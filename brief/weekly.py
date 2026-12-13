"""Write the weekly fashion brief: fixed data, one LLM call, validated, saved as Markdown.

    python -m brief.weekly                     # latest week
    python -m brief.weekly --week 2026-12-07   # a given week (its Monday)
    python -m brief.weekly --dry-run           # print the prompt, do not call the API

Saves briefs/<week>.md and records the run in ops.runs.
"""
import argparse
import logging
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import openai

from agent.warehouse import connect_read_only, db_path_from_env
from brief.compose import (SYSTEM_PROMPT, cited_refs, gather_week, latest_week, render_brief,
                           user_prompt, validate_draft, word_count)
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the weekly fashion brief.")
    parser.add_argument("--week", type=date.fromisoformat, help="Monday of the week (YYYY-MM-DD)")
    parser.add_argument("--dry-run", action="store_true", help="print the prompt, do not call the API")
    args = parser.parse_args()
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    db_path = db_path_from_env()
    with connect_read_only(db_path) as con:
        week = args.week or latest_week(con)
        data = gather_week(con, week)
    if not data.articles:
        sys.exit(f"No fashion articles for the week of {week}.")

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt(data)}]
    if args.dry_run:
        print("=== SYSTEM ===\n" + SYSTEM_PROMPT + "\n=== USER ===\n" + messages[1]["content"])
        return

    config = load_config(["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_BRIEF"])
    model = config["LLM_MODEL_BRIEF"]
    client = make_client(config)
    known_refs = set(data.by_ref)

    with track_run("brief", db_path, model=model,
                   details={"week": str(week), "articles": len(data.articles)}) as run:
        draft, issues = "", []
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                draft, prompt_t, cached_t, completion_t, finish = call_model(client, model, messages)
            except openai.APIConnectionError:
                sys.exit("Could not reach the LLM provider (network or DNS problem).")
            run.add_usage(prompt_t, cached_t, completion_t,
                          estimate_cost_usd(model, prompt_t, cached_t, completion_t))
            issues = validate_draft(draft, known_refs)
            if finish == "length":
                issues.append("The draft was cut off: it hit the output token limit.")
            print(f"Attempt {attempt}: {word_count(draft)} words, "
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
            run.status = "error"
            run.details["rejected_draft"] = draft   # keep it, to see what went wrong
            sys.exit("The brief is not valid after retrying; nothing was saved. "
                     "See ops.runs for the problems.")

        BRIEFS_DIR.mkdir(exist_ok=True)
        out = BRIEFS_DIR / f"{week}.md"
        out.write_text(render_brief(draft, data, model, run.cost_usd,
                                    datetime.now(timezone.utc).date()), encoding="utf-8")
        run.details["file"] = out.name

    cache_pct = 100 * run.cached_tokens / run.prompt_tokens if run.prompt_tokens else 0
    print(f"Saved {out.relative_to(Path.cwd()) if out.is_relative_to(Path.cwd()) else out} | "
          f"{run.llm_calls} LLM call(s) | input {run.prompt_tokens} tokens ({cache_pct:.0f}% cached) | "
          f"output {run.completion_tokens} | ${run.cost_usd:.4f}")


if __name__ == "__main__":
    main()
