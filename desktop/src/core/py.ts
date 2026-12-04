/**
 * Small helpers that make the ports give the same numbers and strings as the Python app (the
 * oracle in the parity tests).
 */

/** Python's round(x, d), exactly: the double's true value is rounded (round(2.675, 2) == 2.67, as
 * 2.675 is really 2.67499...), and only a true half goes to the even digit (round(1.125, 2) == 1.12).
 * toFixed rounds the true value too, but sends halves up. A true half at d digits is a double with
 * x * 2^(d+1) an odd integer. */
export function pyRound(x: number, d = 0): number {
  if (!Number.isFinite(x) || x === 0) return x;
  const s = x < 0 ? -1 : 1, a = Math.abs(x), t = a * 2 ** (d + 1);
  let out: number;
  if (d >= 0 && Number.isInteger(t) && t % 2 === 1 && t < 2 ** 53) {
    const f = 10 ** d, n = (t * 5 ** d - 1) / 2; // a = (n + 0.5) / 10^d
    out = (n % 2 === 0 ? n : n + 1) / f;
  } else if (d >= 0 && d <= 100 && a < 1e21) {
    out = Number(a.toFixed(d));
  } else {
    const f = 10 ** d;
    out = Math.round(a * f) / f;
  }
  return s * out;
}

/** Python 3.12+'s sum() of floats: Neumaier's compensated sum (not plain left-to-right adding). */
export function pySum(xs: Iterable<number>): number {
  let f = 0, c = 0;
  for (const x of xs) {
    const t = f + x;
    c += Math.abs(f) >= Math.abs(x) ? f - t + x : x - t + f;
    f = t;
  }
  return c && Number.isFinite(c) ? f + c : f;
}

/** Python's float(v) for a CSV cell or a JSON value; null where Python raises. */
export function pyFloat(v: any): number | null {
  if (typeof v === "number") return v;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v !== "string") return null;
  const s = v.trim().replace(/(\d)_(?=\d)/g, "$1");
  if (/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(s)) return Number(s);
  if (/^[+-]?(inf|infinity)$/i.test(s)) return s.startsWith("-") ? -Infinity : Infinity;
  if (/^[+-]?nan$/i.test(s)) return NaN;
  return null;
}

/** Python's int(v) for a string or number; null where Python raises ("3.0" isn't an int). */
export function pyInt(v: any): number | null {
  if (typeof v === "number") return Number.isFinite(v) ? Math.trunc(v) : null;
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v !== "string") return null;
  const s = v.trim().replace(/(\d)_(?=\d)/g, "$1");
  return /^[+-]?\d+$/.test(s) ? Number(s) : null;
}

/** Python's str(v) of a value read from CSV or JSON (None -> "None", True -> "True"). */
export const pyStr = (v: any): string => (v === null || v === undefined ? "None" : v === true ? "True" : v === false ? "False" : String(v));

/** s[:n] by characters (code points), as Python slices. */
export const pySlice = (s: string, n: number): string => Array.from(s).slice(0, n).join("");

/** Python's " ".join(s.split()). */
export const squash = (s: string): string => s.split(/\s+/).filter(Boolean).join(" ");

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

/** Python's f"{x:.{d}f}": the exact value rounded, true halves to even (JS toFixed sends them up). */
export const pyFixed = (x: number, d: number): string => pyRound(x, d).toFixed(d);

/** Python's comparison of two tuples of strings/numbers (None sorts first here; Python would raise). */
export function cmpTuple(a: any[], b: any[]): number {
  for (let i = 0; i < Math.min(a.length, b.length); i++) {
    const x = a[i], y = b[i];
    if (x === y) continue;
    if (x == null) return -1;
    if (y == null) return 1;
    return x < y ? -1 : 1;
  }
  return a.length - b.length;
}
