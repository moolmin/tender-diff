import { useSyncExternalStore } from 'react';

// Namespaced to the public demo so the live application never reads or writes it.
const STORAGE_KEY = 'tenderdiff.demo.introDismissed';
const listeners = new Set<() => void>();
// In-memory fallback keeps dismissal for the session when storage is unavailable.
let memoryDismissed = false;

function readDismissed() {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'true';
  } catch {
    return memoryDismissed;
  }
}

export function setDemoIntroDismissed(dismissed: boolean) {
  memoryDismissed = dismissed;
  try {
    if (dismissed) window.localStorage.setItem(STORAGE_KEY, 'true');
    else window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // The in-memory value above still applies.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** Shared by the Tenders banner and the sidebar's reopen control. */
export const useDemoIntroDismissed = () => useSyncExternalStore(subscribe, readDismissed);
