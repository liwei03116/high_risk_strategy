# Crypto Early-Warning Alerts — Project Plan (Approved)

**Status:** Approved by the user on 2026-12-17.

## Goal

Build a local-first monitoring application that surfaces observable crypto-market events and configurable early-warning signals. Signals are informational and may be false positives; the application does not promise price prediction or returns.

## Confirmed requirements

- Product: web dashboard plus Telegram notifications.
- Monitor official listing announcements from Upbit, Bithumb, Binance, and Coinbase.
- Monitor multi-exchange perpetual-market data for open interest (OI), funding rates, basis, price, and volume.
- Include explainable long-watch and short-watch signal directions, as well as neutral/event alerts where direction is not supported by the data.
- Include chain exchange-wallet inflow monitoring through a replaceable provider adapter.
- Apply chase-risk filters, including a prior-move threshold, volume/upper-wick checks, and pullback confirmation.
- Support paper trading/simulation only. No live orders or exchange trading credentials.
- Develop and validate locally first; deployment target is undecided.

## MVP scope

1. **Announcement monitoring**
   - Provider adapters for official exchange announcement endpoints/feeds.
   - Match listing-related terms in English and Korean, extract candidate asset symbols where possible, and report source, title, URL, and observed time.
   - Match candidate assets against configured perpetual listings across supported venues.
   - Poll within each source's documented limits; do not promise millisecond delivery.
2. **Market anomaly signals**
   - Normalize price, volume, OI, funding, and basis data through exchange adapters.
   - Scan the full universe of configured USDT perpetual pairs, not a top-volume shortlist. Use each venue's bulk all-ticker endpoint and/or public market stream at a 3–5 second target cadence, respecting documented limits; maintain rolling trade/candle windows for 1- and 3-minute calculations.
   - Add a market-wide impulse alert preset for both directions: 3-minute price change above +5% for long-watch or below -5% for short-watch, with 3-minute quote turnover above 500,000 USDT. These are configurable screening thresholds, not trade instructions.
   - Configurable OI-change windows/thresholds (initial presets: 5/15 minutes and +10%); combine with price movement to distinguish directional position build-up from OI growth without a corresponding price move. OI growth alone remains direction-neutral.
   - Flag configurable funding-rate transitions/spikes and abnormal perpetual-to-spot basis.
   - Treat funding, basis, announcements, and on-chain flows as context/confirmation; do not infer a long or short direction from any single one of these inputs alone.
   - Show data freshness and provider errors alongside signals; do not treat missing data as a normal reading.
3. **On-chain inflow signals**
   - Define an adapter interface for chain transfer data and labeled exchange wallets.
   - Include a sample/mock adapter for local development. Real provider selection, credentials, chain coverage, wallet labels, and provider costs remain open; do not imply that unlabeled or simulated addresses are verified exchange wallets.
4. **Chase-risk filters**
   - Flag signals after a configurable prior move in either direction (initial preset: absolute move of 15%).
   - Flag a short-term volume spike (initial preset: 10x recent average) with a long upper wick for long-watch signals or a long lower wick for short-watch signals.
   - Mark direction-specific retest confirmation (e.g. 5-minute EMA20 or configurable breakout range: support retest for long-watch, resistance/rejection retest for short-watch) as a later confirmation state, not an instruction to trade.
   - Inspect the trailing 24 hours of candles for an extreme pulse (initial configurable range threshold: 35%, adjustable within 30–40%). A qualifying pulse places the pair in a 48-hour cooldown that suppresses price-based rebound/continuation alerts; show the cooldown reason and expiry. Official listing announcements remain visible and are labeled as occurring during cooldown.
   - Use the `Australia/Melbourne` timezone (including daylight-saving changes) for the 07:00–09:30 local low-liquidity window. During that window, mark price/volume alerts as low liquidity and require 3-minute quote turnover to exceed 20x the pair's average 3-minute turnover over 24 hours (24-hour quote volume / 480) before sending a Telegram price alert. Official announcement alerts are not blocked by this filter.
   - Show why a signal was filtered or is awaiting confirmation.
