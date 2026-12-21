import asyncio
import json
import logging
from collections import deque
from datetime import datetime, timedelta, timezone

import httpx
import websockets

from . import db
from .adapters.markets import BinanceUSDMAdapter, BybitLinearAdapter, OKXSwapAdapter, ProviderStatus
from .config import settings
from .signals import (
    early_market_impulse,
    exit_wick_signal,
    extreme_pulse_cooldown,
    has_volume_wick_rejection,
    market_impulse,
    melbourne_turnover_filter,
    oi_unwind_signal,
    position_profit_pct,
    short_window_trend,
    three_minute_metrics,
    trailing_drawdown_pct,
)

ADAPTERS = [BinanceUSDMAdapter(), BybitLinearAdapter(), OKXSwapAdapter()]
provider_status = {adapter.venue: ProviderStatus(adapter.venue) for adapter in ADAPTERS}
candle_errors: dict[str, str | None] = {adapter.venue: None for adapter in ADAPTERS}
latest_tickers: list[dict] = []
ticker_snapshot_by_key: dict[tuple[str, str], dict] = {}
scanner_task: asyncio.Task | None = None
trend_stream_task: asyncio.Task | None = None
price_history: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
trend_trade_history: dict[tuple[str, str], deque[tuple[int, float, float, float]]] = {}
trend_alerted_until: dict[tuple[str, str, str], datetime] = {}
trend_stream_last_message: dict[str, str | None] = {
    venue: None for venue in ("binance-usdm", "bybit-linear", "okx-swap")
}
trend_stream_error: dict[str, str | None] = {
    venue: None for venue in ("binance-usdm", "bybit-linear", "okx-swap")
}
okx_contract_specs: dict[str, dict] = {}
okx_contract_specs_updated_at: datetime | None = None
pulse_seen: set[str] = set()
telegram_error: str | None = None
latest_scan_at: str | None = None
latest_scan_duration_ms: int | None = None
candle_cache: dict[tuple[str, str], tuple[datetime, list[dict]]] = {}
candle_locks: dict[tuple[str, str], asyncio.Lock] = {}
oi_cache: dict[tuple[str, str], tuple[datetime, dict]] = {}
oi_locks: dict[tuple[str, str], asyncio.Lock] = {}
exit_monitor_errors: dict[str, str | None] = {adapter.venue: None for adapter in ADAPTERS}
BINANCE_AGG_TRADE_STREAM = "wss://fstream.binance.com/ws/!aggTrade@arr"
BYBIT_PUBLIC_TRADE_STREAM = "wss://stream.bybit.com/v5/public/linear"
OKX_PUBLIC_TRADE_STREAM = "wss://ws.okx.com:8443/ws/v5/public"
TREND_STREAM_REFRESH_SECONDS = 60


async def _process_market_trade(
    client: httpx.AsyncClient,
    venue: str,
    symbol: str,
    timestamp_ms: int,
    price: float,
    quote_turnover: float,
    aggressive_side: str,
    received_at: datetime | None = None,
) -> None:
    if not symbol.endswith("USDT") or price <= 0 or quote_turnover <= 0:
        return
    if aggressive_side not in ("buy", "sell"):
        return
    now = received_at or datetime.now(timezone.utc)
    trade_time = datetime.fromtimestamp(timestamp_ms / 1000, tz=timezone.utc)
    if abs((now - trade_time).total_seconds()) > 5:
        return
    trend_stream_last_message[venue] = now.isoformat()
    trend_stream_error[venue] = None

    history = trend_trade_history.setdefault((venue, symbol), deque())
    second_ms = timestamp_ms // 1000 * 1000
    buy_turnover = quote_turnover if aggressive_side == "buy" else 0.0
    sell_turnover = quote_turnover if aggressive_side == "sell" else 0.0
    if history and history[-1][0] == second_ms:
        previous = history[-1]
        history[-1] = (
            second_ms,
            price,
            previous[2] + buy_turnover,
            previous[3] + sell_turnover,
        )
    else:
        history.append((second_ms, price, buy_turnover, sell_turnover))
    retention_ms = (settings.trend_window_seconds + 5) * 1000
    while history and timestamp_ms - history[0][0] > retention_ms:
        history.popleft()

    signal = short_window_trend(
        symbol,
        history,
        timestamp_ms,
        window_seconds=settings.trend_window_seconds,
        move_threshold_pct=settings.trend_move_threshold_pct,
        turnover_threshold=settings.trend_turnover_threshold_usdt,
        flow_dominance=settings.trend_flow_dominance,
    )
    if signal is None:
        return
    direction = signal["direction"]
    alert_key = (venue, symbol, direction)
    if trend_alerted_until.get(alert_key, now) > now:
        return
    ticker = ticker_snapshot_by_key.get((venue, symbol))
    if ticker and abs(ticker["change_24h_pct"]) >= 15:
        trend_alerted_until[alert_key] = now + timedelta(
            minutes=settings.trend_alert_cooldown_minutes
        )
        return
    if db.get_active_cooldown(symbol, now):
        trend_alerted_until[alert_key] = now + timedelta(
            minutes=settings.trend_alert_cooldown_minutes
        )
        return
    since = now - timedelta(minutes=settings.trend_alert_cooldown_minutes)
    if db.has_recent_trend_alert(symbol, direction, since, venue):
        trend_alerted_until[alert_key] = now + timedelta(
            minutes=settings.trend_alert_cooldown_minutes
        )
        return
    alert = {
        "created_at": now.isoformat(),
        "symbol": symbol,
        "direction": direction,
        "source": "market",
        "title": f"{symbol} 15-second trend watch",
        "explanation": signal["explanation"],
        "reason_code": "trend-observation",
        "details": {
            **signal["details"],
            "venue": venue,
            "last_price": price,
            "change_24h_pct": ticker["change_24h_pct"] if ticker else None,
            "confirmation": "awaiting-1m-early-observation",
        },
    }
    db.insert_alert(alert)
    trend_alerted_until[alert_key] = now + timedelta(
        minutes=settings.trend_alert_cooldown_minutes
    )
    await _notify_telegram(client, alert)


