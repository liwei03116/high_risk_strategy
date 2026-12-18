import type { Alert, Cooldown, Health, MarketSnapshot, PaperTrade, PaperTradeInput, PaperVenue, Sources } from "./types";

const base = import.meta.env.VITE_API_BASE ?? "http://localhost:8000";
async function request<T>(path: string): Promise<T> {
  const response = await fetch(`${base}${path}`);
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
  return response.json() as Promise<T>;
}
async function send<T>(path: string, value: unknown): Promise<T> {
  const response = await fetch(`${base}${path}`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(value),
  });
  if (!response.ok) throw new Error(`${response.status} ${response.statusText}: ${await response.text()}`);
  return response.json() as Promise<T>;
}
export const api = {
  health: () => request<Health>("/api/health"),
  alerts: () => request<Alert[]>("/api/alerts"),
  cooldowns: () => request<Cooldown[]>("/api/cooldowns"),
  sources: () => request<Sources>("/api/sources"),
  tickers: () => request<MarketSnapshot>("/api/market/tickers"),
  paperTrades: () => request<PaperTrade[]>("/api/paper-trades"),
  createPaperTrade: (trade: PaperTradeInput) => send<{ id: number; status: string; mode: string }>("/api/paper-trades", trade),
  closePaperTrade: (id: number, exit_price: number) => send<{ id: number; status: string; mode: string }>(`/api/paper-trades/${id}/close`, { exit_price }),
  assignPaperVenue: (id: number, venue: PaperVenue) => send<{ id: number; venue: PaperVenue; mode: string }>(`/api/paper-trades/${id}/venue`, { venue }),
};
