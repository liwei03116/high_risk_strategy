from datetime import datetime, timedelta, timezone
from collections.abc import Sequence
from statistics import median
from zoneinfo import ZoneInfo


def market_impulse(
    symbol: str,
    change_pct: float,
    quote_turnover: float,
    move_threshold_pct: float = 5.0,
    turnover_threshold: float = 500_000.0,
) -> dict | None:
    """3-minute configurable-screening preset; neither direction is a trade instruction."""
    if quote_turnover <= turnover_threshold:
        return None
    if change_pct >= move_threshold_pct:
        direction = "long-watch"
    elif change_pct <= -move_threshold_pct:
        direction = "short-watch"
    else:
        return None
    return {
        "symbol": symbol, "direction": direction, "source": "market",
        "title": f"{symbol} 3-minute impulse",
        "explanation": f"3-minute move {change_pct:.2f}% and quote turnover {quote_turnover:,.0f} USDT exceed screening thresholds.",
        "details": {"change_pct": change_pct, "quote_turnover": quote_turnover, "window": "3m"},
    }


def early_market_impulse(
    symbol: str,
    one_minute_change_pct: float | None,
    candles: list[dict],
    move_threshold_pct: float = 2.0,
    turnover_threshold: float = 100_000.0,
    volume_multiple: float = 3.0,
    now: datetime | None = None,
) -> dict | None:
    if one_minute_change_pct is None or len(candles) < 21:
        return None
    latest = candles[-1]
    if "open_time" in latest:
        now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
        if now_ms - latest["open_time"] > 90_000 or latest["open_time"] > now_ms + 5_000:
            return None
    previous_volumes = [max(0.0, candle["quote_volume"]) for candle in candles[-21:-1]]
    baseline = median(previous_volumes)
    turnover = max(0.0, latest["quote_volume"])
    if baseline <= 0 or turnover <= turnover_threshold or turnover < baseline * volume_multiple:
        return None
    if one_minute_change_pct <= -move_threshold_pct:
        direction = "short-watch"
    elif one_minute_change_pct >= move_threshold_pct:
        direction = "long-watch"
    else:
        return None
    return {
        "symbol": symbol,
        "direction": direction,
        "source": "market",
        "title": f"{symbol} early observation",
        "explanation": (
            f"Early observation: 1-minute move {one_minute_change_pct:.2f}% with "
            f"{turnover:,.0f} USDT turnover ({turnover / baseline:.1f}x the prior "
            "20-minute median). Confirmation remains ±5% over 3 minutes."
        ),
        "details": {
            "tier": "early",
            "change_pct": one_minute_change_pct,
            "quote_turnover": turnover,
            "turnover_baseline_1m": baseline,
            "turnover_multiple": turnover / baseline,
            "window": "1m",
        },
    }


def short_window_trend(
    symbol: str,
    trades: Sequence[tuple[int, float, float, float]],
    now_ms: int,
    window_seconds: int = 15,
    move_threshold_pct: float = 0.5,
    turnover_threshold: float = 50_000.0,
    flow_dominance: float = 0.65,
) -> dict | None:
    points = tuple(trades)
    if len(points) < 2:
        return None
    window_ms = window_seconds * 1000
    baseline_options = [
        (abs((now_ms - timestamp_ms) - window_ms), timestamp_ms, price)
        for timestamp_ms, price, _, _ in points[:-1]
        if window_ms - 5_000 <= now_ms - timestamp_ms <= window_ms + 5_000
    ]
    if not baseline_options:
        return None
    distance, baseline_timestamp, baseline_price = min(baseline_options)
    if distance > 5_000 or baseline_price <= 0:
        return None
    current_price = points[-1][1]
    change_pct = (current_price / baseline_price - 1) * 100
    window_trades = [trade for trade in points if trade[0] > baseline_timestamp]
    buy_turnover = sum(trade[2] for trade in window_trades)
    sell_turnover = sum(trade[3] for trade in window_trades)
    turnover = buy_turnover + sell_turnover
    if turnover < turnover_threshold:
        return None
    if change_pct >= move_threshold_pct:
        direction = "long-watch"
        dominant_flow = buy_turnover
        aggressive_side = "buy"
    elif change_pct <= -move_threshold_pct:
        direction = "short-watch"
        dominant_flow = sell_turnover
        aggressive_side = "sell"
    else:
        return None
    dominance = dominant_flow / turnover
    if dominance < flow_dominance:
        return None
    return {
        "symbol": symbol,
        "direction": direction,
        "source": "market",
        "title": "15-second trend observation",
        "explanation": (
            f"Early trend observation: {window_seconds}-second move {change_pct:.2f}%, "
            f"{turnover:,.0f} USDT traded, and aggressive {aggressive_side} flow "
            f"was {dominance:.0%}. Informational watch only."
        ),
        "details": {
            "tier": "trend",
            "change_pct": change_pct,
            "quote_turnover": turnover,
            "aggressive_side": aggressive_side,
            "flow_dominance": dominance,
            "window": f"{window_seconds}s",
        },
    }


def three_minute_metrics(candles: list[dict], now: datetime | None = None) -> tuple[float, float] | None:
    if len(candles) < 3:
        return None
    bars = candles[-3:]
    if "open_time" in bars[-1]:
        now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
        times = [bar["open_time"] for bar in bars]
        if now_ms - times[-1] > 90_000 or times[-1] > now_ms + 5_000:
            return None
        if any(not 45_000 <= later - earlier <= 90_000 for earlier, later in zip(times, times[1:])):
            return None
    first_open = bars[0]["open"]
    if first_open <= 0:
        return None
    change_pct = (bars[-1]["close"] / first_open - 1) * 100
    turnover = sum(max(0.0, bar["quote_volume"]) for bar in bars)
    return change_pct, turnover


