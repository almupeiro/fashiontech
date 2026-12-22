"""The agent as an explicit LangGraph graph.

    START -> model --(asks for tools?)--yes--> tools -> model -> ...
                   |
                   +--no--> END

The model node calls the LLM with the conversation so far. If the LLM asks for tools,
the tools node runs them and appends their results, and control goes back to the model.
When the LLM answers without asking for tools, the graph ends.
"""
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.graph import END, START, MessagesState, StateGraph

from agent.prompt import build_system_prompt
from agent.search import search_articles as search_articles_impl
from agent.warehouse import run_query
from tagging.llm import load_config

# Each model -> tools round is 2 graph steps, so this allows about 10 tool rounds.
RECURSION_LIMIT = 21


def make_tools(db_path: str) -> list:
    @tool
    def query_warehouse(sql: str) -> str:
        """Run one read-only DuckDB SELECT query on the fashion news warehouse and return
        the result as a pipe-separated table (at most 50 rows), or the error message."""
        return run_query(sql, db_path)

    @tool
    def search_articles(keywords: str, only_fashion: bool = True) -> str:
        """Full-text keyword search (BM25) over article titles and summaries. Use it for
        topics that are not tag columns, e.g. 'sustainability', 'store opening', 'Paris
        runway'. Returns up to 10 articles with score, week, source, title, link and summary.
        Matching is by word, not meaning: try synonyms if nothing is found."""
        return search_articles_impl(keywords, db_path, only_fashion=only_fashion)

    return [query_warehouse, search_articles]


def make_llm(config: dict) -> ChatOpenAI:
    return ChatOpenAI(
        model=config["LLM_MODEL_BRIEF"],
        api_key=config["LLM_API_KEY"],
        base_url=config["LLM_BASE_URL"],
        temperature=0,
        timeout=60,
        max_retries=3,
        # A cap on each reply: listing 33 collaborations with links took about 2,100 tokens.
        max_tokens=4000,
        # DeepSeek thinks by default; off for now (cheaper, simpler message history with tools).
        extra_body={"thinking": {"type": "disabled"}},
    )


def build_graph(db_path: str):
    config = load_config(["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_BRIEF"])
    tools = make_tools(db_path)
    tools_by_name = {t.name: t for t in tools}
    llm = make_llm(config).bind_tools(tools)   # sends the tools' JSON schema with every call
    system_prompt = SystemMessage(build_system_prompt(db_path))

    def call_model(state: MessagesState) -> dict:
        response = llm.invoke([system_prompt] + state["messages"])
        return {"messages": [response]}

    def run_tools(state: MessagesState) -> dict:
        last: AIMessage = state["messages"][-1]
        results = []
        for call in last.tool_calls:
            selected = tools_by_name.get(call["name"])
            if selected is None:
                output = f"Unknown tool: {call['name']}"
            else:
                output = selected.invoke(call["args"])
            # tool_call_id links each result to the request that asked for it.
            results.append(ToolMessage(content=output, tool_call_id=call["id"], name=call["name"]))
        return {"messages": results}

    def route_after_model(state: MessagesState) -> str:
        last: AIMessage = state["messages"][-1]
        return "tools" if last.tool_calls else END

    graph = StateGraph(MessagesState)
    graph.add_node("model", call_model)
    graph.add_node("tools", run_tools)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", route_after_model, ["tools", END])
    graph.add_edge("tools", "model")
    return graph.compile(), config["LLM_MODEL_BRIEF"]
