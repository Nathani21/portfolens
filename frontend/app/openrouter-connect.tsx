"use client";

import { useEffect, useRef, useState } from "react";
import { connectResult, parseStatus, withoutResult, type OpenRouterStatus } from "./openrouter";

type Note = { text: string; isError: boolean };

const CONNECT_FAILED: Note = { text: "OpenRouter wasn't connected. Please try again.", isError: true };
const DISCONNECT_FAILED: Note = { text: "Couldn't disconnect. Please try again.", isError: true };
const DISCONNECTED: Note = {
  text: "Disconnected. You can also delete the Portfolens key in your OpenRouter account.",
  isError: false,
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
  const [status, setStatus] = useState<OpenRouterStatus | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);
  // Counts status checks and disconnects. A status reply only counts if
  // nothing newer has started since (same idea as ask() in dashboard.tsx).
  const latestRequest = useRef(0);
  const disconnecting = useRef(false);

  useEffect(() => {
    let cancelled = false;

    async function loadStatus() {
      const requestId = ++latestRequest.current;
      let body: unknown = null;
      try {
        const response = await fetch("/api/openrouter/status", { cache: "no-store" });
        if (response.ok) body = await response.json();
      } catch {
        // Not reachable: handled below. Questions still work without it.
      }
      if (cancelled || requestId !== latestRequest.current) return;
      // A failed check keeps what we knew; if that's nothing, it counts as switched off.
      setStatus((previous) => (body === null && previous ? previous : parseStatus(body)));
      const result = connectResult(window.location.href);
      if (result === null) return;
      if (result === "failed") setNote(CONNECT_FAILED);
      window.history.replaceState(null, "", withoutResult(window.location.href));
    }

    // Another tab may have connected or disconnected in the meantime.
    const onVisible = () => {
      if (!document.hidden && !disconnecting.current) loadStatus();
    };

    loadStatus();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      cancelled = true;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, []);

  async function disconnect() {
    latestRequest.current += 1;
    disconnecting.current = true;
    setBusy(true);
    setNote(null);
    try {
      const response = await fetch("/api/openrouter/disconnect", { method: "POST" });
      if (!response.ok) throw new Error();
      setStatus({ available: true, connected: false });
      setNote(DISCONNECTED);
    } catch {
      setNote(DISCONNECT_FAILED);
    } finally {
      disconnecting.current = false;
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
      {note && !(status.connected && note === DISCONNECTED) && (
        <p role={note.isError ? "alert" : "status"} className={`mt-2 ${note.isError ? "text-red-400" : ""}`}>
          {note.text}
        </p>
      )}
    </div>
  );
}