async def _process_binance_aggregate_trade(
    client: httpx.AsyncClient,
    trade: dict,
    received_at: datetime | None = None,
) -> None:
    if trade.get("e") != "aggTrade":
        return
    try:
        symbol = trade["s"]
        timestamp_ms = int(trade["T"])
        price = float(trade["p"])
        quantity = float(trade["q"])
        buyer_is_maker = trade["m"]
    except (KeyError, TypeError, ValueError):
        return
    if not isinstance(buyer_is_maker, bool) or quantity <= 0:
        return
    await _process_market_trade(
        client,
        "binance-usdm",
        symbol,
        timestamp_ms,
        price,
        price * quantity,
        "sell" if buyer_is_maker else "buy",
        received_at,
    )


async def _process_bybit_trade_message(client: httpx.AsyncClient, payload: dict) -> None:
    if not str(payload.get("topic", "")).startswith("publicTrade."):
        return
    for trade in payload.get("data", []):
        if not isinstance(trade, dict):
            continue
        try:
            await _process_market_trade(
                client,
                "bybit-linear",
                trade["s"],
                int(trade["T"]),
                float(trade["p"]),
                float(trade["p"]) * float(trade["v"]),
                trade["S"].lower(),
            )
        except (KeyError, TypeError, ValueError):
            continue


def _okx_quote_turnover(price: float, size: float, spec: dict) -> float | None:
    contract_value = spec["ct_val"]
    if price <= 0 or size <= 0 or contract_value <= 0:
        return None
    if spec["ct_val_ccy"] == spec["quote_ccy"]:
        return size * contract_value
    if spec["ct_val_ccy"] == spec["base_ccy"]:
        return price * size * contract_value
    return None


async def _process_okx_trade_message(
    client: httpx.AsyncClient,
    payload: dict,
    contract_specs: dict[str, dict],
) -> None:
    if payload.get("arg", {}).get("channel") != "trades":
        if payload.get("event") == "error":
            raise RuntimeError(f"OKX subscription rejected: {payload.get('code', 'unknown')}")
        return
    for trade in payload.get("data", []):
        if not isinstance(trade, dict):
            continue
        try:
            inst_id = trade["instId"]
            spec = contract_specs[inst_id]
            price = float(trade["px"])
            turnover = _okx_quote_turnover(price, float(trade["sz"]), spec)
            if turnover is None:
                continue
            symbol = inst_id.replace("-", "").replace("SWAP", "")
            await _process_market_trade(
                client,
                "okx-swap",
                symbol,
                int(trade["ts"]),
                price,
                turnover,
                trade["side"].lower(),
            )
        except (KeyError, TypeError, ValueError):
            continue


async def _stream_symbols(venue: str) -> list[str]:
    return sorted(
        symbol
        for market_venue, symbol in ticker_snapshot_by_key
        if market_venue == venue
    )


