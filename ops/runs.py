"""Record every run (tagging, agent question, evaluation, brief) in ops.runs.

Usage:

    with track_run("agent_question", db_path, model=model) as run:
        ...do the work...
        run.add_usage(prompt_tokens, cached_tokens, completion_tokens, cost_usd, calls=2)
        run.details["question"] = question

The row is written when the block ends, whether it ends well or with an exception:
a failed run is exactly the one you most want on record. The exception is re-raised.

Show the latest runs and totals:  python -m ops.runs
"""
import json
import sys
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone

import duckdb

from ops.db import DB_LOCK

DDL = """
create schema if not exists ops;
create table if not exists ops.runs (
    run_id            varchar primary key,
    run_type          varchar not null,     -- tag, agent_question, eval, brief
    started_at        timestamptz not null,
    finished_at       timestamptz,
    duration_s        double,
    status            varchar not null,     -- ok, partial, error, interrupted
    model             varchar,
    llm_calls         integer,
    prompt_tokens     bigint,
    cached_tokens     bigint,
    completion_tokens bigint,
    cost_usd          double,
    error             varchar,
    details           json
);
"""


@dataclass
class Run:
    run_type: str
    model: str | None = None
    run_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    status: str = "ok"          # the code inside the block may set "partial"
    llm_calls: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    details: dict = field(default_factory=dict)

    def add_usage(self, prompt_tokens: int, cached_tokens: int, completion_tokens: int,
                  cost_usd: float | None, calls: int = 1) -> None:
        self.llm_calls += calls
        self.prompt_tokens += prompt_tokens
        self.cached_tokens += cached_tokens
        self.completion_tokens += completion_tokens
        self.cost_usd += cost_usd or 0.0


def save_run(db_path: str, run: Run, error: str | None) -> None:
    finished_at = datetime.now(timezone.utc)
    row = {
        "run_id": run.run_id,
        "run_type": run.run_type,
        "started_at": run.started_at,
        "finished_at": finished_at,
        "duration_s": (finished_at - run.started_at).total_seconds(),
        "status": run.status,
        "model": run.model,
        "llm_calls": run.llm_calls,
        "prompt_tokens": run.prompt_tokens,
        "cached_tokens": run.cached_tokens,
        "completion_tokens": run.completion_tokens,
        "cost_usd": run.cost_usd,
        "error": error,
        "details": json.dumps(run.details, default=str, ensure_ascii=False),
    }
    # A short write connection: DuckDB allows only one writing process at a time.
    with DB_LOCK, duckdb.connect(db_path) as con:
        con.execute(DDL)
        con.execute(
            f"insert into ops.runs ({', '.join(row)}) values ({', '.join('?' for _ in row)})",
            list(row.values()),
        )


@contextmanager
def track_run(run_type: str, db_path: str, model: str | None = None, details: dict | None = None):
    run = Run(run_type=run_type, model=model, details=dict(details or {}))
    error = None
    try:
        yield run
    except KeyboardInterrupt:
        run.status, error = "interrupted", "KeyboardInterrupt"
        raise
    except GeneratorExit:
        # A streaming response whose client went away (e.g. the browser tab was closed).
        run.status, error = "interrupted", "client disconnected"
        raise
    except SystemExit as e:
        if e.code not in (None, 0):
            run.status, error = "error", str(e.code)
        raise
    except BaseException as e:
        run.status, error = "error", f"{type(e).__name__}: {e}"
        raise
    finally:
        try:
            save_run(db_path, run, error)
        except duckdb.Error as e:
            # Logging must never break the work it logs (e.g. the database is locked).
            print(f"Warning: could not record the run in ops.runs: {e}", file=sys.stderr)


def main() -> None:
    from agent.warehouse import connect_read_only, db_path_from_env

    with DB_LOCK, connect_read_only(db_path_from_env()) as con:
        exists = con.sql(
            "select count(*) from information_schema.tables "
            "where table_schema = 'ops' and table_name = 'runs'"
        ).fetchall()[0][0]
        if not exists:
            print("No runs recorded yet.")
            return
        print("Latest runs:")
        con.sql("""
            select strftime(started_at, '%Y-%m-%d %H:%M') as started, run_type, status,
                   llm_calls as calls, prompt_tokens + completion_tokens as tokens,
                   round(cost_usd, 4) as cost_usd, round(duration_s, 1) as secs,
                   left(coalesce(error, ''), 60) as error
            from ops.runs order by started_at desc limit 15
        """).show()
        print("Totals by type:")
        con.sql("""
            select run_type, count(*) as runs,
                   count(*) filter (where status <> 'ok') as not_ok,
                   sum(llm_calls) as calls, round(sum(cost_usd), 4) as cost_usd,
                   round(100 * sum(cached_tokens) / nullif(sum(prompt_tokens), 0)) as cache_pct
            from ops.runs group by run_type order by run_type
        """).show()


if __name__ == "__main__":
    main()
