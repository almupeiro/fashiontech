"""Tests for the refresh orchestrator: which week is due, and how a failing step is reported."""
import sys
from datetime import date

import duckdb
import pytest

from ops import refresh
from ops.refresh import brief_due, last_complete_week, run_step


def test_last_complete_week_is_the_week_that_has_ended():
    assert last_complete_week(date(2026, 12, 20)) == date(2026, 12, 7)    # Sunday: week of 14th not over
    assert last_complete_week(date(2026, 12, 21)) == date(2026, 12, 14)   # Monday: now it is
    assert last_complete_week(date(2026, 12, 23)) == date(2026, 12, 14)   # still that week on Wednesday


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "test.duckdb")
    with duckdb.connect(path) as con:
        con.execute("create schema marts")
        con.execute("create table marts.fct_articles (published_week date, is_fashion boolean)")
        con.execute("insert into marts.fct_articles values ('2026-12-14', true), ('2026-12-07', false)")
    return path


def test_brief_is_due_once_for_a_complete_week_with_fashion_articles(db, tmp_path):
    monday = date(2026, 12, 21)
    assert brief_due(db, tmp_path, monday) == date(2026, 12, 14)
    (tmp_path / "2026-12-14.md").write_text("done")
    assert brief_due(db, tmp_path, monday) is None                 # already written


def test_no_brief_for_a_week_without_fashion_articles(db, tmp_path):
    assert brief_due(db, tmp_path, date(2026, 12, 14)) is None     # week of 7th: only non-fashion


def test_run_step_reports_success_and_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(refresh, "LOG_FILE", tmp_path / "refresh.log")
    ok = run_step("hello", [sys.executable, "-c", "print('hi')"])
    bad = run_step("boom", [sys.executable, "-c", "import sys; print('oops'); sys.exit(3)"])
    assert ok["ok"] and ok["last_lines"] == ["hi"]
    assert not bad["ok"] and bad["last_lines"] == ["oops"]
    assert "FAILED" in (tmp_path / "refresh.log").read_text(encoding="utf-8")


def test_wait_for_network_returns_once_the_connection_is_up():
    answers = iter([False, False, True])        # no Wi-Fi yet, then connected
    naps = []
    assert refresh.wait_for_network(wait_s=60, every_s=10, check=lambda: next(answers),
                                    sleep=naps.append)
    assert naps == [10, 10]


def test_wait_for_network_gives_up_after_the_limit():
    assert not refresh.wait_for_network(wait_s=0, check=lambda: False, sleep=lambda s: None)


@pytest.mark.parametrize("status, expected", [
    ({"ok": [], "failed": ["WWD", "Hypebeast"]}, True),        # no network
    ({"ok": ["WWD"], "failed": ["Hypebeast"]}, False),         # one bad feed: carry on
    ({"ok": ["WWD"], "failed": []}, False),
    ({"ok": [], "failed": []}, False),                         # no feeds enabled: nothing failed
])
def test_ingest_fails_only_when_every_feed_failed(status, expected):
    from ingest.pipeline import all_feeds_failed
    assert all_feeds_failed(status) is expected