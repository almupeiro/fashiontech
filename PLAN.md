# Fashion Brief: project plan

An AI agent that reads fashion news every week, tags each article with an LLM and writes a short brief on launches, collaborations and trends.

## Goals

- Ingest fashion news from public RSS feeds into a small local warehouse.
- Tag every article with structured output from an LLM (brands, news type, garments, colours, materials).
- Model the data with dbt so it can be queried and summarised by week.
- Let an agent answer questions about the data and draft a weekly brief.
- Track the cost, tokens and errors of every run, and measure tagging quality against a hand-labelled set.

## Architecture

Five pieces in a line. If a later piece fails, the earlier ones still work on their own.

1. **Ingestion (dlt):** reads the RSS feeds and stores each article (title, link, date, summary, source) in the DuckDB table `raw.articles`. It merges on `article_id` (a hash of the normalised link), so running it again never creates duplicates.
2. **Tagging (LLM):** for each article not tagged yet, the model returns JSON validated with Pydantic: brands, news type, garments, colours, materials, region and a one-line summary.
3. **Models (dbt):** staging views (`stg_articles`, `stg_article_tags`) prepare the raw tables; `fct_articles` has one row per tagged article, `fct_article_tags` one row per article and tag, and `weekly_brand_summary` counts fashion articles by week, brand and type.
4. **Agent (LangGraph):** two tools, `query_warehouse` (read-only SQL over the dbt models) and `search_articles` (search over the article texts). It answers questions and drafts the brief.
5. **Interface and operations:** an HTTP API (FastAPI) and a web page that is one client of it: a weekly dashboard, questions with live agent steps, the brief, search and costs. A `runs` table stores the date, tokens, cost and errors of each run.

## Stack

| Piece | Tool | Why |
| --- | --- | --- |
| Language and environment | Python 3.11+ (3.13 in use) with `venv` | Simple and familiar |
| Ingestion | `dlt` + `requests` + `feedparser` | `requests` handles HTTP (timeout, status codes), `feedparser` reads the XML, dlt loads with `merge` on a primary key so loads are idempotent |
| Warehouse | DuckDB (a single file) | No server; works with dlt and dbt |
| Transformation | `dbt-duckdb` | Tested, documented SQL models |
| LLM | DeepSeek API through the OpenAI-compatible `openai` client: `deepseek-flash` for tagging, `deepseek-v4-pro` for the agent and the brief | A small model for the repetitive work, a stronger one for writing. Provider, models and key live in `.env`, so switching provider means changing config, not code |
| Validation | Pydantic v2 | The schema validates the LLM output and its field descriptions guide the model |
| Agent | `langgraph` + a LangChain chat model for the same API | Explicit graph with tool calls |
| Text search | DuckDB full-text search; embeddings only if time allows | Fewer dependencies |
| Interface | FastAPI + plain HTML/CSS/JS page | Other systems (Slack, internal tools) can call the same API; OpenAPI docs for free |
| Tests | `pytest` | Checks the schema and helpers without calling the LLM |

## Repository layout

