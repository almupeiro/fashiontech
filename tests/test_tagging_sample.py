"""Tests for the tagging sample: proportional shares, reproducible picks, text cleaning."""
from evals.tagging_sample import allocate, clean_text, stratified_sample


def test_allocate_is_proportional_and_sums_to_total():
    shares = allocate({"FashionUnited": 143, "Hypebeast": 44, "WWD": 24, "Highsnobiety": 20}, 30)
    assert sum(shares.values()) == 30
    # Exact shares 18.57, 5.71, 3.12, 2.60: floors give 28, the 2 left go to the largest decimals.
    assert shares == {"FashionUnited": 18, "Hypebeast": 6, "WWD": 3, "Highsnobiety": 3}


def test_sample_is_reproducible_and_keeps_shares():
    rows = [{"article_id": f"{s}{i}", "source": s} for s in "ab" for i in range(50)] + \
           [{"article_id": f"c{i}", "source": "c"} for i in range(10)]
    first = stratified_sample(rows, 11, seed=1)
    assert first == stratified_sample(list(reversed(rows)), 11, seed=1)   # input order does not matter
    assert first != stratified_sample(rows, 11, seed=2)
    counts = {s: sum(r["source"] == s for r in first) for s in "abc"}
    assert counts == {"a": 5, "b": 5, "c": 1}
    assert len({r["article_id"] for r in first}) == 11                    # no duplicates


def test_clean_text_strips_html_and_cuts_long_text():
    assert clean_text("<p>Nike &amp; Sacai</p>\n\n<b>drop</b>") == "Nike & Sacai drop"
    assert clean_text(None) == ""
    long = clean_text("word " * 1000)
    assert len(long) <= 1202 and long.endswith("…")