async def _subscribe_bybit(stream) -> None:
    symbols = await _stream_symbols("bybit-linear")
    for start in range(0, len(symbols), 100):
        await stream.send(json.dumps({
            "op": "subscribe",
            "args": [f"publicTrade.{symbol}" for symbol in symbols[start:start + 100]],
        }))


async def _get_okx_contract_specs(client: httpx.AsyncClient) -> dict[str, dict]:
    global okx_contract_specs, okx_contract_specs_updated_at
    now = datetime.now(timezone.utc)
    if okx_contract_specs_updated_at and now - okx_contract_specs_updated_at < timedelta(minutes=5):
        return okx_contract_specs
    adapter = next(adapter for adapter in ADAPTERS if adapter.venue == "okx-swap")
    okx_contract_specs = await adapter.fetch_swap_contract_specs(client)
    okx_contract_specs_updated_at = now
    return okx_contract_specs


async def _subscribe_okx(stream, client: httpx.AsyncClient) -> dict[str, dict]:
    specs = await _get_okx_contract_specs(client)
    instrument_ids = sorted(
        ticker["inst_id"]
        for (venue, _), ticker in ticker_snapshot_by_key.items()
        if venue == "okx-swap" and ticker["inst_id"] in specs
    )
    for start in range(0, len(instrument_ids), 50):
        await stream.send(json.dumps({
            "op": "subscribe",
            "args": [
                {"channel": "trades", "instId": inst_id}
                for inst_id in instrument_ids[start:start + 50]
            ],
        }))
    return specs


async def _run_trend_trade_stream(venue: str, url: str) -> None:
    delay_seconds = 1
    async with httpx.AsyncClient() as client:
        while True:
            if venue != "binance-usdm" and not any(
                market_venue == venue for market_venue, _ in ticker_snapshot_by_key
            ):
                await asyncio.sleep(2)
                continue
            try:
                async with websockets.connect(
                    url,
                    ping_interval=20,
                    ping_timeout=20,
                    close_timeout=5,
                    max_queue=1000,
                ) as stream:
                    delay_seconds = 1
                    trend_stream_error[venue] = None
                    contract_specs = {}
                    if venue == "bybit-linear":
                        await _subscribe_bybit(stream)
                    elif venue == "okx-swap":
                        contract_specs = await _subscribe_okx(stream, client)
                    connected_at = asyncio.get_running_loop().time()
                    refresh_seconds = (
                        24 * 60 * 60 if venue == "binance-usdm"
                        else TREND_STREAM_REFRESH_SECONDS
                    )
                    next_application_ping = asyncio.get_running_loop().time() + 20
                    while True:
                        loop = asyncio.get_running_loop()
                        refresh_remaining = refresh_seconds - (loop.time() - connected_at)
                        if refresh_remaining <= 0:
                            break
                        if loop.time() >= next_application_ping:
                            if venue == "bybit-linear":
                                await stream.send(json.dumps({"op": "ping"}))
                            elif venue == "okx-swap":
                                await stream.send("ping")
                            next_application_ping = loop.time() + 20
                            continue
                        remaining = min(refresh_remaining, next_application_ping - loop.time())
                        try:
                            message = await asyncio.wait_for(stream.recv(), timeout=remaining)
                        except asyncio.TimeoutError:
                            continue
                        if message == "ping" and venue == "okx-swap":
                            await stream.send("pong")
                            continue
                        try:
                            payload = json.loads(message)
                        except (json.JSONDecodeError, TypeError):
                            logging.warning("Ignoring malformed %s trade-stream message", venue)
                            continue
                        if isinstance(payload, dict) and "data" in payload and venue == "binance-usdm":
                            payload = payload["data"]
                        if (
                            venue == "bybit-linear"
                            and isinstance(payload, dict)
                            and payload.get("op") == "subscribe"
                            and payload.get("success") is False
                        ):
                            raise RuntimeError("Bybit trade-stream subscription rejected")
                        messages = payload if isinstance(payload, list) else [payload]
                        for item in messages:
                            if not isinstance(item, dict):
                                continue
                            if venue == "binance-usdm":
                                await _process_binance_aggregate_trade(client, item)
                            elif venue == "bybit-linear":
                                await _process_bybit_trade_message(client, item)
                            else:
                                await _process_okx_trade_message(client, item, contract_specs)
            except asyncio.CancelledError:
                raise
            except (
                websockets.exceptions.WebSocketException,
                OSError,
                asyncio.TimeoutError,
                httpx.HTTPError,
                RuntimeError,
            ) as exc:
                trend_stream_error[venue] = type(exc).__name__
                logging.warning(
                    "%s trade stream disconnected (%s); retrying in %ds",
                    venue,
                    trend_stream_error[venue],
                    delay_seconds,
                )
                await asyncio.sleep(delay_seconds)
                delay_seconds = min(delay_seconds * 2, 30)
            else:
                await asyncio.sleep(0.5)


