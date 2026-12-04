/**
 * The playbook, reading (a port of r6playbook/playbook.py: plays, calls, the rounds of the match
 * replays and which play was called in each). Writing stays with the Python app for now.
 */
import * as fs from "fs";
import * as path from "path";
import { ratio } from "./difflib";
import { erf } from "./erf";
import { UserError } from "./errors";
import { writeJson } from "./files";
import { gameFile } from "./gameData";
import { MAP_NAMES } from "./maps";
import { isoLocal, parseLocal, pyFloat, pyInt, pyRound, pySlice, pySum } from "./py";

export const PLANT_CREDIT = 0.5;
export const PRE_MATCH_S = 15 * 60;
export const ROUND_START_S = 30;

export function read(file: string, fallback: any): any {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}

export const starters = (): any[] =>
  (read(gameFile("starter_plays.json"), { plays: [] }).plays || []).map((p: any) => ({ ...p, map: p.map ?? "", site: p.site ?? "", origin: "starter", hidden: false }));

/** Every play, starters first. Starter plays you haven't got yet (added in a later version) join
 * your playbook (saved, as Python's load does); ones you edited or hid stay as you left them. */
export function load(store: string): any[] {
  const data = read(store, null) || { version: 1, plays: [] };
  const have = new Set(data.plays.map((p: any) => p.id)), removed = new Set(data.removed || []);
  const fresh = starters().filter((p) => !have.has(p.id) && !removed.has(p.id));
  if (fresh.length || !fs.existsSync(store)) {
    data.plays = [...fresh, ...data.plays];
    writeJson(store, data);
  }
  return data.plays;
}

export const removedNames = (store: string): Record<string, string> => read(store, {}).removed_names || {};
export const calls = (file: string): any[] => read(file, { calls: [] }).calls;

export function fits(play: any, map: string | null | undefined, side: string | null | undefined): boolean {
  return (!play.map || !map || play.map === map) && ([undefined, null, "any"].includes(play.side) || !side || play.side === side);
}

const roundNo = (name: string) => {
  const m = /-R(\d+)\.rec$/.exec(name);
  return m ? Number(m[1]) : null;
};
const byPair = (a: [number, number], b: [number, number]) => a[0] - b[0] || a[1] - b[1];

/** (round, from, to) in epoch seconds: a round runs from the end of the one before (the match
 * start, less PRE_MATCH_S, for the first) to the moment its replay file was written. */
export function roundWindows(rep: any): [number, number, number][] {
  let ends: [number, number][] = Object.entries<any>(rep.files || {})
    .map(([k, v]) => [roundNo(k), Number(v)] as [number | null, number])
    .filter((x): x is [number, number] => x[0] !== null)
    .sort(byPair);
  const have = new Set(ends.map(([n]) => n));
  const fromEvents = (rep?.intel?.rounds || []).filter((x: any) => x.end_epoch && !have.has(Number(x.round))).map((x: any) => [Number(x.round), Number(x.end_epoch)] as [number, number]);
  ends = [...ends, ...fromEvents].sort(byPair);
  const started = typeof rep.started === "string" ? parseLocal(rep.started) : null;
  let prev = started ? started.getTime() / 1000 - PRE_MATCH_S : ends.length ? ends[0][1] - 600 - PRE_MATCH_S : 0;
  const out: [number, number, number][] = [];
  for (const [n, t] of ends) {
    out.push([n, prev, t]);
    prev = t;
  }
  return out;
}

export function score(side: string | null, won: boolean | null | undefined, planted: boolean): number | null {
  if (won == null) return null;
  if (won) return 1.0;
  return side === "attack" && planted ? PLANT_CREDIT : 0.0;
}

/** Each round of a replay: {match, map, started, round, side, site, won, planted, score}. */
export function roundsOf(rep: any): any[] {
  const intel = new Map<any, any>();
  for (const x of rep?.intel?.rounds || []) intel.set(x.round ?? null, x);
  return (rep.rounds || []).map((r: any) => {
    const x = intel.get(r.round ?? null) || {};
    const won = x.won != null ? x.won : r.won ?? null, side = r.side || x.role || null, planted = Boolean(x.plant);
    return { match: rep.key ?? null, map: rep.map || "", started: rep.started ?? null, match_type: rep.match_type ?? null, round: r.round ?? null, side, site: x.site || "", won, planted, score: score(side, won, planted) };
  });
}

