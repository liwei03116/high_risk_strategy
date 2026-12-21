# Crypto Early-Warning Alerts

Local-first informational monitoring dashboard. Signals are screening alerts, not investment advice or trade instructions. Paper trading only; this project does not submit orders or use exchange account credentials.

## Local development

Requirements: Node.js 20+, Python 3.11+.

1. API: `python -m venv .venv`, activate it, `python -m pip install -r backend/requirements.txt`, then `python -m uvicorn app.main:app --app-dir backend --reload --port 8000`. Startup applies the Alembic SQLite schema migration.
2. Web: `npm --prefix services/web install`, then `npm --prefix services/web run dev`.
3. Open the Vite URL (normally `http://localhost:5173`). API docs: `http://localhost:8000/docs`.

The API stores data in `data/alerts.db` (SQLite). Schema migrations live in `backend/migrations/versions/`; migrations create schema only and do not insert sample rows. To enable Telegram notifications, copy `.env.example` to `.env` in the project root and replace `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` with your own values. The app reads `.env`, not `.env.example`, and loads it from the project root regardless of the launch directory. Restart the API after changing `.env`. When configured, the API sends a startup message and subsequent signal alerts to the configured Telegram chat. Never commit bot tokens; rotate any token that has been exposed.

## Oracle Cloud Ubuntu deployment

For a restricted single-instance deployment using Docker Compose and SSH-tunnel-only dashboard access, see [deploy/oci-ubuntu.md](./deploy/oci-ubuntu.md).

## Integration status and known limitations

- The dashboard reads persisted alerts, public ticker results, provider health, and paper-trade records from the backend. It does not substitute sample alerts when the API fails.
- Binance USDⓈ-M, Bybit Linear, and OKX public ticker adapters scan every returned USDT perpetual pair without a 24-hour-volume ranking cutoff. The dashboard shows per-venue coverage, supports searching/paging the full symbol list, and refreshes the market snapshot every five seconds while the page is visible. A separate 15-second trend-watch layer uses public aggregate-trade WebSockets from all three venues: price must move at least 0.5%, turnover must reach 50,000 USDT, and matching taker buy/sell flow must dominate by at least 65%. Binance streams all markets; Bybit and OKX subscribe to every USDT perpetual in the current ticker universe and refresh their subscriptions every 60 seconds. Alerts are deduplicated per symbol, direction, and exchange for 10 minutes. Stream freshness and errors appear with provider health. OKX contract sizes are converted using public instrument metadata. This layer does not provide listing-announcement or other news-event detection. The REST scanner maintains rolling one- and three-minute price windows and fetches one-minute candles for candidates. Early-observation alerts default to a ±2% one-minute move with current one-minute turnover above 100,000 USDT and 3x the prior 20-minute median. Existing confirmation alerts remain at ±5% over three minutes and more than 500,000 USDT turnover. All tiers are informational watch signals, not trade instructions. REST polling is best effort and subject to external API latency/rate limits.
- Price alerts are suppressed when the absolute 24-hour move is already 15% or more, an extreme 24-hour high/low range has an active persisted 48-hour cooldown, or a 10x volume spike coincides with a direction-opposing long wick. During Melbourne 07:00–09:30 local time, alerts must also pass the 20x turnover check against the pair's 24-hour average three-minute turnover. Signals are informational; retest confirmation is reported as a pending state, not an instruction.
- Filtered candidates are stored with a reason and shown separately from emitted alerts. Active 48-hour cooldowns show their expiry in the dashboard.
- Market-wide entry scanning still does not collect OI, funding, or spot basis. For venue-bound open paper positions only, public OI and one-minute candles are sampled for exit monitoring. Market scanning uses public REST polling and candidate-only candle requests, not a continuous websocket feed; 3–5 second collection is not guaranteed.
- Official Upbit, Bithumb, Binance, and Coinbase listing announcement polling is not implemented; source status explicitly reports `adapter-not-configured`.
- When Telegram bot credentials are configured, generated market alerts are sent through Telegram. Announcement alerts are unavailable until official announcement polling is implemented.
- The on-chain adapter is sample-only and is not polled into generated alerts; its sample wallet labels are unverified.
- Paper-trade records are simulated ledger entries only. No exchange accounts, credentials, or order APIs are present.
- Open paper trades must specify Binance USDⓈ-M, Bybit Linear, or OKX Swap. The scanner can emit paper-position exit warnings for a completed 1-minute reversal wick whose quote volume sets a new record since entry, a 5-minute OI drop of at least 5% while price remains near its favorable extreme, a 3.5% trailing drawdown, and a 20-minute failure to make a new favorable extreme. At +6.5% simulated profit it sends a one-time suggested 60% partial-take-profit alert and, if price later returns to break-even, a reminder to review the remainder. These are alerts only; neither exits nor partial closes are executed.
- OI warnings require at least five minutes of collected OI/price snapshots after monitoring begins. OI API failures are surfaced in provider status and no OI-based exit signal is synthesized.
- Automated proximity to the previous listing day's volume-profile resistance zone is not available because official listing history and volume-profile zone data are not integrated. Manual paper-position close is available and does not transmit orders.
- OI direction classification remains a helper only and does not produce entry signals. Position-exit OI alerts are available only for open paper positions with at least five minutes of fresh provider snapshots. The dashboard's pullback/retest state is informational and is not yet evaluated from a sustained retest series.
- No cloud resources, live trading, exchange credentials, or order APIs are included.

## Checks

- Web production build: `npm --prefix services/web run build`
- API tests: `python -m pytest backend/tests`
