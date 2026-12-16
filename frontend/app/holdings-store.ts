/**
 * The visitor's holdings as a tiny store for React's useSyncExternalStore.
 *
 * The holdings live in localStorage, outside React. On the server (and during
 * hydration) the snapshot is `undefined`, meaning "not read yet"; in the
 * browser it's the saved list, or null for the demo portfolio.
 */
import { loadHoldings, saveHoldings, type Holding, type KeyValueStore } from "./holdings";

let cache: Holding[] | null | undefined; // undefined until first read
const listeners = new Set<() => void>();

/** localStorage, or undefined where the browser blocks it (some private modes throw). */
function storage(): KeyValueStore | undefined {
  try {
    return window.localStorage;
  } catch {
    return undefined;
  }
}

export function subscribeHoldings(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** The saved holdings in the browser (read once, then cached so the snapshot is stable). */
export function getHoldings(): Holding[] | null {
  if (cache === undefined) cache = loadHoldings(storage());
  return cache;
}

/** On the server there's no localStorage: "not read yet". */
export function getServerHoldings(): undefined {
  return undefined;
}

/** Save new holdings (null = back to the demo) and tell React. */
export function setHoldings(next: Holding[] | null): void {
  saveHoldings(storage(), next);
  cache = next;
  listeners.forEach((listener) => listener());
}
