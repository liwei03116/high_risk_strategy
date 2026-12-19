from datetime import datetime, timezone

from app.signals import (
    classify_oi,
    early_market_impulse,
    extreme_pulse_cooldown,
    has_volume_wick_rejection,
    market_impulse,
    melbourne_low_liquidity,
    melbourne_turnover_filter,
    three_minute_metrics,
)


def test_impulse_thresholds_both_directions():
    assert market_impulse("XUSDT", 5, 500001)["direction"] == "long-watch"
    assert market_impulse("XUSDT", -5, 500001)["direction"] == "short-watch"
    assert market_impulse("XUSDT", 5, 500000) is None
    assert market_impulse("XUSDT", 4.99, 900000) is None


def test_oi_alone_is_neutral():
    assert classify_oi(0, 15) == "neutral"
    assert classify_oi(2, 15) == "long-watch"
    assert classify_oi(-2, 15) == "short-watch"


def test_melbourne_local_liquidity_window():
    # 2026-01-15 07:30 in Melbourne (AEDT) = 2026-01-14 20:30 UTC.
    assert melbourne_low_liquidity(datetime(2026, 1, 14, 20, 30, tzinfo=timezone.utc))
    assert not melbourne_low_liquidity(datetime(2026, 1, 14, 23, 0, tzinfo=timezone.utc))


def test_three_minute_metrics_and_symmetric_direction_thresholds():
    candles = [
        {"open": 100.0, "close": 102.0, "quote_volume": 200000.0},
        {"open": 102.0, "close": 104.0, "quote_volume": 200000.0},
        {"open": 104.0, "close": 106.0, "quote_volume": 200000.0},
    ]
    change, turnover = three_minute_metrics(candles)
    assert round(change, 2) == 6.0
    assert turnover == 600000
    assert market_impulse("XUSDT", change, turnover)["direction"] == "long-watch"
    assert market_impulse("XUSDT", -change, turnover)["direction"] == "short-watch"


def test_early_market_impulse_requires_move_and_turnover_acceleration():
    candles = [
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "quote_volume": 20_000.0}
        for _ in range(20)
    ]
    candles.append({
        "open": 100.0, "high": 100.0, "low": 97.8, "close": 97.8, "quote_volume": 100_001.0,
    })

    signal = early_market_impulse("XUSDT", -2.2, candles)

    assert signal is not None
    assert signal["direction"] == "short-watch"
    assert signal["details"]["tier"] == "early"
    assert signal["details"]["turnover_multiple"] > 3
    assert early_market_impulse("XUSDT", -1.9, candles) is None
    candles[-1]["quote_volume"] = 60_001.0
    assert early_market_impulse("XUSDT", -2.2, candles) is None


def test_volume_spike_and_directional_rejection_wick_filter():
    candles = [
        {"open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0, "quote_volume": 1000.0}
        for _ in range(20)
    ]
    candles.append({"open": 100.0, "high": 120.0, "low": 98.0, "close": 102.0, "quote_volume": 12000.0})
    assert has_volume_wick_rejection(candles, "long-watch")
    assert not has_volume_wick_rejection(candles, "short-watch")


def test_extreme_range_cooldown_and_melbourne_turnover_gate():
    now = datetime(2026, 1, 14, 20, 30, tzinfo=timezone.utc)
    cooldown = extreme_pulse_cooldown(140, 100, threshold_pct=35, now=now)
    assert cooldown is not None
    assert cooldown["expires_at"] == "2026-01-16T20:30:00+00:00"
    assert extreme_pulse_cooldown(130, 100, threshold_pct=35, now=now) is None

    filtered = melbourne_turnover_filter(1999, 48000, now)
    assert filtered and filtered["filtered"]
    passed = melbourne_turnover_filter(2000, 48000, now)
    assert passed and not passed["filtered"]
