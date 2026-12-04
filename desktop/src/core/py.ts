/**
 * Small helpers that make the ports give the same numbers and strings as the Python app (the
 * oracle in the parity tests).
 */

/** Python's round(x, d): halves go to the even digit (round(1.125, 2) == 1.12; JS would give 1.13). */
export function pyRound(x: number, d = 0): number {
  if (!Number.isFinite(x)) return x;
  const f = 10 ** d, y = x * f, fl = Math.floor(y), diff = y - fl;
  if (Math.abs(diff - 0.5) < 1e-9 && (fl + 0.5) / f === x) {
    return (fl % 2 === 0 ? fl : fl + 1) / f; // an exact half: to the even digit
  }
  return Math.round(y) / f;
}

/** Python's str.title(): a capital after anything that isn't a letter. */
export const pyTitle = (s: string) => s.toLowerCase().replace(/(^|[^a-z])([a-z])/g, (_m, a, b) => a + b.toUpperCase());

/** Python's Counter(items).most_common(): by count, ties in first-seen order. */
export function mostCommon<T>(items: Iterable<T>): [T, number][] {
  const c = new Map<T, number>();
  for (const x of items) c.set(x, (c.get(x) || 0) + 1);
  return [...c.entries()].sort((a, b) => b[1] - a[1]); // (stable)
}

/** Python's datetime(...).isoformat(timespec=...) for a local time. */
export function isoLocal(d: Date, spec: "seconds" | "minutes" = "seconds"): string {
  const p = (n: number) => String(n).padStart(2, "0");
  const s = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
  return spec === "minutes" ? s : `${s}:${p(d.getSeconds())}`;
}

/** A naive local ISO time ("2026-12-03T19:18:39") as a Date, like datetime.fromisoformat. */
export function parseLocal(s: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(String(s || ""));
  if (!m) return null;
  return new Date(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0));
}
