/**
 * The replay store as the app sees it (a port of r6playbook/replays.py: stored(), queue naming,
 * one record per match). <data>/replays/Match-*.json, plus _maps.json and _queues.json (map ids and
 * queues the player named).
 */
import * as fs from "fs";
import * as path from "path";
import { pyJson, writeText } from "./files";
import { parseLocal } from "./py";

export const MATCH_TYPES: Record<number, string> = { 1: "Quick Match", 2: "Ranked", 3: "Custom game", 4: "Custom game", 7: "Unranked", 8: "Standard", 9: "Unranked", 22: "Ranked Solo/Duo" };
export const PLAYLISTS: Record<number, string> = { 245225348570: "Ranked", 416350367764: "Unranked", 414625537378: "Quick Match", 459529061869: "Ranked Solo/Duo" };
export const QUEUE_NAMES = ["Ranked Solo/Duo", "Ranked Flex", "Ranked", "Unranked", "Quick Match", "Arcade", "Other"];
export const NEW_QUEUE = "New queue";
const SPLIT_SEASON: [number, number] = [11, 4];
const OLD_RANKED = 245225348570;

export const seasonOf = (version: any): string | null => /^(Y\d+S\d+)/.exec(String(version || ""))?.[1] ?? null;
const seasonTuple = (s: any): [number, number] | null => {
  const m = /^Y(\d+)S(\d+)/.exec(String(s || ""));
  return m ? [+m[1], +m[2]] : null;
};
const before = (a: [number, number], b: [number, number]) => a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]);
export const queueKey = (mtype: any, playlist: any) => (playlist ? `p${playlist}` : `t${mtype}`);
export const isRanked = (q: any) => String(q || "").trim().toLowerCase().startsWith("ranked");

export function queueOf(mtype: number | null, playlist: number | null, learned: Record<string, string> | null, season: string | null): [string, boolean] {
  const st = seasonTuple(season);
  if (playlist != null && playlist in PLAYLISTS && st && before(st, SPLIT_SEASON)) return [PLAYLISTS[playlist], true];
  const named = (learned || {})[queueKey(mtype, playlist)];
  if (named) return [named, true];
  if (playlist === OLD_RANKED && st && !before(st, SPLIT_SEASON)) return ["Ranked Flex", true];
  if (playlist != null && playlist in PLAYLISTS) return [PLAYLISTS[playlist], true];
  if (playlist == null && mtype != null && mtype in MATCH_TYPES) return [MATCH_TYPES[mtype], true];
  if (mtype === 2) return [`Ranked (${NEW_QUEUE.toLowerCase()})`, false];
  if (mtype != null && mtype in MATCH_TYPES && mtype !== 1 && mtype !== 7) return [MATCH_TYPES[mtype], true];
  return [`${NEW_QUEUE} (type ${mtype})`, false];
}

function readJson(file: string): any {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return null;
  }
}
export const learnedMaps = (store: string): Record<string, string> => readJson(path.join(store, "_maps.json")) || {};
export const learnedQueues = (store: string): Record<string, string> => {
  const d = readJson(path.join(store, "_queues.json"));
  return d && typeof d === "object" && !Array.isArray(d) ? d : {};
};

/** Every match kept, oldest first; a game events record gives way to the replay file of the same
 * match, which takes the rounds it lacks from it. */
export function stored(store: string): any[] {
  const learned = learnedMaps(store), queues = learnedQueues(store);
  let files: string[] = [];
  try {
    files = fs.readdirSync(store).filter((f) => /^Match-.*\.json$/.test(f));
  } catch {
    return [];
  }
  files.sort((a, b) => (a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0));
  const out: any[] = [];
  for (const f of files) {
    const m = readJson(path.join(store, f));
    if (!m || typeof m !== "object") continue;
    if (!m.map && learned[String(m.map_id)]) m.map = learned[String(m.map_id)];
    if (!("season" in m)) m.season = seasonOf(m.version);
    if (m.queue_key) {
      const pl = m.playlist, st = seasonTuple(m.season);
      if (pl != null && pl in PLAYLISTS && st && before(st, SPLIT_SEASON)) [m.match_type, m.queue_known] = [PLAYLISTS[pl], true];
      else if (queues[m.queue_key]) [m.match_type, m.queue_known] = [queues[m.queue_key], true];
      else if (m.queue_known === false && m.match_type_id != null) [m.match_type, m.queue_known] = queueOf(m.match_type_id, pl, null, m.season);
    }
    if (!("queue_known" in m)) m.queue_known = true;
    out.push(m);
  }
  return onePerMatch(out).sort((a, b) => (a.started < b.started ? -1 : a.started > b.started ? 1 : 0));
}

function onePerMatch(recs: any[], withinS = 180): any[] {
  const files = recs.filter((m) => m.source !== "gep");
  const out = [...files];
  for (const g of recs.filter((m) => m.source === "gep")) {
    const t = parseLocal(g.started)!.getTime();
    const f = files.find((f) => f.map === g.map && Math.abs(parseLocal(f.started)!.getTime() - t) / 1000 <= withinS);
    if (!f) out.push(g);
    else fillRounds(f, g);
  }
  return out;
}

function fillRounds(f: any, g: any): void {
  const have = new Set((f.rounds || []).map((x: any) => x.round));
  const extra = (g.rounds || []).filter((x: any) => !have.has(x.round));
  if (!extra.length) return;
  f.rounds = [...(f.rounds || []), ...extra].sort((a: any, b: any) => a.round - b.round);
  if (f.intel && g.intel) {
    const got = new Set((f.intel.rounds || []).map((x: any) => x.round));
    f.intel.rounds = [...(f.intel.rounds || []), ...(g.intel.rounds || []).filter((x: any) => !got.has(x.round))].sort((a: any, b: any) => a.round - b.round);
  }
  f.filled_from = g.key;
}

/** The season of the newest replay file (game events don't say which season it is). */
export function latestSeason(store: string): string | null {
  const files = stored(store).filter((m) => m.source !== "gep");
  return files.length ? files[files.length - 1].season ?? null : null;
}

/** Name a queue the app didn't know (a key from queue_key). */
export function learnQueue(key: string, name: string, store: string): void {
  if (!/^(?:[pt]\d{1,15}|tNone)$/.test(key || "")) throw new Error("no such queue");
  name = Array.from(String(name || "").split(/\s+/).filter(Boolean).join(" ")).slice(0, 30).join("");
  if (!name) throw new Error("give the queue a name");
  const d = learnedQueues(store);
  d[key] = name;
  writeText(path.join(store, "_queues.json"), pyJson(d));
}

/** A map id the lists don't know, named by the player or a scanned recording of the same match. */
export function learnMap(mapId: number | string, name: string, store: string): void {
  const d = learnedMaps(store);
  if (d[String(mapId)] !== name) {
    d[String(mapId)] = name;
    writeText(path.join(store, "_maps.json"), pyJson(d));
  }
}
