/**
 * The playbook, reading (a port of r6playbook/playbook.py: plays, calls, the rounds of the match
 * replays and which play was called in each). Writing stays with the Python app for now.
 */
import * as fs from "fs";
import * as path from "path";
import { gameFile } from "./gameData";
import { parseLocal, pyFloat, pyInt } from "./py";

export const PLANT_CREDIT = 0.5;
export const PRE_MATCH_S = 15 * 60;
export const ROUND_START_S = 30;

function read(file: string, fallback: any): any {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}

export const starters = (): any[] =>
  (read(gameFile("starter_plays.json"), { plays: [] }).plays || []).map((p: any) => ({ ...p, map: p.map ?? "", site: p.site ?? "", origin: "starter", hidden: false }));

/** Every play, starters first: the ones you haven't got yet join (in memory; the Python app saves
 * them), the ones you edited or hid stay as you left them. */
export function load(store: string): any[] {
  const data = read(store, null) || { version: 1, plays: [] };
  const have = new Set(data.plays.map((p: any) => p.id)), removed = new Set(data.removed || []);
  return [...starters().filter((p) => !have.has(p.id) && !removed.has(p.id)), ...data.plays];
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

const norm = (s: string) => (s || "").toLowerCase().replace(/’/g, "'").replace(/[^a-z0-9' ]/g, " ").split(/\s+/).filter(Boolean).join(" ");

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
