# Integration hand-off checklist

- Backend: `backend/`; run `python -m uvicorn app.main:app --app-dir backend --reload --port 8000`; build/check: `python -m pytest backend/tests`; health: `GET /api/health`.
- Frontend: `services/web/`; build `npm --prefix services/web run build`; dev `npm --prefix services/web run dev`; live API seam `src/api/index.ts`. API failures are surfaced in the dashboard and are not replaced with sample alerts.
- Routes: `GET /api/health`, `GET /api/alerts`, `GET /api/market/tickers`, `GET /api/paper-trades`, `POST /api/paper-trades`, `GET /api/sources`.
- Database: SQLite; initialization in `backend/app/db.py`; default `data/alerts.db`; environment `DATABASE_PATH`. Alembic migrations create alert, paper-trade, and persistent cooldown schemas only—no seed data.
- Shared types: frontend-only contracts in `services/web/src/api/types.ts`; no cross-language shared package yet.
- Services: FastAPI local API and React/Vite dashboard; public Binance USDⓈ-M, Bybit Linear, and OKX ticker/candle adapters; long-watch/short-watch market impulse alerts with risk filters; Telegram delivery for generated market alerts when configured. Official announcement polling, OI/funding/basis collection, live on-chain data, and sustained pullback confirmation remain unimplemented; on-chain data is sample-only.
