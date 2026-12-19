export const KIOSK_WIDGETS = ["battery", "traffic", "nodes"] as const;
export type KioskWidget = typeof KIOSK_WIDGETS[number];

// Critical radio state, alerts and time cannot be hidden.
export function kioskWidgets(saved: unknown): KioskWidget[] {
  if (!Array.isArray(saved)) return [...KIOSK_WIDGETS];
  return KIOSK_WIDGETS.filter((key) => saved.includes(key));
}
