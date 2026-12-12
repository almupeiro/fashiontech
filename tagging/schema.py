"""Structured output the LLM must return for each article, validated with Pydantic.

The Field descriptions double as instructions for the model: they are sent in the prompt.
"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# Bump this when the schema or the prompt changes: rows tagged with an older version get re-tagged.
# v1: first schema. v2: added is_fashion, auctions count as sale.
SCHEMA_VERSION = 2

QUOTES = "'\"‘’“”"  # the model sometimes wraps names in quotes: 'Girls Don't Cry'

NewsType = Literal["launch", "collaboration", "sale", "runway", "business", "other"]


class ArticleTags(BaseModel):
    # Extra keys from the model are dropped instead of failing: harmless, and a retry costs money.
    model_config = ConfigDict(extra="ignore")

    brands: list[str] = Field(
        default_factory=list,
        description=(
            "Fashion brands, labels, designers' houses or retailers explicitly named in the "
            "article. Do not include the publication itself. Keep the brand's usual spelling."
        ),
    )
    news_type: NewsType = Field(
        description=(
            "Main kind of news. launch: a new product, collection or drop. "
            "collaboration: two or more brands or a brand and a person working together "
            "(use this even if the collaboration is being launched). "
            "sale: discounts, promotions, resale or auctions. runway: fashion shows and fashion weeks. "
            "business: results, funding, acquisitions, store openings, executives, strategy. "
            "other: anything else."
        ),
    )
    # Required, no default: if the model skips it, validation fails and we retry.
    is_fashion: bool = Field(
        description=(
            "true if the news is mainly about fashion: clothing, footwear, accessories, jewellery, "
            "watches, textiles, or the fashion business (brands, retailers, results). "
            "Beauty and fragrance count only when the brand is a fashion brand. "
            "A collaboration with a non-fashion brand counts only if the product is fashion. "
            "false for tech, cars, toys, games, food, travel, art or entertainment news."
        ),
    )
    garments: list[str] = Field(
        default_factory=list,
        description="Garment or product types mentioned, as singular lowercase English nouns, e.g. 'sneaker', 'parka', 'knitwear'.",
    )
    colours: list[str] = Field(
        default_factory=list,
        description="Colours mentioned, lowercase English, e.g. 'black', 'navy'.",
    )
    materials: list[str] = Field(
        default_factory=list,
        description="Materials or fibres mentioned, lowercase English, e.g. 'merino wool', 'denim'.",
    )
    region: str | None = Field(
        default=None,
        description="Main country or region the news is about, e.g. 'Scandinavia', 'UK', 'US', 'Global'. null if unclear.",
    )
    summary_en: str = Field(
        min_length=1,
        max_length=300,
        description="One sentence in English summarising the news.",
    )

    # --- Normalisation -------------------------------------------------------------

    @field_validator("brands", "garments", "colours", "materials", mode="before")
    @classmethod
    def null_list_to_empty(cls, value):
        """LLMs sometimes send null instead of []: accept it."""
        return [] if value is None else value

    @field_validator("brands")
    @classmethod
    def clean_brands(cls, values: list[str]) -> list[str]:
        """Strip spaces and stray quotes, drop case-insensitive duplicates, keep the brand's own casing."""
        return _dedupe([v.strip().strip(QUOTES).strip() for v in values], key=str.lower)

    @field_validator("garments", "colours", "materials")
    @classmethod
    def clean_terms(cls, values: list[str]) -> list[str]:
        """Lowercase, strip and dedupe, so GROUP BY in dbt treats 'Black' and 'black' as one."""
        return _dedupe([v.strip().lower() for v in values])

    @field_validator("region", mode="before")
    @classmethod
    def blank_region_to_none(cls, value):
        """Treat '', 'null', 'unknown' and similar as no region."""
        if value is None or str(value).strip().lower() in {"", "null", "none", "unknown", "n/a"}:
            return None
        return str(value).strip()


def _dedupe(values, key=lambda v: v):
    """Remove empty strings and duplicates, keeping the first occurrence and the order."""
    seen, result = set(), []
    for v in values:
        if v and key(v) not in seen:
            seen.add(key(v))
            result.append(v)
    return result
