/**
 * Noisy OCR reads of the room callout snapped to a map's real room names (a port of the analysis
 * half of r6playbook/callouts.py). Room lists: r6playbook/maps/<map>.txt, beside the data folder.
 */
import * as fs from "fs";
import * as path from "path";
import { ratio } from "../core/difflib";
import { gameFile } from "../core/gameData";
import { MAP_NAMES } from "../core/maps";
import { pyRound } from "../core/py";
import { EPISODE_GAP, nextRound } from "./lineup";

export const MIN_SCORE = 0.82, AMBIGUOUS_MARGIN = 0.05;
const mapsDir = () => path.join(path.dirname(gameFile("x")), "..", "maps");
export const mapSlug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** Map slug for an OCR read of the map name on the operator-select screen. */
export function matchMapName(raw: string): string | null {
  const r = mapSlug(raw || "");
  if (r.length < 3) return null;
  let best: [number, string] = [-1, ""];
  for (const n of MAP_NAMES) {
    const c: [number, string] = [ratio(r, mapSlug(n)), mapSlug(n)];
    if (c[0] > best[0] || (c[0] === best[0] && c[1] > best[1])) best = c;
  }
  return best[0] >= 0.8 ? best[1] : null;
}

const PREFIX_FIXES: [RegExp, string][] = [
  [/^(?:[1IlT|!]F|1E)\b/, "1F"], [/^(?:[2Z]F)\b/, "2F"], [/^(?:3F)\b/, "3F"], [/^(?:E\s?XT|[EFB]XT|EAT|EKT|XT)\b/, "EXT"], [/^(?:B81|8[1lI]|B[lI|])\b/, "B1"],
];
export const PREFIX_RE = /^(?:B\d?|1F|2F|3F|EXT|ROOF)\b/;

function fixPrefix(s: string): string {
  for (const [pat, rep] of PREFIX_FIXES) {
    const s2 = s.replace(pat, rep);
    if (s2 !== s) return s2;
  }
  return s;
}

