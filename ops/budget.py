"""Daily spending cap for LLM calls: DAILY_BUDGET_USD in .env.

Everything that calls the LLM asks here first. What was spent today is the sum of cost_usd in
ops.runs since local midnight, so the page, the terminal and the scheduled refresh share it.

- The check runs before a question or a brief starts, and before each article when tagging.
  Work already started is finished, so a day can end slightly over the cap.
- A model without a known price is refused: its cost would count as 0 and the cap would never
  trigger. To switch models, add the price to PRICES_USD_PER_M in tagging/llm.py.
- Costs are our estimate. The hard limit is the balance on the provider's own account.
"""
import math
import os
from datetime import datetime
from pathlib import Path

from agent.warehouse import connect_read_only
from ops.db import DB_LOCK
from tagging.llm import PRICES_USD_PER_M

DEFAULT_DAILY_BUDGET_USD = 0.50


class BudgetError(RuntimeError):
    """The LLM must not be called: cap reached, unknown price or invalid setting."""


def daily_budget_usd() -> float:
    """The cap from the environment. 0 means no LLM spending at all."""
    raw = (os.getenv("DAILY_BUDGET_USD") or "").strip()
    if not raw:
        return DEFAULT_DAILY_BUDGET_USD
    try:
        value = float(raw.replace(",", "."))        # "0,50" is how it is written in Spain
    except ValueError:
        value = math.nan
    if not math.isfinite(value) or value < 0:
        raise BudgetError(f"DAILY_BUDGET_USD in .env must be a number like 0.50, not {raw!r}.")
    return value


def spent_today_usd(db_path: str) -> float:
    """Cost of the runs started since local midnight."""
    if not Path(db_path).exists():
        return 0.0
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    with DB_LOCK, connect_read_only(db_path) as con:
        has_runs = con.execute("select count(*) from information_schema.tables "
                               "where table_schema = 'ops' and table_name = 'runs'").fetchall()[0][0]
        if not has_runs:
            return 0.0
        return con.execute("select coalesce(sum(cost_usd), 0) from ops.runs where started_at >= ?",
                           [midnight]).fetchall()[0][0]


def remaining_budget_usd(db_path: str, model: str) -> float:
    """What is left for today, never negative. Raises BudgetError if the model has no price."""
    if model not in PRICES_USD_PER_M:
        raise BudgetError(f"No price known for the model '{model}', so the daily cap cannot count it. "
                          "Add it to PRICES_USD_PER_M in tagging/llm.py.")
    return max(0.0, daily_budget_usd() - spent_today_usd(db_path))


def check_budget(db_path: str, model: str) -> None:
    """Raise BudgetError if nothing is left for today."""
    if remaining_budget_usd(db_path, model) <= 0:
        raise BudgetError(f"Daily spending cap reached (${daily_budget_usd():.2f}). It resets at midnight; "
                          "to raise it, change DAILY_BUDGET_USD in .env and restart the app.")
