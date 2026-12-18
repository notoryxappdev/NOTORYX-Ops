import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { pollWhileVisible } from "../api";

/** Just enough of `document` for the poller: a visibility state and its change event. */
function fakeDoc(state: "visible" | "hidden" = "visible") {
  const listeners = new Set<() => void>();
  const doc = {
    visibilityState: state,
    addEventListener: (_: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_: string, fn: () => void) => listeners.delete(fn),
  };
  const set = (s: "visible" | "hidden") => {
    doc.visibilityState = s;
    listeners.forEach((fn) => fn());
  };
  return { doc: doc as unknown as Document, set, listeners };
}

describe("pollWhileVisible", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("polls on schedule while visible", () => {
    const { doc } = fakeDoc();
    const tick = vi.fn();
    pollWhileVisible(tick, 1000, doc);
    vi.advanceTimersByTime(3000);
    expect(tick).toHaveBeenCalledTimes(3);
  });

  it("stops while hidden and catches up once when shown again", () => {
    const { doc, set } = fakeDoc();
    const tick = vi.fn();
    pollWhileVisible(tick, 1000, doc);
    set("hidden");
    vi.advanceTimersByTime(10_000);
    expect(tick).not.toHaveBeenCalled();
    set("visible");
    expect(tick).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(1000);
    expect(tick).toHaveBeenCalledTimes(2);
  });

  it("doesn't poll early when shown again before a poll was due", () => {
    const { doc, set } = fakeDoc();
    const tick = vi.fn();
    pollWhileVisible(tick, 10_000, doc);
    set("hidden");
    vi.advanceTimersByTime(2000);
    set("visible");
    expect(tick).not.toHaveBeenCalled();
  });

  it("starts paused in a hidden tab", () => {
    const { doc } = fakeDoc("hidden");
    const tick = vi.fn();
    pollWhileVisible(tick, 1000, doc);
    vi.advanceTimersByTime(5000);
    expect(tick).not.toHaveBeenCalled();
  });

  it("stops polling and listening when cleaned up", () => {
    const { doc, set, listeners } = fakeDoc();
    const tick = vi.fn();
    const stop = pollWhileVisible(tick, 1000, doc);
    stop();
    expect(listeners.size).toBe(0);
    set("visible");
    vi.advanceTimersByTime(5000);
    expect(tick).not.toHaveBeenCalled();
  });
});
