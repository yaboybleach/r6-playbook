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

// ---- rounds and phases from the round clock (rounds.segment) ------------------------------------

export const PREP_MAX = 45, ACTION_MIN = 120, SLACK = 4, NEW_ROUND_GAP = 8, ROUND_BREAK_GAP = 40;
const agrees = (a: [number, number], b: [number, number]) => Math.abs(a[1] - (b[0] - a[0]) - b[1]) <= SLACK;

/** Our round numbers -> the game's, from the "ROUND N" label, when every labelled round agrees. */
export function gameRoundNumbers(rows: any[]): Map<number, number> {
  const seen = new Map<number, Map<number, number>>();
  for (const r of rows) {
    const m = /^ROUND (\d{1,2})$/.exec(r.round_label || "");
    if (m && r.round) {
      if (!seen.has(r.round)) seen.set(r.round, new Map());
      const c = seen.get(r.round)!;
      c.set(+m[1], (c.get(+m[1]) || 0) + 1);
    }
  }
  const offsets = new Set<number>();
  for (const [rnd, c] of seen) {
    const top = Math.max(...c.values());
    for (const [n, k] of c) if (k === top) offsets.add(n - rnd);
  }
  if (offsets.size !== 1) return new Map();
  const off = [...offsets][0];
  if (off === 0) return new Map();
  return new Map([...new Set(rows.filter((r) => r.round).map((r) => r.round as number))].map((rnd) => [rnd, rnd + off]));
}

/** Adds 'round' (1, 2, ...) and 'phase' ('prep'/'action', null before the first clock). */
export function segment(rows: any[]): void {
  const clocks: [number, number, number][] = [];
  rows.forEach((r, i) => r.clock_s != null && clocks.push([i, r.video_s, r.clock_s]));
  const starts = new Map<number, [number, string | null]>();
  let rnd = 0, phase: string | null = null, prev: [number, number] | null = null;
  clocks.forEach(([i, t, c], k) => {
    const nxt: [number, number] | null = k + 1 < clocks.length ? [clocks[k + 1][1], clocks[k + 1][2]] : null;
    const backed = nxt === null || agrees([t, c], nxt);
    if (prev === null) {
      if (backed) {
        [rnd, phase] = [1, c <= PREP_MAX ? "prep" : "action"];
        starts.set(i, [rnd, phase]);
        prev = [t, c];
      }
      return;
    }
    const gap = t - rows[clocks[k - 1][0]].video_s;
    const newRound = c <= PREP_MAX && gap >= ROUND_BREAK_GAP && backed;
    if (agrees(prev, [t, c]) && !newRound) {
      prev = [t, c];
      return;
    }
    if (!backed) return;
    if (c >= ACTION_MIN && phase === "prep") phase = "action";
    else if (c <= PREP_MAX && (gap >= NEW_ROUND_GAP || newRound)) [rnd, phase] = [rnd + 1, "prep"];
    else if (c >= ACTION_MIN && gap >= NEW_ROUND_GAP) [rnd, phase] = [rnd + 1, "action"];
    starts.set(i, [rnd, phase]);
    prev = [t, c];
  });
  let cur: [number | null, string | null] = [null, null];
  rows.forEach((r, i) => {
    if (starts.has(i)) cur = starts.get(i)!;
    [r.round, r.phase] = cur;
  });
  const first = rows.filter((r) => r.round === 1 && r.phase === "prep");
  if (first.length && !rows.some((r) => r.phase === "action" && r.round === 1))
    if (first.slice(0, 20).some((r) => (r.enemies || "").includes("D") || (r.team_roster || "").includes("D"))) for (const r of first) r.phase = "action";
  const renumber = gameRoundNumbers(rows);
  for (const r of rows) if (renumber.has(r.round)) r.round = renumber.get(r.round);
}
