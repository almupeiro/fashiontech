"""Tests for brief/compose.py: validation and rendering, without calling the LLM."""
from datetime import date

from ops.brand import APP_NAME

from brief.compose import (REQUIRED_SECTIONS, Article, WeekData, cited_refs, link_refs,
                           render_brief, validate_draft)

ARTICLES = [
    Article("A1", "Hypebeast", "collaboration", "Nike x Stussy", "A sneaker.", "https://h.com/1", ["Nike"]),
    Article("A2", "WWD", "business", "Kering results", "Sales fell.", "https://w.com/2", ["Kering"]),
]
DATA = WeekData(date(2026, 12, 7), ARTICLES, {"Hypebeast": 1, "WWD": 1},
                [("Nike", 1), ("Kering", 1)], {"garment": [], "colour": [], "material": []})
KNOWN = {"A1", "A2"}


def valid_draft(body: str = "- Nike and Stussy launch a sneaker [A1].") -> str:
    """A draft that passes validation: What to watch cites two articles."""
    return "\n\n".join(f"{s}\n{body}" for s in REQUIRED_SECTIONS[:-1]) + \
        f"\n\n{REQUIRED_SECTIONS[-1]}\n- A pattern across stories [A1, A2]."


def test_cited_refs_single_and_grouped():
    assert cited_refs("x [A1] y [A2, A13] z [A4,A5]") == ["A1", "A2", "A13", "A4", "A5"]


def test_valid_draft_has_no_issues():
    assert validate_draft(valid_draft(), KNOWN) == []


def test_unknown_reference_is_an_issue():
    issues = validate_draft(valid_draft("- Something [A99]."), KNOWN)
    assert any("A99" in i for i in issues)


def test_url_in_draft_is_an_issue():
    issues = validate_draft(valid_draft("- See https://fake.com [A1]."), KNOWN)
    assert any("URL" in i for i in issues)


def test_missing_section_and_no_refs():
    issues = validate_draft("## Top stories\n- Something happened.", KNOWN)
    assert any("Missing sections" in i for i in issues)
    assert any("No article is cited" in i for i in issues)


def test_empty_and_too_long():
    assert validate_draft("  ", KNOWN) == ["The draft is empty."]
    assert any("Too long" in i for i in validate_draft(valid_draft("word " * 300 + "[A1]"), KNOWN))


def test_link_refs_turns_references_into_links():
    text = link_refs("Story [A1]. Same story [A1, A2].", DATA.by_ref)
    assert text == ("Story ([Hypebeast](https://h.com/1)). "
                    "Same story ([Hypebeast](https://h.com/1), [WWD](https://w.com/2)).")


def test_rendered_brief_has_header_table_footer_and_no_raw_refs():
    out = render_brief(valid_draft(), DATA, "model-x", 0.0123, date(2026, 12, 13))
    assert out.startswith(f"# {APP_NAME}: week of 2026-12-07")
    assert "2 fashion articles from 2 sources" in out
    assert "| Nike | 1 |" in out
    assert "Draft: review before sending" in out and "$0.0123" in out
    assert "[A1]" not in out and "(https://h.com/1)" in out


def test_word_count_ignores_references():
    from brief.compose import word_count
    assert word_count("Nike launches a sneaker [A1, A2, A3]. Adidas too [A4].") == 6


def test_every_bullet_needs_a_reference():
    draft = valid_draft().replace("## Business and retail\n- Nike and Stussy launch a sneaker [A1].",
                                  "## Business and retail\n- An uncited claim.")
    assert any("Bullet without references" in i for i in validate_draft(draft, KNOWN))


def test_what_to_watch_needs_two_articles():
    one = valid_draft().replace("- A pattern across stories [A1, A2].", "- A pattern [A1].")
    assert any("at least two articles" in i for i in validate_draft(one, KNOWN))
