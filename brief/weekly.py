"""Write the weekly fashion brief: fixed data, one LLM call, validated, saved as Markdown.

    python -m brief.weekly                     # latest week
    python -m brief.weekly --week 2026-12-07   # a given week (its Monday)
    python -m brief.weekly --dry-run           # print the prompt, do not call the API

Saves briefs/<week>.md and records the run in ops.runs.
"""
import argparse
import logging
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

import openai

from agent.warehouse import connect_read_only, db_path_from_env
from brief.compose import (SYSTEM_PROMPT, cited_refs, gather_week, latest_week, render_brief,
                           user_prompt, validate_draft, word_count)
from ops.budget import BudgetError, check_budget
from ops.db import DB_LOCK
from ops.runs import track_run
from tagging.llm import estimate_cost_usd, load_config, make_client

BRIEFS_DIR = Path(__file__).resolve().parent.parent / "briefs"
MAX_ATTEMPTS = 2
MAX_OUTPUT_TOKENS = 1500


def call_model(client, model: str, messages: list[dict]):
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.3,              # a little variety in wording; facts come from the input
        max_tokens=MAX_OUTPUT_TOKENS,
        extra_body={"thinking": {"type": "disabled"}},
    )
    usage = response.usage
    cached = getattr(usage, "prompt_cache_hit_tokens", None) or 0
    return (response.choices[0].message.content or "",
            usage.prompt_tokens, cached, usage.completion_tokens,
            response.choices[0].finish_reason)


class BriefError(RuntimeError):
    """The brief could not be written. kind: "no_data", "budget", "unreachable" or "invalid"."""

    def __init__(self, message: str, kind: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class BriefResult:
    week: date
    path: Path
    attempts: int
    words: int
    articles_cited: int
    llm_calls: int
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    cost_usd: float


def load_week(db_path: str, week: date | None = None):
    with DB_LOCK, connect_read_only(db_path) as con:
        week = week or latest_week(con)
        data = gather_week(con, week)
    if not data.articles:
        raise BriefError(f"No fashion articles for the week of {week}.", "no_data")
    return data


def generate_brief(db_path: str, week: date | None = None, briefs_dir: Path = BRIEFS_DIR,
                   log=print) -> BriefResult:
    """Gather the week, call the LLM (with one retry), validate, save Markdown, record the run."""
    data = load_week(db_path, week)
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt(data)}]
    config = load_config(["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_BRIEF"])
    model = config["LLM_MODEL_BRIEF"]
    try:
        check_budget(db_path, model)
    except BudgetError as e:
        raise BriefError(str(e), "budget") from e
    client = make_client(config)
    known_refs = set(data.by_ref)

    with track_run("brief", db_path, model=model,
                   details={"week": str(data.week), "articles": len(data.articles)}) as run:
        draft, issues = "", []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                draft, prompt_t, cached_t, completion_t, finish = call_model(client, model, messages)
            except openai.APIConnectionError as e:
                raise BriefError("Could not reach the LLM provider (network or DNS problem).",
                                 "unreachable") from e
            run.add_usage(prompt_t, cached_t, completion_t,
                          estimate_cost_usd(model, prompt_t, cached_t, completion_t))
            issues = validate_draft(draft, known_refs)
            if finish == "length":
                issues.append("The draft was cut off: it hit the output token limit.")
            log(f"Attempt {attempt}: {word_count(draft)} words, "
                f"{len(set(cited_refs(draft)))} articles cited, "
                f"{'valid' if not issues else 'problems: ' + ' '.join(issues)}")
            if not issues:
                break
            # Show the model its own draft and what is wrong with it, once.
            messages += [{"role": "assistant", "content": draft},
                         {"role": "user", "content": "Fix these problems and return the whole "
                          "brief again:\n- " + "\n- ".join(issues)}]

        run.details.update(attempts=attempt, issues=issues,
                           articles_cited=len(set(cited_refs(draft))))
        if issues:
            run.details["rejected_draft"] = draft   # keep it, to see what went wrong
            raise BriefError("The brief is not valid after retrying; nothing was saved. "
                             "See ops.runs for the problems.", "invalid")

        briefs_dir.mkdir(exist_ok=True)
        out = briefs_dir / f"{data.week}.md"
        out.write_text(render_brief(draft, data, model, run.cost_usd,
                                    datetime.now(timezone.utc).date()), encoding="utf-8")
        run.details["file"] = out.name

    return BriefResult(data.week, out, attempt, word_count(draft), len(set(cited_refs(draft))),
                       run.llm_calls, run.prompt_tokens, run.cached_tokens,
                       run.completion_tokens, run.cost_usd)


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the weekly fashion brief.")
    parser.add_argument("--week", type=date.fromisoformat, help="Monday of the week (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true", help="print the prompt, do not call the API")
    args = parser.parse_args()
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)
    db_path = db_path_from_env()

    try:
        if args.dry_run:
            data = load_week(db_path, args.week)
            print("=== SYSTEM ===\n" + SYSTEM_PROMPT + "\n=== USER ===\n" + user_prompt(data))
            return
        r = generate_brief(db_path, args.week)
    except BriefError as e:
        sys.exit(str(e))

    cache_pct = 100 * r.cached_tokens / r.prompt_tokens if r.prompt_tokens else 0
    shown = r.path.relative_to(Path.cwd()) if r.path.is_relative_to(Path.cwd()) else r.path
    print(f"Saved {shown} | {r.llm_calls} LLM call(s) | input {r.prompt_tokens} tokens "
          f"({cache_pct:.0f}% cached) | output {r.completion_tokens} | ${r.cost_usd:.4f}")


if __name__ == "__main__":
    main()