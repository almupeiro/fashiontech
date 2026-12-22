"""Tests for agent/warehouse.py. They use a small temporary DuckDB file, never the real one."""
import duckdb
import pytest

from agent.warehouse import QueryRejected, check_sql, run_query


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "test.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("create schema marts")
        con.execute("create table marts.t as select range as id, 'row ' || range as name from range(120)")
    return str(path)


# --- check_sql -------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "select 1",
    "  SELECT * FROM marts.t  ",
    "with a as (select 1 as x) select * from a",
    "select ';' as semicolon_inside_a_string",
    "select 1;",
])
def test_check_sql_accepts_single_select(sql):
    check_sql(sql)


@pytest.mark.parametrize("sql", [
    "",
    "   ",
    "delete from marts.t",
    "drop table marts.t",
    "insert into marts.t values (1, 'x')",
    "select 1; drop table marts.t",
    "attach 'other.db'",
    "copy (select 1) to 'out.csv'",
    "set enable_external_access = true",
    "install httpfs",
    "this is not sql",
])
def test_check_sql_rejects_everything_else(sql):
    with pytest.raises(QueryRejected):
        check_sql(sql)


# --- run_query -------------------------------------------------------------

def test_run_query_returns_header_rows_and_count(db_path):
    result = run_query("select id, name from marts.t where id < 3 order by id", db_path)
    lines = result.splitlines()
    assert lines[0] == "id | name"
    assert lines[1] == "0 | row 0"
    assert lines[-1] == "(3 rows)"


def test_run_query_truncates_and_says_so(db_path):
    result = run_query("select * from marts.t", db_path, max_rows=10)
    lines = result.splitlines()
    assert len(lines) == 1 + 10 + 1   # header + 10 rows + note
    assert "first 10 rows only" in lines[-1]


def test_run_query_exact_limit_is_not_truncated(db_path):
    result = run_query("select * from marts.t limit 10", db_path, max_rows=10)
    assert result.splitlines()[-1] == "(10 rows)"


def test_run_query_returns_rejection_as_text(db_path):
    result = run_query("drop table marts.t", db_path)
    assert result.startswith("Query rejected:")
    # and the table is still there
    assert run_query("select count(*) as n from marts.t", db_path).splitlines()[1] == "120"


def test_run_query_returns_sql_errors_as_text(db_path):
    result = run_query("select missing_column from marts.t", db_path)
    assert result.startswith("SQL error:")
    assert "missing_column" in result


def test_run_query_cannot_read_files(db_path, tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("LLM_API_KEY=do-not-leak")
    result = run_query(f"select content from read_text('{secret.as_posix()}')", db_path)
    assert result.startswith("SQL error:")
    assert "do-not-leak" not in result


def test_run_query_stops_a_query_that_runs_too_long(db_path):
    import time
    start = time.monotonic()
    out = run_query("select sum(a.range * b.range) from range(100000) a, range(100000) b",
                    db_path, timeout_s=0.5)
    assert out.startswith("Query stopped") and time.monotonic() - start < 10
    assert run_query("select 1 as x", db_path, timeout_s=0.5).startswith("x")   # fast ones unaffected


def test_run_query_cuts_long_cells(db_path):
    result = run_query("select repeat('x', 1000) as long_text", db_path)
    cell = result.splitlines()[1]
    assert len(cell) <= 301 and cell.endswith("…")
