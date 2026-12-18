import { useEffect, useRef } from "react";

/** How close to the end (in pixels) still counts as "reading the newest messages". */
export const FOLLOW_GAP = 200;

/** Should the list jump to its end? Always for a newly opened channel, otherwise only if the reader is near the end. */
export function shouldFollow(fresh: boolean, gapToEnd: number): boolean {
  return fresh || gapToEnd < FOLLOW_GAP;
}

/**
 * Keep a scrolling message list on its newest message. It jumps to the end when a channel's messages first
 * load (the list was empty or the channel, `key`, changed), then follows new messages only while the reader
 * is already near the end, so reading back is not interrupted. Callers clear the list when the channel changes.
 * Scrolls the list itself, never the page, so the send box under it stays in view.
 */
export function useStickToEnd<T extends HTMLElement>(key: unknown, items: readonly unknown[]) {
  const ref = useRef<T>(null);
  const last = useRef<{ key: unknown; count: number }>({ key: undefined, count: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const fresh = last.current.key !== key || last.current.count === 0;
    if (shouldFollow(fresh, el.scrollHeight - el.scrollTop - el.clientHeight)) el.scrollTop = el.scrollHeight;
    last.current = { key, count: items.length };
  }, [key, items]);
  return ref;
}
