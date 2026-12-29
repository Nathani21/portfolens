"use client";

import Link from "next/link";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { A2uiSurface, MarkdownContext } from "@a2ui/react";
import { renderMarkdown } from "@a2ui/markdown-it";
import { MessageProcessor } from "@a2ui/web_core";
import AskBox from "./ask-box";
import { portfolensCatalog } from "./catalog";
import HoldingsPanel from "./holdings-panel";
import Logo from "./logo";
import OpenRouterConnect from "./openrouter-connect";
import { suggestionsFor, type Holding } from "./holdings";
import { getHoldings, getServerHoldings, setHoldings, subscribeHoldings } from "./holdings-store";

// Must match the surface ids in backend/ui_builders.py.
const ANSWER_SURFACE_ID = "portfolio_answer";
const DASHBOARD_SURFACE_ID = "portfolio_dashboard";

// Prices are cached for 60 seconds on the backend, so refreshing faster gains nothing.
const REFRESH_MS = 60_000;

/** POST JSON to our API. Errors carry the backend's message when it sent one. */
async function postJson(path: string, payload: object) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new Error(detail ?? `The API returned ${response.status}.`);
  }
  return body;
}

type LoadState =
  | { kind: "loading" }
  | { kind: "ready" }
  | { kind: "error"; message: string };

/**
 * Fetches the dashboard's A2UI messages from the backend and renders every surface.
 *
 * The backend only describes the UI; @a2ui/react draws it with our catalog
 * (basic components plus Portfolens components such as Change).
 */
