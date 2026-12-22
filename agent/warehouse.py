"""Run SQL written by the LLM against DuckDB, safely, and return the result as text.

Three layers of protection, because the SQL comes from a model:
1. The connection is read-only: DuckDB rejects any write.
2. External access is off: a SELECT cannot read files from disk (read_text('.env') would
   otherwise send the API key to the LLM provider) nor reach the network.
3. Only a single SELECT statement is accepted, checked with DuckDB's own parser, so the
   model gets a clear error instead of a cryptic one.

Errors are returned as text, not raised: the agent reads them and fixes its query.
"""
import os
import threading

import duckdb
from dotenv import load_dotenv

from ops.db import DB_LOCK

MAX_ROWS = 50          # rows returned to the model; more costs tokens and rarely helps
MAX_CELL_CHARS = 300   # long summaries are cut so one row cannot flood the context
QUERY_TIMEOUT_S = 20   # every real query takes well under a second on this data

DEFAULT_DB_PATH = "data/fashion_brief.duckdb"


class QueryRejected(ValueError):
    """The SQL is not a single SELECT statement."""


def db_path_from_env() -> str:
    load_dotenv()
    return os.getenv("DUCKDB_PATH", DEFAULT_DB_PATH)


def check_sql(sql: str) -> None:
    """Raise QueryRejected unless sql is exactly one SELECT (WITH ... SELECT counts)."""
    if not sql or not sql.strip():
        raise QueryRejected("The query is empty.")
    try:
        statements = duckdb.extract_statements(sql)
    except duckdb.Error as e:
        raise QueryRejected(f"The query could not be parsed: {e}") from e
    if len(statements) != 1:
        raise QueryRejected(f"Send exactly one statement, got {len(statements)}.")
    if statements[0].type != duckdb.StatementType.SELECT:
        raise QueryRejected(
            f"Only SELECT queries are allowed, got {statements[0].type.name}."
        )


def connect_read_only(db_path: str) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(
        db_path,
        read_only=True,
        config={"enable_external_access": False},
    )


def _format_cell(value) -> str:
    text = "NULL" if value is None else str(value)
    text = text.replace("\n", " ")
    if len(text) > MAX_CELL_CHARS:
        text = text[:MAX_CELL_CHARS] + "…"
    return text


def format_result(columns: list[str], rows: list[tuple], truncated: bool) -> str:
    """Pipe-separated table: compact for the model and easy to read in the terminal."""
    lines = [" | ".join(columns)]
    lines += [" | ".join(_format_cell(v) for v in row) for row in rows]
    if truncated:
        lines.append(
            f"(showing the first {len(rows)} rows only; aggregate or add a LIMIT)"
        )
    else:
        lines.append(f"({len(rows)} rows)")
    return "\n".join(lines)


def run_query(sql: str, db_path: str, max_rows: int = MAX_ROWS,
              timeout_s: float = QUERY_TIMEOUT_S) -> str:
    """Run one SELECT and return the result, or the error, as text."""
    timer = None
    try:
        check_sql(sql)
        with DB_LOCK, connect_read_only(db_path) as con:
            # The model can write a query that runs for minutes (a huge cross join). It would
            # hold DB_LOCK and freeze the whole API, so a timer interrupts it.
            timer = threading.Timer(timeout_s, con.interrupt)
            timer.start()
            relation = con.sql(sql)
            columns = relation.columns
            # One extra row tells us whether there are more. (DuckDB 2.0 relations have no
            # fetchmany(); limit() also stops DuckDB from computing rows we would discard.)
            rows = relation.limit(max_rows + 1).fetchall()
    except QueryRejected as e:
        return f"Query rejected: {e}"
    except duckdb.InterruptException:
        return (f"Query stopped: it ran for more than {timeout_s:g} s. "
                "Make it cheaper: filter by week, aggregate, avoid joins that multiply rows.")
    except duckdb.Error as e:
        return f"SQL error: {e}"
    finally:
        if timer:
            timer.cancel()
    truncated = len(rows) > max_rows
    return format_result(columns, rows[:max_rows], truncated)


if __name__ == "__main__":
    # See exactly what the agent will see: python -m agent.warehouse "select ..."
    import sys

    if len(sys.argv) != 2:
        sys.exit('Usage: python -m agent.warehouse "select ..."')
    print(run_query(sys.argv[1], db_path_from_env()))
