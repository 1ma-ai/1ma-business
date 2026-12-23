import { useSyncExternalStore } from "react";

// The buttons sit in bb's title bar, the list in the page: this tells the list to look again.
let count = 0;
const listeners = new Set<() => void>();

export function changed() {
  count++;
  for (const listener of listeners) listener();
}

function listen(listener: () => void) {
  listeners.add(listener);
  // What colleagues saved shows when the person comes back to the window.
  window.addEventListener("focus", changed);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("focus", changed);
  };
}

export const useChanges = () => useSyncExternalStore(listen, () => count);
