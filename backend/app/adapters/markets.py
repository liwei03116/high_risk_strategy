"""Public, unauthenticated bulk-ticker adapters; no account or order endpoints."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx


@dataclass
class ProviderStatus:
    venue: str
    last_success: str | None = None
    error: str | None = None


class PublicMarketAdapter:
    venue = "abstract"

    async def fetch_tickers(self, client: httpx.AsyncClient) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def fetch_candles(self, client: httpx.AsyncClient, symbol: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    async def fetch_open_interest(self, client: httpx.AsyncClient, symbol: str) -> dict[str, Any]:
        raise NotImplementedError

    @staticmethod
    def open_interest_observation(value: Any, timestamp_ms: Any = None) -> dict[str, Any]:
        observed_at = (
            datetime.fromtimestamp(float(timestamp_ms) / 1000, tz=timezone.utc)
            if timestamp_ms is not None
            else datetime.now(timezone.utc)
        )
        return {"value": float(value), "observed_at": observed_at.isoformat()}

    @staticmethod
    def stamp(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        observed = datetime.now(timezone.utc).isoformat()
        for row in rows:
            row["observed_at"] = observed
        return rows


class BinanceUSDMAdapter(PublicMarketAdapter):
    venue = "binance-usdm"
    url = "https://fapi.binance.com/fapi/v1/ticker/24hr"
    candles_url = "https://fapi.binance.com/fapi/v1/klines"

    async def fetch_tickers(self, client):
        response = await client.get(self.url, timeout=8)
        response.raise_for_status()
        return self.stamp([
            {"venue": self.venue, "symbol": r["symbol"], "last_price": float(r["lastPrice"]),
             "quote_volume_24h": float(r["quoteVolume"]), "change_24h_pct": float(r["priceChangePercent"]),
             "high_24h": float(r["highPrice"]), "low_24h": float(r["lowPrice"])}
            for r in response.json() if r.get("symbol", "").endswith("USDT")
        ])

    async def fetch_candles(self, client, symbol):
        response = await client.get(self.candles_url, params={"symbol": symbol, "interval": "1m", "limit": 30}, timeout=8)
        response.raise_for_status()
        return [
            {"open_time": int(r[0]), "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "quote_volume": float(r[7])}
            for r in response.json()
        ]

    async def fetch_open_interest(self, client, symbol):
        response = await client.get(
            "https://fapi.binance.com/fapi/v1/openInterest",
            params={"symbol": symbol},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        return self.open_interest_observation(payload["openInterest"], payload.get("time"))


class BybitLinearAdapter(PublicMarketAdapter):
    venue = "bybit-linear"
    url = "https://api.bybit.com/v5/market/tickers?category=linear"

    async def fetch_tickers(self, client):
        response = await client.get(self.url, timeout=8)
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(payload.get("retMsg", "Bybit API error"))
        return self.stamp([
            {"venue": self.venue, "symbol": r["symbol"], "last_price": float(r["lastPrice"]),
             "quote_volume_24h": float(r.get("turnover24h", 0)), "change_24h_pct": float(r.get("price24hPcnt", 0)) * 100,
             "high_24h": float(r.get("highPrice24h", 0)), "low_24h": float(r.get("lowPrice24h", 0))}
            for r in payload.get("result", {}).get("list", []) if r.get("symbol", "").endswith("USDT")
        ])

    async def fetch_candles(self, client, symbol):
        response = await client.get(
            "https://api.bybit.com/v5/market/kline",
            params={"category": "linear", "symbol": symbol, "interval": "1", "limit": 30},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(payload.get("retMsg", "Bybit API error"))
        rows = payload.get("result", {}).get("list", [])
        return [
            {"open_time": int(r[0]), "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "quote_volume": float(r[6])}
            for r in reversed(rows)
        ]

    async def fetch_open_interest(self, client, symbol):
        response = await client.get(
            "https://api.bybit.com/v5/market/open-interest",
            params={
                "category": "linear",
                "symbol": symbol,
                "intervalTime": "5min",
                "limit": 1,
            },
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("retCode") != 0:
            raise RuntimeError(payload.get("retMsg", "Bybit API error"))
        rows = payload.get("result", {}).get("list", [])
        if not rows:
            raise RuntimeError(f"No open-interest data for {symbol}")
        return self.open_interest_observation(rows[0]["openInterest"], rows[0].get("timestamp"))


class OKXSwapAdapter(PublicMarketAdapter):
    venue = "okx-swap"
    url = "https://www.okx.com/api/v5/market/tickers?instType=SWAP"
    instruments_url = "https://www.okx.com/api/v5/public/instruments"

    async def fetch_swap_contract_specs(self, client):
        response = await client.get(
            self.instruments_url,
            params={"instType": "SWAP"},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != "0":
            raise RuntimeError(payload.get("msg", "OKX instruments API error"))
        specs = {}
        for item in payload.get("data", []):
            inst_id = item.get("instId", "")
            if not inst_id.endswith("-USDT-SWAP"):
                continue
            try:
                specs[inst_id] = {
                    "ct_val": float(item["ctVal"]),
                    "ct_val_ccy": item["ctValCcy"],
                    "base_ccy": item["baseCcy"],
                    "quote_ccy": item["quoteCcy"],
                }
            except (KeyError, TypeError, ValueError):
                continue
        return specs

    async def fetch_tickers(self, client):
        response = await client.get(self.url, timeout=8)
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != "0":
            raise RuntimeError(payload.get("msg", "OKX API error"))
        rows = []
        for r in payload.get("data", []):
            inst = r.get("instId", "")
            if not inst.endswith("-USDT-SWAP"):
                continue
            try:
                change = (float(r["last"]) / float(r["open24h"]) - 1) * 100 if float(r["open24h"]) else 0
                rows.append({"venue": self.venue, "symbol": inst.replace("-", "").replace("SWAP", ""),
                             "inst_id": inst,
                             "last_price": float(r["last"]), "quote_volume_24h": float(r.get("volCcy24h", 0)),
                             "change_24h_pct": change, "high_24h": float(r.get("high24h", 0)),
                             "low_24h": float(r.get("low24h", 0))})
            except (KeyError, ValueError, ZeroDivisionError):
                continue
        return self.stamp(rows)

    async def fetch_candles(self, client, symbol):
        base = symbol[:-4] if symbol.endswith("USDT") else symbol
        response = await client.get(
            "https://www.okx.com/api/v5/market/candles",
            params={"instId": f"{base}-USDT-SWAP", "bar": "1m", "limit": 30},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != "0":
            raise RuntimeError(payload.get("msg", "OKX API error"))
        return [
            {"open_time": int(r[0]), "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "quote_volume": float(r[7])}
            for r in reversed(payload.get("data", []))
        ]

    async def fetch_open_interest(self, client, symbol):
        base = symbol[:-4] if symbol.endswith("USDT") else symbol
        response = await client.get(
            "https://www.okx.com/api/v5/public/open-interest",
            params={"instType": "SWAP", "instId": f"{base}-USDT-SWAP"},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if payload.get("code") != "0":
            raise RuntimeError(payload.get("msg", "OKX API error"))
        rows = payload.get("data", [])
        if not rows:
            raise RuntimeError(f"No open-interest data for {symbol}")
        return self.open_interest_observation(rows[0]["oi"], rows[0].get("ts"))


class SampleChainProvider:
    """Deterministic demo events; labels are illustrative, not verified wallets."""
    async def fetch_flows(self):
        return [{"chain": "sample", "asset": "DEMO", "amount_usd": 125000,
                 "wallet_label": "unverified sample label", "simulated": True}]


class AnnouncementAdapter:
    """Extension seam; official source clients must honor each exchange's published limits."""
    sources = ("Upbit", "Bithumb", "Binance", "Coinbase")

    async def fetch(self, source: str):
        raise NotImplementedError(f"{source} official announcement polling is not configured")
