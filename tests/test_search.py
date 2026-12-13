"""Tests for agent/search.py on a small temporary database with its own BM25 index."""
import datetime as dt

import duckdb
import pytest

from agent.search import connect_for_search, search_articles

ARTICLES = [
    ("a1", "Hypebeast", True, "collaboration", "Nike and Stussy launch a recycled sneaker",
     "A sneaker made from recycled materials.", "https://example.com/a1"),
    ("a2", "WWD", True, "business", "Luxury group reports quarterly sales",
     "Sales fell in the third quarter.", "https://example.com/a2"),
    ("a3", "Hypebeast", False, "launch", "New recycled phone case",
     "A phone case from recycled plastic.", "https://example.com/a3"),
]


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "test.duckdb")
    with duckdb.connect(path) as con:
        try:
            con.execute("install fts; load fts")
        except duckdb.Error as e:
            pytest.skip(f"fts extension not available: {e}")
        con.execute("create schema marts")
        con.execute("""create table marts.article_search (article_id varchar, source varchar,
            published_week date, is_fashion boolean, news_type varchar, title varchar,
            summary_en varchar, link varchar)""")
        for a in ARTICLES:
            con.execute("insert into marts.article_search values (?, ?, ?, ?, ?, ?, ?, ?)",
                        [a[0], a[1], dt.date(2026, 12, 7), *a[2:]])
        con.execute("pragma create_fts_index('marts.article_search', 'article_id', "
                    "'title', 'summary_en', overwrite=1)")
    return path


def test_finds_matching_fashion_article(db_path):
    result = search_articles("recycled sneaker", db_path)
    assert "https://example.com/a1" in result
    assert "https://example.com/a3" not in result     # not fashion


def test_can_include_non_fashion(db_path):
    result = search_articles("recycled", db_path, only_fashion=False)
    assert "https://example.com/a1" in result and "https://example.com/a3" in result


def test_no_match_gives_a_clear_message(db_path):
    assert search_articles("copenhagen", db_path).startswith("No articles match")


def test_sql_in_the_search_text_is_just_words(db_path):
    result = search_articles("x'); drop table marts.article_search; --", db_path)
    assert not result.startswith("Search error")
    with duckdb.connect(db_path, read_only=True) as con:
        assert con.sql("select count(*) from marts.article_search").fetchall()[0][0] == 3


def test_empty_and_too_long_queries_are_rejected(db_path):
    assert search_articles("   ", db_path).startswith("Search rejected")
    assert search_articles("x" * 201, db_path).startswith("Search rejected")


def test_search_connection_is_locked_down(db_path, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("do-not-leak")
    with connect_for_search(db_path) as con:
        for sql in [f"select content from read_text('{secret.as_posix()}')",
                    "set enable_external_access = true",
                    "set lock_configuration = false"]:
            with pytest.raises(duckdb.Error):
                con.execute(sql)