def has_volume_wick_rejection(candles: list[dict], direction: str, multiple: float = 10.0) -> bool:
    if len(candles) < 21 or direction not in ("long-watch", "short-watch"):
        return False
    previous_volumes = [max(0.0, bar["quote_volume"]) for bar in candles[-21:-1]]
    baseline = median(previous_volumes)
    latest = candles[-1]
    if baseline <= 0 or latest["quote_volume"] < baseline * multiple:
        return False
    candle_range = latest["high"] - latest["low"]
    if candle_range <= 0:
        return False
    body = abs(latest["close"] - latest["open"])
    if direction == "long-watch":
        wick = latest["high"] - max(latest["open"], latest["close"])
    else:
        wick = min(latest["open"], latest["close"]) - latest["low"]
    return wick >= max(body * 2, candle_range * 0.5)


def melbourne_low_liquidity(now: datetime | None = None) -> bool:
    local = (now or datetime.now(timezone.utc)).astimezone(ZoneInfo("Australia/Melbourne"))
    return (local.hour, local.minute) >= (7, 0) and (local.hour, local.minute) < (9, 30)


def extreme_pulse_cooldown(
    high_24h: float,
    low_24h: float,
    threshold_pct: float = 35.0,
    now: datetime | None = None,
) -> dict | None:
    if low_24h <= 0 or high_24h <= 0:
        return None
    range_pct = (high_24h / low_24h - 1) * 100
    if range_pct < threshold_pct:
        return None
    detected_at = now or datetime.now(timezone.utc)
    expires = detected_at + timedelta(hours=48)
    return {"active": True, "range_pct": range_pct,
            "reason": f"24-hour high-low range {range_pct:.1f}% reached the {threshold_pct:.1f}% extreme-pulse threshold",
            "expires_at": expires.isoformat()}


def classify_oi(price_change_pct: float, oi_change_pct: float) -> str:
    if oi_change_pct < 10:
        return "neutral"
    if price_change_pct > 0:
        return "long-watch"
    if price_change_pct < 0:
        return "short-watch"
    return "neutral"


def position_profit_pct(side: str, entry_price: float, current_price: float) -> float:
    if entry_price <= 0 or current_price <= 0:
        return 0.0
    if side == "long":
        return (current_price / entry_price - 1) * 100
    return (entry_price - current_price) / entry_price * 100


def trailing_drawdown_pct(side: str, best_price: float, current_price: float) -> float:
    if best_price <= 0 or current_price <= 0:
        return 0.0
    if side == "long":
        return (best_price - current_price) / best_price * 100
    return (current_price - best_price) / best_price * 100


def exit_wick_signal(
    candles: list[dict],
    side: str,
    opened_at: datetime,
    previous_max_quote_volume: float,
    now: datetime,
) -> dict | None:
    """Find a completed, record-volume rejection wick since the paper position opened."""
    now_ms = int(now.timestamp() * 1000)
    opened_ms = int(opened_at.timestamp() * 1000)
    completed = [
        candle for candle in candles
        if candle.get("open_time", 0) >= opened_ms
        and candle.get("open_time", 0) + 60_000 <= now_ms
    ]
    if not completed:
        return None
    latest = completed[-1]
    latest_volume = max(0.0, latest["quote_volume"])
    max_volume = max(
        previous_max_quote_volume,
        *(max(0.0, candle["quote_volume"]) for candle in completed),
    )
    if latest_volume <= 0 or latest_volume < max_volume:
        return None
    candle_range = latest["high"] - latest["low"]
    if candle_range <= 0:
        return None
    body = abs(latest["close"] - latest["open"])
    wick = (
        latest["high"] - max(latest["open"], latest["close"])
        if side == "long"
        else min(latest["open"], latest["close"]) - latest["low"]
    )
    if wick <= 0 or wick <= body * 2:
        return None
    return {
        "candle_open_time": latest["open_time"],
        "wick_size": wick,
        "body_size": body,
        "quote_volume": latest_volume,
        "record_volume_since_entry": True,
    }


def oi_unwind_signal(
    side: str,
    current_price: float,
    best_price: float,
    current_oi: float,
    baseline_price: float,
    baseline_oi: float,
    threshold_pct: float = 5.0,
) -> dict | None:
    if min(current_price, best_price, current_oi, baseline_price, baseline_oi) <= 0:
        return None
    drop_pct = (baseline_oi - current_oi) / baseline_oi * 100
    price_change_pct = (current_price / baseline_price - 1) * 100
    near_favorable_extreme = (
        current_price >= best_price * 0.97
        if side == "long"
        else current_price <= best_price * 1.03
    )
    price_not_reversing = price_change_pct >= -2 if side == "long" else price_change_pct <= 2
    if drop_pct < threshold_pct or not near_favorable_extreme or not price_not_reversing:
        return None
    return {"oi_drop_pct": drop_pct, "price_change_5m_pct": price_change_pct}


def melbourne_turnover_filter(
    quote_turnover_3m: float,
    quote_volume_24h: float,
    now: datetime | None = None,
    multiple: float = 20.0,
) -> dict | None:
    if not melbourne_low_liquidity(now):
        return None
    baseline = max(0.0, quote_volume_24h) / 480
    required = baseline * multiple
    if baseline <= 0 or quote_turnover_3m < required:
        return {
            "filtered": True,
            "reason": "Low-liquidity window (Melbourne 07:00–09:30): 3-minute turnover did not reach the 20x 24-hour average baseline.",
            "baseline_3m": baseline,
            "required_turnover": required,
        }
    return {
        "filtered": False,
        "reason": "Low-liquidity window (Melbourne 07:00–09:30): turnover cleared the 20x 24-hour average baseline.",
        "baseline_3m": baseline,
        "required_turnover": required,
    }
