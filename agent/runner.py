"""Run the agent on one question and collect what it did: tool calls, answer, tokens, cost.

Two ways to use it:
- iter_agent(): a generator of events as they happen (tool call, tool result, answer, done).
  The API streams these to the web page.
- run_agent(): runs to the end and returns an AgentResult. Used by the CLI and the evaluation.
"""
from collections.abc import Iterator
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from agent.graph import RECURSION_LIMIT
from tagging.llm import estimate_cost_usd

PREVIEW_LINES = 6


@dataclass
class AgentResult:
    question: str
    answer: str | None = None
    queries: list[str] = field(default_factory=list)
    llm_calls: int = 0
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float | None = None
    stopped_at_limit: bool = False


def usage_of(message: AIMessage) -> tuple[int, int, int]:
    """(prompt, cached, completion) tokens of one LLM call."""
    raw = (message.response_metadata or {}).get("token_usage") or {}
    prompt = raw.get("prompt_tokens", 0)
    completion = raw.get("completion_tokens", 0)
    # DeepSeek reports cache hits in its own field; OpenAI-style providers in prompt_tokens_details.
    cached = raw.get("prompt_cache_hit_tokens")
    if cached is None:
        cached = (raw.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
    return prompt, cached or 0, completion


def describe_call(call: dict) -> tuple[str, str]:
    """('SQL' | 'SEARCH' | tool name, the text worth showing) for one tool call."""
    if call["name"] == "query_warehouse":
        return "SQL", call["args"].get("sql", "")
    if call["name"] == "search_articles":
        text = call["args"].get("keywords", "")
        if call["args"].get("only_fashion") is False:
            text += "  (including non-fashion)"
        return "SEARCH", text
    return call["name"], str(call["args"])


def iter_agent(graph, model: str, question: str) -> Iterator[dict]:
    """Yield events while the agent works; the last event is {"type": "done", "result": AgentResult}.

    Event types: start {result}, tool_call {label, text}, tool_result {preview, lines},
    answer {text}, stopped {reason}, done {result}.

    "start" hands over the same AgentResult that "done" returns, filled in as the agent works:
    if the question is cut short, the caller can still record what it cost.
    """
    result = AgentResult(question=question)
    yield {"type": "start", "result": result}
    try:
        # stream_mode="updates" yields what each node added, as soon as it finishes.
        for update in graph.stream(
            {"messages": [HumanMessage(question)]},
            config={"recursion_limit": RECURSION_LIMIT},
            stream_mode="updates",
        ):
            for output in update.values():
                for message in output["messages"]:
                    yield from _events_for(result, message, model)
    except GraphRecursionError:
        result.stopped_at_limit = True
        yield {"type": "stopped",
               "reason": f"The agent hit the step limit ({RECURSION_LIMIT}) without answering."}

    yield {"type": "done", "result": result}


def _events_for(result: AgentResult, message, model: str) -> Iterator[dict]:
    if isinstance(message, AIMessage):
        prompt, cached, completion = usage_of(message)
        result.llm_calls += 1
        result.prompt_tokens += prompt
        result.cached_tokens += cached
        result.completion_tokens += completion
        result.cost_usd = estimate_cost_usd(
            model, result.prompt_tokens, result.cached_tokens, result.completion_tokens
        )
        for call in message.tool_calls:
            label, text = describe_call(call)
            result.queries.append(f"[{label}] {text}")
            yield {"type": "tool_call", "label": label, "text": text}
        if not message.tool_calls:
            result.answer = message.content
            yield {"type": "answer", "text": message.content}
    elif isinstance(message, ToolMessage):
        lines = str(message.content).splitlines()
        yield {"type": "tool_result", "preview": lines[:PREVIEW_LINES], "lines": len(lines)}


def run_agent(graph, model: str, question: str, verbose: bool = False) -> AgentResult:
    result = None
    for event in iter_agent(graph, model, question):
        if event["type"] == "done":
            result = event["result"]
        elif verbose:
            _print_event(event)
    return result


def _print_event(event: dict) -> None:
    if event["type"] == "tool_call":
        print(f"\n[{event['label']}] {event['text']}")
    elif event["type"] == "tool_result":
        preview = list(event["preview"])
        if event["lines"] > len(preview):
            preview.append(f"... ({event['lines'] - len(preview)} more lines)")
        print("\n".join("  " + line for line in preview))
    elif event["type"] == "stopped":
        print("\n" + event["reason"])
