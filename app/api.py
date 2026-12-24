"""HTTP API of the app. The web page in app/static is just one client of it.

    python -m app            # http://127.0.0.1:8000  (page)  and  /docs  (interactive API docs)

Endpoints (all under /api):
    GET  /health              is the API up, how fresh is the data
    POST /ask                 ask the agent, get the whole answer
    POST /ask/stream          ask the agent, get its steps as Server-Sent Events
    GET  /search?q=...        BM25 search over the articles
    GET  /briefs              weeks with a brief
    GET  /briefs/{week}       one brief (Markdown)
    POST /briefs              write the brief for a week (calls the LLM)
    GET  /runs                latest runs and totals from ops.runs

If APP_API_KEY is set in .env, every endpoint except /health needs the header X-API-Key.
"""
import json
import os
import queue
import secrets
import threading
import time
from collections import deque
from collections.abc import Iterator
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
import openai
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agent.graph import build_graph
from agent.runner import iter_agent
from agent.search import MAX_QUERY_CHARS, SearchRejected, search_rows
from agent.warehouse import connect_read_only, db_path_from_env
from brief.weekly import BRIEFS_DIR, BriefError, generate_brief
from ops.brand import APP_NAME, APP_NAME_ACCENT
from ops.budget import BudgetError, check_budget, daily_budget_usd, spent_today_usd
from ops.db import DB_LOCK
from ops.refresh import last_complete_week
from ops.runs import track_run

STATIC_DIR = Path(__file__).parent / "static"
MAX_QUESTION_CHARS = 500
QUESTIONS_PER_MINUTE = 10   # for everyone together: enough for a person, not for a loop


class Settings:
    """Read once at startup; tests replace these attributes."""

    def __init__(self) -> None:
        load_dotenv()
        self.db_path = db_path_from_env()
        self.briefs_dir = BRIEFS_DIR
        self.api_key = os.getenv("APP_API_KEY") or None


settings = Settings()

app = FastAPI(
    title=f"{APP_NAME} API",
    description="Ask questions about fashion news, search articles, read and write the weekly "
                "brief, and see the cost of every LLM run.",
    version="1.0.0",
)


def require_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """No key configured: open (local use). Key configured: the header must match."""
    if settings.api_key is None:
        return
    if x_api_key is None or not secrets.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Missing or wrong X-API-Key header.")


protected = [Depends(require_api_key)]

_question_times: deque[float] = deque()
_question_lock = threading.Lock()


def limit_questions() -> None:
    """At most QUESTIONS_PER_MINUTE questions in any 60 seconds.

    One shared limit, not one per visitor: through a tunnel or proxy the visitor's address is
    just a header anyone can write, and what we protect is the money, which is shared too."""
    with _question_lock:
        now = time.monotonic()
        while _question_times and now - _question_times[0] >= 60:
            _question_times.popleft()
        if len(_question_times) >= QUESTIONS_PER_MINUTE:
            wait = int(60 - (now - _question_times[0])) + 1
            raise HTTPException(429, f"Too many questions in a minute. Try again in {wait} s.",
                                headers={"Retry-After": str(wait)})
        _question_times.append(now)


def require_budget(model: str) -> None:
    """Refuse before calling the LLM if today's spending cap is reached."""
    try:
        check_budget(settings.db_path, model)
    except BudgetError as e:
        raise HTTPException(429, str(e)) from e
    except duckdb.Error as e:       # locked by the scheduled refresh: we cannot check, so we do not spend
        raise HTTPException(503, "The database is busy, probably refreshing. Try again in a minute.") from e


asking = [*protected, Depends(limit_questions)]     # the key first: strangers must not use up the limit


# --- Models ------------------------------------------------------------------------------

class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS,
                          examples=["Which brands got the most coverage in the latest week?"])


class AskResponse(BaseModel):
    answer: str | None
    tool_calls: list[str]
    llm_calls: int
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    cost_usd: float | None
    stopped_at_limit: bool