```
fashion-brief/
├── ingest/
│   ├── sources.py       # list of RSS feeds (single place to change them)
│   ├── rss.py           # download a feed, turn entries into rows
│   ├── check_feeds.py   # which feeds respond and what they contain
│   └── pipeline.py      # dlt pipeline: RSS -> raw.articles
├── tagging/
│   ├── schema.py        # Pydantic schema ArticleTags
│   ├── llm.py           # client from .env, cost estimate
│   └── tag_articles.py  # tag untagged articles -> tagging.article_tags
├── dbt/
│   ├── dbt_project.yml  # staging = views, marts = tables; tag_schema_version
│   ├── profiles.yml     # DuckDB path (no secrets, so it lives in the repo)
│   ├── macros/          # generate_schema_name: plain "staging" and "marts" schemas
│   ├── models/staging/  # sources (with freshness), stg_articles, stg_article_tags
│   ├── models/marts/    # fct_articles, fct_article_tags, weekly_brand_summary
│   └── tests/           # singular tests, e.g. weekly summary reconciliation
├── scripts/query.py     # run a read-only SQL query from the terminal
├── agent/
│   ├── warehouse.py     # query_warehouse: read-only, no file access, single SELECT
│   ├── prompt.py        # system prompt: live column list + hand-written table notes
│   ├── graph.py         # explicit LangGraph graph: model -> tools -> model
│   ├── search.py        # search_articles: BM25 over titles and summaries
│   ├── runner.py        # run one question, collect tool calls, answer, tokens, cost
│   └── ask.py           # CLI: python -m agent.ask "question"
├── brief/
│   ├── compose.py       # weekly data, prompt, validation, rendering (no LLM)
│   └── weekly.py        # CLI: python -m brief.weekly -> briefs/<week>.md
├── briefs/              # generated weekly briefs (Markdown)
├── ops/runs.py          # ops.runs table: track_run() and python -m ops.runs
├── app/                 # FastAPI service (api.py) and the web page (static/)
├── evals/
│   ├── checks.py           # numbers next to names, links (no invented ones, recall)
│   ├── agent_questions.py  # agent eval: truth computed with SQL at run time
│   └── results/            # JSON of every eval run (answers, SQL, cost)
├── tests/               # pytest tests
├── docs/bitacora.md     # step-by-step log of decisions (Spanish)
├── .dlt/config.toml     # dlt settings (telemetry off), no secrets
├── .env.example         # LLM_API_KEY, LLM_BASE_URL, model names, DUCKDB_PATH
└── README.md
```

Secrets live in `.env`, which is listed in `.gitignore`. The DuckDB file (`data/fashion_brief.duckdb`) is not committed either. Small, frequent commits.

## Sources

Checked with `python -m ingest.check_feeds` (December 2026):

| Source | Feed URL | Focus | Status |
| --- | --- | --- | --- |
| FashionUnited | `https://fashionunited.com/rss-news` | Business, European brands | 200, about 100 entries |
| WWD | `https://wwd.com/feed/` | Fashion business | 200, 10 entries |
| Hypebeast | `https://hypebeast.com/feed` | Launches, collaborations | 200, about 20 entries |
| Highsnobiety | `https://www.highsnobiety.com/feeds/rss` | Launches, collaborations | 200, 7 to 14 entries |
| ~~FashionNetwork~~ | — | Business, European edition | Dropped: 403 to automated clients. We respect that instead of pretending to be a browser |

Only the title, link, date and the summary provided by the feed are stored (plain text, at most 1,000 characters). Full articles are never copied, even when a feed includes them (Hypebeast and Highsnobiety do), and the brief always links back to the original source.

A feed only shows its latest N articles, and copies served by a CDN can be a few hours old. History is built by running the ingestion regularly and merging on `article_id`.

## Tagging schema

The LLM always returns this JSON, validated with Pydantic (`tagging/schema.py`). If validation fails, the call is retried once. If it fails again, the error is logged in the `runs` table.

```python
class ArticleTags(BaseModel):
    brands: list[str] = []         # keeps the brand's own casing, deduplicated
    news_type: Literal["launch", "collaboration", "sale", "runway",
                       "business", "other"]   # auctions count as sale
    is_fashion: bool               # required: filters tech, cars, toys... out of the brief
    garments: list[str] = []       # singular lowercase English, e.g. "sneaker"
    colours: list[str] = []        # lowercase
    materials: list[str] = []      # lowercase
    region: str | None = None      # e.g. "Scandinavia", "US"; blanks become None
    summary_en: str                # one sentence, at most 300 characters
```

- Every field has a `description` that is sent to the model as part of the instructions, including what each `news_type` means.
- Lenient where it is harmless: `null` lists become `[]` and extra keys are ignored, so a retry is not spent on them.
- Strict where it would break the data: an unknown `news_type`, a missing `is_fashion`, a missing or too long `summary_en`.
- Versioned: `SCHEMA_VERSION` is stored with every row. When the schema or the prompt changes, the version goes up and only rows from older versions are re-tagged.

Quality check: 30 articles are labelled by hand in `evals/`, and the model's tags are compared against them (for example, the share of articles where `news_type` matches). Optional, if time allows: compare `news_type` against a small zero-shot classifier from Hugging Face as a baseline.

## Milestones

