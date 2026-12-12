"""LLM client for any OpenAI-compatible API (DeepSeek by default), configured from .env."""
import os

from dotenv import load_dotenv
from openai import OpenAI

REQUIRED_VARS = ["LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL_TAGGING"]

# USD per 1M tokens, DeepSeek peak prices (checked 2026-12-07). Off-peak is half: we stay conservative.
PRICES_USD_PER_M = {
    "deepseek-flash": {"input_cache_miss": 0.30, "input_cache_hit": 0.006, "output": 1.20},
    "deepseek-v4-pro": {"input_cache_miss": 1.32, "input_cache_hit": 0.044, "output": 3.96},
}


def load_config(required=REQUIRED_VARS):
    """Read .env and fail early, with a clear message, if a variable is missing."""
    load_dotenv()
    missing = [v for v in required if not os.environ.get(v)]
    if missing:
        raise RuntimeError(
            f"Missing in .env: {', '.join(missing)}. Copy .env.example to .env and fill them in."
        )
    return {v: os.environ[v] for v in required}


def make_client(config):
    """OpenAI client pointed at the provider's URL.

    The client already retries network errors, 429 and 5xx with exponential backoff (max_retries).
    """
    return OpenAI(
        api_key=config["LLM_API_KEY"],
        base_url=config["LLM_BASE_URL"],
        timeout=60,
        max_retries=3,
    )


def estimate_cost_usd(model, prompt_tokens, cached_tokens, completion_tokens):
    """Estimated cost of one call. Returns None for a model without a known price."""
    price = PRICES_USD_PER_M.get(model)
    if price is None:
        return None
    uncached = prompt_tokens - cached_tokens
    return (
        uncached * price["input_cache_miss"]
        + cached_tokens * price["input_cache_hit"]
        + completion_tokens * price["output"]
    ) / 1_000_000
