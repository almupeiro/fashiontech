"""dlt pipeline: RSS feeds -> DuckDB table raw.articles, without duplicates.

Run from the repo root:
    python -m ingest.pipeline
"""
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import dlt
import duckdb
from dotenv import load_dotenv

from ingest.rss import entry_to_article, fetch_entries
from ingest.sources import enabled_feeds

log = logging.getLogger("ingest")


@dlt.resource(name="articles", primary_key="article_id", write_disposition="merge")
def articles():
    """Yield one row per article from every enabled feed. A failing feed is skipped, not fatal."""
    seen_at = datetime.now(timezone.utc)
    for feed in enabled_feeds():
        try:
            entries = fetch_entries(feed["url"])
        except Exception as exc:
            log.warning("Skipping %s: %s", feed["name"], exc)
            continue

        rows = [entry_to_article(e, feed["name"], seen_at) for e in entries]
        rows = [r for r in rows if r is not None]
        log.info("%-14s %3d entries, %3d valid", feed["name"], len(entries), len(rows))
        yield from rows


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    load_dotenv()
    db_path = Path(os.environ.get("DUCKDB_PATH", "data/fashion_brief.duckdb"))
    db_path.parent.mkdir(parents=True, exist_ok=True)

    pipeline = dlt.pipeline(
        pipeline_name="fashion_brief",
        destination=dlt.destinations.duckdb(str(db_path)),
        dataset_name="raw",
    )
    load_info = pipeline.run(articles())
    log.info("Load finished: %s", load_info.loads_ids)

    # Quick check of what is now stored.
    with duckdb.connect(str(db_path), read_only=True) as con:
        rows = con.sql(
            "select source, count(*) as n, max(published_at) as latest "
            "from raw.articles group by source order by source"
        ).fetchall()
        total = con.sql("select count(*) from raw.articles").fetchall()[0][0]
    print(f"\n{'Source':<15}{'Rows':>6}  Latest article")
    for source, n, latest in rows:
        print(f"{source:<15}{n:>6}  {latest:%Y-%m-%d %H:%M}")
    print(f"{'TOTAL':<15}{total:>6}")


if __name__ == "__main__":
    main()