/** Junk before the floor prefix dropped, garbled prefixes fixed, spaces tidied. */
export function clean(raw: string): string {
  const s = (raw || "").replace(/[^A-Za-z0-9' ]/g, " ").replace(/\s+/g, " ").trim();
  const toks = s.split(" ");
  for (let i = 0; i < Math.min(3, toks.length); i++) {
    const fixed = fixPrefix(toks.slice(i).join(" "));
    if (PREFIX_RE.test(fixed)) return fixed;
  }
  return fixPrefix(s);
}

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
export function fullSimilarity(a: string, b: string): number {
  const x = norm(clean(a)), y = norm(clean(b));
  return x && y ? ratio(x, y) : 0.0;
}
/** Similarity of a read to a room name, tolerant of junk after the name. */
export function similarity(raw: string, name: string): number {
  const r = norm(clean(raw)), n = norm(name);
  if (!r || !n) return 0.0;
  let best = ratio(r, n);
  for (let k = Math.max(1, n.length - 2); k <= Math.min(r.length, n.length + 2); k++) best = Math.max(best, ratio(r.slice(0, k), n));
  return best;
}

const roomsCache = new Map<string, string[]>();
export function loadRooms(map: string): string[] {
  if (!roomsCache.has(map)) {
    let lines: string[] = [];
    try {
      lines = fs.readFileSync(path.join(mapsDir(), `${map}.txt`), "utf8").split(/\r\n|\n|\r/).map((l) => l.split("#")[0].trim()).filter(Boolean);
    } catch {
      /* no list */
    }
    roomsCache.set(map, lines);
  }
  return roomsCache.get(map)!;
}
export function availableMaps(): string[] {
  try {
    return fs.readdirSync(mapsDir()).filter((f) => f.endsWith(".txt") && !f.startsWith("_")).map((f) => f.slice(0, -4)).sort();
  } catch {
    return [];
  }
}

const matchCache = new Map<string, [string | null, number]>();
/** Best room for a read, or [null, score] when nothing is close enough (or two are as close). */
export function match(raw: string, rooms: string[]): [string | null, number] {
  if (!raw || !rooms.length) return [null, 0.0];
  const k = raw + "\u0000" + rooms.join("\u0001");
  if (matchCache.has(k)) return matchCache.get(k)!;
  const ranked = rooms.map((n) => [pyRound(similarity(raw, n), 2), fullSimilarity(raw, n), n] as [number, number, string])
    .sort((a, b) => b[0] - a[0] || b[1] - a[1] || (b[2] < a[2] ? -1 : b[2] > a[2] ? 1 : 0));
  const [score, full, name] = ranked[0];
  let out: [string | null, number];
  if (score < MIN_SCORE) out = [null, score];
  else if (ranked.length > 1 && ranked[1][0] >= score - AMBIGUOUS_MARGIN && ranked[1][1] >= full - AMBIGUOUS_MARGIN) out = [null, score];
  else out = [name, score];
  if (matchCache.size > 50000) matchCache.clear();
  matchCache.set(k, out);
  return out;
}

/** Several reads of the same frame: the best match. */
export function bestOf(reads: string[], rooms: string[]): [string | null, number] {
  const results = reads.filter(Boolean).map((r) => match(r, rooms));
  return results.length ? results.reduce((a, b) => (b[1] > a[1] ? b : a)) : [null, 0.0];
}

/** The map whose room list matches the most reads. */
export function detectMap(reads: string[], maps = availableMaps()): [string | null, Record<string, number>] {
  const sameFloor = (read: string, room: string) => {
    const fl = PREFIX_RE.exec(clean(read));
    return !fl || room.split(" ")[0] === fl[0];
  };
  const votes: Record<string, number> = {};
  for (const m of maps) {
    const rooms = loadRooms(m);
    votes[m] = reads.filter((r) => {
      const n = match(r, rooms)[0];
      return n !== null && sameFloor(r, n);
    }).length;
  }
  const vals = Object.values(votes);
  if (!vals.length || Math.max(...vals) === 0) return [null, votes];
  return [Object.keys(votes).reduce((a, b) => (votes[b] > votes[a] ? b : a)), votes];
}

/** Each row's 'callout' from its raw reads; returns the map used. */
export function resolveRows(rows: any[], map: string | null = null): string | null {
  const readsOf = (r: any): string[] => (r.lineup ? [] : String(r.callout_raw || "").split("|").filter(Boolean));
  if (map === null) {
    const seen: string[] = rows.filter((r) => r.map_name).map((r) => r.map_name);
    if (seen.length) {
      const counts = new Map<string, number>();
      for (const s of seen) counts.set(s, (counts.get(s) || 0) + 1);
      map = [...counts].reduce((a, b) => (b[1] > a[1] ? b : a))[0];
    }
  }
  if (map === null) map = detectMap(rows.flatMap(readsOf))[0];
  const rooms = map ? loadRooms(map) : [];
  for (const r of rows) {
    const reads = readsOf(r);
    if (rooms.length) {
      const [name, score] = bestOf(reads, rooms);
      r.callout = name || "";
      r.callout_score = pyRound(score, 2);
    } else r.callout = reads.map(clean).find((c) => PREFIX_RE.test(c) && c.length > 5) ?? "";
  }
  return map;
}

/** Round -> the bomb site's two rooms, from the lineup screen's objective bar before it. */
export function roundSites(rows: any[], map: string | null): Map<number, string[]> {
  const rooms = map ? loadRooms(map) : [];
  const out = new Map<number, string[]>();
  if (!rooms.length) return out;
  const episodes: [number, string[][]][] = [];
  let last: number | null = null;
  for (const r of rows) {
    const obj: string = r.objective || "";
    if (!obj.replace(/^\|+|\|+$/g, "")) continue;
    if (last === null || r.video_s - last > EPISODE_GAP) episodes.push([r.video_s, []]);
    last = r.video_s;
    const names = obj.split("|").slice(0, 2).map((raw) => match(raw, rooms)[0]);
    if (names.length === 2 && names.every(Boolean) && names[0] !== names[1]) episodes[episodes.length - 1][1].push(names as string[]);
  }
  const starts = new Map<number, number>();
  for (const r of rows) if (r.round && !starts.has(r.round)) starts.set(r.round, r.video_s);
  const key = (s: string[]) => s.join("\u0000");
  for (const [t0, sites] of episodes) {
    const final = [...sites].reverse().find((s) => sites.filter((x) => key(x) === key(s)).length >= 2);
    const rnd = nextRound(starts, t0);
    if (final && rnd !== null) out.set(rnd, final);
  }
  return out;
}
