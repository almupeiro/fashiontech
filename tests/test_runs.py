"""Tests for ops/runs.py, on a temporary DuckDB file."""
import json

import duckdb
import pytest

from ops.runs import track_run


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "test.duckdb")


def fetch_runs(db_path):
    with duckdb.connect(db_path, read_only=True) as con:
        cols = [c[0] for c in con.sql("describe ops.runs").fetchall()]
        return [dict(zip(cols, row)) for row in con.sql("select * from ops.runs").fetchall()]


def test_successful_run_is_recorded_with_usage(db_path):
    with track_run("agent_question", db_path, model="m", details={"question": "q?"}) as run:
        run.add_usage(100, 40, 20, 0.001, calls=2)
        run.add_usage(50, 50, 10, None)          # unknown price counts as 0
    [row] = fetch_runs(db_path)
    assert row["status"] == "ok" and row["error"] is None
    assert row["run_type"] == "agent_question" and row["model"] == "m"
    assert (row["llm_calls"], row["prompt_tokens"], row["cached_tokens"], row["completion_tokens"]) == (3, 150, 90, 30)
    assert row["cost_usd"] == pytest.approx(0.001)
    assert json.loads(row["details"]) == {"question": "q?"}
    assert row["duration_s"] >= 0


def test_failed_run_is_recorded_and_exception_reraised(db_path):
    with pytest.raises(ValueError):
        with track_run("tag", db_path) as run:
            run.add_usage(10, 0, 5, 0.0001)
            raise ValueError("boom")
    [row] = fetch_runs(db_path)
    assert row["status"] == "error"
    assert row["error"] == "ValueError: boom"
    assert row["prompt_tokens"] == 10           # usage before the failure is kept


def test_exit_with_message_is_an_error(db_path):
    with pytest.raises(SystemExit):
        with track_run("agent_question", db_path):
            raise SystemExit("Could not reach the LLM provider")
    [row] = fetch_runs(db_path)
    assert row["status"] == "error" and "Could not reach" in row["error"]


def test_partial_status_set_inside_the_block(db_path):
    with track_run("tag", db_path) as run:
        run.status = "partial"
    assert fetch_runs(db_path)[0]["status"] == "partial"


def test_runs_accumulate(db_path):
    for _ in range(3):
        with track_run("eval", db_path):
            pass
    assert len(fetch_runs(db_path)) == 3


def test_logging_failure_does_not_break_the_work(tmp_path, capsys):
    bad_path = str(tmp_path / "missing_dir" / "x.duckdb")   # directory does not exist
    with track_run("eval", bad_path) as run:
        run.details["ok"] = True
    assert "could not record the run" in capsys.readouterr().err
