"""
Value-Averaging Trading Agent for Bitcoin (BTC-USD) via Coinbase Advanced Trade API.

Value Averaging (VA) Strategy:
  - Set a target portfolio value that grows by a fixed increment each period
  - Target(t) = daily_increment * t  (where t = number of periods elapsed)
  - Each day: buy/sell to bring actual portfolio value to the target
  - If actual_value < target  => buy the difference
  - If actual_value > target  => sell the excess
  - This naturally buys more when prices are low and less (or sells) when prices are high
"""

import json
import logging
import os
import time
from datetime import datetime, date
from pathlib import Path
from typing import Optional

import yaml
from dotenv import load_dotenv

from coinbase_client import CoinbaseClient
from state_manager import StateManager

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

load_dotenv()


def load_config(config_path: str = "config.yaml") -> dict:
    with open(config_path, "r") as f:
        return yaml.safe_load(f)


def setup_logging(cfg: dict) -> logging.Logger:
    log_cfg = cfg.get("logging", {})
    log_file = log_cfg.get("log_file", "logs/trading_agent.log")
    Path(log_file).parent.mkdir(parents=True, exist_ok=True)

    level = getattr(logging, log_cfg.get("level", "INFO").upper(), logging.INFO)

    from logging.handlers import RotatingFileHandler

    logger = logging.getLogger("va_trader")
    logger.setLevel(level)

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Console handler
    ch = logging.StreamHandler()
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    # File handler with rotation
    fh = RotatingFileHandler(
        log_file,
        maxBytes=log_cfg.get("max_bytes", 5_242_880),
        backupCount=log_cfg.get("backup_count", 5),
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    return logger


# ---------------------------------------------------------------------------
# Core Value-Averaging Engine
# ---------------------------------------------------------------------------


class ValueAveragingEngine:
    """
    Implements the Value Averaging investment strategy.

    Target Value at period t: Target(t) = daily_increment * t

    Trade amount each period:
        trade_usd = Target(t) - current_portfolio_value_usd

    Positive trade_usd => BUY
    Negative trade_usd => SELL
    """

    def __init__(self, cfg: dict, logger: logging.Logger):
        self.cfg = cfg
        self.logger = logger
        self.trade_cfg = cfg["trading"]
        self.daily_increment = self.trade_cfg["daily_increment"]
        self.product_id = self.trade_cfg["product_id"]
        self.min_order_usd = self.trade_cfg.get("min_order_usd", 1.0)
        self.max_order_usd = self.trade_cfg.get("max_order_usd", 500.0)

        api_key = os.getenv("COINBASE_API_KEY") or cfg["coinbase"].get("api_key", "")
        api_secret = os.getenv("COINBASE_API_SECRET") or cfg["coinbase"].get("api_secret", "")
        sandbox = cfg["coinbase"].get("sandbox", True)

        self.client = CoinbaseClient(api_key=api_key, api_secret=api_secret, sandbox=sandbox)
        self.state = StateManager(cfg["state"]["state_file"], logger)

    # ------------------------------------------------------------------
    # Main entry point called by the scheduler
    # ------------------------------------------------------------------

    def execute_daily_trade(self) -> dict:
        """Run one value-averaging cycle. Returns a summary dict."""
        today = date.today().isoformat()
        self.logger.info("=" * 60)
        self.logger.info(f"Starting VA cycle for {today}")

        # 1. Fetch current BTC price
        btc_price = self.client.get_btc_price(self.product_id)
        self.logger.info(f"BTC price: ${btc_price:,.2f}")

        # 2. Fetch actual BTC holdings
        btc_balance = self.client.get_btc_balance()
        actual_value_usd = btc_balance * btc_price
        self.logger.info(f"BTC balance: {btc_balance:.8f} BTC  (${actual_value_usd:,.2f})")

        # 3. Advance period counter and compute target
        period = self.state.increment_period(today)
        target_value_usd = self.daily_increment * period
        self.logger.info(f"Period: {period}  |  Target: ${target_value_usd:,.2f}  |  Actual: ${actual_value_usd:,.2f}")

        # 4. Determine trade amount
        trade_usd = target_value_usd - actual_value_usd
        self.logger.info(f"Required trade: ${trade_usd:+,.2f}")

        result = {
            "date": today,
            "period": period,
            "btc_price": btc_price,
            "btc_balance": btc_balance,
            "actual_value_usd": actual_value_usd,
            "target_value_usd": target_value_usd,
            "trade_usd": trade_usd,
            "action": "HOLD",
            "order_id": None,
            "error": None,
        }

        # 5. Execute trade if above minimum threshold
        if abs(trade_usd) < self.min_order_usd:
            self.logger.info(f"Trade amount ${trade_usd:.4f} below minimum ${self.min_order_usd}. Skipping.")
            result["action"] = "HOLD (below minimum)"
        elif trade_usd > 0:
            result = self._execute_buy(trade_usd, btc_price, result)
        else:
            result = self._execute_sell(abs(trade_usd), btc_price, result)

        # 6. Persist state
        self.state.record_trade(result)
        self.logger.info(f"Cycle complete. Action: {result['action']}")
        self.logger.info("=" * 60)
        return result

    # ------------------------------------------------------------------
    # Buy / Sell helpers
    # ------------------------------------------------------------------

    def _execute_buy(self, trade_usd: float, btc_price: float, result: dict) -> dict:
        """Place a market buy order."""
        trade_usd = min(trade_usd, self.max_order_usd)
        self.logger.info(f"BUY  ${trade_usd:.2f} worth of BTC at ~${btc_price:,.2f}")
        result["action"] = "BUY"
        result["trade_usd"] = trade_usd

        try:
            order = self.client.market_buy(self.product_id, quote_size=round(trade_usd, 2))
            result["order_id"] = order.get("order_id") or order.get("id")
            self.logger.info(f"Buy order placed: {result['order_id']}")
        except Exception as exc:
            self.logger.error(f"Buy order failed: {exc}")
            result["action"] = "BUY_FAILED"
            result["error"] = str(exc)

        return result

    def _execute_sell(self, trade_usd: float, btc_price: float, result: dict) -> dict:
        """Place a market sell order denominated in BTC."""
        trade_usd = min(trade_usd, self.max_order_usd)
        btc_to_sell = round(trade_usd / btc_price, 8)
        self.logger.info(f"SELL {btc_to_sell:.8f} BTC (~${trade_usd:.2f}) at ~${btc_price:,.2f}")
        result["action"] = "SELL"
        result["trade_usd"] = -trade_usd

        try:
            order = self.client.market_sell(self.product_id, base_size=btc_to_sell)
            result["order_id"] = order.get("order_id") or order.get("id")
            self.logger.info(f"Sell order placed: {result['order_id']}")
        except Exception as exc:
            self.logger.error(f"Sell order failed: {exc}")
            result["action"] = "SELL_FAILED"
            result["error"] = str(exc)

        return result