class BriefRequest(BaseModel):
    week: date | None = Field(default=None, description="Monday of a complete week; the last complete week if empty")


class BriefInfo(BaseModel):
    week: date
    markdown: str


class BriefCreated(BaseModel):
    week: date
    attempts: int
    words: int
    articles_cited: int
    llm_calls: int
    cost_usd: float


# --- Helpers -------------------------------------------------------------------------------

def read_rows(sql: str, params: list | None = None) -> list[dict]:
    with DB_LOCK, connect_read_only(settings.db_path) as con:
        relation = con.execute(sql, params or [])
        columns = [d[0] for d in relation.description]
        return [dict(zip(columns, row)) for row in relation.fetchall()]


TREND_TOP = 10      # items per ranking; ties at the cut-off are kept...
TREND_MAX = 15      # ...up to this many, so a 20-way tie cannot flood a chart
MIN_WEEK_ARTICLES = 50   # below this a week in progress is too thin to open the page with


def today() -> date:
    """A function, not date.today() inline, so tests can pretend it is another day."""
    return date.today()


def week_is_complete(week: date, on: date) -> bool:
    """A week (Monday) is complete once its Sunday is over."""
    return week + timedelta(days=7) <= on


def default_week(weeks: list[dict], on: date) -> date:
    """The newest week worth showing first: complete, or in progress with enough articles.

    On Monday the new week has a handful of articles, so the page opens on last week;
    by midweek the current week has enough to say something and becomes the default.
    `weeks` is newest first, each with "week" and "articles"."""
    for w in weeks:
        if week_is_complete(w["week"], on) or w["articles"] >= MIN_WEEK_ARTICLES:
            return w["week"]
    return weeks[0]["week"]

# Fashion articles per tag in one week. An article that mentions "black" twice counts once.
TAG_COUNTS_SQL = f"""
    with counts as (
        select tag_key as key, mode(tag_value) as label, count(distinct article_id) as articles
        from marts.fct_article_tags
        where published_week = ? and is_fashion and tag_type = ?
        group by tag_key
    )
    select key, label, articles, count(*) over () as distinct_total from counts
    qualify rank() over (order by articles desc) <= {TREND_TOP}
    order by articles desc, key
    limit {TREND_MAX}
"""

BRAND_COUNTS_SQL = f"""
    with counts as (
        select brand_key as key, any_value(brand) as label, sum(article_count)::int as articles,
               -- An outlet appears once per news type: flatten the lists before counting.
               len(list_distinct(flatten(list(sources))))::int as outlets
        from marts.weekly_brand_summary
        where published_week = ?
        group by brand_key
    )
    select key, label, articles, outlets, count(*) over () as distinct_total from counts
    qualify rank() over (order by articles desc) <= {TREND_TOP}
    order by articles desc, key
    limit {TREND_MAX}
"""


def provider_error(e: openai.APIError) -> HTTPException:
    if isinstance(e, openai.AuthenticationError):
        return HTTPException(502, "The LLM provider rejected the API key (LLM_API_KEY in .env).")
    if isinstance(e, openai.APIConnectionError):
        return HTTPException(502, "Could not reach the LLM provider (network or DNS problem).")
    return HTTPException(502, f"The LLM provider returned an error: {type(e).__name__}.")


def sse(event: str, data) -> str:
    """One Server-Sent Event."""
    return f"event: {event}\ndata: {json.dumps(data, default=str, ensure_ascii=False)}\n\n"


HEARTBEAT_S = 10   # silence longer than this and some proxies or tunnels drop the connection


