"use client";

import { useState } from "react";

type AskBoxProps = {
  onAsk: (question: string) => void;
  busy: boolean;
  /** Suggested questions shown as buttons (see suggestionsFor in holdings.ts). */
  suggestions: string[];
  /** What the box is for. */
  label?: string;
};

/** A question box with suggested questions. The parent does the asking. */
export default function AskBox({ onAsk, busy, suggestions, label = "Ask about your portfolio" }: AskBoxProps) {
  const [question, setQuestion] = useState("");

  function submit(text: string) {
    const trimmed = text.trim();
    if (!trimmed || busy) return;
    setQuestion(trimmed);
    onAsk(trimmed);
  }

  return (
    <form
      className="mb-6"
      onSubmit={(event) => {
        event.preventDefault();
        submit(question);
      }}
    >
      <label htmlFor="question" className="sr-only">
        {label}
      </label>
      <div className="flex gap-2">
        <input
          id="question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          maxLength={300}
          placeholder={`${label}…`}
          disabled={busy}
          className="flex-1 rounded-md border border-neutral-700 bg-neutral-900 px-3 py-2 text-sm text-neutral-100 placeholder:text-neutral-500 focus:outline-none focus:ring-2 focus:ring-sky-500"
        />
        <button
          type="submit"
          disabled={busy || !question.trim()}
          className="rounded-md bg-sky-500 px-4 py-2 text-sm font-medium text-neutral-950 disabled:opacity-50"
        >
          {busy ? "Thinking…" : "Ask"}
        </button>
      </div>
      <div className="mt-2 flex flex-wrap gap-2">
        {suggestions.map((suggestion) => (
          <button
            key={suggestion}
            type="button"
            onClick={() => submit(suggestion)}
            disabled={busy}
            className="rounded-full border border-neutral-700 px-3 py-1 text-xs text-neutral-300 hover:border-sky-500 disabled:opacity-50"
          >
            {suggestion}
          </button>
        ))}
      </div>
    </form>
  );
}
