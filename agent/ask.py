"""Ask the agent a question from the terminal and watch what it does.

    python -m agent.ask "Which brands got the most coverage in the latest week?"

Prints every SQL query the agent runs and a preview of its result, then the answer,
the tokens and the estimated cost.
"""
import argparse
import logging

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.errors import GraphRecursionError

from agent.graph import RECURSION_LIMIT, build_graph
from agent.warehouse import db_path_from_env
from tagging.llm import estimate_cost_usd

PREVIEW_LINES = 6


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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    args = parser.parse_args()
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    graph, model = build_graph(db_path_from_env())
    totals = {"calls": 0, "prompt": 0, "cached": 0, "completion": 0}
    answer = None

    try:
        # stream_mode="updates" yields what each node added, as soon as it finishes.
        for update in graph.stream(
            {"messages": [HumanMessage(args.question)]},
            config={"recursion_limit": RECURSION_LIMIT},
            stream_mode="updates",
        ):
            for node, output in update.items():
                for message in output["messages"]:
                    if isinstance(message, AIMessage):
                        prompt, cached, completion = usage_of(message)
                        totals["calls"] += 1
                        totals["prompt"] += prompt
                        totals["cached"] += cached
                        totals["completion"] += completion
                        for call in message.tool_calls:
                            print(f"\n[SQL] {call['args'].get('sql', call['args'])}")
                        if not message.tool_calls:
                            answer = message.content
                    elif isinstance(message, ToolMessage):
                        lines = str(message.content).splitlines()
                        preview = lines[:PREVIEW_LINES]
                        if len(lines) > PREVIEW_LINES:
                            preview.append(f"... ({len(lines) - PREVIEW_LINES} more lines)")
                        print("\n".join("  " + line for line in preview))
    except GraphRecursionError:
        print(f"\nStopped: the agent hit the step limit ({RECURSION_LIMIT}) without answering.")

    print("\n" + "=" * 70)
    print(answer if answer else "(no answer)")
    print("=" * 70)

    cost = estimate_cost_usd(model, totals["prompt"], totals["cached"], totals["completion"])
    cache_pct = 100 * totals["cached"] / totals["prompt"] if totals["prompt"] else 0
    cost_text = f"${cost:.4f}" if cost is not None else "unknown price"
    print(
        f"{model} | {totals['calls']} LLM calls | input {totals['prompt']} tokens "
        f"({cache_pct:.0f}% cached) | output {totals['completion']} | {cost_text}"
    )


if __name__ == "__main__":
    main()
