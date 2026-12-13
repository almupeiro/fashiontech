"""Pick 30 tagged articles and write a sheet for labelling them by hand.

Usage:  python -m evals.tagging_sample

The sheet is "blind": it shows the publisher's own title and text, never the model's tags or
summary, so the labeller is not nudged towards the model's answer (anchoring bias).

Sampling is random, stratified by source (each source gets its share of the 30), with a fixed
seed so the same articles come out every time. It does NOT look at the model's tags: choosing
articles by predicted label would bias the measurement.

The sheet holds publishers' text, so it stays local (evals/labels/ is git-ignored). Only the
labels go to the repo, later, in evals/tagging_gold.csv.
"""
import csv
import html
import random
import re
import sys
from pathlib import Path

import duckdb

from agent.warehouse import db_path_from_env

SAMPLE_SIZE = 30
SEED = 20261213
MAX_TEXT_CHARS = 1200
LABELS_DIR = Path(__file__).parent / "labels"
SHEET = LABELS_DIR / "to_label.csv"
LABEL_COLUMNS = ["is_fashion", "news_type", "brands", "notes"]
COLUMNS = ["n", "article_id", "source", "title", *LABEL_COLUMNS, "text", "link"]


def clean_text(raw: str | None) -> str:
    """RSS summaries can carry HTML: drop tags and entities, collapse spaces, cut long ones."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= MAX_TEXT_CHARS else text[:MAX_TEXT_CHARS].rsplit(" ", 1)[0] + " …"


def allocate(counts: dict[str, int], total: int) -> dict[str, int]:
    """Share `total` between groups in proportion to their size (largest remainder method)."""
    population = sum(counts.values())
    exact = {k: total * v / population for k, v in counts.items()}
    shares = {k: int(x) for k, x in exact.items()}
    by_remainder = sorted(counts, key=lambda k: (exact[k] - shares[k], k), reverse=True)
    for k in by_remainder[: total - sum(shares.values())]:
        shares[k] += 1
    return shares


def stratified_sample(rows: list[dict], size: int, seed: int) -> list[dict]:
    """Random sample with each source's share preserved; same seed, same articles."""
    by_source: dict[str, list[dict]] = {}
    for row in sorted(rows, key=lambda r: r["article_id"]):      # stable order before shuffling
        by_source.setdefault(row["source"], []).append(row)
    shares = allocate({s: len(v) for s, v in by_source.items()}, size)
    rng = random.Random(seed)
    picked = [r for s in sorted(by_source) for r in rng.sample(by_source[s], shares[s])]
    rng.shuffle(picked)                                            # mix sources in the sheet
    return picked


def load_tagged_articles(db_path: str) -> list[dict]:
    """Articles the model has tagged (current schema), with the publisher's original text."""
    with duckdb.connect(db_path, read_only=True) as con:
        rel = con.execute("""
            select a.article_id, a.source, r.title, r.summary, r.link
            from marts.fct_articles a join raw.articles r using (article_id)
        """)
        columns = [d[0] for d in rel.description]
        return [dict(zip(columns, row)) for row in rel.fetchall()]


def write_sheet(rows: list[dict], path: Path) -> None:
    # ';' and a BOM so a Spanish-locale Excel opens it in columns, with accents intact.
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, delimiter=";")
        writer.writeheader()
        for n, row in enumerate(rows, start=1):
            writer.writerow({"n": n, "article_id": row["article_id"], "source": row["source"],
                             "title": clean_text(row["title"]), "text": clean_text(row["summary"]),
                             "link": row["link"], **{c: "" for c in LABEL_COLUMNS}})


def main() -> None:
    if SHEET.exists():
        # Never overwrite a sheet that may already hold an hour of hand labelling.
        sys.exit(f"{SHEET} already exists. Delete or rename it first if you really want a new one.")
    LABELS_DIR.mkdir(exist_ok=True)
    rows = stratified_sample(load_tagged_articles(db_path_from_env()), SAMPLE_SIZE, SEED)
    write_sheet(rows, SHEET)
    sources = {}
    for r in rows:
        sources[r["source"]] = sources.get(r["source"], 0) + 1
    print(f"Wrote {len(rows)} articles to {SHEET}")
    print("By source: " + ", ".join(f"{s} {n}" for s, n in sorted(sources.items(), key=lambda x: -x[1])))
    print("Labelling guide: evals/labelling_guide.md")


if __name__ == "__main__":
    main()
