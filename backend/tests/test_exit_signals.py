import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from app import db, main, services
from app.signals import exit_wick_signal, oi_unwind_signal, position_profit_pct, trailing_drawdown_pct


def test_position_profit_and_trailing_drawdown_are_side_aware():
    assert position_profit_pct("long", 100, 106.5) == pytest.approx(6.5)
    assert position_profit_pct("short", 100, 93.5) == pytest.approx(6.5)
    assert trailing_drawdown_pct("long", 110, 106) == pytest.approx(3.63636, rel=1e-4)
    assert trailing_drawdown_pct("short", 90, 93) == pytest.approx(3.33333, rel=1e-4)


def test_oi_exit_requires_drop_and_price_staying_near_favorable_extreme():
    result = oi_unwind_signal("long", 119, 120, 940, 120, 1000, threshold_pct=5)
    assert result is not None
    assert result["oi_drop_pct"] == pytest.approx(6)
    assert oi_unwind_signal("long", 110, 120, 900, 120, 1000, threshold_pct=5) is None
    assert oi_unwind_signal("short", 110, 100, 900, 100, 1000, threshold_pct=5) is None


def test_exit_wick_requires_completed_record_volume_candle():
    now = datetime(2026, 12, 18, 0, 0, 30, tzinfo=timezone.utc)
    opened = now - timedelta(minutes=3)
    opened_ms = int(opened.timestamp() * 1000)
    candles = [
        {"open_time": opened_ms, "open": 100, "high": 101, "low": 99, "close": 100, "quote_volume": 10},
        {"open_time": opened_ms + 60_000, "open": 100, "high": 110, "low": 99, "close": 101, "quote_volume": 20},
        {"open_time": opened_ms + 120_000, "open": 100, "high": 102, "low": 99, "close": 101, "quote_volume": 15},
    ]
    assert exit_wick_signal(candles, "long", opened, 10, now) is None

    candles[-1]["open_time"] = opened_ms + 60_000
    candles[-1]["open"] = 100
    candles[-1]["high"] = 108
    candles[-1]["low"] = 99
    candles[-1]["close"] = 101
    candles[-1]["quote_volume"] = 25
    result = exit_wick_signal(candles, "long", opened, 20, now)
    assert result is not None
    assert result["record_volume_since_entry"]


