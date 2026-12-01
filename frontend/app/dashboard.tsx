"use client";

import { useEffect, useRef, useState } from "react";
import { A2uiSurface, MarkdownContext } from "@a2ui/react";
import { renderMarkdown } from "@a2ui/markdown-it";
import { MessageProcessor } from "@a2ui/web_core";
import AskBox from "./ask-box";
import { portfolensCatalog } from "./catalog";

// Must match ANSWER_SURFACE_ID in backend/ui_builders.py.
const ANSWER_SURFACE_ID = "portfolio_answer";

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

  // Load the messages once. In development React runs effects twice; the
  // `cancelled` flag makes sure only one createSurface reaches the processor.
  useEffect(() => {
    let cancelled = false;

    async function loadDashboard() {
      try {
        const response = await fetch("/api/dashboard");
        if (!response.ok) {
          throw new Error(`The API returned ${response.status}.`);
        }
        const body = await response.json();
        if (cancelled) return;
        processor.processMessages(body.messages);
        setLoad({ kind: "ready" });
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
  }, [processor]);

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
      const response = await fetch("/api/ask", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });
      const body = await response.json().catch(() => null);
      if (!isCurrent()) return;
      if (!response.ok) {
        const detail = typeof body?.detail === "string" ? body.detail : null;
        throw new Error(detail ?? `The API returned ${response.status}.`);
      }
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

  // While an answer is showing, show only the answer.
  const answer = surfaces.find((surface) => surface.id === ANSWER_SURFACE_ID);
  const visible = answer ? [answer] : surfaces;

  return (
    <main className="mx-auto max-w-3xl p-6">
      {load.kind === "ready" && <AskBox onAsk={ask} busy={asking} />}
      {askError && (
        <p role="alert" className="mb-4 text-sm text-red-400">
          {askError}
        </p>
      )}
      {answer && (
        <div className="mb-4 flex items-center justify-between gap-4 text-sm text-neutral-400">
          <span>{fallbackNote ?? "Arranged by AI. Every number comes from Portfolens."}</span>
          <button
            type="button"
            onClick={showDashboard}
            className="shrink-0 rounded-md border border-neutral-700 px-3 py-1 hover:border-sky-500"
          >
            Show full dashboard
          </button>
        </div>
      )}
      {load.kind === "loading" && <p>Loading dashboard…</p>}
      {load.kind === "error" && (
        <p role="alert">
          Couldn&apos;t load the dashboard: {load.message} Is the backend
          running?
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
