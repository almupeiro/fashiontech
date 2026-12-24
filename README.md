# The AItelier

*Fashion news, read by AI.* An AI pipeline that reads fashion news every week, tags each article with an LLM, models the data with dbt, and lets an agent answer questions and write a weekly brief. A FastAPI service exposes it all, and a small web page is one client of that API.

New to the project? The [glossary](docs/glossary.md) explains in plain words what the page counts: articles, sources, stories, mentions.

Everything runs locally: a DuckDB file, a Python process and an OpenAI-compatible LLM API (DeepSeek).

## Architecture

```mermaid
flowchart LR
    rss["RSS feeds<br/>FashionUnited · WWD<br/>Hypebeast · Highsnobiety"]

    subgraph pipeline["Batch pipeline"]
        ingest["Ingestion<br/>dlt · merge on article_id"]
        tag["Tagging<br/>LLM + Pydantic schema<br/>one retry"]
        dbt["dbt models<br/>staging → marts<br/>tests · BM25 index"]
    end

    subgraph duck["DuckDB (one file)"]
        raw[("raw.articles")]
        tags[("tagging.article_tags")]
        marts[("marts.*")]
        runs[("ops.runs")]
    end

    subgraph serve["Serving"]
        agent["LangGraph agent<br/>query_warehouse<br/>search_articles"]
        brief["Weekly brief<br/>SQL + one LLM call<br/>validator"]
        api["FastAPI<br/>/api/ask (SSE) · /api/trends<br/>/api/briefs · /api/search · /api/runs"]
        web["Web page<br/>plain HTML/CSS/JS"]
    end

    llm{{"LLM API<br/>DeepSeek"}}

    rss --> ingest --> raw
    raw --> tag --> tags
    raw --> dbt
    tags --> dbt --> marts
    marts --> agent
    marts --> brief
    agent --> api
    brief --> api
    marts --> api
    api --> web
    tag -.-> llm
    agent -.-> llm
    brief -.-> llm
    tag -.-> runs
    agent -.-> runs
    brief -.-> runs
```

Each stage only reads what the previous one wrote, so if a later stage fails the earlier ones keep working. Dotted lines are LLM calls; every one of them is logged in `ops.runs` with tokens, cache hits, cost and errors, even when it fails.

| Stage | What it does | Code |
| --- | --- | --- |
| Ingestion | Downloads the feeds (`requests`, with timeout), parses them (`feedparser`) and loads title, link, date and summary with dlt. Merges on a hash of the normalised link, so re-running never duplicates. Full articles are never stored | `ingest/` |
| Tagging | One LLM call per new article returns JSON validated by a Pydantic schema: brands, news type, `is_fashion`, garments, colours, materials, region, summary. Invalid output gets one retry with the error. The schema is versioned; only older rows are re-tagged | `tagging/` |
| Models | dbt staging views and marts (`fct_articles`, `fct_article_tags`, `weekly_brand_summary`) with tests, source freshness and a reconciliation test. Builds the full-text search index | `dbt/` |
| Agent | Explicit LangGraph graph with two tools: read-only SQL over the marts, and BM25 search over the articles | `agent/` |
| Brief | Fixed pipeline: SQL gathers the week, one LLM call writes it citing `[A12]` references, code inserts the links and a validator enforces sections and citations | `brief/` |
| API and page | FastAPI with Pydantic contracts, streaming agent steps (SSE) and OpenAPI docs. The page has no business logic: it only calls the API | `app/` |

## Results

| What | Result |
| --- | --- |
| Data | 520 articles from 4 feeds, 436 about fashion (30 Nov to 23 Dec 2026) |
| Tagging quality, 20 holdout articles labelled blind by hand | `is_fashion` 20/20. `news_type` 18/19 (majority baseline 32%). Brands precision 90% (26 of 29, 95% CI about 74–96%), recall 96%. The previous schema version scored 79% precision on the same articles |
| Agent | 4/4 questions with answers computed by SQL at run time (two are traps); search eval 5/5 |
| Cost | Tagging about $0.19 per 1,000 articles. Agent question $0.001–$0.004. Weekly brief about $0.02 |
| Tests | 131 pytest tests (no LLM calls) plus dbt data tests, including a reconciliation between marts |