const k2 = (key: string, n: any) => `${key}\u0000${n}`;

/** {(match key, round): the click that counts}: the last click in each round's window. */
export function link(clicks: any[], reps: any[]): Map<string, any> {
  const wins = reps.flatMap((rep) => roundWindows(rep).map(([n, a, b]) => [rep.key, n, a, b] as [string, number, number, number]));
  const out = new Map<string, any>();
  for (const c of [...clicks].sort((a, b) => a.t - b.t))
    for (const [key, n, a, b] of wins)
      if (a < c.t && c.t <= b) {
        out.set(k2(key, n), c);
        break;
      }
  return out;
}

/** Every round a play was called in, with how it went. voice: {(match key, round): call}. */
export function uses(plays: any[], clicks: any[], reps: any[], voice: Map<string, any> = new Map(), names: Record<string, string> = {}): any[] {
  const byId = new Map(plays.map((p) => [p.id, p]));
  const clicked = link(clicks, reps);
  const out: any[] = [];
  for (const rep of reps)
    for (const r of roundsOf(rep)) {
      const k = k2(rep.key, r.round), c = clicked.get(k) || voice.get(k);
      if (!c) continue;
      const p = byId.get(c.play_id);
      out.push({ ...r, play_id: c.play_id, play: p ? p.name : names[c.play_id] ?? "(deleted play)", source: c.source ?? "click", call_id: c.id ?? null, t: c.t ?? null, text: c.text ?? "" });
    }
  return out;
}
export const useKey = k2;

// ---- voice ----------------------------------------------------------------------------------

