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

1. **Ingestion (dlt):** reads the RSS feeds and stores each article (title, link, date, summary, source) in DuckDB, without duplicates.
2. **Tagging (LLM):** for each new article, the model returns JSON validated with Pydantic: brands, news type, garments, colours and materials.
3. **Models (dbt):** `stg_articles` cleans the data, `fct_article_tags` has one row per article and tag, and `weekly_brand_summary` counts articles by week, brand and type.
4. **Agent (LangGraph):** two tools, `query_warehouse` (read-only SQL over the dbt models) and `search_articles` (search over the article texts). It answers questions and drafts the brief.
5. **Interface and operations:** a Streamlit app to ask questions and read the brief. A `runs` table stores the date, tokens, cost and errors of each run.

## Stack

| Piece | Tool | Why |
| --- | --- | --- |
| Language and environment | Python 3.11+ (3.13 in use) with `venv` | Simple and familiar |
| Ingestion | `dlt` + `feedparser` | Declarative loading with incremental state |
| Warehouse | DuckDB (a single file) | No server; works with dlt and dbt |
| Transformation | `dbt-duckdb` | Tested, documented SQL models |
| LLM | DeepSeek API through the OpenAI-compatible `openai` client: `deepseek-flash` for tagging, `deepseek-v4-pro` for the agent and the brief | A small model for the repetitive work, a stronger one for writing. Provider, models and key live in `.env`, so switching provider means changing config, not code |
| Agent | `langgraph` + a LangChain chat model for the same API | Explicit graph with tool calls |
| Text search | DuckDB full-text search; embeddings only if time allows | Fewer dependencies |
| Interface | Streamlit | Quick to build |

## Repository layout

```
fashion-brief/
├── ingest/          # dlt pipeline (RSS -> DuckDB)
├── tagging/         # LLM call + Pydantic schema
├── dbt/             # dbt project (staging, marts)
├── agent/           # LangGraph graph and tools
├── app/             # Streamlit interface
├── evals/           # hand-labelled articles
├── .env.example     # LLM_API_KEY=..., LLM_BASE_URL=..., model names
└── README.md
```

Secrets live in `.env`, which is listed in `.gitignore`. Small, frequent commits.

## Sources

Candidate feeds, to be checked with `feedparser` before use. Keep 3 or 4 that respond and cover business news, launches and streetwear:

- FashionUnited (business and European brands)
- WWD (fashion business): `wwd.com/feed/`
- Hypebeast (launches and collaborations): `hypebeast.com/feed`
- Highsnobiety (launches and collaborations): `highsnobiety.com/feed/`
- ~~FashionNetwork (business, European edition)~~: dropped, its feeds return 403 to automated clients.

Only the title, link, date and the summary provided by the feed are stored. Full articles are never copied, and the brief always links back to the original source.

## Tagging schema

The LLM always returns this JSON, validated with Pydantic. If validation fails, the call is retried once. If it fails again, the error is logged in the `runs` table.

```python
class ArticleTags(BaseModel):
    brands: list[str]
    news_type: Literal["launch", "collaboration", "sale", "runway",
                       "business", "other"]
    garments: list[str]            # e.g. "knitwear", "sneakers"
    colours: list[str]
    materials: list[str]
    region: str | None             # e.g. "Scandinavia", "US"
    summary_en: str                # one sentence
```

Quality check: 30 articles are labelled by hand in `evals/`, and the model's tags are compared against them (for example, the share of articles where `news_type` matches). Optional, if time allows: compare `news_type` against a small zero-shot classifier from Hugging Face as a baseline.

## Milestones

- [ ] Repository, environment, `.env.example`, and a script that checks which RSS feeds respond.
- [ ] dlt pipeline from RSS to DuckDB. Tag the first 50 articles with the Pydantic schema.
- [ ] dbt project with `stg_articles`, `fct_article_tags` and `weekly_brand_summary`.
- [ ] LangGraph agent with the `query_warehouse` tool, answering 3 test questions.
- [ ] `search_articles` tool, weekly brief generation, and the `runs` table with tokens, cost and errors.
- [ ] Streamlit app, evaluation on the 30 labelled articles, and a README with an architecture diagram.

## If time runs short

Cut in this order:

1. Embeddings: DuckDB full-text search is enough.
2. Streamlit: a notebook or the terminal works for a demo.
3. The `search_articles` tool: the agent can work with SQL only.
4. dbt: as a last resort, a SQL view in DuckDB.

Never cut: API ingestion, structured tagging, an agent with at least one tool, and cost logging.

## Running it in production (future)

- Schedule the pipeline weekly.
- Alert when ingestion or tagging fails.
- Set a spending limit on the LLM API.
- Check where the LLM provider processes data before sending anything internal or personal (GDPR). Public news is fine; company data may need an EU-hosted provider.
- Have a person review the brief before it is sent.
