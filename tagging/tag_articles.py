"""Tag articles from raw.articles with the LLM and store the result in tagging.article_tags.

Run from the repo root:
    python -m tagging.tag_articles --dry-run      # show the prompt, no API call
    python -m tagging.tag_articles --limit 3      # tag 3 articles
    python -m tagging.tag_articles                # tag up to 50 untagged articles
"""
import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone

import duckdb
import openai
from pydantic import ValidationError

from ops.budget import BudgetError, remaining_budget_usd
from ops.runs import track_run
from tagging.llm import estimate_cost_usd, load_config, make_client
from tagging.schema import SCHEMA_VERSION, ArticleTags

log = logging.getLogger("tagging")

# --- Prompt -----------------------------------------------------------------------
# The system prompt is identical for every article, so the provider can serve it from
# its prompt cache. Only the user message changes.

EXAMPLE_OUTPUT = {
    "brands": ["Candiani", "Woolmark"],
    "news_type": "collaboration",
    "is_fashion": True,
    "garments": ["jeans"],
    "colours": ["indigo"],
    "materials": ["merino wool", "denim"],
    "region": "Italy",
    "summary_en": "Italian mill Candiani develops a merino wool denim with Woolmark.",
}

SYSTEM_PROMPT = f"""You tag fashion industry news for a weekly brief.
Read the article (source, title and summary) and return only a json object that follows this JSON Schema:

{json.dumps(ArticleTags.model_json_schema(), indent=2)}

Rules:
- Use only what the article says. Do not guess brands, garments, colours or materials it does not mention.
- Empty lists are fine.
- Write every value in English.

Example output:
{json.dumps(EXAMPLE_OUTPUT)}"""


def user_message(article):
    return f"Source: {article['source']}\nTitle: {article['title']}\nSummary: {article['summary']}"


# --- LLM call with validation and one retry ---------------------------------------


def call_model(client, model, messages):
    resp = client.chat.completions.create(
        model=model,
        messages=messages,
        response_format={"type": "json_object"},
        temperature=0,
        max_tokens=600,
        extra_body={"thinking": {"type": "disabled"}},  # tagging needs no reasoning tokens
    )
    usage = resp.usage
    tokens = {
        "prompt_tokens": usage.prompt_tokens,
        "cached_tokens": getattr(usage, "prompt_cache_hit_tokens", 0) or 0,
        "completion_tokens": usage.completion_tokens,
    }
    return resp.choices[0].message.content or "", tokens


def tag_article(client, model, article, max_attempts=2):
    """Return (tags or None, raw_response, attempts, tokens, error)."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message(article)},
    ]
    total = {"prompt_tokens": 0, "cached_tokens": 0, "completion_tokens": 0}
    content, error = "", None

    for attempt in range(1, max_attempts + 1):
        content, tokens = call_model(client, model, messages)
        for k in total:
            total[k] += tokens[k]
        try:
            if not content.strip():
                raise ValueError("empty response (the API blanks invalid JSON)")
            return ArticleTags.model_validate_json(content), content, attempt, total, None
        except (ValidationError, ValueError) as exc:
            error = str(exc)
            log.warning("  attempt %d invalid: %s", attempt, error.splitlines()[0][:120])
            # Show the model its own output and the error, and ask for a fix.
            messages += [
                {"role": "assistant", "content": content},
                {"role": "user", "content": f"That json was invalid:\n{error[:1000]}\nReturn the corrected json object only."},
            ]
    return None, content, max_attempts, total, error


# --- Storage ----------------------------------------------------------------------

DDL = """
create schema if not exists tagging;
create table if not exists tagging.article_tags (
    article_id varchar primary key,
    brands varchar[], news_type varchar, garments varchar[], colours varchar[],
    materials varchar[], region varchar, summary_en varchar,
    model varchar, attempts integer,
    prompt_tokens integer, cached_tokens integer, completion_tokens integer, cost_usd double,
    raw_response varchar, tagged_at timestamptz,
    is_fashion boolean, schema_version integer
);
-- Tables created before v2 lack these columns: add them without losing rows.
alter table tagging.article_tags add column if not exists is_fashion boolean;
alter table tagging.article_tags add column if not exists schema_version integer;
-- Tags from older schema versions, kept when an article is re-tagged with a new one, so the
-- versions can be compared (python -m evals.tagging_eval --schema-version 2).
create table if not exists tagging.article_tags_archive as
    select * from tagging.article_tags limit 0;
create table if not exists tagging.tag_failures (
    article_id varchar, model varchar, attempts integer, error varchar, raw_response varchar,
    prompt_tokens integer, cached_tokens integer, completion_tokens integer, cost_usd double,
    failed_at timestamptz
);
"""

SELECT_UNTAGGED = """
select a.article_id, a.source, a.title, a.summary
from raw.articles a
-- untagged = no row tagged with the current schema version (older versions get re-tagged)
where not exists (
    select 1 from tagging.article_tags t
    where t.article_id = a.article_id and t.schema_version = ?
)
order by a.published_at desc
limit ?
"""


# The table keeps one row per article, so re-tagging would overwrite the old version.
# Copy every older-version row to the archive first (once: re-running copies nothing new).
ARCHIVE_OLD_VERSIONS = """
insert into tagging.article_tags_archive by name
select * from tagging.article_tags t
where t.schema_version < ?
  and not exists (
    select 1 from tagging.article_tags_archive x
    where x.article_id = t.article_id and x.schema_version = t.schema_version
  )
