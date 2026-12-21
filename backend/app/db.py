import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

from .config import settings


def _db_path() -> Path:
    path = Path(settings.database_path)
    if not path.is_absolute():
        path = Path(__file__).resolve().parents[2] / path
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    db = sqlite3.connect(_db_path())
    db.row_factory = sqlite3.Row
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def initialize() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.upgrade(config, "head")


def insert_alert(item: dict[str, Any]) -> int:
    with connect() as db:
        cur = db.execute(
            """
            INSERT INTO alerts(
                created_at,symbol,direction,source,title,explanation,details,status,reason_code,trade_id
            ) VALUES(?,?,?,?,?,?,?,?,?,?)
            """,
            (item["created_at"], item["symbol"], item["direction"], item["source"],
             item["title"], item["explanation"], json.dumps(item.get("details", {})),
             item.get("status", "active"), item.get("reason_code"), item.get("trade_id")),
        )
        return int(cur.lastrowid)


def list_alerts(limit: int = 100) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item["details"])
        result.append(item)
    return result


def create_trade(item: dict[str, Any]) -> int:
    with connect() as db:
        cur = db.execute(
            """
            INSERT INTO paper_trades(
                created_at,symbol,side,quantity,entry_price,venue,best_price,best_price_at
            ) VALUES(?,?,?,?,?,?,?,?)
            """,
            (
                item["created_at"], item["symbol"], item["side"], item["quantity"],
                item["entry_price"], item["venue"], item["entry_price"], item["created_at"],
            ),
        )
        return int(cur.lastrowid)


def list_trades() -> list[dict[str, Any]]:
    with connect() as db:
        return [dict(row) for row in db.execute("SELECT * FROM paper_trades ORDER BY id DESC")]


def list_open_trades() -> list[dict[str, Any]]:
    with connect() as db:
        return [
            dict(row)
            for row in db.execute(
                "SELECT * FROM paper_trades WHERE status='open' AND venue IS NOT NULL ORDER BY id"
            )
        ]


def update_trade_monitoring(
    trade_id: int,
    best_price: float,
    best_price_at: str,
    max_quote_volume: float,
) -> None:
    with connect() as db:
        db.execute(
            """
            UPDATE paper_trades
            SET best_price=?, best_price_at=?, max_quote_volume=?
            WHERE id=? AND status='open'
            """,
            (best_price, best_price_at, max_quote_volume, trade_id),
        )


def mark_partial_tp_alerted(trade_id: int, timestamp: str) -> bool:
    with connect() as db:
        cursor = db.execute(
            """
            UPDATE paper_trades SET partial_tp_alerted_at=?
            WHERE id=? AND status='open' AND partial_tp_alerted_at IS NULL
            """,
            (timestamp, trade_id),
        )
    return cursor.rowcount == 1


def close_trade(trade_id: int, exit_price: float) -> bool:
    with connect() as db:
        cursor = db.execute(
            "UPDATE paper_trades SET status='closed', exit_price=? WHERE id=? AND status='open'",
            (exit_price, trade_id),
        )
    return cursor.rowcount == 1


def assign_trade_venue(trade_id: int, venue: str) -> bool:
    with connect() as db:
        cursor = db.execute(
            "UPDATE paper_trades SET venue=? WHERE id=? AND status='open' AND venue IS NULL",
            (venue, trade_id),
        )
    return cursor.rowcount == 1


def latest_position_snapshot(trade_id: int) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            """
            SELECT observed_at, price, open_interest FROM position_market_snapshots
            WHERE trade_id=? ORDER BY observed_at DESC LIMIT 1
            """,
            (trade_id,),
        ).fetchone()
    return dict(row) if row else None


def position_snapshot_before(trade_id: int, timestamp: str) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            """
            SELECT observed_at, price, open_interest FROM position_market_snapshots
            WHERE trade_id=? AND observed_at<=? ORDER BY observed_at DESC LIMIT 1
            """,
            (trade_id, timestamp),
        ).fetchone()
    return dict(row) if row else None


