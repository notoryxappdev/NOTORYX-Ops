import { lazy, type ComponentType } from "react";

const RELOADED_KEY = "notoryx-ops-chunk-reload";

/**
 * Load a page's code the first time it is opened.
 *
 * Built files have hashed names, so after the station updates, a tab that was already open asks
 * for files that are gone. When that happens the page reloads once to pick up the new build;
 * if it still fails, the error is shown instead of reloading again and again.
 */
export function lazyPage<T extends ComponentType<any>>(load: () => Promise<{ default: T }>) {
  return lazy(() =>
    load().then(
      (mod) => {
        forget();
        return mod;
      },
      (err) => {
        if (!reloadedAlready()) {
          remember();
          window.location.reload();
          // Never settles: the page is going away.
          return new Promise<{ default: T }>(() => {});
        }
        forget();
        throw err;
      },
    ),
  );
}

function reloadedAlready(): boolean {
  try {
    return sessionStorage.getItem(RELOADED_KEY) === "1";
  } catch {
    return true; // storage blocked: don't risk a reload loop
  }
}

function remember() {
  try {
    sessionStorage.setItem(RELOADED_KEY, "1");
  } catch {
    /* storage blocked */
  }
}

function forget() {
  try {
    sessionStorage.removeItem(RELOADED_KEY);
  } catch {
    /* storage blocked */
  }
}
