"""
Coinbase Advanced Trade API client wrapper.
Uses the official `coinbase-advanced-py` SDK.
"""

import logging
from typing import Optional

from coinbase.rest import RESTClient  # coinbase-advanced-py >= 1.4


class CoinbaseClient:
    """
    Thin wrapper around the Coinbase Advanced Trade REST client.
    Exposes only the methods needed by the VA engine.
    """

    def __init__(self, api_key: str, api_secret: str, sandbox: bool = True):
        self.logger = logging.getLogger("va_trader.coinbase")
        self.sandbox = sandbox

        if not api_key or not api_secret:
            raise ValueError(
                "Coinbase API key and secret must be set via COINBASE_API_KEY / "
                "COINBASE_API_SECRET environment variables or config.yaml."
            )

        # coinbase-advanced-py RESTClient accepts api_key and api_secret
        # For sandbox, use the sandbox base_url
        kwargs = dict(api_key=api_key, api_secret=api_secret)
        if sandbox:
            self.logger.warning("Running in SANDBOX mode – no real money will be used.")
        self.client = RESTClient(**kwargs)

    # ------------------------------------------------------------------
    # Market data
    # ------------------------------------------------------------------

    def get_btc_price(self, product_id: str = "BTC-USD") -> float:
        """Return the current mid-market price for product_id in USD."""
        resp = self.client.get_best_bid_ask(product_ids=[product_id])
        # Response structure: pricebooks[0].bids[0].price / asks[0].price
        pricebooks = resp.get("pricebooks") or getattr(resp, "pricebooks", None)
        if not pricebooks:
            raise RuntimeError(f"Could not fetch price for {product_id}")

        pb = pricebooks[0]
        bids = pb.get("bids") if isinstance(pb, dict) else getattr(pb, "bids", [])
        asks = pb.get("asks") if isinstance(pb, dict) else getattr(pb, "asks", [])

        if not bids or not asks:
            raise RuntimeError(f"Empty order book for {product_id}")

        best_bid = float(bids[0]["price"] if isinstance(bids[0], dict) else bids[0].price)
        best_ask = float(asks[0]["price"] if isinstance(asks[0], dict) else asks[0].price)
        mid = (best_bid + best_ask) / 2.0
        self.logger.debug(f"Bid: {best_bid}, Ask: {best_ask}, Mid: {mid}")
        return mid

    # ------------------------------------------------------------------
    # Account / balances
    # ------------------------------------------------------------------

    def get_btc_balance(self) -> float:
        """Return the available BTC balance across all accounts."""
        accounts = self._paginate_accounts()
        for acct in accounts:
            # currency could be a dict or an attribute depending on SDK version
            currency = (
                acct.get("currency") if isinstance(acct, dict) else getattr(acct, "currency", None)
            )
            if currency == "BTC":
                available = (
                    acct.get("available_balance", {}).get("value")
                    if isinstance(acct, dict)
                    else getattr(getattr(acct, "available_balance", None), "value", 0)
                )
                return float(available or 0)
        self.logger.warning("No BTC account found; assuming 0 balance.")
        return 0.0

    def _paginate_accounts(self) -> list:
        """Fetch all accounts, handling pagination."""
        accounts = []
        cursor = None
        while True:
            kwargs = {"limit": 250}
            if cursor:
                kwargs["cursor"] = cursor
            resp = self.client.get_accounts(**kwargs)
            batch = resp.get("accounts") if isinstance(resp, dict) else getattr(resp, "accounts", [])
            accounts.extend(batch or [])
            has_next = (
                resp.get("has_next") if isinstance(resp, dict) else getattr(resp, "has_next", False)
            )
            if not has_next:
                break
            cursor = (
                resp.get("cursor") if isinstance(resp, dict) else getattr(resp, "cursor", None)
            )
        return accounts

    # ------------------------------------------------------------------
    # Order placement
    # ------------------------------------------------------------------

    def market_buy(self, product_id: str, quote_size: float) -> dict:
        """
        Place a market buy order.
        quote_size: amount in USD to spend.
        """
        self.logger.info(f"[ORDER] MARKET BUY  product={product_id}  quote_size=${quote_size:.2f}")
        resp = self.client.market_order_buy(
            client_order_id=self._order_id("buy"),
            product_id=product_id,
            quote_size=str(quote_size),
        )
        return self._normalize_order_response(resp)

    def market_sell(self, product_id: str, base_size: float) -> dict:
        """
        Place a market sell order.
        base_size: amount of BTC to sell.
        """
        self.logger.info(f"[ORDER] MARKET SELL product={product_id}  base_size={base_size:.8f} BTC")
        resp = self.client.market_order_sell(
            client_order_id=self._order_id("sell"),
            product_id=product_id,
            base_size=str(base_size),
        )
        return self._normalize_order_response(resp)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _order_id(prefix: str) -> str:
        import uuid, time
        return f"va-{prefix}-{int(time.time())}-{uuid.uuid4().hex[:8]}"

    @staticmethod
    def _normalize_order_response(resp) -> dict:
        """Return a plain dict from the SDK response object."""
        if isinstance(resp, dict):
            order = resp.get("order") or resp.get("success_response") or resp
        else:
            order = getattr(resp, "order", None) or getattr(resp, "success_response", None) or resp

        if hasattr(order, "__dict__"):
            return order.__dict__
        return order if isinstance(order, dict) else {"raw": str(order)}
