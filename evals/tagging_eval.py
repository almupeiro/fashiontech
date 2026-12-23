"""Compare the model's tags with hand labels (the gold standard).

Usage:  python -m evals.tagging_eval                          # main set, the tags the app uses
        python -m evals.tagging_eval --set holdout            # the 20-article holdout set
        python -m evals.tagging_eval --schema-version 2       # tags of an older schema version

1. Reads the hand-labelled sheet (evals/labels/to_label.csv, local only) and saves just the
   labels to evals/tagging_gold.csv, which goes to the repo. Without the sheet, it reads that file.
2. Reads the model's tags for the same articles from marts.fct_articles.
3. Prints and saves (evals/results/tagging_<time>.json) three measurements:
   - is_fashion: accuracy over all articles, and which way the errors go.
   - news_type: accuracy over the articles the labeller called fashion (that is what the
     brief uses), with a confusion matrix.
   - brands: precision and recall over the same articles, after normalising spellings.
   Every accuracy comes with a 95% Wilson interval (30 articles is a small sample) and the
   score of a "majority class" baseline that always answers the most common label.
4. Lists every disagreement, to be reviewed by hand: some will be model errors, some label errors.
"""
import argparse
import csv
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from agent.warehouse import db_path_from_env
from evals.tagging_sample import SETS
from tagging.schema import NewsType

EVALS_DIR = Path(__file__).parent
RESULTS_DIR = EVALS_DIR / "results"
GOLD_COLUMNS = ["article_id", "source", "title", "is_fashion", "news_type", "brands", "notes"]
NEWS_TYPES = set(NewsType.__args__)
YES, NO = {"si", "sí", "yes", "true", "1"}, {"no", "false", "0"}


# --- Reading the labels -----------------------------------------------------------


