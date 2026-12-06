/**
 * Picks and bans from the player's own match history (the in-game playbook's Pick / Ban panel):
 *
 * - maps: the 5 maps in the ranked pool (data/maps.json) with the best match win %;
 * - operator bans: the enemy operators the player's team loses to most (loss % of the rounds the
 *   enemy had that operator), attackers from your defence rounds, defenders from your attack rounds;
 * - operator picks: the player's own operators by round win %, for the side they're on.
 *
 * On a known map the operator lists use that map's rounds when there are enough of them, else every
 * map's (and say so). A match stored twice (from Siege's replay file and from game events) counts once.
 */
import { rankedPool } from "./gameData";
import { mapTitle } from "./maps";

export const MIN_MATCHES = 3; // a map needs this many finished matches
export const MIN_ROUNDS = 5; // an operator needs this many rounds
const TOP_MAPS = 5, TOP_OPS = 5, ENOUGH = 3; // ENOUGH: rows a map's own list needs, else every map's

type Side = "attack" | "defense";
export interface Row { name: string; n: number; pct: number }

const norm = (s: any) => String(s || "").toLowerCase().replace(/[^a-z0-9]/g, "");
const opName = (s: any) => {
  const t = String(s || "").trim();
  return t && t === t.toUpperCase() ? t.charAt(0) + t.slice(1).toLowerCase() : t;
};

/** The same match from two sources (same map, started within 5 minutes): the one that knows more
 * enemy operators is kept. */
export function distinct(reps: any[]): any[] {
  const known = (r: any) => (r.rounds || []).filter((x: any) => x.enemy_operators?.length).length;
  const t = (r: any) => Date.parse(String(r.started || "")) || 0;
  const out: any[] = [];
  for (const r of [...reps].sort((a, b) => t(a) - t(b))) {
    const i = out.findIndex((o) => norm(o.map) === norm(r.map) && Math.abs(t(o) - t(r)) <= 300_000);
    if (i < 0) out.push(r);
    else if (known(r) > known(out[i])) out[i] = r;
  }
  return out;
}

/** The maps with the best match win % (finished matches; at least MIN_MATCHES), from the ranked
 * pool when it's known (a map out of rotation can't be picked). */
export function topMaps(reps: any[], pool: string[] | null = null): Row[] {
  const inPool = pool ? new Set(pool.map(norm)) : null;
  const by = new Map<string, { name: string; n: number; won: number }>();
  for (const r of reps) {
    if (!r.map || (r.won !== true && r.won !== false)) continue;
    if (inPool && !inPool.has(norm(r.map))) continue;
    const k = norm(r.map), e = by.get(k) ?? { name: mapTitle(r.map), n: 0, won: 0 };
    e.n += 1;
    e.won += Number(r.won);
    by.set(k, e);
  }
  return [...by.values()].filter((e) => e.n >= MIN_MATCHES).map((e) => ({ name: e.name, n: e.n, pct: Math.round((100 * e.won) / e.n) }))
    .sort((a, b) => b.pct - a.pct || b.n - a.n).slice(0, TOP_MAPS);
}

/** Every finished round on one side ("attack" / "defense"), on one map or (map null) all of them. */
function roundsOn(reps: any[], side: Side, map: string | null): any[] {
  const out: any[] = [];
  for (const r of reps) {
    if (map && norm(r.map) !== norm(map)) continue;
    for (const x of r.rounds || []) if (x.side === side && (x.won === true || x.won === false)) out.push(x);
  }
  return out;
}

/** Counts rounds per operator (each operator once a round) and ranks them, best first by `score`. */
function rank(rounds: any[], ops: (x: any) => any[], good: (x: any) => boolean): Row[] {
  const by = new Map<string, { name: string; n: number; good: number }>();
  for (const x of rounds) {
    const seen = new Set<string>();
    for (const o of ops(x)) {
      const k = norm(o);
      if (!k || k === "none" || seen.has(k)) continue;
      seen.add(k);
      const e = by.get(k) ?? { name: opName(o), n: 0, good: 0 };
      e.n += 1;
      e.good += Number(good(x));
      by.set(k, e);
    }
  }
  return [...by.values()].filter((e) => e.n >= MIN_ROUNDS).map((e) => ({ name: e.name, n: e.n, pct: Math.round((100 * e.good) / e.n) }))
    .sort((a, b) => b.pct - a.pct || b.n - a.n).slice(0, TOP_OPS);
}

/** A list for the map when it has enough rows, else every map's: {rows, map: true if this map's}. */
function onMap(reps: any[], side: Side, map: string | null, f: (rounds: any[]) => Row[]): { rows: Row[]; here: boolean } {
  if (map) {
    const rows = f(roundsOn(reps, side, map));
    if (rows.length >= ENOUGH) return { rows, here: true };
  }
  return { rows: f(roundsOn(reps, side, null)), here: false };
}

/** Your operators on a side by round win %. */
export const picks = (reps: any[], side: Side, map: string | null) =>
  onMap(reps, side, map, (rs) => rank(rs.filter((x) => x.my_operator), (x) => [x.my_operator], (x) => x.won === true));

/** Enemy operators by your loss % against them: attackers come from your defence rounds. */
export const bans = (reps: any[], enemies: Side, map: string | null) =>
  onMap(reps, enemies === "attack" ? "defense" : "attack", map, (rs) => rank(rs, (x) => x.enemy_operators || [], (x) => x.won === false));

/** The Pick / Ban panel: maps, attacker and defender bans, and picks for the side you're on. */
export function pickBan(reps: any[], map: string | null, side: Side, pool: string[] | null = rankedPool()): any {
  const all = distinct(reps);
  return {
    map: map ? mapTitle(map) : null, side, matches: all.length,
    maps: topMaps(all, pool),
    ban_attack: bans(all, "attack", map), ban_defense: bans(all, "defense", map),
    pick: picks(all, side, map),
    min_rounds: MIN_ROUNDS, min_matches: MIN_MATCHES,
  };
}
