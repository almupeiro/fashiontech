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
    monkeypatch.setattr(api, "build_graph", lambda db_path: (None, "fake-model"))
    monkeypatch.setattr(api, "iter_agent", fake_iter)


def test_health(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["latest_week"] == str(WEEK) and body["tagged_articles"] == 1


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
    assert client.get("/api/runs").json() == {"runs": [], "totals": []}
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


def test_api_key_when_configured(client, monkeypatch):
    monkeypatch.setattr(api.settings, "api_key", "secret-123")
    assert client.get("/api/briefs").status_code == 401
    assert client.get("/api/briefs", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/api/briefs", headers={"X-API-Key": "secret-123"}).status_code == 200
    assert client.get("/api/health").status_code == 200      # health stays open
