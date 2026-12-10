"""Shared RSS helpers: download a feed and turn each entry into an article row."""
import hashlib
import html
import re
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import requests

from ingest.sources import REQUEST_TIMEOUT_S, USER_AGENT

SUMMARY_MAX_CHARS = 1000


def download(url):
    """HTTP GET with a timeout and an honest User-Agent. Does not raise on 4xx/5xx."""
    return requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=REQUEST_TIMEOUT_S)


def fetch_entries(url):
    """Download a feed and return its parsed entries. Raises if the server does not answer 200."""
    resp = download(url)
    resp.raise_for_status()
    return feedparser.parse(resp.content).entries


def normalize_link(link):
    """Drop tracking parameters (utm_*) and the #fragment, so one article has one URL."""
    parts = urlsplit(link.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.lower().startswith("utm_")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def make_article_id(link):
    """Short, fixed-length id derived from the normalized link."""
    return hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]


def clean_summary(raw):
    """HTML -> plain text, collapse whitespace and cut to SUMMARY_MAX_CHARS at a word boundary."""
    text = re.sub(r"<[^>]+>", " ", raw or "")
    text = re.sub(r"\s+", " ", html.unescape(text)).strip()
    if len(text) > SUMMARY_MAX_CHARS:
        text = text[:SUMMARY_MAX_CHARS].rsplit(" ", 1)[0] + "…"
    return text


def entry_to_article(entry, source, seen_at):
    """Map one feedparser entry to the row we store. Returns None if a required field is missing.

    The full article text (entry.content) is deliberately ignored: we only keep the summary.
    """
    if not (entry.get("title") and entry.get("link") and entry.get("published_parsed")):
        return None
    link = normalize_link(entry.link)
    return {
        "article_id": make_article_id(link),
        "source": source,
        "title": html.unescape(entry.title).strip(),
        "link": link,
        # feedparser already converts the feed's date to UTC
        "published_at": datetime(*entry.published_parsed[:6], tzinfo=timezone.utc),
        "summary": clean_summary(entry.get("summary")),
        "last_seen_at": seen_at,
    }
