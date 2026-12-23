"""Evaluate the agent on questions whose answers we compute ourselves with SQL.

    python -m evals.agent_questions            # all questions
    python -m evals.agent_questions --only 2   # one question, by number

For each question: compute the truth with hand-written SQL, run the agent, compare.
Results (answers, SQL, checks, cost) are saved to evals/results/agent_<timestamp>.json.
Each full run costs about 1-2 US cents.
"""
import argparse
import json
import logging
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import openai

from agent.graph import build_graph
from agent.runner import run_agent
from agent.warehouse import connect_read_only, db_path_from_env
from ops.budget import BudgetError, remaining_budget_usd
from ops.runs import track_run
from evals.checks import check_links, check_pairs

RESULTS_DIR = Path(__file__).parent / "results"

LATEST_WEEK = "(select max(published_week) from marts.fct_articles)"


def q(con, sql: str) -> list[tuple]:
    return con.sql(sql).fetchall()


def case_top_brands(con):
    """Top brands of the latest week: every brand above the tie at the cut-off must be right."""
    rows = q(con, f"""
        select tag_key, count(distinct article_id) as n
        from marts.fct_article_tags
        where tag_type = 'brand' and is_fashion and published_week = {LATEST_WEEK}
        group by tag_key order by n desc
    """)
    # Brands with more articles than the 5th brand: their place in the ranking is unambiguous.
    cutoff = rows[4][1]
    expected = [(key, n) for key, n in rows if n > cutoff]
    return "Which brands got the most coverage in the latest week?", \
        lambda answer: check_pairs(answer, expected)


def case_collaborations(con):
    """All collaborations of the latest week, with links: recall and no invented links."""
    expected = {r[0] for r in q(con, f"""
        select link from marts.fct_articles
        where news_type = 'collaboration' and is_fashion and published_week = {LATEST_WEEK}
    """)}
    known = {r[0] for r in q(con, "select link from marts.fct_articles")}
    return "List all of this week's fashion collaborations, with the link to each article.", \
        lambda answer: check_links(answer, expected, known, min_recall=0.9)


def case_non_fashion_by_source(con):
    """Trap: weekly_brand_summary has fashion only, so the agent must use fct_articles."""
    expected = q(con, """
        select source, count(*) from marts.fct_articles where not is_fashion group by 1
    """)
    return "How many articles per source were not about fashion?", \
        lambda answer: check_pairs(answer, expected)


def case_nike_sources(con):
    """Trap: summing source_count over news types double-counts (the '6 sources' bug)."""
    (n,) = q(con, f"""
        select count(distinct source) from marts.fct_article_tags
        where tag_type = 'brand' and tag_key = 'nike' and is_fashion
          and published_week = {LATEST_WEEK}
    """)[0]
    return "In how many different sources did Nike appear in the latest week?", \
        lambda answer: check_pairs(answer, [("Nike", n)])


def case_ceo_articles(con):
    """A topic that is not a tag column: needs search_articles (or a text filter in SQL)."""
    expected = {r[0] for r in q(con, f"""
        select link from marts.fct_articles
        where is_fashion and published_week = {LATEST_WEEK}
          and regexp_matches(title || ' ' || summary_en, '\\bCEO\\b', 'i')
    """)}
    known = {r[0] for r in q(con, "select link from marts.fct_articles")}
    return "Which fashion articles from the latest week are about CEOs? Give the links.", \
        lambda answer: check_links(answer, expected, known, min_recall=0.75)


CASES = [case_top_brands, case_collaborations, case_non_fashion_by_source, case_nike_sources,
         case_ceo_articles]


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate the agent on questions with known answers.")
    parser.add_argument("--only", type=int, help="run only question number N (1-based)")
    args = parser.parse_args()
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    db_path = db_path_from_env()
    graph, model = build_graph(db_path)
    try:
        remaining = remaining_budget_usd(db_path, model)
    except BudgetError as e:
        sys.exit(str(e))
    selected = [(i, c) for i, c in enumerate(CASES, 1) if args.only in (None, i)]

    with track_run("eval", db_path, model=model, details={"only": args.only}) as run:
        records = []
        for i, make_case in selected:
            if sum(r["cost_usd"] or 0 for r in records) >= remaining:
                print("\nStopped: daily spending cap reached (DAILY_BUDGET_USD in .env).")
                run.status = "partial"
                run.details["stopped_by_budget"] = True
                break
            with connect_read_only(db_path) as con:
                question, check = make_case(con)
            print(f"\n[{i}] {question}")
            try:
                result = run_agent(graph, model, question)
            except openai.AuthenticationError:
                raise   # a bad key will fail every question: stop now
            except openai.APIError as e:
                # Network or provider failure: record it and go on with the next question,
                # so one outage does not throw away the other results.
                print(f"    ERROR | {type(e).__name__}: {e}")
                records.append({"case": make_case.__name__, "passed": False, "status": "ERROR",
                                "detail": f"{type(e).__name__}: {e}", "question": question,
                                "cost_usd": None})
                continue
            passed, detail = check(result.answer or "")
            if result.stopped_at_limit:
                passed, detail = False, "agent hit the step limit"
            status = "PASS" if passed else "FAIL"
            cost = f"${result.cost_usd:.4f}" if result.cost_usd is not None else "?"
            print(f"    {status} | {detail} | {len(result.queries)} queries | {cost}")
            records.append({"case": make_case.__name__, "passed": passed, "status": status,
                            "detail": detail, **asdict(result)})

        total_cost = sum(r["cost_usd"] or 0 for r in records)
        n_passed = sum(r["passed"] for r in records)
        n_errors = sum(r["status"] == "ERROR" for r in records)
        errors_text = f" | {n_errors} could not run (see ERROR above)" if n_errors else ""
        print(f"\n{n_passed}/{len(records)} passed{errors_text} | total ${total_cost:.4f}")

        RESULTS_DIR.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out = RESULTS_DIR / f"agent_{stamp}.json"
        out.write_text(json.dumps({"model": model, "results": records}, indent=2, ensure_ascii=False),
                       encoding="utf-8")
        print(f"Saved answers and SQL to {out.relative_to(Path.cwd()) if out.is_relative_to(Path.cwd()) else out}")
        for r in records:
            if r["status"] != "ERROR":
                run.add_usage(r["prompt_tokens"], r["cached_tokens"], r["completion_tokens"],
                              r["cost_usd"], calls=r["llm_calls"])
        run.details.update(passed=n_passed, total=len(records), errors=n_errors, results_file=out.name)
        # status = could it run? Quality (passed/total) lives in details, not in status.
        if n_errors:
            run.status = "partial"


if __name__ == "__main__":
    main()
