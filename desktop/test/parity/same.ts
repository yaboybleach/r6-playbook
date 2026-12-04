/** Deep equality for the parity tests, with the first difference spelled out. */
/** Equal, with numbers compared to 1e-6 (Python and JS round floats the same, but stay safe). */
export function same(a: any, b: any, at = "$"): string | null {
  if (typeof a === "number" && typeof b === "number") return Math.abs(a - b) < 1e-6 ? null : `${at}: ${a} != ${b}`;
  if (a === null || b === null || typeof a !== "object" || typeof b !== "object") return a === b ? null : `${at}: ${JSON.stringify(a)} != ${JSON.stringify(b)}`;
  if (Array.isArray(a) !== Array.isArray(b)) return `${at}: array vs object`;
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) {
    const d = same(a[k], b[k], `${at}.${k}`);
    if (d) return d;
  }
  return null;
}

