/** Rough charge left from a single LiPo cell's voltage. Reads high while charging. */
export function batteryPercent(mv: number | null | undefined): number | null {
  if (!mv || mv < 2500 || mv > 4500) return null;
  const curve: [number, number][] = [[3300, 0], [3500, 5], [3600, 10], [3700, 25], [3750, 35], [3800, 45],
    [3850, 55], [3900, 62], [4000, 75], [4100, 88], [4200, 100]];
  if (mv <= curve[0][0]) return 0;
  for (let i = 1; i < curve.length; i++) {
    const [v1, p1] = curve[i], [v0, p0] = curve[i - 1];
    if (mv <= v1) return Math.round(p0 + ((mv - v0) / (v1 - v0)) * (p1 - p0));
  }
  return 100;
}