def read_csv(path: Path) -> list[dict]:
    """Excel may save as UTF-8 or as the Windows codepage, with ';' or ',': accept all four."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            text = path.read_text(encoding=encoding)
            break
        except UnicodeDecodeError:
            continue
    delimiter = ";" if ";" in text.splitlines()[0] else ","
    return list(csv.DictReader(text.splitlines(), delimiter=delimiter))


def parse_bool(value: str) -> bool | None:
    v = (value or "").strip().lower()
    return True if v in YES else False if v in NO else None


def parse_label(row: dict) -> dict:
    news_type = (row.get("news_type") or "").strip().lower() or None
    brands = [b.strip() for b in (row.get("brands") or "").split(",") if b.strip()]
    return {
        "article_id": row["article_id"].strip(),
        "source": row.get("source", ""),
        "title": row.get("title", ""),
        "is_fashion": parse_bool(row.get("is_fashion")),
        "news_type": news_type,
        "brands": brands,
        "notes": (row.get("notes") or "").strip(),
    }


def check_labels(labels: list[dict]) -> list[str]:
    """Problems that would make the comparison wrong: say them, do not guess a fix."""
    problems = []
    for i, g in enumerate(labels, start=1):
        if g["is_fashion"] is None:
            problems.append(f"row {i}: is_fashion must be si or no")
        if g["news_type"] is not None and g["news_type"] not in NEWS_TYPES:
            problems.append(f"row {i}: unknown news_type '{g['news_type']}'")
        if g["is_fashion"] and g["news_type"] is None:
            problems.append(f"row {i}: fashion article without news_type")
    return problems


def write_gold(labels: list[dict], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=GOLD_COLUMNS)
        writer.writeheader()
        for g in labels:
            writer.writerow({**g, "is_fashion": "si" if g["is_fashion"] else "no",
                             "news_type": g["news_type"] or "", "brands": ", ".join(g["brands"])})


# --- Metrics -----------------------------------------------------------------------


def norm_brand(name: str) -> str:
    """'J.Crew' = 'JCrew', '66°North' = '66north', 'Ski & Snowboard' = 'Ski and Snowboard',
    'Tendam Group' = 'Tendam' (the same company, written with or without 'Group')."""
    name = re.sub(r"\s+group$", "", name.strip().lower())
    name = unicodedata.normalize("NFKD", name.replace("&", " and "))
    return "".join(ch for ch in name if ch.isalnum())


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval for a proportion; unlike p ± 1.96·se it stays inside [0, 1] for small n."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def accuracy(pairs: list[tuple]) -> dict:
    """pairs = [(gold, model)]. Accuracy, its interval, and the majority-class baseline."""
    n = len(pairs)
    hits = sum(g == m for g, m in pairs)
    majority, majority_n = Counter(g for g, _ in pairs).most_common(1)[0] if pairs else (None, 0)
    low, high = wilson(hits, n)
    return {"n": n, "correct": hits, "accuracy": hits / n if n else None,
            "ci95": [round(low, 3), round(high, 3)],
            "baseline": {"always": majority, "accuracy": majority_n / n if n else None}}


def brand_scores(items: list[tuple[list[str], list[str]]]) -> dict:
    """Micro-averaged: pool every (article, brand) pair, then count matches."""
    tp = fp = fn = 0
    for gold, model in items:
        g, m = {norm_brand(b) for b in gold}, {norm_brand(b) for b in model}
        tp, fp, fn = tp + len(g & m), fp + len(m - g), fn + len(g - m)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else None
    return {"articles": len(items), "true_pos": tp, "false_pos": fp, "false_neg": fn,
            "precision": precision, "recall": recall, "f1": f1}


def evaluate(labels: list[dict], model: dict[str, dict]) -> dict:
    """labels from the sheet, model = {article_id: {is_fashion, news_type, brands}}."""
    rows = [(g, model[g["article_id"]]) for g in labels if g["article_id"] in model]
    fashion = [(g, m) for g, m in rows if g["is_fashion"]]

    errors = Counter()
    for g, m in rows:
        if g["is_fashion"] != m["is_fashion"]:
            errors["model_yes_gold_no" if m["is_fashion"] else "model_no_gold_yes"] += 1

    confusion: dict[str, Counter] = {}
    for g, m in fashion:
        confusion.setdefault(g["news_type"], Counter())[m["news_type"]] += 1

    disagreements = []
    for g, m in rows:
        diffs = {}
        if g["is_fashion"] != m["is_fashion"]:
            diffs["is_fashion"] = {"gold": g["is_fashion"], "model": m["is_fashion"]}
        if g["is_fashion"]:
            if g["news_type"] != m["news_type"]:
                diffs["news_type"] = {"gold": g["news_type"], "model": m["news_type"]}
            gb, mb = {norm_brand(b): b for b in g["brands"]}, {norm_brand(b): b for b in m["brands"]}
            missed, extra = sorted(gb.keys() - mb.keys()), sorted(mb.keys() - gb.keys())
            if missed or extra:
                diffs["brands"] = {"missed": [gb[k] for k in missed], "extra": [mb[k] for k in extra]}
        if diffs:
            disagreements.append({"article_id": g["article_id"], "title": g["title"],
                                  "notes": g["notes"], **diffs})

    return {
        "articles": len(rows),
        "missing_in_model": [g["article_id"] for g in labels if g["article_id"] not in model],
        "is_fashion": {**accuracy([(g["is_fashion"], m["is_fashion"]) for g, m in rows]),
                       "errors": dict(errors)},
        "news_type": {**accuracy([(g["news_type"], m["news_type"]) for g, m in fashion]),
                      "confusion": {k: dict(v) for k, v in sorted(confusion.items())}},
        "brands": brand_scores([(g["brands"], m["brands"]) for g, m in fashion]),
        "disagreements": disagreements,
    }


# --- Model tags and report ---------------------------------------------------------


def load_model_tags(db_path: str, ids: list[str], schema_version: int | None = None) -> dict[str, dict]:
    """The tags the app uses (marts), or those of one schema version, current or archived."""
    if schema_version is None:
        sql, params = """
            select article_id, is_fashion, news_type, brands
            from marts.fct_articles where article_id in (select unnest(?))
        """, [ids]
    with duckdb.connect(db_path, read_only=True) as con:
        if schema_version is not None:
            cols = "article_id, is_fashion, news_type, brands, schema_version"
            tables = ["tagging.article_tags"]
            # The archive appears the first time a new schema version re-tags something.
            if con.execute("select count(*) from duckdb_tables() where schema_name = 'tagging' "
                           "and table_name = 'article_tags_archive'").fetchone()[0]:
                tables.append("tagging.article_tags_archive")
            union = " union all ".join(f"select {cols} from {t}" for t in tables)
            sql, params = f"""
                select article_id, is_fashion, news_type, brands from ({union})
                where schema_version = ? and article_id in (select unnest(?))
            """, [schema_version, ids]
        rows = con.execute(sql, params).fetchall()
    return {a: {"is_fashion": f, "news_type": t, "brands": list(b or [])} for a, f, t, b in rows}


def pct(x) -> str:
    return "n/a" if x is None else f"{x:.0%}"


def print_report(r: dict) -> None:
    f, t, b = r["is_fashion"], r["news_type"], r["brands"]
    print(f"\nArticles compared: {r['articles']}")
    print(f"is_fashion  {f['correct']}/{f['n']} = {pct(f['accuracy'])}  "
          f"(95% CI {pct(f['ci95'][0])}-{pct(f['ci95'][1])})  "
          f"baseline 'always {f['baseline']['always']}' {pct(f['baseline']['accuracy'])}  errors {f['errors']}")
    print(f"news_type   {t['correct']}/{t['n']} = {pct(t['accuracy'])}  "
          f"(95% CI {pct(t['ci95'][0])}-{pct(t['ci95'][1])})  "
          f"baseline 'always {t['baseline']['always']}' {pct(t['baseline']['accuracy'])}")
    for gold, row in t["confusion"].items():
        print(f"    gold {gold:<14} model {row}")
    print(f"brands      precision {pct(b['precision'])}  recall {pct(b['recall'])}  F1 {pct(b['f1'])}  "
          f"(TP {b['true_pos']}, FP {b['false_pos']}, FN {b['false_neg']}, {b['articles']} articles)")
    print(f"\nDisagreements ({len(r['disagreements'])}):")
    for d in r["disagreements"]:
        print(f"- {d['title'][:80]}")
        for field in ("is_fashion", "news_type", "brands"):
            if field in d:
                print(f"    {field}: {d[field]}")
        if d["notes"]:
            print(f"    your note: {d['notes'][:150]}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the model's tags with hand labels.")
    parser.add_argument("--set", choices=SETS, default="main", help="evaluation set (default main)")
    parser.add_argument("--schema-version", type=int, default=None,
                        help="tags of this schema version (default: the ones the app uses)")
    args = parser.parse_args()
    sheet, gold = SETS[args.set]["sheet"], SETS[args.set]["gold"]
    if sheet.exists():
        labels = [parse_label(row) for row in read_csv(sheet)]
        problems = check_labels(labels)
        if problems:
            sys.exit("Fix these in the sheet first:\n  " + "\n  ".join(problems))
        write_gold(labels, gold)
        print(f"Saved {len(labels)} labels to {gold}")
    else:
        labels = [parse_label(row) for row in read_csv(gold)]
    ids = [g["article_id"] for g in labels]
    result = evaluate(labels, load_model_tags(db_path_from_env(), ids, args.schema_version))
    result["set"], result["schema_version"] = args.set, args.schema_version or "app"
    print(f"Set: {args.set} | tags: " + (f"schema v{args.schema_version}" if args.schema_version else "the app's (marts)"))
    print_report(result)
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"tagging_{args.set}_v{args.schema_version or 'app'}_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
