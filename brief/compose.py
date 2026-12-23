"""Everything about the weekly brief except the LLM call: gather the data, build the prompt,
validate the draft, render the final Markdown. Pure functions where possible, so they can be
tested without the API.

Design: the model never writes links or totals.
- Each article is given to the model with a short reference, [A12]. The model cites references;
  the code turns them into real links. An invented link is impossible by construction, and the
  only thing to check is that every reference exists.
- Totals and the top-brands table are computed by SQL and inserted by the code.
"""
import re
from dataclasses import dataclass, field
from datetime import date

from ops.brand import APP_NAME

REQUIRED_SECTIONS = ["## Top stories", "## Collaborations and launches", "## Business and retail",
                     "## What to watch"]
MAX_WORDS = 600
TOP_BRANDS = 10

REF_GROUP_RE = re.compile(r"\[(A\d+(?:\s*,\s*A\d+)*)\]")
REF_RE = re.compile(r"A(\d+)")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)


@dataclass
class Article:
    ref: str
    source: str
    news_type: str
    title: str
    summary_en: str
    link: str
    brands: list[str] = field(default_factory=list)


@dataclass
class WeekData:
    week: date
    articles: list[Article]
    sources: dict[str, int]                 # source -> fashion articles
    top_brands: list[tuple[str, int]]       # (brand, articles), ties at the cut-off included
    top_terms: dict[str, list[tuple[str, int]]]   # garment/colour/material -> [(term, articles)]

    @property
    def by_ref(self) -> dict[str, Article]:
        return {a.ref: a for a in self.articles}


# --- Data ------------------------------------------------------------------------------

def latest_week(con) -> date:
    return con.sql("select max(published_week) from marts.fct_articles").fetchall()[0][0]


def gather_week(con, week: date) -> WeekData:
    rows = con.execute("""
        select source, news_type, title, summary_en, link, brands
        from marts.fct_articles
        where is_fashion and published_week = ?
        order by case news_type when 'collaboration' then 1 when 'launch' then 2
                 when 'business' then 3 when 'runway' then 4 when 'sale' then 5 else 6 end,
                 published_at_utc, article_id
    """, [week]).fetchall()
    articles = [Article(f"A{i}", *row[:5], brands=list(row[5] or [])) for i, row in enumerate(rows, 1)]

    sources = dict(con.execute("""
        select source, count(*) from marts.fct_articles
        where is_fashion and published_week = ? group by 1 order by 2 desc, 1
    """, [week]).fetchall())

    brand_rows = con.execute("""
        select brand, sum(article_count) as n from marts.weekly_brand_summary
        where published_week = ? group by brand order by n desc, brand
    """, [week]).fetchall()
    top_brands = brand_rows[:TOP_BRANDS]
    if len(brand_rows) > TOP_BRANDS:   # keep the whole tie at the cut-off, never split it
        cutoff = brand_rows[TOP_BRANDS - 1][1]
        top_brands = [r for r in brand_rows if r[1] >= cutoff] if cutoff > 1 else top_brands

    top_terms = {}
    for tag_type in ("garment", "colour", "material"):
        top_terms[tag_type] = con.execute("""
            select tag_key, count(distinct article_id) as n from marts.fct_article_tags
            where is_fashion and published_week = ? and tag_type = ?
            group by 1 having n >= 2 order by n desc, tag_key limit 5
        """, [week, tag_type]).fetchall()

    return WeekData(week, articles, sources, top_brands, top_terms)


# --- Prompt ----------------------------------------------------------------------------

SYSTEM_PROMPT = f"""\
You write a weekly fashion news brief for the product, merchandising and marketing team of a
contemporary fashion brand. You receive this week's fashion articles, each with a reference
like [A12], plus brand and trend counts. Write the brief in English Markdown.

Structure, with exactly these headings:
{chr(10).join(REQUIRED_SECTIONS)}

- Top stories: the 3 to 5 most important stories of the week, one bullet each.
- Collaborations and launches: at most 6 bullets, the most relevant; group similar ones.
- Business and retail: at most 6 bullets: results, openings, closures, leadership, deals.
- What to watch: 1 to 3 patterns that appear in at least two articles (cite them).
- Each bullet: one or two short sentences. Do not repeat a story in two sections.

Rules:
- Every bullet must cite its sources with references in square brackets, e.g. [A3] or [A3, A17].
- If several articles cover the same story, write one bullet and cite all of them.
- Use only facts from the articles and counts given. Do not add anything from your own
  knowledge (owners of brands, history, prices, opinions about brands).
- Never write URLs or links: the references are turned into links automatically.
- Do not write the title, totals or a brand table: they are added automatically.
- At most {MAX_WORDS} words. Be specific and plain; no hype.
"""


