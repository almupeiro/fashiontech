"""Tests for the tagging schema. No LLM calls: we feed hand-written JSON."""
import pytest
from pydantic import ValidationError

from tagging.schema import ArticleTags

VALID = {
    "brands": ["DC Shoes", "Sony Pictures"],
    "news_type": "collaboration",
    "is_fashion": True,
    "garments": ["sneaker"],
    "colours": ["green"],
    "materials": [],
    "region": "US",
    "summary_en": "DC Shoes partners with Sony Pictures on Jumanji-themed footwear.",
}


def test_valid_json_passes():
    tags = ArticleTags.model_validate(VALID)
    assert tags.news_type == "collaboration"
    assert tags.brands == ["DC Shoes", "Sony Pictures"]


def test_unknown_news_type_fails():
    # This is the error that triggers the retry in the tagging step.
    with pytest.raises(ValidationError):
        ArticleTags.model_validate({**VALID, "news_type": "trend"})


def test_missing_is_fashion_fails():
    # Required on purpose: a default would hide that the model skipped the question.
    data = {k: v for k, v in VALID.items() if k != "is_fashion"}
    with pytest.raises(ValidationError):
        ArticleTags.model_validate(data)


def test_missing_summary_fails():
    data = {k: v for k, v in VALID.items() if k != "summary_en"}
    with pytest.raises(ValidationError):
        ArticleTags.model_validate(data)


def test_too_long_summary_fails():
    with pytest.raises(ValidationError):
        ArticleTags.model_validate({**VALID, "summary_en": "x" * 301})


def test_null_and_missing_lists_become_empty():
    data = {**VALID, "colours": None}
    del data["materials"]
    tags = ArticleTags.model_validate(data)
    assert tags.colours == []
    assert tags.materials == []


def test_terms_are_lowercased_and_deduplicated():
    tags = ArticleTags.model_validate({**VALID, "colours": ["Black", " black ", "Navy", ""]})
    assert tags.colours == ["black", "navy"]


def test_brands_keep_casing_but_deduplicate():
    tags = ArticleTags.model_validate({**VALID, "brands": ["adidas", "Adidas ", "COS"]})
    assert tags.brands == ["adidas", "COS"]


def test_brands_lose_wrapping_quotes_but_keep_inner_ones():
    # Real case from the first run: the model returned 'Girls Don\'t Cry' with quotes.
    tags = ArticleTags.model_validate({**VALID, "brands": ["'Girls Don't Cry'", "“VERDY”"]})
    assert tags.brands == ["Girls Don't Cry", "VERDY"]


@pytest.mark.parametrize("blank", ["", "  ", "null", "Unknown", "N/A", None])
def test_blank_region_becomes_none(blank):
    assert ArticleTags.model_validate({**VALID, "region": blank}).region is None


def test_extra_keys_are_ignored():
    tags = ArticleTags.model_validate({**VALID, "confidence": 0.9})
    assert not hasattr(tags, "confidence")


def test_dbt_reads_the_same_schema_version_as_the_tagger():
    """The version lives in Python and in dbt_project.yml. If they drift apart, dbt silently
    shows the old tags (or none), so a mismatch must fail here instead."""
    import re
    from pathlib import Path

    from tagging.schema import SCHEMA_VERSION
    project = (Path(__file__).parent.parent / "dbt" / "dbt_project.yml").read_text(encoding="utf-8")
    [dbt_version] = re.findall(r"^\s*tag_schema_version:\s*(\d+)", project, flags=re.M)
    assert int(dbt_version) == SCHEMA_VERSION