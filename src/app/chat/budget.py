"""What the Ask chat costs (designs/chat_design.md section 8): a model call's usage priced from config.CHAT_PRICES,
and a ledger of the day's spend that stops the chat at config.CHAT_DAILY_USD_CAP.

The API reports per call `input_tokens` (full price), `cache_creation_input_tokens` (written to the prompt cache, the
1-hour part of them in `cache_creation_1h_input_tokens`, which the loop adds), `cache_read_input_tokens` and
`output_tokens`; `cost` prices them. A model missing from the price table is priced at the table's highest price of
each kind, so a cap still holds after CHAT_MODEL changes.

The ledger is one small JSON file in the workspace (`chat_usage.json`: local day -> tokens of each kind, questions,
USD), shared by every team (the key and the bill are the app's, not a team's). Each model call is added as it comes
back, so a question that fails halfway still counts; the cap is checked before a question, never in the middle of
one."""
from __future__ import annotations

import json
import os
import threading
from datetime import date
from pathlib import Path

from src import config

# usage key -> its price in config.CHAT_PRICES (the 1h writes are part of cache_creation_input_tokens)
KINDS = (("input_tokens", "input"), ("cache_creation_input_tokens", "cache_write_5m"),
         ("cache_read_input_tokens", "cache_read"), ("output_tokens", "output"))
ONE_HOUR = "cache_creation_1h_input_tokens"
_LOCK = threading.Lock()


def prices(model: str) -> dict[str, float]:
    """USD per million tokens of each kind for `model` (config.CHAT_PRICES; an unknown model: the highest of each)."""
    table = config.CHAT_PRICES
    if model in table:
        return table[model]
    return {k: max(p[k] for p in table.values()) for k in next(iter(table.values()))}


def cost(usage: dict, model: str) -> float:
    """The USD price of `usage` (one call's or a question's) on `model`."""
    p = prices(model)
    one_h = int(usage.get(ONE_HOUR, 0) or 0)
    total = sum(int(usage.get(k, 0) or 0) * p[kind] for k, kind in KINDS)
    return (total + one_h * (p["cache_write_1h"] - p["cache_write_5m"])) / 1e6


def today() -> str:
    return date.today().isoformat()


class Ledger:
    """The day's spend in `path` (module doc). Safe across the app's request threads; written through a temporary
    file, so a reader never sees half of it."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def spent(self, day: str | None = None) -> dict:
        """{usd, questions, <usage keys>} of `day` (today by default); zeros for a day without questions."""
        with _LOCK:
            entry = self._read().get(day or today())
        return entry if isinstance(entry, dict) else {"usd": 0.0, "questions": 0}

    def add(self, usage: dict, usd: float, question: bool = False) -> dict:
        """Add one model call's usage (and `question`: count a new question) to today's entry; returns it."""
        with _LOCK:
            data = self._read()
            entry = data.get(today()) if isinstance(data.get(today()), dict) else {"usd": 0.0, "questions": 0}
            for k, v in usage.items():
                entry[k] = int(entry.get(k, 0) or 0) + int(v or 0)
            entry["usd"] = round(float(entry.get("usd", 0.0)) + usd, 6)
            entry["questions"] = int(entry.get("questions", 0)) + int(question)
            data[today()] = entry
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
            return entry

    def refusal(self) -> str | None:
        """The sentence the API answers instead of calling the model when today's questions reached
        config.CHAT_DAILY_QUESTIONS or today's spend config.CHAT_DAILY_USD_CAP; None when neither has (or both are
        None). The page may be a client's: the sentence names no price and no setting."""
        day, limit, cap = self.spent(), config.CHAT_DAILY_QUESTIONS, config.CHAT_DAILY_USD_CAP
        if limit is not None and int(day.get("questions", 0)) >= limit:
            return f"Today's {limit} questions are used up. The chat opens again at midnight."
        if cap is not None and float(day.get("usd", 0.0)) >= cap:
            return "The chat's daily limit is reached. It opens again at midnight."
        return None

    def allowance(self) -> dict:
        """Today's questions asked and the day's limit (config.CHAT_DAILY_QUESTIONS, None: no limit): what the page
        shows, never a price."""
        return {"questions_today": int(self.spent().get("questions", 0)), "questions_limit": config.CHAT_DAILY_QUESTIONS}