- [x] Repository, environment, `.env.example`, and a script that checks which RSS feeds respond.
- [x] dlt pipeline from RSS to DuckDB. Tag the first 50 articles with the Pydantic schema.
  - [x] dlt pipeline to `raw.articles`, idempotent.
  - [x] Pydantic schema with tests.
  - [x] Tag 50 articles with DeepSeek, with one retry and token logging: 50/50 valid, 70% of input tokens from cache, about $0.01.
  - [x] Schema v2: `is_fashion` field and schema versioning, after finding that a third of Hypebeast's articles are not about fashion.
- [x] dbt project with `stg_articles`, `fct_article_tags` and `weekly_brand_summary`.
  - [x] Sources with freshness checks, staging views in UTC, only the current tag schema version.
  - [x] Marts: `fct_articles`, `fct_article_tags`, `weekly_brand_summary` (fashion only). 34 tests, including a reconciliation test.
- [x] LangGraph agent with the `query_warehouse` tool, answering 3 test questions.
  - [x] `query_warehouse` with three safety layers and 23 tests. Found that a plain SELECT could read local files (e.g. `.env`); external access is now disabled.
  - [x] Explicit graph, `agent.ask` CLI with SQL trace, tokens and cost (about $0.001 to $0.004 per question).
  - [x] Evaluation on 4 questions with answers computed by SQL (two of them traps): 4/4 in two runs, about $0.015 per run. Network errors are recorded as ERROR, not FAIL.
- [x] `search_articles` tool, weekly brief generation, and the `runs` table with tokens, cost and errors.
  - [x] `ops.runs`: every LLM run (tag, agent question, eval, brief) with status, tokens, cache hits, cost and errors, recorded even when the run fails.
  - [x] `search_articles`: BM25 index built by dbt, words passed as a bound parameter, same locked-down connection. Eval: 5/5.
  - [x] Weekly brief as a fixed pipeline (SQL + one LLM call). The model cites references like `[A12]`, code inserts the links and totals, a validator enforces structure and citations. About 2 US cents per brief.
- [x] API, web page, evaluation on the 30 labelled articles, and a README with an architecture diagram.
  - [x] FastAPI service: ask (with streaming), search, briefs, trends, runs; process-wide DuckDB lock
  - [x] Web page: weekly dashboard with charts and licensed mood photos, ask, brief, search, costs
  - [x] Tagging evaluation on 30 hand-labelled articles: is_fashion 30/30, news_type 19/22 first pass (22/22 after reviewing disagreements), brands precision 73%→86%, recall 91%→95%. Weak spot: the model tags funds, investors and people as brands (schema v3 fix pending).
  - [x] README with architecture diagram (Mermaid, rendered by GitHub)
- [ ] From project to product: runs on its own, survives network problems, improves what the eval measured.
  - [x] A. Fresh data: `python -m ops.refresh` (ingest, tag, dbt, brief when due); scheduled every 6 hours; the page shows the last complete week and how fresh the data is
    - [x] `ops.refresh` orchestrator, logged in `ops.runs` and `logs/refresh.log`
    - [x] Windows Task Scheduler every 6 hours (`scripts/schedule_refresh.ps1`; temporary, a small server later). Frequency does not change cost: each article is tagged once
    - [x] Page: opens on the newest week that is complete or already has 50+ fashion articles; current week marked "in progress"; "updated N h ago", red after 24 h; colour names the model invents fall back to the basic colour they contain
  - [x] B. Robust Ask, also through a tunnel (VS Code port forwarding): SQL time limit (20 s), heartbeat every 10 s, no-transform headers, stall detection in the page, plan B without streaming, readable errors, max_tokens on agent replies
  - [x] Identity: renamed to The AItelier (name in ops/brand.py), red-pink accent #c8324a, chart tabs on This week
  - [x] A+. Refresh without network: the task runs only with a network, the refresh waits up to 3 min for DNS, and ingest fails when every feed fails
  - [x] C. Phase C
    - [x] Schema v3 for brands (groups yes; investors, institutions, people no; product lines -> parent), re-tagged 503 articles ($0.096), archive of old versions, test that Python and dbt agree on the version
    - [x] Holdout eval, 20 new hand-labelled articles: brand precision 79% (v2) -> 90% (v3), recall 96%
    - [x] Daily spending cap (DAILY_BUDGET_USD in .env, $0.50) and 10 questions per minute
    - [x] Story clustering: measured first (about 2% of articles repeat a story), not built. Measure again during fashion weeks or when adding outlets
    - [x] Brand aliases (dbt seed) and outlets per brand on This week

