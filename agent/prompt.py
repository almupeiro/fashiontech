"""System prompt for the agent: what the tables mean, plus the columns read live from DuckDB."""
from agent.warehouse import connect_read_only
from ops.db import DB_LOCK

# What the column names alone do not say. Written by hand, kept short.
TABLE_NOTES = """\
marts.fct_articles: one row per tagged article. Use it to list, count or cite articles.
  - brands, garments, colours, materials are lists (VARCHAR[]); use list_contains() or unnest().
  - is_fashion = false marks articles that are not about fashion (tech, cars, toys...).
  - link is the URL of the original article: always include it when you cite an article.
  - summary_en is a one-line English summary of the article, written by an LLM.
marts.fct_article_tags: one row per article and tag. Best for counting brands, garments, colours, materials.
  - tag_type is one of: brand, garment, colour, material.
  - tag_key is the lowercased value: filter with tag_key = 'nike', never with tag_value.
  - Brands with several names are unified here: Christian Dior is 'dior', Louboutin is
    'christian louboutin', Tiffany is 'tiffany & co.'. The brands list in fct_articles keeps the
    original spellings, so count brands here. If a brand is not found, try tag_key LIKE '%name%'.
  - Includes non-fashion articles: filter is_fashion unless the user asks otherwise.
marts.weekly_brand_summary: one row per week, brand and news_type, fashion articles only.
  - brand_key is lowercased; brand is the display name.
  - For a brand's total in a week, SUM(article_count) over its news types.
  - Never SUM(source_count) across rows: the same source is counted once per news_type row.
    For distinct sources per brand use fct_article_tags: COUNT(DISTINCT source).
  - article_ids can be joined to fct_articles to get titles and links.

All tables:
  - published_week is the Monday (a DATE) of the publication week, in UTC.
  - news_type is one of: launch, collaboration, sale, runway, business, other.
  - The same story can appear in several sources, and is then counted once per source."""

RULES = """\
Rules:
- Answer only from the results of your tools. Never invent brands, numbers or links.
- Never add facts from your own knowledge (e.g. which group owns a brand): the data does not say it.
- If the data cannot answer the question, say so and say what the data does cover.
- Unless the user asks otherwise, consider fashion articles only (is_fashion = true).
- "This week" or "latest week" means the latest published_week in the data (given below).
- Prefer aggregated queries over selecting many rows; results are cut at 50 rows.
- When ranking, break ties by name, and say so if the cut-off falls inside a tie
  (e.g. "8 more brands also have 3 articles").
- If a query fails, read the error, fix the query and try again.
- Be concise. When you mention specific articles, include their title and link.
- Answer in the language of the question."""


def describe_marts(db_path: str) -> str:
    """Column names and types of every table in the marts schema, read from DuckDB."""
    with DB_LOCK, connect_read_only(db_path) as con:
        rows = con.sql(
            """
            select table_name, column_name, data_type
            from information_schema.columns
            where table_schema = 'marts'
              and table_name <> 'article_search'   -- used only by search_articles
            order by table_name, ordinal_position
            """
        ).fetchall()
    tables: dict[str, list[str]] = {}
    for table, column, data_type in rows:
        tables.setdefault(table, []).append(f"{column} {data_type}")
    return "\n".join(f"marts.{t}({', '.join(cols)})" for t, cols in tables.items())


def data_coverage(db_path: str) -> str:
    with DB_LOCK, connect_read_only(db_path) as con:
        first, latest, n = con.sql(
            "select min(published_week), max(published_week), count(*) from marts.fct_articles"
        ).fetchall()[0]
    return (
        f"The data has {n} tagged articles, from the week of {first} to the week of {latest}. "
        f"The latest week is {latest}. The first week may be incomplete: feeds only keep recent articles."
    )


def build_system_prompt(db_path: str) -> str:
    # Static parts first and the part that changes (coverage) last, so the provider can
    # reuse the cached prefix between calls.
    return "\n\n".join([
        "You are a fashion news analyst. You answer questions about recent fashion news "
        "with two tools:\n"
        "- query_warehouse: SQL (DuckDB dialect) over the tables below. Use it for counts, "
        "rankings and filters on brands, garments, colours, materials, news types, sources and weeks.\n"
        "- search_articles: keyword search over titles and summaries. Use it for topics that "
        "are not columns (e.g. sustainability, store openings, a city or an event). You can "
        "combine both: search first, then use SQL on the article links or titles you found.",
        "Tables and columns:\n" + describe_marts(db_path),
        "What the tables mean:\n" + TABLE_NOTES,
        RULES,
        data_coverage(db_path),
    ])
