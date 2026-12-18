import json
from datetime import datetime, timezone

import httpx
import pytest

from app import services


class CandleAdapter:
    venue = "test-venue"

    def __init__(self, candles):
        self.candles = candles

    async def fetch_candles(self, client, symbol):
        return self.candles


def candles_for(change_pct):
    candles = [
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "quote_volume": 200000.0}
        for _ in range(27)
    ]
    prices = [100.0, 100.0 * (1 + change_pct / 200), 100.0 * (1 + change_pct / 100)]
    for index, price in enumerate(prices):
        candles.append({
            "open": 100.0 if index == 0 else prices[index - 1],
            "high": max(100.0, price) + 0.1,
            "low": min(100.0, price) - 0.1,
            "close": price,
            "quote_volume": 200000.0,
        })
    return candles


@pytest.mark.asyncio
@pytest.mark.parametrize(("change_pct", "direction"), [(6.0, "long-watch"), (-6.0, "short-watch")])
async def test_market_candidate_persists_directional_alert(monkeypatch, change_pct, direction):
    alerts = []

    monkeypatch.setattr(services.db, "get_active_cooldown", lambda symbol, now: None)
    monkeypatch.setattr(services.db, "has_recent_alert", lambda symbol, side, since: False)
    monkeypatch.setattr(services.db, "insert_alert", lambda alert: alerts.append(alert))

    async def no_telegram(client, alert):
        return None

    monkeypatch.setattr(services, "_notify_telegram", no_telegram)
    adapter = CandleAdapter(candles_for(change_pct))
    ticker = {
        "symbol": f"TEST{direction}",
        "venue": adapter.venue,
        "last_price": 100.0,
        "change_24h_pct": 0.0,
        "quote_volume_24h": 100_000_000.0,
    }

    async with httpx.AsyncClient() as client:
        await services._evaluate_candidate(
            client,
            adapter,
            ticker,
            datetime(2026, 1, 14, 23, 0, tzinfo=timezone.utc),
            services.asyncio.Semaphore(1),
        )

    assert len(alerts) == 1
    assert alerts[0]["direction"] == direction
    assert alerts[0]["details"]["confirmation"] == "awaiting-directional-retest"


@pytest.mark.asyncio
async def test_prior_move_filter_is_persisted_without_sending_alert(monkeypatch):
    alerts = []
    monkeypatch.setattr(services.db, "has_recent_filtered_alert", lambda *args: False)
    monkeypatch.setattr(services.db, "insert_alert", lambda alert: alerts.append(alert))

    async def no_telegram(client, alert):
        raise AssertionError("filtered signals must not be sent")

    monkeypatch.setattr(services, "_notify_telegram", no_telegram)
    adapter = CandleAdapter(candles_for(6.0))
    ticker = {
        "symbol": "OVERBOUGHTUSDT",
        "venue": adapter.venue,
        "last_price": 100.0,
        "change_24h_pct": 16.0,
        "quote_volume_24h": 100_000_000.0,
    }

    async with httpx.AsyncClient() as client:
        await services._evaluate_candidate(
            client,
            adapter,
            ticker,
            datetime(2026, 1, 14, 23, 0, tzinfo=timezone.utc),
            services.asyncio.Semaphore(1),
        )

    assert len(alerts) == 1
    assert alerts[0]["status"] == "filtered"
    assert alerts[0]["reason_code"] == "prior-move"


@pytest.mark.asyncio
async def test_startup_notification_is_sent_to_configured_telegram(monkeypatch):
    monkeypatch.setattr(services.settings, "telegram_bot_token", "123:test-token")
    monkeypatch.setattr(services.settings, "telegram_chat_id", "test-chat")
    requests = []

    async def telegram_api(request):
        requests.append(request)
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(transport=httpx.MockTransport(telegram_api)) as client:
        await services.notify_telegram_startup(client)

    assert len(requests) == 1
    assert requests[0].url.path == "/bot123:test-token/sendMessage"
    payload = json.loads(requests[0].content)
    assert payload["chat_id"] == "test-chat"
    assert "is online" in payload["text"]
    assert "no orders are placed" in payload["text"]