export const norm = (s: string) => (s || "").toLowerCase().replace(/’/g, "'").replace(/[^a-z0-9' ]/g, " ").split(/\s+/).filter(Boolean).join(" ");

export function voiceNames(play: any): string[] {
  const out = [norm(play.name)];
  for (const a0 of play.aliases || []) {
    const a = norm(a0);
    if (a.includes(" ") || a.length >= 8) out.push(a);
  }
  return [...new Set(out)].filter((n) => n.length >= 4);
}

const CALL_WORDS = "(?:let'?s|lets|we(?:'re| are)? (?:gonna|going to|should|can|will)|we'll|gonna|run|do|call|play|go|try)";
const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

/** The play a phrase calls, or null: the name said anywhere, or a voice name right after a call. */
export function voicePlay(text: string, plays: any[]): any | null {
  const t = norm(text);
  let best: [number, any] | null = null;
  for (const p of plays)
    voiceNames(p).forEach((n, i) => {
      const name = esc(n);
      const rx = i === 0 ? `(?<![a-z0-9])${name}(?![a-z0-9])` : `\\b${CALL_WORDS}\\s+(?:(?:a|an|the|our|that|with|it)\\s+)?${name}(?![a-z0-9])`;
      if (new RegExp(rx).test(t) && (!best || n.length > best[0])) best = [n.length, p];
    });
  return best ? best[1] : null;
}

/** {round: call} from a recorded match's mic phrases (<prefix>_said.csv). */
export function voiceCalls(said: any[], plays: any[], map: string | null, sides: Map<any, any>): Map<number, any> {
  const out = new Map<number, any>();
  for (const p of [...said].sort((a, b) => (pyFloat(a.video_s || 0) ?? 0) - (pyFloat(b.video_s || 0) ?? 0))) {
    const rnd = pyInt(p.round);
    if (rnd === null || out.has(rnd)) continue;
    const clock = p.clock_s;
    const early = ["prep", "ban"].includes(p.phase) || (p.phase === "action" && clock != null && clock !== "" && (pyFloat(clock) ?? -1) >= 180 - ROUND_START_S);
    if (!early) continue;
    const got = voicePlay(p.text || "", plays.filter((x) => fits(x, map, sides.get(rnd))));
    if (got) out.set(rnd, { id: null, play_id: got.id, source: "voice", text: (p.text || "").trim(), video_s: pyFloat(p.video_s || 0) ?? 0 });
  }
  return out;
}

export const storeIn = (dir: string) => ({ plays: path.join(dir, "playbook.json"), calls: path.join(dir, "play_calls.json") });

// ---- plays: cleaning and saving -------------------------------------------------------------

export const SIDES = ["attack", "defense", "any"];
export const KINDS = ["site / hit", "setup / hold", "tempo", "rotate / retake", "plant / defuse", "utility", "role", "together / numbers", "pick / ban"];
export const MIN_USES = 5, PRIOR = 4, SURE = 0.75, MIN_GAP = 0.05;
export const LIMITS = { name: 60, summary: 400, step: 160, steps: 8, alias: 40, aliases: 6, site: 80 };
export const CALL_SOURCES = ["click", "phone", "hotkey", "tray"];
export const FOLDERS = ["favorites", "basic", "imported", "all"];

const hex = (n: number) => require("crypto").randomBytes(n).toString("hex");
const pyStrOf = (v: any): string => (v == null || v === false || v === "" || v === 0 ? "" : typeof v === "string" ? v : Array.isArray(v) || typeof v === "object" ? JSON.stringify(v) : String(v));
export const cleanText = (v: any, n: number) => pySlice(pyStrOf(v).split(/\s+/).filter(Boolean).join(" "), n);
const splitLines = (s: string) => s.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/);

function cleanSource(s: any): any {
  if (!s || typeof s !== "object" || Array.isArray(s)) return null;
  let url: string | null = String(s.url || "").trim();
  url = /^https?:\/\/\S+$/.test(url) && Array.from(url).length <= 500 ? url : null;
  const title = cleanText(s.title, 120) || null;
  return title || url ? { title, url } : null;
}

/** A play as stored, or a UserError for one that can't be saved. */
export function cleanPlay(p: any, maps?: string[]): any {
  const name = cleanText(p.name, LIMITS.name);
  if (!name) throw new UserError("a play needs a name");
  const side = p.side || "any";
  if (!SIDES.includes(side)) throw new UserError("side must be attack, defense or any");
  const mp = cleanText(p.map, 40);
  if (mp && !(maps || MAP_NAMES).includes(mp)) throw new UserError(`unknown map: ${mp}`);
  const kind = p.kind || "site / hit";
  if (!KINDS.includes(kind)) throw new UserError(`unknown kind: ${kind}`);
  let steps = p.steps || [];
  if (typeof steps === "string") steps = splitLines(steps);
  let aliases = p.aliases || [];
  if (typeof aliases === "string") aliases = aliases.split(",");
  return {
    id: String(p.id || ""), name, side, map: mp, site: mp ? cleanText(p.site, LIMITS.site) : "", kind, summary: cleanText(p.summary, LIMITS.summary),
    steps: steps.map((x: any) => cleanText(x, LIMITS.step)).filter(Boolean).slice(0, LIMITS.steps),
    aliases: aliases.map((x: any) => cleanText(x, LIMITS.alias).toLowerCase()).filter(Boolean).slice(0, LIMITS.aliases),
    operators: (p.operators || []).map((x: any) => cleanText(x, 24)).filter(Boolean).slice(0, 8),
    source: cleanSource(p.source), hidden: Boolean(p.hidden),
  };
}

const nowIso = () => isoLocal(new Date());
const emptyStore = () => ({ version: 1, plays: [] as any[] });

/** Add a play (no id) or change one. A starter you change stays a starter (by id). */
export function save(play: any, store: string): any {
  load(store);
  let p = cleanPlay(play);
  const data = read(store, emptyStore());
  const old = p.id ? data.plays.find((x: any) => x.id === p.id) : null;
  if (p.id && !old) throw new UserError("no such play");
  if (!old) {
    Object.assign(p, { id: "p-" + hex(4), origin: "mine", created: nowIso() });
    data.plays.push(p);
  } else {
    const keep = new Set(["operators", "source"].filter((k) => !(k in play)));
    for (const [k, v] of Object.entries(p)) if (k !== "id" && !keep.has(k)) old[k] = v;
    p = old;
  }
  writeJson(store, data);
  return p;
}

/** Delete one of your plays (its calls stay in the record, under its name); starters are hidden. */
export function remove(playId: string, store: string): boolean {
  load(store);
  const data = read(store, emptyStore());
  const p = data.plays.find((x: any) => x.id === playId);
  if (!p) return false;
  if (p.origin === "starter") p.hidden = true;
  else {
    p.removed = true;
    data.plays = data.plays.filter((x: any) => x.id !== playId);
    (data.removed_names ||= {})[playId] = p.name;
  }
  writeJson(store, data);
  return true;
}

export function folder(play: any): string {
  if (play.origin === "starter") return "basic";
  if (play.source) return "imported";
  return play.origin === "team" ? "team" : "mine";
}

export const favorites = (store: string): string[] => [...(read(store, {}).favorites || [])];

export function setFavorite(playId: any, on: boolean, store: string): string[] {
  load(store);
  playId = String(playId || "");
  if (!playId) throw new UserError("which play?");
  const data = read(store, emptyStore());
  const fav = (data.favorites || []).filter((x: string) => x !== playId);
  if (on) fav.push(playId);
  data.favorites = fav;
  writeJson(store, data);
  return fav;
}

export function setFavorites(ids: any[], store: string): string[] {
  load(store);
  const data = read(store, emptyStore());
  data.favorites = [...new Set(ids.filter(Boolean).map(String))];
  writeJson(store, data);
  return data.favorites;
}

// ---- calls ----------------------------------------------------------------------------------

/** A click (in the app, a numpad key, the tray): this play for the round being played or about
 * to start. extra: other plays you can call (the team's). */
export function call(playId: string, opts: { map?: string; side?: string; site?: string; t?: number | null; calls: string; store: string; extra?: any[]; source?: string }): any {
  if (![...load(opts.store), ...(opts.extra || [])].some((p) => p.id === playId)) throw new UserError("no such play");
  const c = {
    id: "c-" + hex(5), play_id: playId, t: pyRound(Number(opts.t || Date.now() / 1000), 2), map: cleanText(opts.map, 40),
    side: SIDES.includes(opts.side || "") ? opts.side : "", site: cleanText(opts.site, LIMITS.site), source: CALL_SOURCES.includes(opts.source || "") ? opts.source : "click",
  };
  const data = read(opts.calls, { calls: [] });
  data.calls.push(c);
  writeJson(opts.calls, data);
  return c;
}

export function uncall(callId: string, file: string): boolean {
  const data = read(file, { calls: [] });
  const n = data.calls.length;
  data.calls = data.calls.filter((c: any) => c.id !== callId);
  if (data.calls.length === n) return false;
  writeJson(file, data);
  return true;
}

/** Clicks that don't belong to a stored match yet (its match report isn't read until it ends). */
export function pending(clicks: any[], reps: any[]): any[] {
  const wins = reps.flatMap((rep) => roundWindows(rep).map(([, a, b]) => [a, b]));
  return clicks.filter((c) => !wins.some(([a, b]) => a < c.t && c.t <= b));
}

// ---- sites ----------------------------------------------------------------------------------

const TERMS = () => read(gameFile("strategy_terms.json"), {});

function rooms(site: string): string[] {
  return (site || "").split(/\s*[,/]\s*/).filter((p) => p.trim()).map((p) => norm(p.replace(/^\s*(?:B|1F|2F|3F|EXT)\s+/i, "")).replaceAll("'", "")).sort();
}

/** Two names of a bomb site agree ('1F Tellers' Office, 1F Archives' and 'Tellers / Archives'). */
export function sameSite(a: string, b: string): boolean {
  const ra = rooms(a), rb = rooms(b);
  if (!ra.length || !rb.length || ra.length !== rb.length) return false;
  return ra.every((x) => Math.max(...rb.map((y) => ratio(x, y))) >= 0.8 || rb.some((y) => x.includes(y) || y.includes(x)));
}

/** A map's bomb sites as the game names them: from your reports first, then the research list. */
export function sites(map: string, reps: any[] = []): string[] {
  const out: string[] = [];
  for (const rep of reps)
    if (rep.map === map)
      for (const x of rep?.intel?.rounds || []) {
        const s = x.site;
        if (s && !out.some((o) => sameSite(s, o))) out.push(s);
      }
  for (const s of (TERMS().sites || {})[(map || "").toLowerCase()] || []) {
    const fl = s.floor || "";
    const name = s.site.split("/").map((r: string) => `${fl} ${r.trim()}`.trim()).join(", ");
    if (!out.some((o) => sameSite(name, o))) out.push(name);
  }
  const floor: Record<string, number> = { B: 0, "1F": 1, "2F": 2, "3F": 3 };
  const k = (s: string) => floor[s.split(" ")[0]] ?? 9;
  return out.sort((a, b) => k(a) - k(b) || (a < b ? -1 : a > b ? 1 : 0));
}

export const termSiteMaps = (): string[] => Object.keys(TERMS().sites || {});

// ---- the record and recommendations -------------------------------------------------------

function betaSure(total: number, n: number, base: number): number {
  const a = total + 1, b = n - total + 1, mean = a / (a + b);
  const sd = Math.sqrt((a * b) / ((a + b) ** 2 * (a + b + 1)));
  const z = sd ? (mean - base) / sd : 0.0;
  return 0.5 * (1 + erf(z / Math.SQRT2));
}

/** n rounds, their score, the shrunk rate, and a verdict against base. */
export function record(rows: any[], base: number): any {
  const scored = rows.filter((r) => r.score != null);
  const n = scored.length, total = pySum(scored.map((r) => r.score)), won = scored.filter((r) => r.won).length;
  const shrunk = (total + PRIOR * base) / (n + PRIOR), sure = n ? betaSure(total, n, base) : 0.5;
  const verdict = n === 0 ? "new" : n < MIN_USES ? "trying" : shrunk - base >= MIN_GAP && sure >= SURE ? "recommended" : base - shrunk >= MIN_GAP && 1 - sure >= SURE ? "avoid" : "even";
  return { n, won, score: pyRound(total, 2), rate: n ? pyRound(total / n, 3) : null, shrunk: pyRound(shrunk, 3), sure: pyRound(sure, 2), verdict, needed: Math.max(0, MIN_USES - n) };
}

/** Your usual score per round on this map and side; all maps when the map has too few rounds. */
export function baseline(reps: any[], map: string | null, side: string | null): any {
  const pick = (m: string | null) => reps.flatMap(roundsOf).filter((r) => r.score != null && (!m || r.map === m) && (!side || r.side === side));
  let rows = pick(map), where = map || "all maps";
  if (rows.length < MIN_USES * 2) [rows, where] = [pick(null), "all maps"];
  const rate = rows.length ? pySum(rows.map((r) => r.score)) / rows.length : 0.5;
  return { rate: pyRound(rate, 3), rounds: rows.length, where };
}

/** The Playbook tab's view of a map and side: each play that fits with its record here, on this
 * site and on all maps, and the calls to make, best first. */
export function board(plays: any[], allUses: any[], reps: any[], map: string | null, side: string | null, site: string | null = null): any {
  const base = baseline(reps, map, side), b = base.rate;
  const out: any[] = [];
  for (const p of plays) {
    if (p.hidden || !fits(p, map, side)) continue;
    const mine = allUses.filter((u) => u.play_id === p.id && (!side || u.side === side));
    const here = mine.filter((u) => !map || u.map === map);
    const onSite = here.filter((u) => site && sameSite(u.site, site));
    const bySite = new Map<string, any[]>();
    for (const u of here)
      if (u.site) {
        const key = [...bySite.keys()].find((k) => sameSite(k, u.site)) ?? u.site;
        if (!bySite.has(key)) bySite.set(key, []);
        bySite.get(key)!.push(u);
      }
    out.push({
      ...p, here: record(here, b), all: record(mine, b), on_site: site ? record(onSite, b) : null,
      sites: [...bySite].map(([k, v]) => ({ site: k, ...record(v, b) })).sort((x, y) => y.shrunk - x.shrunk),
    });
  }
  const picks: any[] = [];
  for (const p of out) {
    if (p.here.verdict === "recommended") picks.push({ play_id: p.id, name: p.name, site: "", ...p.here });
    for (const s of p.sites) if (s.verdict === "recommended" && (!site || sameSite(s.site, site))) picks.push({ play_id: p.id, name: p.name, ...s });
  }
  picks.sort((x, y) => -(x.shrunk - b) * x.sure - -(y.shrunk - b) * y.sure || y.n - x.n);
  return { map: map || "", side: side || "", site: site || "", base, plays: out, picks: picks.slice(0, 3), called_here: out.reduce((a, p) => a + p.here.n, 0), min_uses: MIN_USES };
}
