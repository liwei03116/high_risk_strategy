import { FormEvent, useEffect, useMemo, useState } from "react";
import { Activity, Bell, CircleHelp, RadioTower, RefreshCw, ShieldCheck, Waves } from "lucide-react";
import { api } from "./api";
import type { Alert, Cooldown, Health, MarketTicker, PaperTrade, PaperVenue, Sources } from "./api/types";

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [cooldowns, setCooldowns] = useState<Cooldown[]>([]);
  const [tickers, setTickers] = useState<MarketTicker[]>([]);
  const [tickerCounts, setTickerCounts] = useState<Record<string, number>>({});
  const [tickerScan, setTickerScan] = useState<{ completed_at: string | null; duration_ms: number | null; target_interval_seconds: number; volume_rank_cutoff: boolean } | null>(null);
  const [tickerSearch, setTickerSearch] = useState("");
  const [tickerVenue, setTickerVenue] = useState("all");
  const [tickerPage, setTickerPage] = useState(0);
  const [trades, setTrades] = useState<PaperTrade[]>([]);
  const [sources, setSources] = useState<Sources | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [tradeMessage, setTradeMessage] = useState("");
  const [legacyVenues, setLegacyVenues] = useState<Record<number, PaperVenue>>({});
  async function refresh() {
    setBusy(true);
    try {
      const [h, a, c, t, p, s] = await Promise.all([api.health(), api.alerts(), api.cooldowns(), api.tickers(), api.paperTrades(), api.sources()]);
      setHealth(h); setAlerts(a); setCooldowns(c); setTickers(t.items); setTickerCounts(t.by_venue); setTickerScan(t.scan); setTrades(p); setSources(s); setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "API unavailable");
    } finally { setBusy(false); }
  }
  async function submitTrade(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    try {
      await api.createPaperTrade({
        symbol: String(form.get("symbol")).trim().toUpperCase(),
        side: String(form.get("side")) as "long" | "short",
        quantity: Number(form.get("quantity")),
        entry_price: Number(form.get("entry_price")),
        venue: String(form.get("venue")) as PaperVenue,
      });
      setTradeMessage("Paper simulation recorded.");
      element.reset();
      await refresh();
    } catch (e) {
      setTradeMessage(e instanceof Error ? e.message : "Could not record paper trade.");
    }
  }
  async function closePaperTrade(trade: PaperTrade) {
    const ticker = tickers.find((item) => item.venue === trade.venue && item.symbol === trade.symbol);
    if (!ticker) {
      setTradeMessage(`No current ticker for ${trade.symbol} on ${trade.venue ?? "unknown venue"}.`);
      return;
    }
    try {
      await api.closePaperTrade(trade.id, ticker.last_price);
      setTradeMessage(`Paper position ${trade.symbol} marked closed at ${ticker.last_price}.`);
      await refresh();
    } catch (e) {
      setTradeMessage(e instanceof Error ? e.message : "Could not close paper position.");
    }
  }
  async function assignPaperVenue(trade: PaperTrade) {
    const venue = legacyVenues[trade.id] ?? "binance-usdm";
    try {
      await api.assignPaperVenue(trade.id, venue);
      setTradeMessage(`${trade.symbol} is now monitored on ${venue}.`);
      await refresh();
    } catch (e) {
      setTradeMessage(e instanceof Error ? e.message : "Could not assign paper position venue.");
    }
  }
  useEffect(() => {
    void refresh();
    const id = window.setInterval(() => void refresh(), 15000);
    const marketId = window.setInterval(() => {
      if (document.visibilityState === "visible") {
        void api.tickers().then((snapshot) => {
          setTickers(snapshot.items);
          setTickerCounts(snapshot.by_venue);
          setTickerScan(snapshot.scan);
        }).catch((e: unknown) => setError(e instanceof Error ? e.message : "Market API unavailable"));
      }
    }, 5000);
    return () => { clearInterval(id); clearInterval(marketId); };
  }, []);
  const providers = health?.providers ?? [];
  const visibleTickers = useMemo(() => tickers.filter((ticker) =>
    (tickerVenue === "all" || ticker.venue === tickerVenue)
    && ticker.symbol.toLowerCase().includes(tickerSearch.trim().toLowerCase())
  ), [tickers, tickerSearch, tickerVenue]);
  const tickerPageSize = 25;
  const tickerPageCount = Math.ceil(visibleTickers.length / tickerPageSize);
  const tickerPageItems = visibleTickers.slice(tickerPage * tickerPageSize, (tickerPage + 1) * tickerPageSize);
  const visibleTrades = [...trades.filter((trade) => trade.status === "open"), ...trades.filter((trade) => trade.status !== "open").slice(0, 5)];
  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-icon"><Waves size={19}/></div><div><b>MARKET WATCH</b><small>EARLY WARNING</small></div></div>
      <div className="nav-label">WORKSPACE</div>
      <div className="nav-item active"><Activity size={17}/> Overview</div>
      <div className="nav-item"><Bell size={17}/> Signals <span className="nav-count">{alerts.length}</span></div>
      <div className="nav-item"><RadioTower size={17}/> Providers</div>
      <div className="sidebar-bottom"><ShieldCheck size={16}/> <span>Paper mode only<br/><small>No orders or exchange accounts</small></span></div>
    </aside>
    <main>
      <header><div><div className="eyebrow">MARKET INTELLIGENCE / OVERVIEW</div><h1>Early-warning dashboard</h1></div>
        <button className="refresh" onClick={() => void refresh()} disabled={busy}><RefreshCw size={15} className={busy ? "spin" : ""}/> Refresh</button></header>
      <div className="notice"><CircleHelp size={17}/><span>Screening signals can be false positives. They are informational only—not predictions or trade instructions.</span></div>
      {error && <div className="warning">Live API data unavailable ({error}). Displayed values may be stale; no sample data is substituted.</div>}
      <section className="stats">
        <article className="stat"><label>RECENT SIGNAL EVENTS</label><strong>{alerts.length}</strong><small>Active and filtered informational signals</small></article>
        <article className="stat"><label>MARKET PROVIDERS</label><strong>{providers.length || "—"}</strong><small>{providers.filter(p => p.last_success && !p.error).length} reporting healthy</small></article>
        <article className="stat"><label>TELEGRAM</label><strong className="small-value">{health?.telegram?.status === "error" ? "Delivery error" : health?.telegram_configured ? "Configured" : "Not configured"}</strong><small>{health?.telegram?.error || "Market alerts only · local environment setting"}</small></article>
      </section>
      <div className="content-grid">
        <section className="panel alerts-panel"><div className="panel-head"><div><h2>Recent signals</h2><p>Explainable events from configured providers</p></div><span className="live-tag"><i/> LOCAL</span></div>
          <div className="table-head"><span>ASSET / EVENT</span><span>DIRECTION</span><span>SOURCE</span><span>OBSERVED</span></div>
          {alerts.map(a => <div className="alert-row" key={a.id}><div><b>{a.symbol}</b><small>{a.title}<br/>{a.explanation}{typeof a.details.confirmation === "string" && <><br/>State: {a.details.confirmation}</>}</small></div><span className={`badge ${a.status === "filtered" ? "filtered" : a.direction}`}>{a.status === "filtered" ? "filtered" : a.direction}</span><span className="source">{a.source}</span><time>{new Date(a.created_at).toLocaleTimeString()}</time></div>)}
          {!alerts.length && <div className="empty">{error ? "Alerts unavailable until the API responds." : "No persisted alerts. Provider errors and freshness are shown at right."}</div>}
        </section>
        <section className="panel health-panel"><div className="panel-head"><div><h2>Source health</h2><p>Public market data · best-effort freshness</p></div></div>
          {providers.map(p => <div className="provider" key={p.venue}><span className={`dot ${p.error ? "bad" : p.last_success ? "good" : ""}`}/><div><b>{p.venue}</b><small>{p.error || (p.last_success ? `Last success ${new Date(p.last_success).toLocaleTimeString()}` : "Waiting for first poll")}</small></div></div>)}
          {!providers.length && <div className="empty">Connect to the local API to view providers.</div>}
          {sources?.announcements.map((item) => <div className="provider" key={item.source}>
            <span className="dot"/><div><b>{item.source} announcements</b><small>{item.status}</small></div>
          </div>)}
          {sources?.onchain && <div className="provider"><span className="dot"/><div><b>On-chain flows</b><small>{sources.onchain.status}</small></div></div>}
          {cooldowns.length > 0 && <><div className="health-foot">Active 48-hour cooldowns ({cooldowns.length})</div>
            {cooldowns.slice(0, 8).map((item) => <div className="provider" key={item.symbol}>
              <span className="dot bad"/><div><b>{item.symbol}</b><small>{item.reason}<br/>Expires {new Date(item.expires_at).toLocaleString()}</small></div>
            </div>)}
          </>}
          <div className="health-foot">Ticker polling targets 3–5 seconds where venue limits permit. This endpoint does not imply 3-minute signal history is available.</div>
        </section>
      </div>
      <section className="panel market-panel">
        <div className="panel-head"><div><h2>Full-market scanner</h2><p>{tickers.length.toLocaleString()} USDT perpetual pairs scanned · no 24h-volume ranking cutoff · refreshed every 5 seconds in this view</p></div>
          <span className="live-tag"><i/> ALL SYMBOLS</span></div>
        <div className="market-controls">
          <input value={tickerSearch} onChange={(event) => { setTickerSearch(event.target.value); setTickerPage(0); }} placeholder="Search any symbol, e.g. PEPEUSDT" aria-label="Search all market symbols"/>
          <select value={tickerVenue} onChange={(event) => { setTickerVenue(event.target.value); setTickerPage(0); }} aria-label="Filter by exchange">
            <option value="all">All venues</option>
            {Object.keys(tickerCounts).sort().map((venue) => <option value={venue} key={venue}>{venue} ({tickerCounts[venue]})</option>)}
          </select>
        </div>
        <div className="universe-meta">
          <span>{Object.entries(tickerCounts).map(([venue, count]) => `${venue}: ${count.toLocaleString()}`).join(" · ") || "Waiting for first full scan"}</span>
          <span>{tickerScan?.completed_at ? `Last scan ${new Date(tickerScan.completed_at).toLocaleTimeString()}${tickerScan.duration_ms === null ? "" : ` · ${tickerScan.duration_ms} ms`}` : "Scan status unavailable"}</span>
        </div>
        <div className="table-head market-head"><span>SYMBOL</span><span>VENUE</span><span>LAST</span><span>24H CHANGE</span></div>
        {tickerPageItems.map((ticker) => <div className="alert-row market-row" key={`${ticker.venue}:${ticker.symbol}`}>
          <b>{ticker.symbol}</b><span className="source">{ticker.venue}</span>
          <span>{ticker.last_price}</span><span className={ticker.change_24h_pct >= 0 ? "positive" : "negative"}>{ticker.change_24h_pct.toFixed(2)}%</span>
        </div>)}
        {visibleTickers.length > 0 && <div className="market-pagination">
          <span>{visibleTickers.length.toLocaleString()} matches · page {tickerPage + 1} of {tickerPageCount}</span>
          <div><button className="refresh" disabled={tickerPage === 0} onClick={() => setTickerPage((page) => Math.max(0, page - 1))}>Previous</button>
            <button className="refresh" disabled={tickerPage + 1 >= tickerPageCount} onClick={() => setTickerPage((page) => Math.min(tickerPageCount - 1, page + 1))}>Next</button></div>
        </div>}
        {!visibleTickers.length && tickers.length > 0 && <div className="empty">No symbols match the current search.</div>}
        {!tickers.length && <div className="empty">No live tickers returned. Provider errors are not replaced with sample values.</div>}
      </section>
      <section className="panel paper-panel">
        <div className="panel-head"><div><h2>Paper-trade ledger</h2><p>Venue-bound open simulations receive exit warnings. Alerts are manual-review only; no exchange orders are submitted.</p></div></div>
        <form className="trade-form" onSubmit={(event) => void submitTrade(event)}>
          <input name="symbol" required maxLength={40} placeholder="BTCUSDT" aria-label="Symbol"/>
          <select name="venue" aria-label="Exchange"><option value="binance-usdm">Binance USDⓈ-M</option><option value="bybit-linear">Bybit Linear</option><option value="okx-swap">OKX Swap</option></select>
          <select name="side" aria-label="Side"><option value="long">Long</option><option value="short">Short</option></select>
          <input name="quantity" type="number" step="any" min="0.00000001" required placeholder="Quantity" aria-label="Quantity"/>
          <input name="entry_price" type="number" step="any" min="0.00000001" required placeholder="Entry price" aria-label="Entry price"/>
          <button className="refresh" type="submit">Record simulation</button>
        </form>
        {tradeMessage && <p className="trade-message">{tradeMessage}</p>}
        {visibleTrades.map((trade) => <div className="trade-row" key={trade.id}>
          <b>{trade.symbol}</b><span>{trade.venue ?? "venue missing"} · {trade.side} · {trade.quantity} @ {trade.entry_price}</span>
          <small>{trade.status} · simulated</small>
          {trade.status === "open" && trade.venue && <button className="refresh" onClick={() => void closePaperTrade(trade)}>Mark closed</button>}
          {trade.status === "open" && !trade.venue && <>
            <select aria-label={`Exchange for ${trade.symbol}`} value={legacyVenues[trade.id] ?? "binance-usdm"}
              onChange={(event) => setLegacyVenues((current) => ({ ...current, [trade.id]: event.target.value as PaperVenue }))}>
              <option value="binance-usdm">Binance USDⓈ-M</option><option value="bybit-linear">Bybit Linear</option><option value="okx-swap">OKX Swap</option>
            </select>
            <button className="refresh" onClick={() => void assignPaperVenue(trade)}>Assign venue</button>
          </>}
        </div>)}
        {!trades.length && !error && <div className="empty">No paper simulations recorded.</div>}
      </section>
      <footer>Local-first · SQLite · Public market data only <span>Melbourne liquidity window: 07:00–09:30</span></footer>
    </main>
  </div>;
}
