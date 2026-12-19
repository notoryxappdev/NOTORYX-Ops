export const MAX_ANIMATIONS = 200;
export const FRAME_MS = 1000 / 30;

export function pushBounded<T>(items: T[], value: T, limit = MAX_ANIMATIONS): void {
  items.push(value);
  if (items.length > limit) items.splice(0, items.length - limit);
}

// Publish while animating, once to clear the final frame, or after source recreation.
export function shouldPublish(active: boolean, wasActive: boolean, recreated: boolean): boolean {
  return active || wasActive || recreated;
}