@pytest.mark.asyncio
async def test_open_position_emits_partial_take_profit_alert_only(monkeypatch):
    now = datetime.now(timezone.utc)
    opened = now - timedelta(minutes=5)
    trade = {
        "id": 42,
        "created_at": opened.isoformat(),
        "symbol": "TESTUSDT",
        "venue": "binance-usdm",
        "side": "long",
        "entry_price": 100.0,
        "best_price": 100.0,
        "best_price_at": opened.isoformat(),
        "max_quote_volume": 0.0,
        "partial_tp_alerted_at": None,
    }
    ticker = {"last_price": 106.5}
    alerts = []
    monkeypatch.setattr(services, "_get_candles", lambda *args: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(db, "update_trade_monitoring", lambda *args: None)
    monkeypatch.setattr(db, "latest_position_snapshot", lambda trade_id: {
        "observed_at": now.isoformat(), "price": 106.5, "open_interest": 1000.0,
    })
    monkeypatch.setattr(db, "has_recent_trade_exit_alert", lambda *args: False)
    monkeypatch.setattr(db, "insert_alert", lambda alert: alerts.append(alert))
    monkeypatch.setattr(db, "mark_partial_tp_alerted", lambda *args: True)

    async def no_telegram(client, alert):
        return None

    monkeypatch.setattr(services, "_notify_telegram", no_telegram)
    async with httpx.AsyncClient() as client:
        await services._evaluate_open_position(
            client,
            object(),
            trade,
            ticker,
            now,
            asyncio.Semaphore(1),
        )

    assert len(alerts) == 1
    assert alerts[0]["reason_code"] == "partial-take-profit"
    assert alerts[0]["details"]["suggested_close_fraction"] == pytest.approx(0.6)
    assert alerts[0]["trade_id"] == 42


@pytest.mark.asyncio
async def test_open_position_emits_time_stop_after_no_new_favorable_extreme(monkeypatch):
    now = datetime.now(timezone.utc)
    opened = now - timedelta(minutes=21)
    trade = {
        "id": 43,
        "created_at": opened.isoformat(),
        "symbol": "TESTUSDT",
        "venue": "binance-usdm",
        "side": "long",
        "entry_price": 100.0,
        "best_price": 100.0,
        "best_price_at": opened.isoformat(),
        "max_quote_volume": 0.0,
        "partial_tp_alerted_at": None,
    }
    alerts = []
    monkeypatch.setattr(services, "_get_candles", lambda *args: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(db, "latest_position_snapshot", lambda trade_id: {
        "observed_at": now.isoformat(), "price": 99.5, "open_interest": 1000.0,
    })
    monkeypatch.setattr(db, "has_recent_trade_exit_alert", lambda *args: False)
    monkeypatch.setattr(db, "insert_alert", lambda alert: alerts.append(alert))

    async def no_telegram(client, alert):
        return None

    monkeypatch.setattr(services, "_notify_telegram", no_telegram)
    async with httpx.AsyncClient() as client:
        await services._evaluate_open_position(
            client,
            object(),
            trade,
            {"last_price": 99.5},
            now,
            asyncio.Semaphore(1),
        )

    assert len(alerts) == 1
    assert alerts[0]["reason_code"] == "time-stop"


@pytest.mark.asyncio
async def test_open_position_emits_fresh_five_minute_oi_unwind_alert(monkeypatch):
    now = datetime.now(timezone.utc)
    opened = now - timedelta(minutes=30)
    trade = {
        "id": 44,
        "created_at": opened.isoformat(),
        "symbol": "TESTUSDT",
        "venue": "binance-usdm",
        "side": "long",
        "entry_price": 100.0,
        "best_price": 120.0,
        "best_price_at": (now - timedelta(minutes=5)).isoformat(),
        "max_quote_volume": 0.0,
        "partial_tp_alerted_at": None,
    }
    alerts = []
    monkeypatch.setattr(services, "_get_candles", lambda *args: asyncio.sleep(0, result=[]))
    monkeypatch.setattr(db, "latest_position_snapshot", lambda trade_id: {
        "observed_at": (now - timedelta(minutes=1)).isoformat(),
        "price": 119.5,
        "open_interest": 980.0,
    })
    monkeypatch.setattr(db, "position_snapshot_before", lambda *args: {
        "observed_at": (now - timedelta(minutes=5)).isoformat(),
        "price": 120.0,
        "open_interest": 1000.0,
    })
    monkeypatch.setattr(db, "insert_position_snapshot", lambda *args: None)
    monkeypatch.setattr(db, "has_recent_trade_exit_alert", lambda *args: False)
    monkeypatch.setattr(db, "insert_alert", lambda alert: alerts.append(alert))

    async def current_oi(*args):
        return {"value": 940.0, "observed_at": now.isoformat()}

    async def no_telegram(client, alert):
        return None

    monkeypatch.setattr(services, "_get_open_interest", current_oi)
    monkeypatch.setattr(services, "_notify_telegram", no_telegram)
    async with httpx.AsyncClient() as client:
        await services._evaluate_open_position(
            client,
            object(),
            trade,
            {"last_price": 119.5},
            now,
            asyncio.Semaphore(1),
        )

    assert len(alerts) == 1
    assert alerts[0]["reason_code"] == "oi-unwind"
    assert alerts[0]["details"]["oi_drop_pct"] == pytest.approx(6)


def test_position_schema_migration_supports_venue_and_snapshots(monkeypatch, tmp_path):
    monkeypatch.setattr(db.settings, "database_path", str(tmp_path / "exit-monitor.db"))
    db.initialize()
    trade_id = db.create_trade({
        "created_at": "2026-12-18T00:00:00+00:00",
        "symbol": "TESTUSDT",
        "side": "long",
        "quantity": 1,
        "entry_price": 100,
        "venue": "binance-usdm",
    })
    assert db.list_open_trades()[0]["venue"] == "binance-usdm"
    db.insert_position_snapshot(trade_id, "2026-12-18T00:00:30+00:00", 101, 1000)
    assert db.latest_position_snapshot(trade_id)["open_interest"] == 1000
    assert db.close_trade(trade_id, 102)
    assert not db.list_open_trades()


def test_paper_trade_api_creates_venue_bound_position_and_manual_close(monkeypatch, tmp_path):
    monkeypatch.setattr(db.settings, "database_path", str(tmp_path / "api-exits.db"))
    startup_notifications = []

    async def idle_scanner():
        await asyncio.Event().wait()

    async def notify_startup(client):
        startup_notifications.append(True)

    monkeypatch.setattr(main, "scanner_loop", idle_scanner)
    monkeypatch.setattr(services, "notify_telegram_startup", notify_startup)
    monkeypatch.setattr(services, "trend_stream_loop", idle_scanner)
    with TestClient(main.app) as client:
        assert startup_notifications == [True]
        created = client.post("/api/paper-trades", json={
            "symbol": "TESTUSDT",
            "side": "long",
            "quantity": 1,
            "entry_price": 100,
            "venue": "binance-usdm",
        })
        assert created.status_code == 201
        trade_id = created.json()["id"]
        listed = client.get("/api/paper-trades").json()
        assert listed[0]["venue"] == "binance-usdm"
        closed = client.post(f"/api/paper-trades/{trade_id}/close", json={"exit_price": 105})
        assert closed.status_code == 200
        assert client.get("/api/paper-trades").json()[0]["status"] == "closed"
