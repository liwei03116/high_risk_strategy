import asyncio
from collections import Counter
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import db
from .config import settings
from .services import provider_health, scanner_loop, telegram_health


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.initialize()
    import app.services as services
    async with httpx.AsyncClient() as client:
        await services.notify_telegram_startup(client)
    services.scanner_task = asyncio.create_task(scanner_loop())
    services.trend_stream_task = asyncio.create_task(services.trend_stream_loop())
    try:
        yield
    finally:
        for task in (services.scanner_task, services.trend_stream_task):
            if task:
                task.cancel()
        for task in (services.scanner_task, services.trend_stream_task):
            if task:
                with suppress(asyncio.CancelledError):
                    await task


app = FastAPI(title="Crypto Early-Warning Alerts API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[x.strip() for x in settings.cors_origins.split(",")],
    allow_methods=["*"], allow_headers=["*"],
)


class TradeIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)
    side: str
    quantity: float = Field(gt=0)
    entry_price: float = Field(gt=0)
    venue: Literal["binance-usdm", "bybit-linear", "okx-swap"]


class PaperCloseIn(BaseModel):
    exit_price: float = Field(gt=0)


class PaperVenueIn(BaseModel):
    venue: Literal["binance-usdm", "bybit-linear", "okx-swap"]


@app.get("/api/health")
def health():
    return {"status": "ok", "storage": "sqlite", "telegram_configured": bool(
        settings.telegram_bot_token and settings.telegram_chat_id), "telegram": telegram_health(),
        "providers": provider_health()}


@app.get("/api/alerts")
def alerts(limit: int = 100):
    return db.list_alerts(max(1, min(limit, 500)))


@app.get("/api/cooldowns")
def cooldowns():
    return db.list_active_cooldowns(datetime.now(timezone.utc))


@app.get("/api/market/tickers")
def tickers():
    import app.services as services
    return {
        "count": len(services.latest_tickers),
        "by_venue": dict(Counter(item["venue"] for item in services.latest_tickers)),
        "items": services.latest_tickers,
        "scan": {
            "completed_at": services.latest_scan_at,
            "duration_ms": services.latest_scan_duration_ms,
            "target_interval_seconds": settings.market_poll_seconds,
            "universe": "all active USDT perpetual pairs returned by configured providers",
            "volume_rank_cutoff": False,
        },
    }


@app.get("/api/paper-trades")
def paper_trades():
    return db.list_trades()


@app.post("/api/paper-trades", status_code=201)
def create_paper_trade(item: TradeIn):
    if item.side not in ("long", "short"):
        raise HTTPException(422, "side must be long or short")
    trade_id = db.create_trade({"created_at": datetime.now(timezone.utc).isoformat(),
                                "symbol": item.symbol.upper(), "side": item.side,
                                "quantity": item.quantity, "entry_price": item.entry_price,
                                "venue": item.venue})
    return {"id": trade_id, "status": "open", "mode": "paper-only"}


@app.post("/api/paper-trades/{trade_id}/close")
def close_paper_trade(trade_id: int, item: PaperCloseIn):
    if not db.close_trade(trade_id, item.exit_price):
        raise HTTPException(404, "Open paper trade not found")
    return {"id": trade_id, "status": "closed", "mode": "paper-only"}


@app.post("/api/paper-trades/{trade_id}/venue")
def assign_paper_trade_venue(trade_id: int, item: PaperVenueIn):
    if not db.assign_trade_venue(trade_id, item.venue):
        raise HTTPException(404, "Open paper trade without a venue not found")
    return {"id": trade_id, "venue": item.venue, "mode": "paper-only"}


@app.get("/api/sources")
def sources():
    return {"market": provider_health(), "announcements": [
        {"source": name, "status": "adapter-not-configured"} for name in ("Upbit", "Bithumb", "Binance", "Coinbase")
    ], "onchain": {"status": "sample-adapter-only"}}
