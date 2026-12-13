"""search_articles: BM25 full-text search over article titles and summaries.

For topics that are not tags ("sustainability", "Copenhagen Fashion Week", "store opening"),
where SQL on the tag columns cannot help. The index is built by dbt (model article_search).

The model only sends search words, never SQL: the words are passed as a bound parameter,
so they cannot change the query. The connection is still locked down like query_warehouse:
the fts extension is loaded first, because with external access off DuckDB cannot load it;
then external access is turned off and the configuration is locked so it cannot be turned on again.
"""
import duckdb

from agent.warehouse import format_result
from ops.db import DB_LOCK

MAX_RESULTS = 10
MAX_QUERY_CHARS = 200

SEARCH_SQL = """
select round(score, 2) as score, published_week, source, news_type, title, link, summary_en
from (
    select *, fts_marts_article_search.match_bm25(article_id, ?) as score
    from marts.article_search
    where is_fashion or not ?
)
where score is not null
order by score desc, published_week desc
limit ?
"""


def connect_for_search(db_path: str) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect(db_path, read_only=True)
    try:
        con.execute("load fts")
        con.execute("set enable_external_access = false")
        con.execute("set lock_configuration = true")
    except Exception:
        con.close()
        raise
    return con


class SearchRejected(ValueError):
    """The search text is empty or too long."""


def search_rows(query: str, db_path: str, only_fashion: bool = True,
                max_results: int = MAX_RESULTS) -> tuple[list[str], list[tuple]]:
    """(columns, rows) of the best-matching articles. Raises SearchRejected or duckdb.Error."""
    query = (query or "").strip()
    if not query:
        raise SearchRejected("the search text is empty.")
    if len(query) > MAX_QUERY_CHARS:
        raise SearchRejected(f"use at most {MAX_QUERY_CHARS} characters of keywords.")
    with DB_LOCK, connect_for_search(db_path) as con:
        relation = con.execute(SEARCH_SQL, [query, only_fashion, max_results])
        columns = [d[0] for d in relation.description]
        return columns, relation.fetchall()


def search_articles(query: str, db_path: str, only_fashion: bool = True,
                    max_results: int = MAX_RESULTS) -> str:
    """For the agent: the best-matching articles as a pipe-separated table, or a message."""
    try:
        columns, rows = search_rows(query, db_path, only_fashion, max_results)
    except SearchRejected as e:
        return f"Search rejected: {e}"
    except duckdb.Error as e:
        return f"Search error: {e}"
    if not rows:
        return "No articles match these words. Try other or fewer keywords."
    return format_result(columns, rows, truncated=False)


if __name__ == "__main__":
    # See exactly what the agent will see: python -m agent.search "sustainability"
    import sys

    from agent.warehouse import db_path_from_env

    if len(sys.argv) != 2:
        sys.exit('Usage: python -m agent.search "keywords"')
    print(search_articles(sys.argv[1], db_path_from_env()))