5. **Dashboard, alerts, and simulation**
   - Dashboard for active/recent alerts, source health, data freshness, and per-signal explanations.
   - Telegram notifications for configured signal types; bot token is supplied through local environment configuration and never committed.
   - Paper-trade ledger supports simulated long and short entries/exits only, clearly separated from live exchange activity. Open paper positions are venue-bound and monitored for exit warnings: record-volume reversal wick, 5-minute OI drop (default 5%) while price stays near its favorable extreme, 3.5% trailing drawdown, 20-minute no-new-favorable-extreme time stop, and one-time +6.5% partial-take-profit suggestion (60%) with break-even protection reminder.
   - Exit warnings and manual paper-position close are informational/manual only; the system never submits live orders or auto-closes a simulation.
   - Settings for enabled sources, assets/venues, thresholds, and notification preferences.

## Proposed implementation

- Frontend: React + TypeScript + Vite.
- Backend: Python + FastAPI, with provider adapters and a background polling/signal-evaluation service.
- Local persistence: SQLite for alert history and paper-trade records; keep storage access behind a repository boundary so a future Azure deployment can use a managed database.
- Local development uses sample data for providers that need credentials. No paid services or cloud resources are provisioned in the MVP.
- Keep secrets in environment variables/local ignored configuration; provide an example configuration containing placeholders only.

## Out of scope

- Live trading, exchange account access, custody, or order placement.
- Claims that OI/chain activity proves insider knowledge or predicts a listing/price move.
- Guaranteed announcement latency or complete coverage of private/unpublished exchange data.
- Selecting or purchasing a paid on-chain data plan.
- Production Azure deployment, historical backtesting, and investment recommendations.

## Acceptance criteria

- Local setup starts the web app and API with documented commands.
- Sample events can exercise all four signal dimensions without external credentials.
- Announcement and market provider failures are visible in health/status output and do not generate success-shaped signals.
- A listing candidate is shown with its source link and can be marked as matched/unmatched against configured perpetual venues.
- The full configured USDT perpetual universe is scanned without a top-volume cutoff; a sample pair crossing both 3-minute impulse thresholds triggers an explainable alert, while pairs below either threshold do not.
- Equivalent positive and negative 3-minute moves can produce long-watch and short-watch alerts respectively; neutral OI build-up, announcement, or chain-flow events remain neutral unless independent price evidence supports a direction.
- The market scanner targets a 3–5 second update cadence where provider capabilities and rate limits allow, and reports when data is stale or that cadence cannot be met.
- The 24-hour high/low ticker range detects the configured extreme-pulse threshold, suppresses price-based alerts for 48 hours, and leaves official listing announcements visible with a cooldown label.
- Low-liquidity handling follows Melbourne local time across daylight-saving changes; price alerts in the window require the configured 20x turnover test against the 24-hour average and include the low-liquidity marker.
- Configurable thresholds produce explainable signal states, including filtered and awaiting-pullback states.
- Directional alerts identify their evidence and risk filters; long and short simulations are recorded separately and neither can submit exchange orders.
- Venue-bound open paper positions produce explainable exit alerts from available public candles/OI. Missing or stale OI is surfaced as a provider error and cannot produce an OI-based exit alert.
- Telegram notifications work when a user configures a bot token and destination; missing credentials are reported clearly.
- Paper-trade records are visibly simulated and cannot invoke exchange order APIs.
- Tests cover symbol matching, threshold boundaries, chase-risk filtering, provider failures, and paper-trade isolation.

## Assumptions and open items

- Initial perpetual-market support is multi-exchange, implemented incrementally through public-data adapters. Exact venues and their available public metrics must be verified during implementation.
- Full-market scanning depends on the selected venue exposing a suitable bulk ticker or public stream; exact 3–5 second freshness is best-effort and must not bypass venue rate limits.
- Announcement APIs/feeds and rate limits may change; each provider must expose health and last-success timestamps.
- The on-chain adapter is sample-only until a real provider and supported networks are selected.
- Signal thresholds are initial configurable defaults, not validated trading rules.
- Telegram is the requested external notification channel; the user supplies bot credentials.
