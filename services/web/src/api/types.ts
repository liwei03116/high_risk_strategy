export type Alert = {
  id: number; created_at: string; symbol: string; direction: string;
  source: string; title: string; explanation: string; status: "active" | "filtered";
  reason_code: string | null; trade_id: number | null; details: Record<string, unknown>;
};
export type Health = {
  status: string; storage: string; telegram_configured: boolean;
  telegram?: { configured: boolean; status: string; error: string | null };
  providers: { venue: string; last_success: string | null; error: string | null; freshness: string }[];
};
export type MarketTicker = {
  venue: string; symbol: string; last_price: number; quote_volume_24h: number;
  change_24h_pct: number; observed_at: string;
};
export type MarketSnapshot = {
  count: number;
  by_venue: Record<string, number>;
  items: MarketTicker[];
  scan: {
    completed_at: string | null;
    duration_ms: number | null;
    target_interval_seconds: number;
    universe: string;
    volume_rank_cutoff: boolean;
  };
};
export type PaperVenue = "binance-usdm" | "bybit-linear" | "okx-swap";
export type PaperTrade = {
  id: number; created_at: string; symbol: string; side: "long" | "short";
  quantity: number; entry_price: number; exit_price: number | null; status: string;
  venue: PaperVenue | null;
};
export type PaperTradeInput = Pick<PaperTrade, "symbol" | "side" | "quantity" | "entry_price"> & { venue: PaperVenue };
export type Cooldown = { symbol: string; detected_at: string; expires_at: string; reason: string };
export type Sources = {
  market: Health["providers"];
  announcements: { source: string; status: string }[];
  onchain: { status: string };
};
