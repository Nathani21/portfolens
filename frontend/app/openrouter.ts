/** Pure helpers for connecting the visitor's own OpenRouter account (tested in openrouter.test.ts). */

export type OpenRouterStatus = { available: boolean; connected: boolean };
export type ConnectResult = "connected" | "failed";

/** The backend's status reply. Anything unexpected counts as "not available". */
export function parseStatus(body: unknown): OpenRouterStatus {
  const status = (typeof body === "object" && body !== null ? body : {}) as Record<string, unknown>;
  const available = status.available === true;
  return { available, connected: available && status.connected === true };
}

/** How connecting went, from the ?openrouter=... the backend sends the visitor back with. */
export function connectResult(url: string): ConnectResult | null {
  const value = new URL(url).searchParams.get("openrouter");
  return value === "connected" || value === "failed" ? value : null;
}

/** The same address without ?openrouter=..., so a reload doesn't repeat the message. */
export function withoutResult(url: string): string {
  const clean = new URL(url);
  clean.searchParams.delete("openrouter");
  return clean.pathname + clean.search + clean.hash;
}
