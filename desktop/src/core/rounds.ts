/** The breaks between rounds in a scan (a port of r6playbook/rounds.py: breaks, break_at). */
import { pyFloat, pyInt } from "./py";

export const REGULATION = 6;
const BAN_MODES = ["ranked", "unranked"];
const NO_BAN_MODES = ["quick match", "standard", "custom game", "arcade"];
export const BREAK_NAMES: Record<string, string> = { ban: "Ban phase", overtime: "Overtime", select: "Operator select" };

const isSet = (v: any) => v != null && v !== "" && String(v).replace(/^,+|,+$/g, "") !== "";

/** 'ban', 'overtime' or 'select' (a mode without bans). */
export function breakKind(before: number, matchType?: string | null): string {
  const q = (matchType || "").trim().toLowerCase();
  if (q && !BAN_MODES.includes(q) && !q.startsWith("ranked") && (NO_BAN_MODES.includes(q) || !q.startsWith("new queue"))) return "select";
  return before > REGULATION ? "overtime" : "ban";
}

export interface Break { before: number; start: number; end: number; kind: string; name: string; map: string | null }

/** The ban phase / operator select before each round, from a scan's rows (_frames.csv). */
export function breaks(rows: any[], matchType?: string | null): Break[] {
  const rs: [number, number | null, any][] = [];
  for (const r of rows) {
    const t = pyFloat(r.video_s);
    if (t !== null) rs.push([t, pyInt(r.round), r]);
  }
  const first = new Map<number, number>(), order: number[] = [];
  for (const [t, n] of rs)
    if (n !== null && !first.has(n)) {
      first.set(n, t);
      order.push(n);
    }
  const out: Break[] = [];
  order.forEach((n, k) => {
    const prev = k ? order[k - 1] : null;
    const mine = rs.filter(([t, m]) => t < first.get(n)! && m === prev);
    const clocks = mine.filter(([, , r]) => isSet(r.clock_s) || isSet(r.clock_est)).map(([t]) => t);
    const after = clocks.length ? clocks[clocks.length - 1] : null;
    const screen = mine.filter(([t, , r]) => (after === null || t > after) && (isSet(r.map_name) || isSet(r.lineup)));
    if (!screen.length) return;
    const kind = breakKind(n, matchType);
    const maps = screen.filter(([, , r]) => isSet(r.map_name)).map(([, , r]) => r.map_name as string);
    const count = (m: string) => maps.filter((x) => x === m).length;
    const map = maps.length ? [...new Set(maps)].reduce((a, b) => (count(b) > count(a) ? b : a)) : null;
    out.push({ before: n, start: screen[0][0], end: first.get(n)!, kind, name: BREAK_NAMES[kind], map });
  });
  return out;
}

/** The break a moment falls in, or null. */
export function breakAt(brs: Break[], t: any): Break | null {
  const f = pyFloat(t);
  return brs.find((b) => f !== null && b.start <= f && f < b.end) || null;
}