def insert_position_snapshot(trade_id: int, observed_at: str, price: float, open_interest: float) -> None:
    with connect() as db:
        db.execute(
            """
            INSERT INTO position_market_snapshots(trade_id,observed_at,price,open_interest)
            VALUES(?,?,?,?)
            """,
            (trade_id, observed_at, price, open_interest),
        )
        db.execute(
            "DELETE FROM position_market_snapshots WHERE trade_id=? AND observed_at<?",
            (trade_id, (datetime.fromisoformat(observed_at) - timedelta(hours=1)).isoformat()),
        )


def has_recent_trade_exit_alert(trade_id: int, reason_code: str, since: datetime) -> bool:
    with connect() as db:
        row = db.execute(
            """
            SELECT 1 FROM alerts
            WHERE trade_id=? AND source='position-exit' AND reason_code=? AND created_at>=?
            LIMIT 1
            """,
            (trade_id, reason_code, since.isoformat()),
        ).fetchone()
    return row is not None


def ensure_cooldown(symbol: str, detected_at: str, expires_at: str, reason: str) -> None:
    with connect() as db:
        db.execute(
            """
            INSERT INTO symbol_cooldowns(symbol,detected_at,expires_at,reason) VALUES(?,?,?,?)
            ON CONFLICT(symbol) DO UPDATE SET
                detected_at=excluded.detected_at,
                expires_at=excluded.expires_at,
                reason=excluded.reason
            WHERE symbol_cooldowns.expires_at<=excluded.detected_at
            """,
            (symbol, detected_at, expires_at, reason),
        )


def get_active_cooldown(symbol: str, now: datetime) -> dict[str, Any] | None:
    with connect() as db:
        row = db.execute(
            "SELECT symbol,detected_at,expires_at,reason FROM symbol_cooldowns WHERE symbol=? AND expires_at>?",
            (symbol, now.isoformat()),
        ).fetchone()
    return dict(row) if row else None


def list_active_cooldowns(now: datetime) -> list[dict[str, Any]]:
    with connect() as db:
        rows = db.execute(
            "SELECT symbol,detected_at,expires_at,reason FROM symbol_cooldowns WHERE expires_at>? ORDER BY expires_at",
            (now.isoformat(),),
        ).fetchall()
    return [dict(row) for row in rows]


def has_recent_alert(symbol: str, direction: str, since: datetime) -> bool:
    with connect() as db:
        row = db.execute(
            """
            SELECT 1 FROM alerts
            WHERE symbol=? AND direction=? AND source='market' AND status='active'
              AND COALESCE(reason_code, '') NOT IN ('early-observation', 'trend-observation')
              AND created_at>=?
            LIMIT 1
            """,
            (symbol, direction, since.isoformat()),
        ).fetchone()
    return row is not None


def has_recent_early_alert(symbol: str, direction: str, since: datetime) -> bool:
    with connect() as db:
        row = db.execute(
            """
            SELECT 1 FROM alerts
            WHERE symbol=? AND direction=? AND source='market' AND status='active'
              AND reason_code='early-observation' AND created_at>=?
            LIMIT 1
            """,
            (symbol, direction, since.isoformat()),
        ).fetchone()
    return row is not None


def has_recent_trend_alert(
    symbol: str,
    direction: str,
    since: datetime,
    venue: str | None = None,
) -> bool:
    with connect() as db:
        if venue is None:
            row = db.execute(
                """
                SELECT 1 FROM alerts
                WHERE symbol=? AND direction=? AND source='market' AND status='active'
                  AND reason_code='trend-observation' AND created_at>=?
                LIMIT 1
                """,
                (symbol, direction, since.isoformat()),
            ).fetchone()
        else:
            row = db.execute(
                """
                SELECT 1 FROM alerts
                WHERE symbol=? AND direction=? AND source='market' AND status='active'
                  AND reason_code='trend-observation' AND created_at>=?
                  AND json_extract(details, '$.venue')=?
                LIMIT 1
                """,
                (symbol, direction, since.isoformat(), venue),
            ).fetchone()
    return row is not None


def has_recent_filtered_alert(
    symbol: str,
    direction: str,
    reason_code: str,
    since: datetime,
) -> bool:
    with connect() as db:
        row = db.execute(
            """
            SELECT 1 FROM alerts
            WHERE symbol=? AND direction=? AND status='filtered' AND reason_code=? AND created_at>=?
            LIMIT 1
            """,
            (symbol, direction, reason_code, since.isoformat()),
        ).fetchone()
    return row is not None
