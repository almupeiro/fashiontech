"""Check which RSS feeds respond and what they contain.

Run from the repo root:
    python -m ingest.check_feeds          # enabled feeds only
    python -m ingest.check_feeds --all    # also the disabled ones
"""
import sys
import time

import feedparser
import requests

from ingest.sources import FEEDS, REQUEST_TIMEOUT_S, USER_AGENT, enabled_feeds


def check_feed(feed):
    """Download one feed and return a dict with what we found."""
    result = {"name": feed["name"], "url": feed["url"]}

    # 1. HTTP: download the raw XML ourselves, with a timeout and an honest User-Agent.
    try:
        resp = requests.get(
            feed["url"], headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT_S
        )
    except requests.RequestException as exc:
        return {**result, "status": None, "usable": False, "error": type(exc).__name__}

    result["status"] = resp.status_code
    result["final_url"] = resp.url  # differs from url if there was a redirect
    if resp.status_code != 200:
        return {**result, "usable": False, "error": f"HTTP {resp.status_code}"}

    # 2. Parsing: turn the XML into Python objects.
    parsed = feedparser.parse(resp.content)
    entries = parsed.entries

    # bozo = True means the XML had defects; feedparser often still recovers the entries.
    result["xml_warning"] = str(parsed.bozo_exception)[:60] if parsed.bozo else ""
    result["n_entries"] = len(entries)

    # 3. Content: do the entries have the fields we plan to store?
    complete = [e for e in entries if e.get("title") and e.get("link") and e.get("published_parsed")]
    result["n_complete"] = len(complete)
    result["n_summary"] = sum(1 for e in entries if e.get("summary"))
    result["has_full_content"] = any("content" in e for e in entries)

    dates = [e.published_parsed for e in complete]
    result["latest"] = time.strftime("%Y-%m-%d %H:%M", max(dates)) if dates else "-"

    result["usable"] = len(complete) > 0
    result["error"] = "" if result["usable"] else "no entry with title, link and date"
    return result


def print_report(results):
    print(f"\n{'Feed':<15}{'HTTP':>5}{'Entries':>9}{'Complete':>10}{'Summary':>9}  {'Latest':<17}Usable")
    print("-" * 75)
    for r in results:
        print(
            f"{r['name']:<15}{str(r['status'] or '-'):>5}"
            f"{r.get('n_entries', 0):>9}{r.get('n_complete', 0):>10}{r.get('n_summary', 0):>9}  "
            f"{r.get('latest', '-'):<17}{'yes' if r['usable'] else 'NO'}"
        )

    print("\nNotes:")
    for r in results:
        notes = []
        if r.get("error"):
            notes.append(r["error"])
        if r.get("final_url") and r["final_url"] != r["url"]:
            notes.append(f"redirected to {r['final_url']}")
        if r.get("xml_warning"):
            notes.append(f"XML warning: {r['xml_warning']}")
        if r.get("has_full_content"):
            notes.append("feed includes full article text: we will NOT store it")
        if notes:
            print(f"  {r['name']}: " + "; ".join(notes))

    usable = [r["name"] for r in results if r["usable"]]
    print(f"\nUsable feeds: {len(usable)}/{len(results)} -> {', '.join(usable) or 'none'}")


def main():
    feeds = FEEDS if "--all" in sys.argv else enabled_feeds()
    results = [check_feed(f) for f in feeds]
    print_report(results)


if __name__ == "__main__":
    main()
