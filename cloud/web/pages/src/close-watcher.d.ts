// What a browser has for a request to close that is not a key, not yet in TypeScript's own list.
interface CloseWatcher {
  oncancel: ((event: Event) => void) | null;
  onclose: (() => void) | null;
  destroy(): void;
}
declare var CloseWatcher: { new (): CloseWatcher };