async def trend_stream_loop() -> None:
    tasks = [
        asyncio.create_task(_run_trend_trade_stream("binance-usdm", BINANCE_AGG_TRADE_STREAM)),
        asyncio.create_task(_run_trend_trade_stream("bybit-linear", BYBIT_PUBLIC_TRADE_STREAM)),
        asyncio.create_task(_run_trend_trade_stream("okx-swap", OKX_PUBLIC_TRADE_STREAM)),
    ]
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


def _window_price_change(
    history: list[tuple[datetime, float]],
    now: datetime,
    window_seconds: int,
) -> float | None:
    candidates = [
        (abs((now - stamp).total_seconds() - window_seconds), value, (now - stamp).total_seconds())
        for stamp, value in history[:-1]
    ]
    if not candidates:
        return None
    distance, base_price, age = min(candidates, key=lambda row: row[0])
    if distance > 10 or base_price <= 0 or age < window_seconds - 10:
        return None
    return (history[-1][1] / base_price - 1) * 100


async def _send_telegram_message(client: httpx.AsyncClient, text: str) -> None:
    global telegram_error
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return
    try:
        response = await client.post(
            f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage",
            json={"chat_id": settings.telegram_chat_id, "text": text},
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        if not payload.get("ok"):
            raise RuntimeError("Telegram API rejected the message")
        telegram_error = None
    except Exception as exc:
        # Do not retain or expose the request URL, which contains the bot token.
        telegram_error = type(exc).__name__
        logging.getLogger(__name__).error("Telegram notification failed (%s)", telegram_error)


async def notify_telegram_startup(client: httpx.AsyncClient) -> None:
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    await _send_telegram_message(
        client,
        "Crypto Early-Warning Alerts is online.\n"
        f"Started at {started_at} (UTC).\n"
        "Informational alerts only; no orders are placed.",
    )


async def _notify_telegram(client: httpx.AsyncClient, alert: dict) -> None:
    text = (
        f"{alert['direction'].upper()} · {alert['symbol']} ({alert['details']['venue']})\n"
        f"{alert['explanation']}\nInformational alert only; not a trade instruction."
    )
    await _send_telegram_message(client, text)


async def _get_candles(
    client: httpx.AsyncClient,
    adapter,
    symbol: str,
    now: datetime,
    semaphore: asyncio.Semaphore,
) -> list[dict]:
    key = (adapter.venue, symbol)
    cached = candle_cache.get(key)
    if cached and (now - cached[0]).total_seconds() < 15:
        return cached[1]
    lock = candle_locks.setdefault(key, asyncio.Lock())
    async with lock:
        cached = candle_cache.get(key)
        if cached and (now - cached[0]).total_seconds() < 15:
            return cached[1]
        async with semaphore:
            candles = await adapter.fetch_candles(client, symbol)
        candle_cache[key] = (now, candles)
        return candles


async def _get_open_interest(
    client: httpx.AsyncClient,
    adapter,
    symbol: str,
    now: datetime,
    semaphore: asyncio.Semaphore,
) -> dict:
    key = (adapter.venue, symbol)
    cached = oi_cache.get(key)
    if cached and (now - cached[0]).total_seconds() < settings.oi_poll_seconds:
        return cached[1]
    lock = oi_locks.setdefault(key, asyncio.Lock())
    async with lock:
        cached = oi_cache.get(key)
        if cached and (now - cached[0]).total_seconds() < settings.oi_poll_seconds:
            return cached[1]
        async with semaphore:
            observation = await adapter.fetch_open_interest(client, symbol)
        oi_cache[key] = (now, observation)
    exit_monitor_errors[adapter.venue] = None
    return observation


async def _emit_exit_alert(
    client: httpx.AsyncClient,
    trade: dict,
    now: datetime,
    reason_code: str,
    title: str,
    explanation: str,
    details: dict,
    *,
    partial: bool = False,
) -> None:
    trade_id = trade["id"]
    if db.has_recent_trade_exit_alert(trade_id, reason_code, now - timedelta(minutes=10)):
        return
    if partial and trade.get("partial_tp_alerted_at"):
        return
    alert = {
        "created_at": now.isoformat(),
        "symbol": trade["symbol"],
        "direction": f"close-{trade['side']}",
        "source": "position-exit",
        "title": title,
        "explanation": explanation,
        "reason_code": reason_code,
        "details": {
            **details,
            "trade_id": trade_id,
            "venue": trade["venue"],
            "side": trade["side"],
            "mode": "paper-only",
            "action": "manual-review-only",
        },
        "trade_id": trade_id,
    }
    db.insert_alert(alert)
    if partial:
        db.mark_partial_tp_alerted(trade_id, now.isoformat())
    await _notify_telegram(client, alert)


async def _evaluate_open_position(
    client: httpx.AsyncClient,
    adapter,
    trade: dict,
    ticker: dict,
    now: datetime,
    semaphore: asyncio.Semaphore,
) -> None:
    candles = await _get_candles(client, adapter, trade["symbol"], now, semaphore)
    opened_at = datetime.fromisoformat(trade["created_at"])
    best_price = trade["best_price"] or trade["entry_price"]
    best_price_at = trade["best_price_at"] or trade["created_at"]
    max_quote_volume = trade["max_quote_volume"]
    best_changed = False
    opened_ms = int(opened_at.timestamp() * 1000)

    for candle in candles:
        if candle.get("open_time", 0) < opened_ms:
            continue
        favorable_price = candle["high"] if trade["side"] == "long" else candle["low"]
        improves = (
            favorable_price > best_price if trade["side"] == "long"
            else favorable_price < best_price
        )
        if improves:
            best_price = favorable_price
            best_price_at = datetime.fromtimestamp(
                min(candle["open_time"] + 60_000, int(now.timestamp() * 1000)) / 1000,
                tz=timezone.utc,
            ).isoformat()
            best_changed = True
        if candle["open_time"] + 60_000 <= int(now.timestamp() * 1000):
            max_quote_volume = max(max_quote_volume, candle["quote_volume"])

    current_price = ticker["last_price"]
    current_improves = (
        current_price > best_price if trade["side"] == "long"
        else current_price < best_price
    )
    if current_improves:
        best_price = current_price
        best_price_at = now.isoformat()
        best_changed = True
    if best_changed or max_quote_volume != trade["max_quote_volume"]:
        db.update_trade_monitoring(
            trade["id"],
            best_price,
            best_price_at,
            max_quote_volume,
        )
        trade["best_price"] = best_price
        trade["best_price_at"] = best_price_at
        trade["max_quote_volume"] = max_quote_volume

    profit_pct = position_profit_pct(trade["side"], trade["entry_price"], current_price)
    details_base = {
        "current_price": current_price,
        "entry_price": trade["entry_price"],
        "profit_pct": profit_pct,
        "best_price_since_entry": best_price,
    }

    wick = exit_wick_signal(
        candles,
        trade["side"],
        opened_at,
        trade["max_quote_volume"],
        now,
    )
    if wick:
        await _emit_exit_alert(
            client,
            trade,
            now,
            "record-volume-rejection-wick",
            f"{trade['symbol']} 天量反转影线平仓预警",
            "已完成的1分钟K线出现方向性反转影线，且成交额创入场以来新高；请复核纸面仓位。",
            {**details_base, **wick, "suggested_action": "review-full-exit"},
        )
        return

    snapshot = db.latest_position_snapshot(trade["id"])
    should_sample_oi = (
        snapshot is None
        or (now - datetime.fromisoformat(snapshot["observed_at"])).total_seconds() >= settings.oi_poll_seconds
    )
    if should_sample_oi:
        try:
            observation = await _get_open_interest(client, adapter, trade["symbol"], now, semaphore)
            oi_value = observation["value"]
            oi_observed_at = datetime.fromisoformat(observation["observed_at"])
            observation_age = (now - oi_observed_at).total_seconds()
            if observation_age < -5 or observation_age > 360:
                raise RuntimeError("Open-interest data is outside the acceptable freshness window")
            if snapshot is None or oi_observed_at > datetime.fromisoformat(snapshot["observed_at"]):
                prior = db.position_snapshot_before(
                    trade["id"],
                    (oi_observed_at - timedelta(minutes=5)).isoformat(),
                )
                db.insert_position_snapshot(
                    trade["id"],
                    oi_observed_at.isoformat(),
                    current_price,
                    oi_value,
                )
                if prior:
                    age = (oi_observed_at - datetime.fromisoformat(prior["observed_at"])).total_seconds()
                    if 240 <= age <= 360:
                        oi_signal = oi_unwind_signal(
                            trade["side"],
                            current_price,
                            best_price,
                            oi_value,
                            prior["price"],
                            prior["open_interest"],
                            settings.oi_drop_threshold_pct,
                        )
                        if oi_signal:
                            await _emit_exit_alert(
                                client,
                                trade,
                                now,
                                "oi-unwind",
                                f"{trade['symbol']} OI骤降平仓预警",
                                f"近5分钟OI下降{oi_signal['oi_drop_pct']:.2f}%，价格仍处于高位/有利区间；请复核纸面仓位。",
                                {**details_base, **oi_signal, "oi_observed_at": oi_observed_at.isoformat(),
                                 "suggested_action": "review-full-exit"},
                            )
                            return
        except Exception as exc:
            exit_monitor_errors[adapter.venue] = f"{type(exc).__name__}: {exc}"

    drawdown_pct = trailing_drawdown_pct(trade["side"], best_price, current_price)
    if drawdown_pct >= settings.exit_trailing_drawdown_pct:
        await _emit_exit_alert(
            client,
            trade,
            now,
            "trailing-stop",
            f"{trade['symbol']} 追踪止盈回撤平仓预警",
            f"价格从入场后有利极值回撤{drawdown_pct:.2f}%，达到{settings.exit_trailing_drawdown_pct:.2f}%阈值。",
            {**details_base, "drawdown_pct": drawdown_pct, "suggested_action": "review-full-exit"},
        )
        return

    best_at = datetime.fromisoformat(best_price_at)
    if (
        now - opened_at >= timedelta(minutes=settings.exit_time_stop_minutes)
        and best_at <= opened_at
    ):
        await _emit_exit_alert(
            client,
            trade,
            now,
            "time-stop",
            f"{trade['symbol']} 时间止损平仓预警",
            f"入场{settings.exit_time_stop_minutes}分钟内未创出新的有利极值。",
            {**details_base, "held_minutes": (now - opened_at).total_seconds() / 60,
             "suggested_action": "review-full-exit"},
        )
        return

    if trade.get("partial_tp_alerted_at") and profit_pct <= 0:
        await _emit_exit_alert(
            client,
            trade,
            now,
            "breakeven-protection",
            f"{trade['symbol']} 保本保护平仓预警",
            "部分止盈提醒已发出，当前价格回到成本附近或不利区间；请复核剩余纸面仓位。",
            {**details_base, "suggested_action": "review-exit-remainder"},
        )
        return

    if (
        profit_pct + 1e-9 >= settings.exit_partial_profit_pct
        and not trade.get("partial_tp_alerted_at")
    ):
        await _emit_exit_alert(
            client,
            trade,
            now,
            "partial-take-profit",
            f"{trade['symbol']} 分批止盈预警",
            f"浮盈达到{profit_pct:.2f}%；建议评估减仓{settings.exit_partial_fraction:.0%}，余仓设置成本价保护。系统不会执行减仓或移动止损。",
            {
                **details_base,
                "suggested_action": "review-partial-exit",
                "suggested_close_fraction": settings.exit_partial_fraction,
                "remaining_stop_price": trade["entry_price"],
            },
            partial=True,
        )


def _record_filtered_candidate(
    candidate: dict,
    ticker: dict,
    now: datetime,
    reason_code: str,
    reason: str,
    extra_details: dict | None = None,
) -> None:
    if db.has_recent_filtered_alert(
        ticker["symbol"],
        candidate["direction"],
        reason_code,
        now - timedelta(minutes=10),
    ):
        return
    details = {
        **candidate["details"],
        "venue": ticker["venue"],
        "last_price": ticker["last_price"],
        "state": "filtered",
        "reason": reason,
    }
    if extra_details:
        details.update(extra_details)
    db.insert_alert({
        "created_at": now.isoformat(),
        "symbol": ticker["symbol"],
        "direction": candidate["direction"],
        "source": "market",
        "title": f"{candidate['title']} · filtered",
        "explanation": reason,
        "details": details,
        "status": "filtered",
        "reason_code": reason_code,
    })


async def _evaluate_candidate(
    client: httpx.AsyncClient,
    adapter,
    ticker: dict,
    now: datetime,
    semaphore: asyncio.Semaphore,
    one_minute_change_pct: float | None = None,
) -> None:
    candles = await _get_candles(client, adapter, ticker["symbol"], now, semaphore)
    candle_errors[adapter.venue] = None
    metrics = three_minute_metrics(candles, now)
    if metrics is None:
        change_pct = None
        quote_turnover = sum(max(0.0, candle["quote_volume"]) for candle in candles[-3:])
        candidate = None
    else:
        change_pct, quote_turnover = metrics
        candidate = market_impulse(
            ticker["symbol"],
            change_pct,
            quote_turnover,
            move_threshold_pct=settings.impulse_change_threshold_pct,
            turnover_threshold=settings.impulse_turnover_threshold_usdt,
        )
    early_candidate = None
    if candidate is None:
        early_candidate = early_market_impulse(
            ticker["symbol"],
            one_minute_change_pct,
            candles,
            move_threshold_pct=settings.early_move_threshold_pct,
            turnover_threshold=settings.early_turnover_threshold_usdt,
            volume_multiple=settings.early_volume_multiple,
            now=now,
        )
        candidate = early_candidate
    if candidate is None:
        return

    direction = candidate["direction"]
    is_early = early_candidate is not None
    prior_move = ticker["change_24h_pct"]
    if abs(prior_move) >= 15:
        _record_filtered_candidate(
            candidate, ticker, now, "prior-move", "Filtered: absolute 24-hour price move is already at least 15%.",
        )
        return
    cooldown = db.get_active_cooldown(ticker["symbol"], now)
    if cooldown:
        _record_filtered_candidate(
            candidate,
            ticker,
            now,
            "extreme-pulse-cooldown",
            f"Filtered by 48-hour cooldown through {cooldown['expires_at']}: {cooldown['reason']}",
            {"cooldown_expires_at": cooldown["expires_at"]},
        )
        return
    if has_volume_wick_rejection(candles, direction):
        _record_filtered_candidate(
            candidate,
            ticker,
            now,
            "volume-wick-rejection",
            "Filtered: a 10x volume spike coincided with a direction-opposing long wick.",
        )
        return

    liquidity = melbourne_turnover_filter(quote_turnover, ticker["quote_volume_24h"], now)
    if liquidity and liquidity["filtered"]:
        _record_filtered_candidate(
            candidate,
            ticker,
            now,
            "melbourne-low-liquidity",
            liquidity["reason"],
            {
                "turnover_baseline_3m": liquidity["baseline_3m"],
                "required_turnover": liquidity["required_turnover"],
            },
        )
        return
    since = now - timedelta(minutes=10)
    if is_early and db.has_recent_early_alert(ticker["symbol"], direction, since):
        return
    if not is_early and db.has_recent_alert(ticker["symbol"], direction, since):
        return

    details = {
        **candidate["details"],
        "venue": adapter.venue,
        "last_price": ticker["last_price"],
        "change_24h_pct": prior_move,
        "state": "active",
        "confirmation": "early-observation" if is_early else "awaiting-directional-retest",
    }
    if liquidity:
        details["liquidity_window"] = liquidity["reason"]
        details["turnover_baseline_3m"] = liquidity["baseline_3m"]
    alert = {
        "created_at": now.isoformat(),
        "symbol": ticker["symbol"],
        "direction": direction,
        "source": "market",
        "title": candidate["title"],
        "explanation": candidate["explanation"],
        "details": details,
        "reason_code": "early-observation" if is_early else None,
    }
    db.insert_alert(alert)
    await _notify_telegram(client, alert)


async def scan_once() -> list[dict]:
    global latest_tickers, ticker_snapshot_by_key, latest_scan_at, latest_scan_duration_ms
    started = asyncio.get_running_loop().time()
    now = datetime.now(timezone.utc)
    fresh = []
    async with httpx.AsyncClient() as client:
        results = await asyncio.gather(
            *(adapter.fetch_tickers(client) for adapter in ADAPTERS),
            return_exceptions=True,
        )
        candidates = []
        semaphore = asyncio.Semaphore(8)
        current_pulse_symbols = set()
        for adapter, result in zip(ADAPTERS, results):
            status = provider_status[adapter.venue]
            if isinstance(result, Exception):
                status.error = f"{type(result).__name__}: {result}"
                continue
            rows = result
            fresh.extend(rows)
            status.last_success = now.isoformat()
            status.error = None
            for ticker in rows:
                symbol = ticker["symbol"]
                pulse = extreme_pulse_cooldown(
                    ticker["high_24h"],
                    ticker["low_24h"],
                    threshold_pct=settings.extreme_range_threshold_pct,
                    now=now,
                )
                if pulse:
                    current_pulse_symbols.add(symbol)
                    if symbol not in pulse_seen:
                        db.ensure_cooldown(symbol, now.isoformat(), pulse["expires_at"], pulse["reason"])

                key = (adapter.venue, symbol)
                history = price_history.setdefault(key, [])
                history.append((now, ticker["last_price"]))
                history[:] = [
                    (stamp, value) for stamp, value in history
                    if now - stamp <= timedelta(minutes=5)
                ]
                one_minute_change = _window_price_change(history, now, 60)
                three_minute_change = _window_price_change(history, now, 180)
                if (
                    (one_minute_change is not None
                     and abs(one_minute_change) >= settings.early_move_threshold_pct)
                    or (three_minute_change is not None
                        and abs(three_minute_change) >= settings.impulse_change_threshold_pct * 0.8)
                ):
                    candidates.append((adapter, ticker, one_minute_change))
        pulse_seen.clear()
        pulse_seen.update(current_pulse_symbols)
        latest_tickers = fresh
        ticker_snapshot_by_key = {(ticker["venue"], ticker["symbol"]): ticker for ticker in fresh}
        ticker_by_key = ticker_snapshot_by_key
        adapter_by_venue = {adapter.venue: adapter for adapter in ADAPTERS}
        open_trades = db.list_open_trades()
        position_checks = []
        for trade in open_trades:
            adapter = adapter_by_venue.get(trade["venue"])
            ticker = ticker_by_key.get((trade["venue"], trade["symbol"]))
            if adapter and ticker:
                position_checks.append(
                    (trade, adapter, _evaluate_open_position(client, adapter, trade, ticker, now, semaphore))
                )
        position_results = await asyncio.gather(
            *(check for _, _, check in position_checks),
            return_exceptions=True,
        )
        for (trade, adapter, _), result in zip(position_checks, position_results):
            if isinstance(result, Exception):
                exit_monitor_errors[adapter.venue] = f"{type(result).__name__}: {result}"
        evaluations = [
            _evaluate_candidate(client, adapter, ticker, now, semaphore, one_minute_change)
            for adapter, ticker, one_minute_change in candidates
        ]
        results = await asyncio.gather(*evaluations, return_exceptions=True)
        for (adapter, _, _), result in zip(candidates, results):
            if isinstance(result, Exception):
                candle_errors[adapter.venue] = f"{type(result).__name__}: {result}"
    latest_scan_at = datetime.now(timezone.utc).isoformat()
    latest_scan_duration_ms = round((asyncio.get_running_loop().time() - started) * 1000)
    return fresh


async def scanner_loop():
    while True:
        started = asyncio.get_running_loop().time()
        try:
            await scan_once()
        except Exception:
            logging.exception("Market scan failed")
        elapsed = asyncio.get_running_loop().time() - started
        if elapsed > settings.market_poll_seconds:
            logging.warning(
                "Market scan took %.2fs; target cadence is %ds",
                elapsed,
                settings.market_poll_seconds,
            )
        await asyncio.sleep(max(0.0, settings.market_poll_seconds - elapsed))


def provider_health():
    now = datetime.now(timezone.utc)
    result = []
    for provider in provider_status.values():
        age_seconds = None
        if provider.last_success:
            last_success = datetime.fromisoformat(provider.last_success)
            age_seconds = max(0, int((now - last_success).total_seconds()))
        result.append({
            "venue": provider.venue,
            "last_success": provider.last_success,
            "error": provider.error or candle_errors[provider.venue] or exit_monitor_errors[provider.venue],
            "freshness": "unknown" if age_seconds is None else (
                "stale" if age_seconds > settings.market_poll_seconds * 3 else "fresh"
            ),
            "age_seconds": age_seconds,
        })
    for venue, last_message_at in trend_stream_last_message.items():
        stream_age_seconds = None
        if last_message_at:
            last_message = datetime.fromisoformat(last_message_at)
            stream_age_seconds = max(0, int((now - last_message).total_seconds()))
        result.append({
            "venue": f"{venue}-trades",
            "last_success": last_message_at,
            "error": trend_stream_error[venue],
            "freshness": "unknown" if stream_age_seconds is None else (
                "stale" if stream_age_seconds > 30 else "fresh"
            ),
            "age_seconds": stream_age_seconds,
        })
    return result


def telegram_health():
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return {"configured": False, "status": "not-configured", "error": None}
    return {
        "configured": True,
        "status": "error" if telegram_error else "configured",
        "error": telegram_error,
    }