def with_heartbeat(events: Iterator, every: float) -> Iterator:
    """Yield the items of `events`, and None whenever `every` seconds pass without one.

    The agent can think for 10-20 s between events. A thread runs it and hands its events
    over through a queue, so this side can wake up on time and send a heartbeat.
    Exceptions inside the agent are re-raised here, in the caller's thread.
    If the caller goes away (closed tab), the thread stops at the next event instead of
    letting the agent finish, and spend, for nobody."""
    q: queue.Queue = queue.Queue()
    abandoned = threading.Event()

    def work() -> None:
        try:
            for item in events:
                if abandoned.is_set():
                    return
                q.put(("item", item))
        except BaseException as e:      # handed over and re-raised below, not swallowed
            q.put(("error", e))
        q.put(("end", None))

    threading.Thread(target=work, daemon=True).start()
    try:
        while True:
            try:
                kind, item = q.get(timeout=every)
            except queue.Empty:
                yield None
                continue
            if kind == "end":
                return
            if kind == "error":
                raise item
            yield item
    finally:
        abandoned.set()


# --- Endpoints -----------------------------------------------------------------------------

@app.get("/api/health", tags=["ops"])
def health() -> dict:
    """Is the API up, and how fresh is the data? No API key needed."""
    try:
        [row] = read_rows("""
            select max(published_week) as latest_week, count(*) as tagged_articles,
                   (select max(last_seen_at) from raw.articles) as last_ingest,
                   -- Computed here, not in the browser: the page's clock may be wrong.
                   round(date_diff('minute', (select max(last_seen_at) from raw.articles),
                                   now()) / 60.0, 1) as hours_since_ingest
            from marts.fct_articles
        """)
    except duckdb.Error as e:
        raise HTTPException(503, f"Database not ready: {e}")
    return {"status": "ok", "app_name": APP_NAME, "app_name_accent": APP_NAME_ACCENT, **row}


@app.get("/api/trends", tags=["trends"], dependencies=protected)
def trends(week: date | None = Query(default=None, description="Monday of the week; latest if empty")) -> dict:
    """What fashion news talked about in one week: brands, colours, materials, garments, news types.

    Counts are fashion articles, not mentions. No LLM involved: plain SQL over the marts.
    """
    weeks = read_rows("""
        select published_week as week, count(*) as articles, min(published_at_utc) as first_article
        from marts.fct_articles where is_fashion group by 1 order by 1 desc
    """)
    if not weeks:
        raise HTTPException(404, "No tagged fashion articles yet.")
    on = today()
    for w in weeks:
        w["complete"] = week_is_complete(w["week"], on)
    by_week = {w["week"]: w for w in weeks}
    week = week or default_week(weeks, on)
    if week not in by_week:
        raise HTTPException(404, f"No fashion articles in the week of {week}.")

    def ranking(sql: str, params: list) -> dict:
        rows = read_rows(sql, params)
        total = rows[0].pop("distinct_total") if rows else 0
        for r in rows[1:]:
            r.pop("distinct_total")
        return {"items": rows, "distinct": total}

    def tags(tag_type: str) -> dict:
        return ranking(TAG_COUNTS_SQL, [week, tag_type])

    return {
        "week": week,
        "complete": by_week[week]["complete"],
        "fashion_articles": by_week[week]["articles"],
        "weeks": [{"week": w["week"], "articles": w["articles"], "complete": w["complete"]}
                  for w in weeks],
        "brands": ranking(BRAND_COUNTS_SQL, [week]),
        "colours": tags("colour"),
        "materials": tags("material"),
        "garments": tags("garment"),
        "news_types": read_rows("""
            select news_type as key, news_type as label, count(*) as articles
            from marts.fct_articles where published_week = ? and is_fashion
            group by 1 order by articles desc, key
        """, [week]),
    }


@app.post("/api/ask", tags=["agent"], response_model=AskResponse, dependencies=asking)
def ask(body: AskRequest) -> AskResponse:
    """Ask the agent and wait for the whole answer. Calls the LLM: costs about $0.001-0.01."""
    graph, model = build_graph(settings.db_path)
    require_budget(model)
    result = None
    with track_run("agent_question", settings.db_path, model=model,
                   details={"question": body.question, "source": "api"}) as run:
        try:
            for event in iter_agent(graph, model, body.question):
                if event["type"] in ("start", "done"):
                    result = event["result"]
        except openai.APIError as e:
            raise provider_error(e) from e
        finally:                      # a failed question also cost money
            _record_agent_usage(run, result)
    return AskResponse(
        answer=result.answer, tool_calls=result.queries, llm_calls=result.llm_calls,
        prompt_tokens=result.prompt_tokens, cached_tokens=result.cached_tokens,
        completion_tokens=result.completion_tokens, cost_usd=result.cost_usd,
        stopped_at_limit=result.stopped_at_limit,
    )


