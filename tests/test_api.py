"""Tests for the HTTP API, on a temporary database and briefs folder. No LLM is called:
the agent is replaced by a fake that yields fixed events."""
import datetime as dt
import json

import duckdb
import pytest
from fastapi.testclient import TestClient

import app.api as api
from agent.runner import AgentResult
from ops.runs import track_run

WEEK = dt.date(2026, 12, 7)


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = str(tmp_path / "test.duckdb")
    with duckdb.connect(db_path) as con:
        try:
            con.execute("install fts; load fts")
        except duckdb.Error as e:
            pytest.skip(f"fts extension not available: {e}")
        con.execute("create schema raw; create schema marts")
        con.execute("create table raw.articles as select 'a1' as article_id, "
                    "timestamptz '2026-12-08 10:00:00+00' as last_seen_at")
        con.execute(f"create table marts.fct_articles as select 'a1' as article_id, "
                    f"date '{WEEK}' as published_week")
        con.execute(f"""create table marts.article_search as select 'a1' as article_id,
            'Hypebeast' as source, date '{WEEK}' as published_week, true as is_fashion,
            'launch' as news_type, 'Nike launches a recycled sneaker' as title,
            'A sneaker made from recycled materials.' as summary_en,
            'https://example.com/a1' as link""")
        con.execute("pragma create_fts_index('marts.article_search', 'article_id', "
                    "'title', 'summary_en', overwrite=1)")
    briefs = tmp_path / "briefs"
    briefs.mkdir()
    (briefs / f"{WEEK}.md").write_text("# Fashion Brief: week of 2026-12-07\n", encoding="utf-8")
    (briefs / "notes.md").write_text("not a week", encoding="utf-8")   # must be ignored

    monkeypatch.setattr(api.settings, "db_path", db_path)
    monkeypatch.setattr(api.settings, "briefs_dir", briefs)
    monkeypatch.setattr(api.settings, "api_key", None)
    monkeypatch.setenv("DAILY_BUDGET_USD", "0.50")
    api._question_times.clear()
    return TestClient(api.app)


@pytest.fixture
def fake_agent(monkeypatch):
    """Replace the LLM agent with fixed events: one SQL call, its result and an answer."""
    def fake_iter(graph, model, question):
        yield {"type": "tool_call", "label": "SQL", "text": "select 1"}
        yield {"type": "tool_result", "preview": ["x", "1"], "lines": 2}
        yield {"type": "answer", "text": "Nike leads."}
        yield {"type": "done", "result": AgentResult(
            question=question, answer="Nike leads.", queries=["[SQL] select 1"], llm_calls=2,
            prompt_tokens=100, cached_tokens=50, completion_tokens=10, cost_usd=0.001)}
    monkeypatch.setattr(api, "build_graph", lambda db_path: (None, "deepseek-flash"))
    monkeypatch.setattr(api, "iter_agent", fake_iter)


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["latest_week"] == str(WEEK) and body["tagged_articles"] == 1
    assert body["hours_since_ingest"] > 24          # last_seen_at in the fixture is long ago


def test_page_files_are_revalidated_but_api_responses_are_untouched(client):
    assert client.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert client.get("/").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/api/health").headers


def test_connections_are_not_reused(client, fake_agent):
    assert client.get("/api/health").headers["connection"] == "close"
    assert client.get("/static/app.js").headers["connection"] == "close"
    assert client.post("/api/ask/stream", json={"question": "q?"}).headers["connection"] == "close"


def test_search_returns_articles(client):
    results = client.get("/api/search", params={"q": "recycled sneaker"}).json()
    assert [r["link"] for r in results] == ["https://example.com/a1"]


def test_search_validates_input(client):
    assert client.get("/api/search", params={"q": ""}).status_code == 422
    assert client.get("/api/search", params={"q": "x", "limit": 500}).status_code == 422


def test_briefs_list_and_get(client):
    assert client.get("/api/briefs").json() == [str(WEEK)]
    body = client.get(f"/api/briefs/{WEEK}").json()
    assert body["markdown"].startswith("# Fashion Brief")
    assert client.get("/api/briefs/2026-11-30").status_code == 404
    assert client.get("/api/briefs/not-a-date").status_code == 422


def test_runs_empty_then_filled(client):
    assert client.get("/api/runs").json() == {
        "runs": [], "totals": [], "budget": {"spent_today_usd": 0.0, "limit_usd": 0.5}}
    with track_run("agent_question", api.settings.db_path, details={"question": "q?"}) as run:
        run.add_usage(10, 5, 2, 0.0005)
    body = client.get("/api/runs").json()
    assert body["runs"][0]["question"] == "q?"
    assert body["totals"][0]["run_type"] == "agent_question"


