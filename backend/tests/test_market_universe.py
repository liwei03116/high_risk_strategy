import asyncio

from app import services
from app.adapters.markets import BinanceUSDMAdapter
from app.main import tickers as ticker_endpoint


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self.body


class FakeClient:
    async def get(self, url, timeout):
        assert url == BinanceUSDMAdapter.url
        return FakeResponse([
            {
                "symbol": f"ALT{index}USDT",
                "lastPrice": "0.001",
                "quoteVolume": str(index),
                "priceChangePercent": "0",
                "highPrice": "0.0011",
                "lowPrice": "0.0009",
            }
            for index in range(250)
        ] + [{
            "symbol": "ALTUSDC",
            "lastPrice": "0.001",
            "quoteVolume": "999999999",
            "priceChangePercent": "0",
            "highPrice": "0.0011",
            "lowPrice": "0.0009",
        }])


def test_binance_universe_keeps_low_volume_pairs_without_rank_cutoff():
    rows = asyncio.run(BinanceUSDMAdapter().fetch_tickers(FakeClient()))

    assert len(rows) == 250
    assert rows[0]["symbol"] == "ALT0USDT"
    assert rows[0]["quote_volume_24h"] == 0
    assert rows[-1]["symbol"] == "ALT249USDT"
    assert all(row["symbol"].endswith("USDT") for row in rows)


def test_ticker_endpoint_returns_entire_scanned_universe(monkeypatch):
    rows = [
        {
            "venue": "test-venue",
            "symbol": f"ALT{index}USDT",
            "last_price": 0.001,
            "quote_volume_24h": float(index),
            "change_24h_pct": 0.0,
            "observed_at": "2026-12-17T00:00:00+00:00",
        }
        for index in range(250)
    ]
    monkeypatch.setattr(services, "latest_tickers", rows)

    response = ticker_endpoint()

    assert response["count"] == 250
    assert response["by_venue"] == {"test-venue": 250}
    assert response["scan"]["volume_rank_cutoff"] is False
    assert response["items"][0]["symbol"] == "ALT0USDT"
    assert response["items"][-1]["symbol"] == "ALT249USDT"
