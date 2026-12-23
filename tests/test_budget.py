"""The daily spending cap and the questions-per-minute limit. No LLM is called."""
import time
from datetime import datetime, timedelta, timezone

import duckdb
import pytest
from langchain_core.messages import AIMessage

import app.api as api
from agent.runner import AgentResult, iter_agent
from brief.weekly import BriefError, generate_brief
from ops.budget import BudgetError, check_budget, daily_budget_usd, remaining_budget_usd, spent_today_usd
from ops.runs import track_run
from tests.test_api import client, fake_agent  # noqa: F401  (fixtures)

MODEL = "deepseek-flash"


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    monkeypatch.setenv("DAILY_BUDGET_USD", "0.50")
    return str(tmp_path / "budget.duckdb")


def spend(db_path, usd):
    with track_run("agent_question", db_path, model=MODEL) as run:
        run.add_usage(1, 0, 1, usd)


@pytest.mark.parametrize("raw, expected", [("", 0.5), ("2", 2.0), ("0,75", 0.75), ("0", 0.0)])
def test_the_cap_comes_from_the_environment(monkeypatch, raw, expected):
    monkeypatch.setenv("DAILY_BUDGET_USD", raw)
    assert daily_budget_usd() == expected


@pytest.mark.parametrize("raw", ["lots", "-1", "nan", "inf"])
def test_an_invalid_cap_is_an_error_not_unlimited_spending(monkeypatch, raw):
    monkeypatch.setenv("DAILY_BUDGET_USD", raw)
    with pytest.raises(BudgetError, match="DAILY_BUDGET_USD"):
        daily_budget_usd()


def test_only_todays_runs_count(db_path):
    assert spent_today_usd(db_path) == 0.0                       # no database yet
    spend(db_path, 0.30)
    with duckdb.connect(db_path) as con:                         # move it to yesterday
        con.execute("update ops.runs set started_at = ?", [datetime.now(timezone.utc) - timedelta(days=1)])
    spend(db_path, 0.10)
    assert spent_today_usd(db_path) == pytest.approx(0.10)
    assert remaining_budget_usd(db_path, MODEL) == pytest.approx(0.40)


def test_the_cap_blocks_and_raising_it_unblocks(db_path, monkeypatch):
    spend(db_path, 0.50)
    with pytest.raises(BudgetError, match="cap reached"):
        check_budget(db_path, MODEL)
    monkeypatch.setenv("DAILY_BUDGET_USD", "1")
    check_budget(db_path, MODEL)


def test_a_model_without_a_price_is_refused(db_path):
    with pytest.raises(BudgetError, match="No price known for the model 'new-model'"):
        check_budget(db_path, "new-model")


@pytest.mark.parametrize("path", ["/api/ask", "/api/ask/stream"])
def test_questions_are_refused_over_the_cap(client, fake_agent, path):  # noqa: F811
    spend(api.settings.db_path, 0.50)
    response = client.post(path, json={"question": "One more?"})
    assert response.status_code == 429 and "cap reached" in response.json()["detail"]


def test_brief_is_refused_over_the_cap(db_path, monkeypatch):
    import brief.weekly as weekly
    spend(db_path, 0.50)
    monkeypatch.setattr(weekly, "load_week", lambda *a: type("W", (), {"by_ref": {}})())
    monkeypatch.setattr(weekly, "user_prompt", lambda data: "")
    monkeypatch.setattr(weekly, "load_config", lambda names: {"LLM_MODEL_BRIEF": "deepseek-v4-pro"})
    monkeypatch.setattr(weekly, "make_client", lambda config: pytest.fail("must stop before the LLM"))
    with pytest.raises(BriefError) as e:
        generate_brief(db_path)
    assert e.value.kind == "budget"


def test_questions_per_minute_are_limited(client, fake_agent, monkeypatch):  # noqa: F811
    monkeypatch.setattr(api, "QUESTIONS_PER_MINUTE", 2)
    codes = [client.post("/api/ask", json={"question": "Again?"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    api._question_times[0] -= 60                                 # a minute later
    assert client.post("/api/ask", json={"question": "Again?"}).status_code == 200


def test_agent_reports_its_cost_while_it_works():
    class Graph:
        def stream(self, *args, **kwargs):
            message = AIMessage("Partial.", response_metadata={
                "token_usage": {"prompt_tokens": 1_000_000, "completion_tokens": 0}})
            yield {"agent": {"messages": [message]}}
            raise RuntimeError("connection lost")
    events = iter_agent(Graph(), MODEL, "q?")
    result = next(events)["result"]
    with pytest.raises(RuntimeError):
        list(events)
    assert result.cost_usd == pytest.approx(0.30)                # known although it never finished


def test_a_failed_question_still_counts(client, monkeypatch):  # noqa: F811
    import httpx
    import openai

    def failing(graph, model, question):
        yield {"type": "start", "result": AgentResult(question=question, llm_calls=1, cost_usd=0.02)}
        raise openai.APIConnectionError(request=httpx.Request("POST", "https://example.com"))
    monkeypatch.setattr(api, "build_graph", lambda db_path: (None, MODEL))
    monkeypatch.setattr(api, "iter_agent", failing)
    assert client.post("/api/ask", json={"question": "q?"}).status_code == 502
    assert "event: error" in client.post("/api/ask/stream", json={"question": "q?"}).text
    assert spent_today_usd(api.settings.db_path) == pytest.approx(0.04)


def test_the_agent_stops_when_the_browser_goes_away():
    produced = []

    def endless():
        while True:
            time.sleep(0.02)
            produced.append(1)
            yield "event"
    stream = api.with_heartbeat(endless(), every=5)
    next(stream)
    stream.close()                                               # what a closed tab does
    time.sleep(0.1)
    count = len(produced)
    time.sleep(0.15)
    assert len(produced) == count


def test_tagging_stops_at_the_cap_and_keeps_what_it_did(db_path, monkeypatch):
    import tagging.tag_articles as tagger
    from tagging.schema import ArticleTags
    with duckdb.connect(db_path) as con:
        con.execute("create schema raw")
        con.execute("create table raw.articles as select 'a' || i as article_id, 's' as source, "
                    "'t' as title, '' as summary, now() as published_at from range(5) r(i)")
    # 0.20 already spent: 0.30 left, and each article costs 0.15.
    spend(db_path, 0.20)
    tags = ArticleTags(news_type="other", is_fashion=True, summary_en="x")
    tokens = {"prompt_tokens": 500_000, "cached_tokens": 0, "completion_tokens": 0}
    monkeypatch.setenv("DUCKDB_PATH", db_path)
    monkeypatch.setattr(tagger, "load_config", lambda: {"LLM_MODEL_TAGGING": MODEL})
    monkeypatch.setattr(tagger, "make_client", lambda config: None)
    monkeypatch.setattr(tagger, "tag_article", lambda *a: (tags, "{}", 1, tokens, None))
    monkeypatch.setattr("sys.argv", ["tag_articles"])
    tagger.main()
    with duckdb.connect(db_path, read_only=True) as con:
        assert con.execute("select count(*) from tagging.article_tags").fetchall() == [(2,)]
        [(status, details)] = con.execute(
            "select status, details from ops.runs where run_type = 'tag'").fetchall()
    assert status == "partial" and '"left_by_budget": 3' in details
