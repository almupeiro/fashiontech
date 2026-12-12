"""Run a read-only SQL query against the project's DuckDB file and print the result.

Usage (from the repo root):
    python scripts/query.py "select brand, sum(article_count) from marts.weekly_brand_summary group by 1"
"""
import os
import sys

import duckdb
from dotenv import load_dotenv


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    load_dotenv()
    db_path = os.getenv("DUCKDB_PATH", "data/fashion_brief.duckdb")
    with duckdb.connect(db_path, read_only=True) as con:
        con.sql(sys.argv[1]).show(max_rows=50)


if __name__ == "__main__":
    main()
