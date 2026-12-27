"use client";

import { useEffect, useState } from "react";
import {
  connectResult,
  noteAfterCheck,
  parseStatus,
  withoutResult,
  type Note,
  type OpenRouterStatus,
} from "./openrouter";

const NOTES: Record<Note, { text: string; isError: boolean }> = {
  "connect-failed": { text: "OpenRouter wasn't connected. Please try again.", isError: true },
  "disconnect-failed": { text: "Couldn't disconnect. Please try again.", isError: true },
  disconnected: {
    text: "Disconnected. You can also delete the Portfolens key in your OpenRouter account.",
    isError: false,
  },
};

const BUTTON =
  "inline-flex h-10 shrink-0 items-center rounded-lg border border-neutral-700 bg-neutral-900 px-4 text-neutral-100 hover:border-sky-500 disabled:opacity-50";

/**
 * Lets visitors answer questions with their own OpenRouter account.
 *
 * The key is in a cookie that scripts can't read, so this asks the backend
 * whether it's there. Shows nothing when connecting is switched off.
 *
 * `hidden` hides it while the dashboard loads. The parent keeps it mounted, so
 * a disconnect still on its way can update what the visitor sees.
 */
export default function OpenRouterConnect({ hidden }: { hidden: boolean }) {
  const [status, setStatus] = useState<OpenRouterStatus | null>(null); // null = not known yet
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false); // a disconnect is on its way
  const [visits, setVisits] = useState(0); // goes up when the visitor comes back to this tab

  useEffect(() => {
    const onVisible = () => {
      if (!document.hidden) setVisits((count) => count + 1);
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, []);

  // Check the status when the dashboard is ready, when the visitor comes back
  // (another tab may have changed it) and after every disconnect. Starting a new
  // check or a disconnect cancels the one before, so an old reply never counts.
  useEffect(() => {
    if (hidden || busy) return;
    let cancelled = false;

    async function checkStatus() {
      let body: unknown = null;
      try {
        const response = await fetch("/api/openrouter/status", { cache: "no-store" });
        if (response.ok) body = await response.json();
      } catch {
        // Not reachable. Questions still work without it.
      }
      // A failed check changes nothing: keep what we knew and try again next time.
      if (cancelled || body === null) return;
      const next = parseStatus(body);
      const result = connectResult(window.location.href);
      setStatus(next);
      setNote((current) => noteAfterCheck(result === "failed" ? "connect-failed" : current, next.connected));
      if (result !== null) window.history.replaceState(null, "", withoutResult(window.location.href));
    }

    checkStatus();
    return () => {
      cancelled = true;
    };
  }, [hidden, busy, visits]);

  async function disconnect() {
    setBusy(true);
    setNote(null);
    try {
      const response = await fetch("/api/openrouter/disconnect", { method: "POST" });
      if (!response.ok) throw new Error();
      setStatus({ available: true, connected: false });
      setNote("disconnected");
    } catch {
      setNote("disconnect-failed");
    } finally {
      setBusy(false);
    }
  }

  if (hidden || !status?.available) return null;

  return (
    <div className="mb-6 text-sm text-neutral-400">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <span>
          {status.connected
            ? "AI answers use your OpenRouter account."
            : "All visitors share a daily limit of AI answers. Use your own free OpenRouter allowance instead:"}
        </span>
        {status.connected ? (
          <button type="button" onClick={disconnect} disabled={busy} className={BUTTON}>
            Disconnect
          </button>
        ) : (
          // A plain link, not next/link: it leaves the site, and must not be prefetched.
          <a href="/api/openrouter/connect" className={BUTTON}>
            Connect OpenRouter
          </a>
        )}
      </div>
      {note && (
        <p
          role={NOTES[note].isError ? "alert" : "status"}
          className={`mt-2 ${NOTES[note].isError ? "text-red-400" : ""}`}
        >
          {NOTES[note].text}
        </p>
      )}
    </div>
  );
}