## Changes from the original plan

| Original idea | Now | Why |
| --- | --- | --- |
| Claude API (Haiku for tagging, Sonnet for the brief) | DeepSeek API (`deepseek-flash`, `deepseek-v4-pro`) via the `openai` client | Existing credit, very low price, JSON output and tool calling. Config in `.env`, so the provider can change without code changes |
| Python 3.11 with `uv` or `venv` | Python 3.13 with `venv` | The environment was already set up and every library supports it |
| Five candidate sources | Four: FashionNetwork dropped | It returns 403 to automated clients |
| `feedparser` downloads the feed | `requests` downloads, `feedparser` parses | `feedparser` has no timeout; a server that hangs would block the pipeline |
| "Without duplicates" | `merge` on `article_id`, a hash of the link without `utm_*` and `#fragment` | Idempotent loads; the same article with tracking parameters is not counted twice |
| Schedule the pipeline weekly | Ingest several times a day, tag and write the brief weekly | Feeds only keep their latest 10 to 100 articles |
| Basic schema | Schema with field descriptions, normalisation and tests | Cleaner data for dbt and fewer wasted retries |
| No fashion filter | Required `is_fashion` field, versioned schema | A third of Hypebeast's articles are tech, cars or toys. Filtering `news_type = 'other'` would mix two questions and fail both ways |
| Three dbt models | Two staging views and three marts, adding `fct_articles` | The agent needs whole articles (title, link, summary) to cite sources, not only tag counts |
| Agent built with LangGraph's prebuilt helper | Explicit graph written by hand, `langchain-openai` pointed at DeepSeek, thinking off | Easier to explain and debug; same OpenAI-compatible API as tagging |
| `query_warehouse` = read-only SQL | Read-only, external access disabled, one SELECT checked by DuckDB's parser | A read-only connection still let a SELECT read files from disk; a prompt injection could have leaked the API key |
| Agent tested on 3 questions | 4 questions with answers computed by SQL, automatic checks, results saved as JSON | Answers stay valid as data changes; a trap question catches the "summed distinct count" error found while testing |
| The agent drafts the brief | Fixed pipeline: SQL gathers the week, one LLM call writes it | Same steps every week: reproducible, cheaper, and every link can be checked. The agent stays for open questions |
| Brief with links written by the model | The model cites `[A12]`; code inserts links and totals; validator enforces sections and citations | Invented links become impossible by construction; rules in code are kept, rules only in the prompt were not |
| `stg_articles` cleans the summaries | Summaries kept as they are | Photo captions ("Credits: ...") have no delimiter, so a regex would cut real sentences. `summary_en` from the LLM is the clean text |
| Streamlit app | FastAPI service + a plain HTML/CSS/JS page that only calls the API | Other systems can integrate through the same API; validated contracts, OpenAPI docs, streaming; the page has no business logic |
| Trend charts over time | "This week" rankings (brands, colours, materials, garments, news types) | Only two weeks of data, one partial: a trend line would mislead. Week-over-week comes when there are 3-4 full weeks |

## If time runs short

Cut in this order:

1. Embeddings: DuckDB full-text search is enough.
2. The web page: the API with its /docs page, or the terminal, works for a demo.
3. The `search_articles` tool: the agent can work with SQL only.
4. dbt: as a last resort, a SQL view in DuckDB.

Never cut: API ingestion, structured tagging, an agent with at least one tool, and cost logging.

## Running it in production (future)

- Schedule the ingestion several times a day, and the tagging and the brief weekly.
- Alert when ingestion or tagging fails.
- Set a spending limit on the LLM API.
- Check where the LLM provider processes data before sending anything internal or personal (GDPR). Public news is fine; company data may need an EU-hosted provider.
- Have a person review the brief before it is sent.