"""


def save_tags(con, article_id, tags, model, attempts, tokens, cost, raw):
    # Column names spelled out: columns added with ALTER TABLE go to the end,
    # so relying on their order would silently put values in the wrong place.
    row = {
        "article_id": article_id, "brands": tags.brands, "news_type": tags.news_type,
        "is_fashion": tags.is_fashion, "garments": tags.garments, "colours": tags.colours,
        "materials": tags.materials, "region": tags.region, "summary_en": tags.summary_en,
        "model": model, "attempts": attempts, "prompt_tokens": tokens["prompt_tokens"],
        "cached_tokens": tokens["cached_tokens"], "completion_tokens": tokens["completion_tokens"],
        "cost_usd": cost, "raw_response": raw, "tagged_at": datetime.now(timezone.utc),
        "schema_version": SCHEMA_VERSION,
    }
    con.execute(
        f"insert or replace into tagging.article_tags ({', '.join(row)}) "
        f"values ({', '.join('?' for _ in row)})",
        list(row.values()),
    )


def save_failure(con, article_id, model, attempts, error, raw, tokens, cost):
    con.execute(
        "insert into tagging.tag_failures values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [article_id, model, attempts, error, raw, tokens["prompt_tokens"], tokens["cached_tokens"],
         tokens["completion_tokens"], cost, datetime.now(timezone.utc)],
    )


# --- Main -------------------------------------------------------------------------


def main():
    parser = argparse.ArgumentParser(description="Tag untagged articles with the LLM.")
    parser.add_argument("--limit", type=int, default=50, help="max articles to tag (default 50)")
    parser.add_argument("--dry-run", action="store_true", help="print the prompt, do not call the API")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("httpx", "httpx2"):  # openai 3.x logs each request through httpx2
        logging.getLogger(name).setLevel(logging.WARNING)

    config = load_config()
    model = config["LLM_MODEL_TAGGING"]
    db_path = os.environ.get("DUCKDB_PATH", "data/fashion_brief.duckdb")
    # Read before opening the write connection: DuckDB allows one configuration per file.
    try:
        remaining = 0.0 if args.dry_run else remaining_budget_usd(db_path, model)
    except BudgetError as e:
        sys.exit(str(e))
    con = duckdb.connect(db_path)
    con.execute(DDL)

    cols = ["article_id", "source", "title", "summary"]
    rows = con.execute(SELECT_UNTAGGED, [SCHEMA_VERSION, args.limit]).fetchall()
    articles = [dict(zip(cols, row)) for row in rows]
    log.info("%d articles to tag with schema v%d (limit %d), model %s",
             len(articles), SCHEMA_VERSION, args.limit, model)

    if args.dry_run:
        print("\n=== SYSTEM ===\n" + SYSTEM_PROMPT)
        if articles:
            print("\n=== USER (first article) ===\n" + user_message(articles[0]))
        return

    archived = con.execute(ARCHIVE_OLD_VERSIONS, [SCHEMA_VERSION]).fetchone()[0]
    if archived:
        log.info("Archived %d rows tagged with an older schema version", archived)

    client = make_client(config)
    totals = {"ok": 0, "failed": 0, "prompt_tokens": 0, "cached_tokens": 0, "completion_tokens": 0, "cost": 0.0}
    run_details = {"schema_version": SCHEMA_VERSION, "limit": args.limit, "to_tag": len(articles)}

    with track_run("tag", db_path, model=model, details=run_details) as run:
        for i, art in enumerate(articles, 1):
            if totals["cost"] >= remaining:
                # Not an error: what is tagged is saved, and the next run continues from here.
                left = len(articles) - i + 1
                log.warning("Daily spending cap reached (DAILY_BUDGET_USD): %d articles left for later", left)
                run.status = "partial"
                run.details["left_by_budget"] = left
                break
            try:
                tags, raw, attempts, tokens, error = tag_article(client, model, art)
            except openai.AuthenticationError:
                raise  # a wrong key will fail for every article: stop now
            except openai.APIError as exc:  # still failing after the client's own retries
                log.error("[%d/%d] API error, skipped: %s", i, len(articles), exc)
                totals["failed"] += 1
                continue

            cost = estimate_cost_usd(model, **tokens) or 0.0
            for k in ("prompt_tokens", "cached_tokens", "completion_tokens"):
                totals[k] += tokens[k]
            totals["cost"] += cost
            run.add_usage(tokens["prompt_tokens"], tokens["cached_tokens"],
                          tokens["completion_tokens"], cost, calls=attempts)

            if tags:
                save_tags(con, art["article_id"], tags, model, attempts, tokens, cost, raw)
                totals["ok"] += 1
                log.info("[%d/%d] %-13s %-13s %s", i, len(articles), art["source"], tags.news_type,
                         ", ".join(tags.brands[:3]) or "-")
            else:
                save_failure(con, art["article_id"], model, attempts, error, raw, tokens, cost)
                totals["failed"] += 1
                log.error("[%d/%d] failed after %d attempts", i, len(articles), attempts)

        con.close()
        run.details.update(tagged=totals["ok"], failed=totals["failed"])
        if totals["failed"]:
            run.status = "partial"
    cache_pct = 100 * totals["cached_tokens"] / totals["prompt_tokens"] if totals["prompt_tokens"] else 0
    print(
        f"\nTagged: {totals['ok']}  Failed: {totals['failed']}\n"
        f"Tokens: {totals['prompt_tokens']} input ({cache_pct:.0f}% from cache), "
        f"{totals['completion_tokens']} output\n"
        f"Estimated cost: ${totals['cost']:.4f}"
    )


if __name__ == "__main__":
    main()