def test_ask_rejects_empty_or_huge_question_without_calling_the_llm(client, monkeypatch):
    monkeypatch.setattr(api, "build_graph", lambda db_path: pytest.fail("LLM must not be called"))
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
    assert client.post("/api/ask", json={"question": "x" * 501}).status_code == 422


def test_ask_returns_answer_and_records_run(client, fake_agent):
    body = client.post("/api/ask", json={"question": "Who leads?"}).json()
    assert body["answer"] == "Nike leads." and body["tool_calls"] == ["[SQL] select 1"]
    assert body["cost_usd"] == pytest.approx(0.001)
    run = client.get("/api/runs").json()["runs"][0]
    assert run["question"] == "Who leads?" and run["llm_calls"] == 2


def test_ask_stream_sends_events_in_order(client, fake_agent):
    with client.stream("POST", "/api/ask/stream", json={"question": "Who leads?"}) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        text = "".join(response.iter_text())
    events = [line.removeprefix("event: ") for line in text.splitlines() if line.startswith("event: ")]
    assert events == ["tool_call", "tool_result", "answer", "done"]
    done = json.loads(text.strip().splitlines()[-1].removeprefix("data: "))
    assert done["llm_calls"] == 2


def test_brief_defaults_to_last_complete_week_and_refuses_one_in_progress(client, monkeypatch):
    asked = []
    def fake_generate(db_path, week, briefs_dir, log):
        asked.append(week)
        raise api.BriefError("stop here", "no_data")       # no LLM: we only check the week
    monkeypatch.setattr(api, "generate_brief", fake_generate)
    monkeypatch.setattr(api, "today", lambda: dt.date(2026, 12, 20))      # Sunday

    assert client.post("/api/briefs", json={}).status_code == 404         # reached generate_brief
    assert asked == [dt.date(2026, 12, 7)]                                # week of 14th is not over
    refused = client.post("/api/briefs", json={"week": "2026-12-14"})
    assert refused.status_code == 422 and "not over" in refused.json()["detail"]
    assert asked == [dt.date(2026, 12, 7)]                                # refused before the LLM


def test_health_gives_the_product_name_from_one_place(client):
    from ops.brand import APP_NAME
    assert client.get("/api/health").json()["app_name"] == APP_NAME
    assert api.app.title == f"{APP_NAME} API"


def test_ask_stream_sends_heartbeats_while_the_agent_is_slow(client, monkeypatch):
    import time
    def slow_iter(graph, model, question):
        time.sleep(0.35)                                   # "thinking" with nothing to send
        yield {"type": "answer", "text": "Done."}
        yield {"type": "done", "result": AgentResult(question=question, answer="Done.", cost_usd=0.0)}
    monkeypatch.setattr(api, "build_graph", lambda db_path: (None, "deepseek-flash"))
    monkeypatch.setattr(api, "iter_agent", slow_iter)
    monkeypatch.setattr(api, "HEARTBEAT_S", 0.1)
    with client.stream("POST", "/api/ask/stream", json={"question": "Slow?"}) as response:
        assert "no-transform" in response.headers["cache-control"]
        assert response.headers["x-accel-buffering"] == "no"
        text = "".join(response.iter_text())
    assert text.startswith(": connected")
    assert text.count(": ping") >= 2                       # about 3 in 0.35 s at one every 0.1 s
    assert text.index(": ping") < text.index("event: answer") < text.index("event: done")


def test_heartbeat_passes_on_errors_from_the_agent():
    def broken():
        yield 1
        raise RuntimeError("provider down")
    gen = api.with_heartbeat(broken(), every=5)
    assert next(gen) == 1
    with pytest.raises(RuntimeError, match="provider down"):
        next(gen)


