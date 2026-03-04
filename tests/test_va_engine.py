"""
tests/test_va_engine.py – Unit tests for the Value-Averaging engine logic.

Run with:   pytest tests/
"""

import json
import tempfile
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# ── Minimal config used by all tests ──────────────────────────────────────────
SAMPLE_CONFIG = {
    "trading": {
        "product_id": "BTC-USD",
        "daily_increment": 42.8,
        "frequency": "daily",
        "execution_time": "09:00",
        "min_order_usd": 1.0,
        "max_order_usd": 500.0,
    },
    "coinbase": {
        "api_key": "test_key",
        "api_secret": "test_secret",
        "sandbox": True,
    },
    "state": {"state_file": ""},  # overridden per test
    "logging": {"level": "WARNING"},
}

import logging
LOGGER = logging.getLogger("test")
LOGGER.addHandler(logging.NullHandler())


# ── StateManager tests ─────────────────────────────────────────────────────────

class TestStateManager:
    def _make_state(self, tmp_path):
        from state_manager import StateManager
        cfg_state_file = str(tmp_path / "state.json")
        return StateManager(cfg_state_file, LOGGER)

    def test_initial_period_is_zero(self, tmp_path):
        sm = self._make_state(tmp_path)
        assert sm.state["period"] == 0

    def test_increment_period_each_day(self, tmp_path):
        sm = self._make_state(tmp_path)
        p1 = sm.increment_period("2025-01-01")
        p2 = sm.increment_period("2025-01-02")
        assert p1 == 1
        assert p2 == 2

    def test_idempotent_same_day(self, tmp_path):
        sm = self._make_state(tmp_path)
        p1 = sm.increment_period("2025-01-01")
        p2 = sm.increment_period("2025-01-01")  # same day again
        assert p1 == p2 == 1

    def test_record_buy_increases_cumulative(self, tmp_path):
        sm = self._make_state(tmp_path)
        sm.record_trade({"action": "BUY", "trade_usd": 42.8, "date": "2025-01-01"})
        assert sm.state["cumulative_invested"] == pytest.approx(42.8)

    def test_record_sell_decreases_cumulative(self, tmp_path):
        sm = self._make_state(tmp_path)
        sm.record_trade({"action": "BUY", "trade_usd": 100.0, "date": "2025-01-01"})
        sm.record_trade({"action": "SELL", "trade_usd": -30.0, "date": "2025-01-02"})
        assert sm.state["cumulative_invested"] == pytest.approx(70.0)

    def test_state_persists_to_disk(self, tmp_path):
        from state_manager import StateManager
        state_file = str(tmp_path / "state.json")
        sm1 = StateManager(state_file, LOGGER)
        sm1.increment_period("2025-01-01")
        sm1.record_trade({"action": "BUY", "trade_usd": 42.8, "date": "2025-01-01"})

        # Load fresh instance
        sm2 = StateManager(state_file, LOGGER)
        assert sm2.state["period"] == 1
        assert sm2.state["cumulative_invested"] == pytest.approx(42.8)
        assert len(sm2.state["trade_history"]) == 1

    def test_get_summary(self, tmp_path):
        sm = self._make_state(tmp_path)
        sm.increment_period("2025-01-01")
        sm.record_trade({"action": "BUY", "trade_usd": 42.8, "date": "2025-01-01"})
        summary = sm.get_summary()
        assert summary["period"] == 1
        assert summary["total_buys"] == 1
        assert summary["total_sells"] == 0


# ── Value-Averaging math tests ─────────────────────────────────────────────────

class TestVAMath:
    """Test the core VA formula: target(t) = increment * t, trade = target - actual."""

    def _make_engine(self, tmp_path):
        """Create engine with mocked Coinbase client."""
        cfg = dict(SAMPLE_CONFIG)
        cfg["state"] = {"state_file": str(tmp_path / "state.json")}

        with patch("va_engine.CoinbaseClient") as MockClient:
            mock_client = MagicMock()
            MockClient.return_value = mock_client
            from va_engine import ValueAveragingEngine
            engine = ValueAveragingEngine(cfg, LOGGER)
            engine.client = mock_client
        return engine

    def test_first_period_buys_full_increment(self, tmp_path):
        """Period 1: target=$42.8, actual=$0 => buy $42.8"""
        engine = self._make_engine(tmp_path)
        engine.client.get_btc_price.return_value = 50_000.0
        engine.client.get_btc_balance.return_value = 0.0
        engine.client.market_buy.return_value = {"order_id": "test-order-1"}

        result = engine.execute_daily_trade()

        assert result["action"] == "BUY"
        assert result["trade_usd"] == pytest.approx(42.8)
        assert result["period"] == 1
        assert result["target_value_usd"] == pytest.approx(42.8)

    def test_second_period_buys_only_deficit(self, tmp_path):
        """Period 2: target=$85.6, actual=$50 => buy $35.6"""
        engine = self._make_engine(tmp_path)
        # Pre-load state as if period 1 already ran
        engine.state.state["period"] = 1
        engine.state.state["last_trade_date"] = "2025-01-01"
        engine.state._save()

        engine.client.get_btc_price.return_value = 50_000.0
        # 0.001 BTC at $50k = $50
        engine.client.get_btc_balance.return_value = 0.001
        engine.client.market_buy.return_value = {"order_id": "test-order-2"}

        result = engine.execute_daily_trade()

        assert result["action"] == "BUY"
        assert result["period"] == 2
        assert result["target_value_usd"] == pytest.approx(85.6)
        assert result["trade_usd"] == pytest.approx(35.6, rel=1e-3)

    def test_sells_when_value_exceeds_target(self, tmp_path):
        """If portfolio value exceeds target, agent should SELL."""
        engine = self._make_engine(tmp_path)
        engine.client.get_btc_price.return_value = 100_000.0
        # 0.01 BTC at $100k = $1000, period=1 => target=$42.8 => sell $957.2 (capped at $500)
        engine.client.get_btc_balance.return_value = 0.01
        engine.client.market_sell.return_value = {"order_id": "test-sell-1"}

        result = engine.execute_daily_trade()

        assert result["action"] == "SELL"

    def test_hold_when_below_minimum(self, tmp_path):
        """If |trade_usd| < min_order_usd, action should be HOLD."""
        engine = self._make_engine(tmp_path)
        # Period 1, target $42.8 – set actual almost equal to target
        engine.client.get_btc_price.return_value = 50_000.0
        # 0.000856 BTC * $50000 = $42.8  (exactly on target)
        engine.client.get_btc_balance.return_value = 42.8 / 50_000.0
        result = engine.execute_daily_trade()

        assert "HOLD" in result["action"]

    def test_max_order_cap_on_buy(self, tmp_path):
        """Trade amount should never exceed max_order_usd."""
        engine = self._make_engine(tmp_path)
        engine.client.get_btc_price.return_value = 50_000.0
        engine.client.get_btc_balance.return_value = 0.0  # $0 actual, large target

        # Advance many periods so target is well above max_order_usd
        engine.state.state["period"] = 100
        engine.state.state["last_trade_date"] = "2025-01-01"
        engine.state._save()

        engine.client.market_buy.return_value = {"order_id": "test-cap"}
        result = engine.execute_daily_trade()

        assert result["trade_usd"] <= engine.max_order_usd