The first evaluation, on 30 other articles, showed that the model tagged funds, institutions and people as brands. Schema version 3 sharpened that definition. Because its rules came from those errors, it was measured on 20 new articles instead. The scores above are after reviewing disagreements and fixing 9 label cells, which favours the model: with the labels untouched, precision was 42% before and 48% after. Small samples, so read them as a direction rather than an exact figure. Details in `evals/` and in the log.

## Design decisions

- **Rules in code, not only in the prompt.** The model cites references and code writes the links, so the brief cannot contain an invented URL. Schema validation and the brief validator reject output instead of trusting it.
- **The agent's SQL is locked down.** Read-only connection, external file access disabled and a single `SELECT` checked by DuckDB's own parser. A read-only connection alone still let a query read `.env` from disk.
- **LLM output is untrusted in the browser.** The page escapes everything, then renders a small Markdown subset with http(s) links only.
- **Evaluation against truth, not vibes.** Agent answers are checked against SQL computed at run time; tagging is checked against blind hand labels from the same text the model saw, with confidence intervals and baselines.
- **Honest charts.** The dashboard shows rankings for one week instead of trend lines: with two weeks of data, one partial, a trend would mislead.
- **Provider in config.** Any OpenAI-compatible API works by changing `.env`: a small model tags, a stronger one writes.

Every decision, alternative and test is logged step by step in [`docs/bitacora.md`](docs/bitacora.md) (Spanish). The plan and the changes from it are in [`PLAN.md`](PLAN.md).

## Run it

Python 3.11+ and a DeepSeek (or other OpenAI-compatible) API key.

```powershell
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                 # then fill in LLM_API_KEY

python -m ingest.pipeline              # RSS -> raw.articles
python -m tagging.tag_articles         # tag new articles (up to 50 per run)
dbt build --project-dir dbt --profiles-dir dbt
python -m brief.weekly                 # write briefs/<week>.md
python -m app                          # http://127.0.0.1:8000  (API docs at /docs)
```

Other commands:

```powershell
python -m agent.ask "Which brands had the most collaborations this week?"
python -m evals.agent_questions        # agent evaluation
python -m evals.tagging_eval --set holdout   # tagging evaluation against hand labels
python -m ops.runs                     # recent runs, tokens and cost
python -m pytest -q
```

LLM spending is capped per day by `DAILY_BUDGET_USD` in `.env` ($0.50 by default), counted from `ops.runs` and shared by the page, the terminal and the scheduled refresh. A model without a known price is refused, because the cap could not count it.

The API listens on 127.0.0.1 only. Setting `APP_API_KEY` in `.env` makes the endpoints that spend money require an `X-API-Key` header.

## Limitations and next steps

- Only the feeds' summaries are read, not full articles, so tags are as good as those summaries.
- Two weeks of data: week-over-week trends come with 3–4 full weeks.
- The same story covered by several articles counts once per article. Exact duplicates are handled (the ID is a hash of the normalised link and loads are merges), but others are not. Measured on 453 fashion articles, they are about 2% (8 clear cases, 12 counting follow-ups), and the top two brands never change, so story clustering is not worth building yet. To be measured again when outlets that overlap more are added, or during fashion weeks.
- DuckDB allows one writer, so the API serialises connections with a lock. A shared deployment would use Postgres or a cloud warehouse, a scheduler (cron, Airflow, Dagster) for the batch pipeline, and proper authentication.

## Data and images

Only titles, links, dates and feed summaries are stored, and the brief always links to the original article. The mood images on the page are public domain or Unsplash-licensed; see [`app/static/img/CREDITS.md`](app/static/img/CREDITS.md).
