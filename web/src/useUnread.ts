import { useCallback, useEffect, useState } from "react";
import { isUnread, loadSeen, markSeen, saveSeen, seedSeen, type Seen } from "./chat";

type Chan = { key: string; last: number | null | undefined };

/**
 * Unread marks for a list of chat channels. `channels` is the list as the station reports it,
 * `open` the key of the channel on screen. Live messages can bump a channel with `bump`.
 */
export function useUnread(channels: Chan[] | null, open: string | null) {
  const [seen, setSeen] = useState<Seen | null>(() => loadSeen());
  const [bumped, setBumped] = useState<Record<string, number>>({});

  const update = useCallback((fn: (s: Seen | null) => Seen | null) => {
    setSeen((s) => {
      const next = fn(s);
      if (next && next !== s) saveSeen(next);
      return next;
    });
  }, []);

  // First visit ever: everything counts as read.
  const ready = channels != null && channels.length > 0;
  useEffect(() => {
    if (ready) update((s) => (s ? s : seedSeen(loadSeen(), channels!)));
  }, [ready]); // eslint-disable-line react-hooks/exhaustive-deps

  // The open channel is read up to now, and again whenever something new arrives in it.
  const openLast = open ? Math.max(channels?.find((c) => c.key === open)?.last ?? 0, bumped[open] ?? 0) : 0;
  useEffect(() => {
    if (open && ready) update((s) => markSeen(s, open, Math.max(openLast, Date.now() / 1000)));
  }, [open, openLast, ready, update]);

  const bump = useCallback((key: string, at: number) => {
    setBumped((b) => ((b[key] ?? 0) >= at ? b : { ...b, [key]: at }));
  }, []);

  const unread = useCallback(
    (key: string) => {
      const last = Math.max(channels?.find((c) => c.key === key)?.last ?? 0, bumped[key] ?? 0) || null;
      return isUnread(seen, key, last, key === open);
    },
    [channels, bumped, seen, open],
  );

  return { unread, bump };
}