@app.post("/api/ask/stream", tags=["agent"], dependencies=asking,
          response_class=StreamingResponse)
def ask_stream(body: AskRequest) -> StreamingResponse:
    """Ask the agent and receive its steps as they happen (Server-Sent Events):
    tool_call, tool_result, answer, stopped, error and finally done (tokens and cost)."""
    graph, model = build_graph(settings.db_path)
    require_budget(model)

    def events() -> Iterator[str]:
        # A comment line (starts with ":") is part of SSE and ignored by clients. Sending one
        # at once makes proxies pass the response on instead of waiting for more.
        yield ": connected\n\n"
        with track_run("agent_question", settings.db_path, model=model,
                       details={"question": body.question, "source": "api-stream"}) as run:
            result = None
            try:
                for event in with_heartbeat(iter_agent(graph, model, body.question), HEARTBEAT_S):
                    if event is None:
                        yield ": ping\n\n"
                    elif event["type"] in ("start", "done"):
                        result = event["result"]
                    else:
                        yield sse(event["type"], {k: v for k, v in event.items() if k != "type"})
            except openai.APIError as e:
                run.status = "error"
                run.details["error"] = provider_error(e).detail
                yield sse("error", {"detail": provider_error(e).detail})
                return
            finally:                  # also when it failed or the browser went away
                _record_agent_usage(run, result)
            yield sse("done", {k: v for k, v in asdict(result).items() if k != "answer"})

    # The generator runs in a worker thread; the agent's blocking calls do not block the server.
    # no-transform and X-Accel-Buffering: ask proxies and tunnels (e.g. VS Code port
    # forwarding) not to compress or hold back the stream until it ends.
    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform",
                                      "X-Accel-Buffering": "no"})


def _record_agent_usage(run, result) -> None:
    if result is None:
        return
    run.add_usage(result.prompt_tokens, result.cached_tokens, result.completion_tokens,
                  result.cost_usd, calls=result.llm_calls)
    run.details.update(queries=result.queries, answered=result.answer is not None,
                       stopped_at_limit=result.stopped_at_limit)
    if result.stopped_at_limit:
        run.status = "partial"


@app.get("/api/search", tags=["search"], dependencies=protected)
def search(q: str = Query(min_length=1, max_length=MAX_QUERY_CHARS, description="Keywords"),
           only_fashion: bool = True, limit: int = Query(default=10, ge=1, le=50)) -> list[dict]:
    """BM25 keyword search over article titles and summaries. No LLM, no cost."""
    try:
        columns, rows = search_rows(q, settings.db_path, only_fashion, limit)
    except SearchRejected as e:
        raise HTTPException(422, str(e))
    except duckdb.Error as e:
        raise HTTPException(503, f"Search index not ready (run dbt build): {e}")
    return [dict(zip(columns, row)) for row in rows]


@app.get("/api/briefs", tags=["brief"], dependencies=protected)
def list_briefs() -> list[date]:
    """Weeks (Mondays) that have a brief, newest first."""
    weeks = []
    for path in settings.briefs_dir.glob("*.md"):
        try:
            weeks.append(date.fromisoformat(path.stem))
        except ValueError:
            continue
    return sorted(weeks, reverse=True)


@app.get("/api/briefs/{week}", tags=["brief"], response_model=BriefInfo, dependencies=protected)
def get_brief(week: date) -> BriefInfo:
    """One brief as Markdown."""
    path = settings.briefs_dir / f"{week}.md"
    if not path.is_file():
        raise HTTPException(404, f"No brief for the week of {week}.")
    return BriefInfo(week=week, markdown=path.read_text(encoding="utf-8"))