def article_line(a: Article) -> str:
    brands = f" | brands: {', '.join(a.brands)}" if a.brands else ""
    return f"[{a.ref}] ({a.news_type} | {a.source}{brands}) {a.title}. {a.summary_en}"


def user_prompt(data: WeekData) -> str:
    brands = ", ".join(f"{b} ({n})" for b, n in data.top_brands)
    terms = "; ".join(
        f"{kind}s: " + ", ".join(f"{t} ({n})" for t, n in rows)
        for kind, rows in data.top_terms.items() if rows
    )
    return "\n".join([
        f"Week of {data.week} (Monday). {len(data.articles)} fashion articles.",
        f"Most mentioned brands (articles): {brands}",
        f"Most mentioned {terms}" if terms else "",
        "",
        "Articles:",
        *(article_line(a) for a in data.articles),
    ])


# --- Validation ------------------------------------------------------------------------

def cited_refs(text: str) -> list[str]:
    return [f"A{n}" for group in REF_GROUP_RE.findall(text) for n in REF_RE.findall(group)]


def validate_draft(text: str, known_refs: set[str]) -> list[str]:
    """Problems that make the draft unusable. Empty list = valid."""
    issues = []
    if not text or not text.strip():
        return ["The draft is empty."]
    missing = [s for s in REQUIRED_SECTIONS if s not in text]
    if missing:
        issues.append(f"Missing sections: {', '.join(missing)}.")
    refs = cited_refs(text)
    if not refs:
        issues.append("No article is cited: every bullet needs references like [A3].")
    unknown = sorted(set(refs) - known_refs, key=lambda r: int(r[1:]))
    if unknown:
        issues.append(f"Unknown references (not in the input): {', '.join(unknown)}.")
    if URL_RE.search(text):
        issues.append("The draft contains a URL; use only references like [A3].")
    for section, bullet in bullets_by_section(text):
        refs = set(cited_refs(bullet))
        short = bullet[:60] + ("…" if len(bullet) > 60 else "")
        if not refs:
            issues.append(f"Bullet without references in '{section}': \"{short}\"")
        elif section == "## What to watch" and len(refs) < 2:
            issues.append(f"'What to watch' needs at least two articles per pattern: \"{short}\"")
    words = word_count(text)
    if words > MAX_WORDS * 1.25:
        issues.append(f"Too long: {words} words (limit {MAX_WORDS}). Use fewer bullets and "
                      f"shorter sentences; keep the most important stories.")
    return issues


def bullets_by_section(text: str) -> list[tuple[str, str]]:
    """(heading, bullet text) for every Markdown bullet under a '## ' heading."""
    section, out = "", []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped
        elif stripped.startswith(("- ", "* ")) and section:
            out.append((section, stripped[2:]))
    return out


def word_count(text: str) -> int:
    """Words of prose: references like [A3, A17] are not counted."""
    tokens = REF_GROUP_RE.sub("", text or "").split()
    return sum(1 for t in tokens if any(ch.isalnum() for ch in t))   # "." or "-" alone is not a word


# --- Rendering -------------------------------------------------------------------------

def link_refs(text: str, by_ref: dict[str, Article]) -> str:
    """[A3, A17] -> ([FashionUnited](url), [WWD](url))"""
    def replace(match: re.Match) -> str:
        refs = [f"A{n}" for n in REF_RE.findall(match.group(1))]
        links = [f"[{by_ref[r].source}]({by_ref[r].link})" for r in refs if r in by_ref]
        return "(" + ", ".join(links) + ")" if links else ""
    return REF_GROUP_RE.sub(replace, text)


def render_brief(draft: str, data: WeekData, model: str, cost_usd: float | None,
                 generated_on: date) -> str:
    sources = ", ".join(f"{s} ({n})" for s, n in data.sources.items())
    brand_rows = "\n".join(f"| {b} | {n} |" for b, n in data.top_brands)
    cost = f"${cost_usd:.4f}" if cost_usd is not None else "unknown cost"
    return "\n".join([
        f"# {APP_NAME}: week of {data.week}",
        "",
        f"{len(data.articles)} fashion articles from {len(data.sources)} sources: {sources}.",
        "",
        link_refs(draft.strip(), data.by_ref),
        "",
        "## Most mentioned brands",
        "",
        "| Brand | Articles |",
        "| --- | --- |",
        brand_rows,
        "",
        "---",
        "",
        f"*Draft: review before sending. Written by `{model}` from {len(data.articles)} "
        f"articles on {generated_on}; estimated cost {cost}. Counts are computed from the data; "
        f"the same story covered by several outlets counts once per outlet.*",
        "",
    ])