def test_api_key_when_configured(client, monkeypatch):
    monkeypatch.setattr(api.settings, "api_key", "secret-123")
    assert client.get("/api/briefs").status_code == 401
    assert client.get("/api/briefs", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/briefs", headers={"X-API-Key": "secret-123"}).status_code == 200
    assert client.get("/api/health").status_code == 200      # health stays open


# --- /api/trends ---------------------------------------------------------------------------

@pytest.fixture
def trends_client(tmp_path, monkeypatch):
    """Week 2026-12-07: a1, a2, a3 are fashion, a4 is not. a1 names 'black' twice."""
    db_path = str(tmp_path / "trends.duckdb")
    with duckdb.connect(db_path) as con:
        con.execute("create schema marts")
        con.execute("""create table marts.fct_articles as select * from (values
            ('a1', date '2026-12-07', true,  'launch',   timestamptz '2026-12-08 10:00:00+00'),
            ('a2', date '2026-12-07', true,  'business', timestamptz '2026-12-09 10:00:00+00'),
            ('a3', date '2026-12-07', true,  'launch',   timestamptz '2026-12-09 11:00:00+00'),
            ('a4', date '2026-12-07', false, 'other',    timestamptz '2026-12-09 12:00:00+00'),
            ('b1', date '2026-11-30', true,  'runway',   timestamptz '2026-12-04 10:00:00+00')
        ) t(article_id, published_week, is_fashion, news_type, published_at_utc)""")
        con.execute("""create table marts.fct_article_tags as select * from (values
            ('a1', date '2026-12-07', true,  'colour', 'black', 'Black'),
            ('a1', date '2026-12-07', true,  'colour', 'black', 'black'),
            ('a2', date '2026-12-07', true,  'colour', 'black', 'black'),
            ('a3', date '2026-12-07', true,  'colour', 'red',   'red'),
            ('a4', date '2026-12-07', false, 'colour', 'white', 'white'),
            ('a1', date '2026-12-07', true,  'material', 'leather', 'leather')
        ) t(article_id, published_week, is_fashion, tag_type, tag_key, tag_value)""")
        # 12 brands with one article each, plus nike with two: the tie at the cut-off.
        rows = ", ".join(f"('2026-12-07', 'b{i:02d}', 'Brand {i:02d}', 'launch', 1, ['WWD'])" for i in range(12))
        con.execute(f"""create table marts.weekly_brand_summary as select
            published_week::date as published_week, brand_key, brand, news_type, article_count, sources
            from (values ('2026-12-07', 'nike', 'Nike', 'launch', 1, ['WWD']),
                         ('2026-12-07', 'nike', 'Nike', 'business', 1, ['Hypebeast', 'WWD']), {rows})
            t(published_week, brand_key, brand, news_type, article_count, sources)""")
    monkeypatch.setattr(api.settings, "db_path", db_path)
    monkeypatch.setattr(api.settings, "api_key", None)
    monkeypatch.setenv("DAILY_BUDGET_USD", "0.50")
    api._question_times.clear()
    return TestClient(api.app)


def test_trends_defaults_to_latest_week_and_counts_articles_not_mentions(trends_client):
    d = trends_client.get("/api/trends").json()
    assert d["week"] == "2026-12-07"
    assert d["fashion_articles"] == 3                       # a4 is not fashion
    assert [w["week"] for w in d["weeks"]] == ["2026-12-07", "2026-11-30"]
    colours = {c["key"]: c["articles"] for c in d["colours"]["items"]}
    assert colours == {"black": 2, "red": 1}                # a1's double 'black' counts once; white is not fashion
    assert d["colours"]["distinct"] == 2
    assert {t["key"]: t["articles"] for t in d["news_types"]} == {"launch": 2, "business": 1}


def test_trends_brands_sum_news_types_and_keep_ties_up_to_the_cap(trends_client):
    brands = trends_client.get("/api/trends").json()["brands"]
    # WWD appears under two news types but is one outlet.
    assert brands["items"][0] == {"key": "nike", "label": "Nike", "articles": 2, "outlets": 2}
    # 12 brands tie in second place: all are in the top 10 by rank, capped at TREND_MAX rows.
    assert len(brands["items"]) == min(13, api.TREND_MAX)
    assert brands["distinct"] == 13


def test_trends_marks_the_week_in_progress_and_opens_on_a_complete_one(trends_client, monkeypatch):
    monkeypatch.setattr(api, "today", lambda: dt.date(2026, 12, 10))    # a Thursday
    d = trends_client.get("/api/trends").json()
    # The week of 7 Dec is not over and has only 3 articles: the page opens on the last complete week.
    assert d["week"] == "2026-11-30" and d["complete"] is True
    assert [(w["week"], w["complete"]) for w in d["weeks"]] == [("2026-12-07", False), ("2026-11-30", True)]
    # It can still be chosen, and says it is in progress.
    assert trends_client.get("/api/trends", params={"week": "2026-12-07"}).json()["complete"] is False


def test_default_week_prefers_a_full_enough_week_in_progress():
    weeks = [{"week": dt.date(2026, 12, 14), "articles": 129}, {"week": dt.date(2026, 12, 7), "articles": 165}]
    sunday, monday_next = dt.date(2026, 12, 20), dt.date(2026, 12, 14)
    assert api.default_week(weeks, sunday) == dt.date(2026, 12, 14)          # in progress but 129 articles
    thin = [{"week": dt.date(2026, 12, 14), "articles": 8}, weeks[1]]
    assert api.default_week(thin, monday_next) == dt.date(2026, 12, 7)        # 8 articles on Monday: last week
    assert api.default_week(thin[:1], monday_next) == dt.date(2026, 12, 14)   # nothing better: newest anyway


def test_trends_other_week_and_unknown_week(trends_client):
    old = trends_client.get("/api/trends", params={"week": "2026-11-30"}).json()
    assert old["fashion_articles"] == 1 and old["colours"]["items"] == []
    assert trends_client.get("/api/trends", params={"week": "2026-01-05"}).status_code == 404
    assert trends_client.get("/api/trends", params={"week": "not-a-date"}).status_code == 422