@app.post("/api/briefs", tags=["brief"], response_model=BriefCreated, status_code=201,
          dependencies=protected)
def create_brief(body: BriefRequest) -> BriefCreated:
    """Write the brief for a complete week (the last one if empty). Calls the LLM: about $0.02, 10-25 s.

    A week still in progress is refused: its brief would be missing days, and since the file
    would then exist, the scheduled refresh would never write the complete one."""
    on = today()
    week = body.week or last_complete_week(on)
    if not week_is_complete(week, on):
        raise HTTPException(422, f"The week of {week} is not over yet: its brief can be written "
                                 f"from {week + timedelta(days=7)}.")
    try:
        r = generate_brief(settings.db_path, week, settings.briefs_dir, log=lambda _: None)
    except BriefError as e:
        status = {"no_data": 404, "budget": 429, "unreachable": 502, "invalid": 422}.get(e.kind, 500)
        raise HTTPException(status, str(e))
    except openai.APIError as e:
        raise provider_error(e) from e
    return BriefCreated(week=r.week, attempts=r.attempts, words=r.words,
                        articles_cited=r.articles_cited, llm_calls=r.llm_calls, cost_usd=r.cost_usd)


@app.get("/api/runs", tags=["ops"], dependencies=protected)
def runs(limit: int = Query(default=20, ge=1, le=200)) -> dict:
    """Latest runs and totals by type, from ops.runs, and today's spending against the cap."""
    try:
        limit_usd = daily_budget_usd()
    except BudgetError:
        limit_usd = None              # invalid setting: asking will explain it
    budget = {"spent_today_usd": spent_today_usd(settings.db_path), "limit_usd": limit_usd}
    exists = read_rows("select count(*) as n from information_schema.tables "
                       "where table_schema = 'ops' and table_name = 'runs'")[0]["n"]
    if not exists:
        return {"runs": [], "totals": [], "budget": budget}
    latest = read_rows("""
        select run_id, run_type, status, started_at, round(duration_s, 1) as duration_s, model,
               llm_calls, prompt_tokens, cached_tokens, completion_tokens, cost_usd, error,
               json_extract_string(details, '$.question') as question,
               coalesce(error, case run_type
                   when 'agent_question' then json_extract_string(details, '$.question')
                   when 'brief' then 'Week of ' || json_extract_string(details, '$.week')
                   when 'eval' then json_extract_string(details, '$.passed') || ' of '
                                    || json_extract_string(details, '$.total') || ' questions passed'
                   when 'tag' then json_extract_string(details, '$.tagged') || ' articles tagged, '
                                   || json_extract_string(details, '$.failed') || ' failed'
               end) as detail
        from ops.runs order by started_at desc limit ?
    """, [limit])
    totals = read_rows("""
        select run_type, count(*) as runs, count(*) filter (where status <> 'ok') as not_ok,
               sum(llm_calls) as llm_calls, sum(cost_usd) as cost_usd,
               round(100 * sum(cached_tokens) / nullif(sum(prompt_tokens), 0)) as cache_pct
        from ops.runs group by run_type order by run_type
    """)
    return {"runs": latest, "totals": totals, "budget": budget}


# --- Web page ------------------------------------------------------------------------------

@app.middleware("http")
async def one_request_per_connection(request, call_next):
    """Uvicorn closes a connection after 5 idle seconds without a word. A tunnel that reuses it
    can repeat a lost GET but not a POST, so questions never arrived. "close" announces it."""
    response = await call_next(request)
    response.headers["Connection"] = "close"
    return response


@app.middleware("http")
async def revalidate_page_files(request, call_next):
    """Without a Cache-Control header the browser guesses how long to keep app.js, and kept
    an old copy after an update. "no-cache" means: always ask the server first. Unchanged
    files still come back as a tiny 304 thanks to their ETag, so it costs almost nothing."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


if STATIC_DIR.is_dir():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
