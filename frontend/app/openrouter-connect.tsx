"use client";

import { useEffect, useState } from "react";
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
 */
export default function OpenRouterConnect() {
  const [status, setStatus] = useState<OpenRouterStatus | null>(null);
  const [note, setNote] = useState<Note | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;

    async function loadStatus() {
      let body: unknown = null;
      try {
        const response = await fetch("/api/openrouter/status", { cache: "no-store" });
        if (response.ok) body = await response.json();
      } catch {
        // Not reachable: the same as switched off. Questions still work without it.
      }
      if (cancelled) return;
      setStatus(parseStatus(body));
      const result = connectResult(window.location.href);
      if (result === null) return;
      if (result === "failed") setNote(CONNECT_FAILED);
      window.history.replaceState(null, "", withoutResult(window.location.href));
    }

    loadStatus();
    return () => {
      cancelled = true;
    };
  }, []);

  async function disconnect() {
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
      setBusy(false);
    }
  }

  if (!status?.available) return null;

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
        <p role={note.isError ? "alert" : "status"} className={`mt-2 ${note.isError ? "text-red-400" : ""}`}>
          {note.text}
        </p>
      )}
    </div>
  );
}
