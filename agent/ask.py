"""Ask the agent a question from the terminal and watch what it does.

    python -m agent.ask "Which brands got the most coverage in the latest week?"

Prints every SQL query the agent runs and a preview of its result, then the answer,
the tokens and the estimated cost.
"""
import argparse
import logging
import sys

import openai

from agent.graph import build_graph
from agent.runner import run_agent
from agent.warehouse import db_path_from_env


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("question")
    args = parser.parse_args()
    for name in ("httpx", "httpx2"):
        logging.getLogger(name).setLevel(logging.WARNING)

    graph, model = build_graph(db_path_from_env())
    try:
        r = run_agent(graph, model, args.question, verbose=True)
    except openai.AuthenticationError:
        sys.exit("The LLM provider rejected the API key. Check LLM_API_KEY in .env.")
    except openai.APIConnectionError:
        sys.exit("Could not reach the LLM provider (network or DNS problem). "
                 "Check your connection and try again.")
    except openai.APIError as e:
        sys.exit(f"The LLM provider returned an error: {type(e).__name__}: {e}")

    print("\n" + "=" * 70)
    print(r.answer if r.answer else "(no answer)")
    print("=" * 70)
    cache_pct = 100 * r.cached_tokens / r.prompt_tokens if r.prompt_tokens else 0
    cost_text = f"${r.cost_usd:.4f}" if r.cost_usd is not None else "unknown price"
    print(
        f"{model} | {r.llm_calls} LLM calls | input {r.prompt_tokens} tokens "
        f"({cache_pct:.0f}% cached) | output {r.completion_tokens} | {cost_text}"
    )


if __name__ == "__main__":
    main()
