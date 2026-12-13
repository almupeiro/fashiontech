"""Run the agent on one question and collect what it did: SQL, answer, tokens, cost.

Used by the terminal command (agent/ask.py) and by the evaluation (evals/agent_questions.py).
"""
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


def run_agent(graph, model: str, question: str, verbose: bool = False) -> AgentResult:
    result = AgentResult(question=question)
    try:
        # stream_mode="updates" yields what each node added, as soon as it finishes.
        for update in graph.stream(
            {"messages": [HumanMessage(question)]},
            config={"recursion_limit": RECURSION_LIMIT},
            stream_mode="updates",
        ):
            for output in update.values():
                for message in output["messages"]:
                    _record(result, message, verbose)
    except GraphRecursionError:
        result.stopped_at_limit = True
        if verbose:
            print(f"\nStopped: the agent hit the step limit ({RECURSION_LIMIT}) without answering.")

    result.cost_usd = estimate_cost_usd(
        model, result.prompt_tokens, result.cached_tokens, result.completion_tokens
    )
    return result


def _record(result: AgentResult, message, verbose: bool) -> None:
    if isinstance(message, AIMessage):
        prompt, cached, completion = usage_of(message)
        result.llm_calls += 1
        result.prompt_tokens += prompt
        result.cached_tokens += cached
        result.completion_tokens += completion
        for call in message.tool_calls:
            if call["name"] == "query_warehouse":
                label, text = "SQL", call["args"].get("sql", "")
            elif call["name"] == "search_articles":
                label, text = "SEARCH", call["args"].get("keywords", "")
                if call["args"].get("only_fashion") is False:
                    text += "  (including non-fashion)"
            else:
                label, text = call["name"], str(call["args"])
            result.queries.append(f"[{label}] {text}")
            if verbose:
                print(f"\n[{label}] {text}")
        if not message.tool_calls:
            result.answer = message.content
    elif isinstance(message, ToolMessage) and verbose:
        lines = str(message.content).splitlines()
        preview = lines[:PREVIEW_LINES]
        if len(lines) > PREVIEW_LINES:
            preview.append(f"... ({len(lines) - PREVIEW_LINES} more lines)")
        print("\n".join("  " + line for line in preview))