export default function Dashboard() {
  const [processor] = useState(() => new MessageProcessor([portfolensCatalog]));
  const [surfaces, setSurfaces] = useState(() =>
    Array.from(processor.model.surfacesMap.values()),
  );
  const [load, setLoad] = useState<LoadState>({ kind: "loading" });
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);
  const [fallbackNote, setFallbackNote] = useState<string | null>(null);
  // Counts questions. A reply only counts if no newer question (or
  // "Show full dashboard") happened while it was on its way.
  const latestRequest = useRef(0);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const [refreshFailed, setRefreshFailed] = useState(false);
  // The visitor's own holdings, saved in this browser (holdings-store.ts):
  // undefined until read (the server can't see localStorage), then the list,
  // or null for the demo portfolio.
  const holdings = useSyncExternalStore<Holding[] | null | undefined>(
    subscribeHoldings,
    getHoldings,
    getServerHoldings,
  );
  const holdingsLoaded = holdings !== undefined;
  // The refresh timer and ask() read the latest holdings without restarting.
  const holdingsRef = useRef<Holding[] | null>(null);

  useEffect(() => {
    holdingsRef.current = holdings ?? null;
  }, [holdings]);

  // Keep the surface list in sync with the processor.
  useEffect(() => {
    const sync = () =>
      setSurfaces(Array.from(processor.model.surfacesMap.values()));
    const createdSub = processor.onSurfaceCreated(sync);
    const deletedSub = processor.onSurfaceDeleted(sync);
    return () => {
      createdSub.unsubscribe();
      deletedSub.unsubscribe();
    };
  }, [processor]);

  // Draw the dashboard, and again whenever the holdings change. In development
  // React runs effects twice; the `cancelled` flag makes sure only one
  // createSurface reaches the processor.
  useEffect(() => {
    if (!holdingsLoaded) return;
    let cancelled = false;

    async function loadDashboard() {
      try {
        const body = await postJson("/api/dashboard", { holdings });
        if (cancelled) return;
        // changeHoldings already cleared the old list's surfaces; this also
        // covers the first load and React's double effect in development.
        const stale = [DASHBOARD_SURFACE_ID, ANSWER_SURFACE_ID]
          .filter((id) => processor.model.surfacesMap.has(id))
          .map((id) => ({ version: "1.0" as const, deleteSurface: { surfaceId: id } }));
        processor.processMessages([...stale, ...body.messages]);
        setLoad({ kind: "ready" });
        setUpdatedAt(new Date());
        setRefreshFailed(false);
      } catch (error) {
        if (cancelled) return;
        const message =
          error instanceof Error ? error.message : "Something went wrong.";
        setLoad({ kind: "error", message });
      }
    }

    loadDashboard();
    return () => {
      cancelled = true;
    };
  }, [processor, holdings, holdingsLoaded]);

  // Refresh the dashboard's numbers every minute while the tab is visible.
  // Only the data model is replaced, so the layout doesn't jump.
  useEffect(() => {
    if (load.kind !== "ready") return;
    let cancelled = false;
    // The timer and the tab-visible listener can overlap, so number each
    // refresh and only let the newest one write (same idea as ask()).
    let latestRefresh = 0;

    async function refresh() {
      if (document.hidden) return;
      if (!processor.model.surfacesMap.has(DASHBOARD_SURFACE_ID)) return;
      const refreshId = ++latestRefresh;
      const isCurrent = () => !cancelled && refreshId === latestRefresh;
      try {
        const body = await postJson("/api/dashboard/update", { holdings: holdingsRef.current });
        if (!isCurrent()) return;
        processor.processMessages(body.messages);
        setUpdatedAt(new Date());
        setRefreshFailed(false);
      } catch {
        if (isCurrent()) setRefreshFailed(true);
      }
    }

    // Catch up straight away when the visitor comes back to the tab.
    const onVisible = () => {
      if (!document.hidden) refresh();
    };
    const timer = window.setInterval(refresh, REFRESH_MS);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [load.kind, processor]);

  /** Remove the current answer surface, if there is one. */
  function removeAnswer() {
    if (processor.model.surfacesMap.has(ANSWER_SURFACE_ID)) {
      processor.processMessages([
        { version: "1.0" as const, deleteSurface: { surfaceId: ANSWER_SURFACE_ID } },
      ]);
    }
    setFallbackNote(null);
  }

  /** Go back to the dashboard, and ignore any answer still on its way. */
  function showDashboard() {
    latestRequest.current += 1;
    removeAnswer();
    setAsking(false);
    setAskError(null);
  }

  /** Send a question to the backend and draw the answer surface it returns. */
  async function ask(question: string) {
    const requestId = ++latestRequest.current;
    const isCurrent = () => requestId === latestRequest.current;
    setAsking(true);
    setAskError(null);
    try {
      const body = await postJson("/api/ask", { question, holdings: holdingsRef.current });
      if (!isCurrent()) return;
      removeAnswer();
      processor.processMessages(body.messages);
      setFallbackNote(body.fallback ? body.reason : null);
    } catch (error) {
      if (!isCurrent()) return;
      setAskError(error instanceof Error ? error.message : "Something went wrong.");
    } finally {
      if (isCurrent()) setAsking(false);
    }
  }

  /**
   * Save the visitor's new holdings in this browser; the dashboard redraws.
   * Everything about the old list goes at once: any answer (shown or still on
   * its way), its error or fallback note, and the old dashboard.
   */
  function changeHoldings(next: Holding[] | null) {
    latestRequest.current += 1;
    const old = [DASHBOARD_SURFACE_ID, ANSWER_SURFACE_ID]
      .filter((id) => processor.model.surfacesMap.has(id))
      .map((id) => ({ version: "1.0" as const, deleteSurface: { surfaceId: id } }));
    if (old.length > 0) processor.processMessages(old);
    setFallbackNote(null);
    setAskError(null);
    setAsking(false);
    setLoad({ kind: "loading" });
    setHoldings(next);
  }

  // While an answer is showing, show only the answer.
  const answer = surfaces.find((surface) => surface.id === ANSWER_SURFACE_ID);
  const visible = answer ? [answer] : surfaces;

  return (
    <main className="w-full px-4 py-10 sm:px-6 lg:px-10 2xl:px-16">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="flex items-center gap-3 text-2xl font-bold tracking-tight text-neutral-100">
          <Logo className="h-8 w-auto" />
          Portfolens
        </h1>
        {updatedAt && (
          <span className="text-sm text-neutral-400">
            {answer
              ? "Answers are a snapshot; the dashboard refreshes every minute"
              : refreshFailed
                ? `Couldn't refresh prices · showing ${formatTime(updatedAt)}`
                : `Prices updated ${formatTime(updatedAt)} · refreshes every minute`}
          </span>
        )}
      </header>
      <p className="mb-6">
        <Link href="/reports" className="text-sm text-sky-300 underline hover:text-sky-200">
          Ask about a company&apos;s annual report
        </Link>
      </p>
      {holdings !== undefined && <HoldingsPanel holdings={holdings} onChange={changeHoldings} />}
      {load.kind === "ready" && <AskBox onAsk={ask} busy={asking} suggestions={suggestionsFor(holdings ?? null)} />}
      <OpenRouterConnect hidden={load.kind !== "ready"} />
      {askError && (
        <p role="alert" className="mb-4 text-sm text-red-400">
          {askError}
        </p>
      )}
      {answer && (
        <div className="mb-4 flex flex-wrap items-center justify-between gap-4 text-sm text-neutral-400">
          <span>{fallbackNote ?? "Arranged by AI."}</span>
          <button
            type="button"
            onClick={showDashboard}
            className="h-10 shrink-0 rounded-lg border border-neutral-700 bg-neutral-900 px-4 text-neutral-100 hover:border-sky-500"
          >
            Show full dashboard
          </button>
        </div>
      )}
      {load.kind === "loading" && <p className="text-neutral-400">Loading dashboard…</p>}
      {load.kind === "error" && (
        <p role="alert" className="text-red-400">
          Couldn&apos;t load the dashboard: {load.message}
        </p>
      )}
      <MarkdownContext.Provider value={renderMarkdown}>
        {visible.map((surface) => (
          <A2uiSurface key={surface.id} surface={surface} />
        ))}
      </MarkdownContext.Provider>
    </main>
  );
}

/** 13:55-style time in the visitor's locale. */
function formatTime(date: Date) {
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}
