"""
State manager: persists VA engine state to a JSON file.
Tracks: period counter, trade history, cumulative stats.
"""

import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Optional


class StateManager:
    """
    Persists portfolio state between runs in a JSON file.

    State schema:
    {
        "period": <int>,            # number of completed periods
        "last_trade_date": <str>,   # ISO date of last trade
        "cumulative_invested": <float>,   # total USD deployed (buys - sells)
        "trade_history": [<trade_dict>, ...],
    }
    """

    def __init__(self, state_file: str, logger: logging.Logger):
        self.state_file = Path(state_file)
        self.logger = logger
        self._ensure_dir()
        self.state = self._load()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def increment_period(self, today: str) -> int:
        """
        Increment the period if we haven't already run today.
        Returns the current (possibly just-incremented) period number.
        """
        last = self.state.get("last_trade_date")
        if last == today:
            # Idempotent: already ran today, return current period
            self.logger.info(f"Already ran today ({today}). Returning period {self.state['period']}.")
            return self.state["period"]

        self.state["period"] = self.state.get("period", 0) + 1
        self.state["last_trade_date"] = today
        self._save()
        self.logger.debug(f"Period advanced to {self.state['period']}")
        return self.state["period"]

    def record_trade(self, trade: dict) -> None:
        """Append trade result to history and update cumulative stats."""
        history = self.state.setdefault("trade_history", [])
        history.append(trade)

        # Update cumulative invested
        invested = self.state.get("cumulative_invested", 0.0)
        trade_usd = trade.get("trade_usd", 0.0)
        if trade.get("action") == "BUY":
            invested += abs(trade_usd)
        elif trade.get("action") == "SELL":
            invested -= abs(trade_usd)
        self.state["cumulative_invested"] = round(invested, 4)

        self._save()
        self.logger.debug(f"Trade recorded. Cumulative invested: ${self.state['cumulative_invested']:,.2f}")

    def get_summary(self) -> dict:
        """Return a human-readable summary of current state."""
        history = self.state.get("trade_history", [])
        buys = [t for t in history if t.get("action") == "BUY"]
        sells = [t for t in history if t.get("action") == "SELL"]
        return {
            "period": self.state.get("period", 0),
            "last_trade_date": self.state.get("last_trade_date"),
            "cumulative_invested_usd": self.state.get("cumulative_invested", 0.0),
            "total_trades": len(history),
            "total_buys": len(buys),
            "total_sells": len(sells),
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _ensure_dir(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict:
        if self.state_file.exists():
            try:
                with open(self.state_file, "r") as f:
                    data = json.load(f)
                self.logger.info(f"Loaded state from {self.state_file}")
                return data
            except (json.JSONDecodeError, IOError) as exc:
                self.logger.warning(f"Could not read state file ({exc}); starting fresh.")
        return {"period": 0, "last_trade_date": None, "cumulative_invested": 0.0, "trade_history": []}

    def _save(self) -> None:
        try:
            with open(self.state_file, "w") as f:
                json.dump(self.state, f, indent=2, default=str)
        except IOError as exc:
            self.logger.error(f"Failed to save state: {exc}")
