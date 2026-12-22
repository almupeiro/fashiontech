"""Bring the data up to date in one command: ingest -> tag -> dbt build -> brief if one is due.

    python -m ops.refresh              # what the scheduled task runs every few hours
    python -m ops.refresh --no-brief   # skip the brief step

Each step is the same command you would type by hand, run as a separate process, so a step
behaves exactly as it does in the terminal and records its own row in ops.runs. The refresh
itself is recorded too (run_type "refresh"), with every step's result. Its cost stays 0
there, because tagging and the brief already record theirs; adding them would count twice.

Before the first step it waits for the network (up to 3 minutes): a run started right after
the laptop wakes up would otherwise fail at every step.

If a step fails, the later steps are skipped: dbt on half-tagged data is fine, but a brief
on stale tables is not worth paying for. Every step is idempotent, so the next scheduled
run simply catches up. That is also why there is no retry loop here.

The brief is written for the last complete week (Monday to Sunday) once, as soon as it is
missing: on Monday morning normally, or on Tuesday if the laptop was off on Monday.

Output also goes to logs/refresh.log, since a scheduled task has no console to look at.
"""
import argparse
import socket
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from agent.warehouse import connect_read_only, db_path_from_env
from brief.weekly import BRIEFS_DIR
from ops.db import DB_LOCK
from ops.runs import track_run

ROOT = Path(__file__).resolve().parent.parent
LOG_FILE = ROOT / "logs" / "refresh.log"
TAG_LIMIT = 500          # per refresh; normal traffic is about 30-60 new articles a day
STEP_TIMEOUT_S = 30 * 60  # a hung step must not block the next scheduled run forever
NETWORK_WAIT_S = 3 * 60   # after waking up, the Wi-Fi can take a minute or two to connect
NETWORK_CHECK_HOST = "api.deepseek.com"


def network_ready(host: str = NETWORK_CHECK_HOST) -> bool:
    """Can we resolve a name? Every step needs DNS: the feeds and the LLM provider."""
    try:
        socket.getaddrinfo(host, 443)
        return True
    except OSError:
        return False


def wait_for_network(wait_s: float = NETWORK_WAIT_S, every_s: float = 10,
                     check=network_ready, sleep=time.sleep) -> bool:
    """Wait until the network is up, at most wait_s seconds.

    After the laptop wakes up, Windows starts the missed run at once, often before the Wi-Fi
    has connected. Waiting a little avoids a run that fails at every step."""
    deadline = time.monotonic() + wait_s
    while not check():
        if time.monotonic() >= deadline:
            return False
        sleep(every_s)
    return True


def last_complete_week(today: date) -> date:
    """Monday of the last week that has fully ended. On a Sunday that is still last week."""
    this_monday = today - timedelta(days=today.weekday())
    return this_monday - timedelta(days=7)


def brief_due(db_path: str, briefs_dir: Path, today: date) -> date | None:
    """The week that needs a brief, or None: complete, has fashion articles, no file yet."""
    week = last_complete_week(today)
    if (briefs_dir / f"{week}.md").exists():
        return None
    with DB_LOCK, connect_read_only(db_path) as con:
        [(n,)] = con.execute(
            "select count(*) from marts.fct_articles where published_week = ? and is_fashion",
            [week],
        ).fetchall()
    return week if n else None


def dbt_command() -> list[str]:
    """dbt is installed next to python in the virtual environment (Scripts/ on Windows)."""
    exe = Path(sys.executable).with_name("dbt.exe" if sys.platform == "win32" else "dbt")
    return [str(exe) if exe.exists() else "dbt", "build",
            "--project-dir", str(ROOT / "dbt"), "--profiles-dir", str(ROOT / "dbt")]


def log(message: str) -> None:
    line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
    print(line, flush=True)
    LOG_FILE.parent.mkdir(exist_ok=True)
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_step(name: str, command: list[str]) -> dict:
    """Run one step as its own process; keep the last lines of its output for the log."""
    log(f"--- {name}: {' '.join(command)}")
    start = time.monotonic()
    try:
        done = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=STEP_TIMEOUT_S,
                              # Scheduled runs: no console window popping up for each step.
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ok, output = done.returncode == 0, (done.stdout + done.stderr).strip()
    except subprocess.TimeoutExpired:
        ok, output = False, f"timed out after {STEP_TIMEOUT_S} s"
    seconds = round(time.monotonic() - start, 1)
    tail = output.splitlines()[-5:]
    for line in tail:
        log(f"    {line}")
    log(f"    {'ok' if ok else 'FAILED'} in {seconds} s")
    return {"step": name, "ok": ok, "seconds": seconds, "last_lines": tail}


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest, tag, rebuild dbt and write a due brief.")
    parser.add_argument("--no-brief", action="store_true", help="never write the brief")
    args = parser.parse_args()

    db_path = db_path_from_env()
    python = sys.executable
    steps = [
        ("ingest", [python, "-m", "ingest.pipeline"]),
        ("tag", [python, "-m", "tagging.tag_articles", "--limit", str(TAG_LIMIT)]),
        ("dbt", dbt_command()),
    ]

    with track_run("refresh", db_path) as run:
        results = []
        if not wait_for_network():
            log(f"--- network: still no connection after {NETWORK_WAIT_S} s, nothing to do")
            results.append({"step": "network", "ok": False, "seconds": NETWORK_WAIT_S,
                             "last_lines": ["no network"]})
            steps = []          # the next scheduled run will catch up
        for name, command in steps:
            results.append(run_step(name, command))
            if not results[-1]["ok"]:
                break

        if all(r["ok"] for r in results) and not args.no_brief:
            week = brief_due(db_path, BRIEFS_DIR, date.today())
            if week:
                results.append(run_step("brief", [python, "-m", "brief.weekly", "--week", str(week)]))
            else:
                log("--- brief: not due (already written, or no complete week with data)")

        run.details["steps"] = results
        failed = [r["step"] for r in results if not r["ok"]]
        if failed:
            run.status = "error"
            run.details["failed_step"] = failed[0]
        log(f"=== refresh {'FAILED at ' + failed[0] if failed else 'ok'}")
    if failed:
        sys.exit(1)   # a non-zero exit code shows up as a failed run in Task Scheduler


if __name__ == "__main__":
    main()
