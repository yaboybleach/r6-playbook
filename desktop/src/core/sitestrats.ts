/**
 * The site strats library (data/site_strats.json, docs/plan_site_strats.md) for the in-game
 * playbook's Strats tab (docs/plan_ban_phase_flow.md):
 *
 * - every bomb site of the map, in the library's order (keys 1-4 choose one);
 * - attack: one strat per site until the player picks the site the drones found, then that site's
 *   strats;
 * - defense: once the player picks their site, the team's operators (the top strat's lineup, banned
 *   operators swapped for another of the same role) and the site's strats.
 *
 * Bans: only the enemy's stop your team (your team's only stop theirs), so the list is the enemy's
 * bans in effect this round (matchBans.inEffect). A strat that uses a banned operator is marked
 * "can't run as written", with a substitute when the lineup names one. The order
 * is the library's for now (rankStrats), with strats that can't run moved down.
 */
import * as fs from "fs";
import { gameFile, operators } from "./gameData";
import { mapTitle } from "./maps";
import { opRoles, opSlug } from "./profile";

type Side = "attack" | "defense";
let lib: any = null;
let libFile = "";

export function library(): any {
  const f = gameFile("site_strats.json");
  if (lib && libFile === f) return lib;
  try {
    lib = JSON.parse(fs.readFileSync(f, "utf8"));
  } catch {
    lib = { maps: {} };
  }
  libFile = f;
  return lib;
}

const norm = (s: any) => String(s || "").normalize("NFKD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/[^a-z0-9]/g, "");

/** The library's entry for a map (Siege's map id, or a map name). */
export function mapEntry(map: string | null): any | null {
  if (!map) return null;
  const k = norm(mapTitle(map));
  for (const [key, m] of Object.entries<any>(library().maps || {})) if (norm(key) === k || norm(m.name) === k) return m;
  return null;
}

/** Operator names of a side (attack: attackers), as the game spells them. */
export function sideOps(side: Side): string[] {
  const o = operators();
  return Object.values<any>(side === "attack" ? o.attackers : o.defenders).map((x) => x.name).sort((a, b) => a.localeCompare(b));
}

/** The operators a strat relies on: its lineup, plus any operator its text names. */
export function usesOf(e: any, side: Side): string[] {
  const out = new Set<string>(e.lineup || []);
  const text = ` ${String(e.summary || "")} `;
  for (const n of sideOps(side)) if (new RegExp(`[^\\p{L}]${n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}[^\\p{L}]`, "u").test(text)) out.add(n);
  return [...out];
}

/** Another operator for a banned one: the same main role, not banned, not already in the lineup;
 * the player's own best first (prefer: names, best first), else the game's list order. */
export function substitute(op: string, side: Side, banned: Set<string>, taken: Set<string>, prefer: string[] = []): string | null {
  const role = opRoles(op, side)[0];
  if (!role) return null;
  const free = (n: string) => !banned.has(norm(n)) && !taken.has(norm(n)) && norm(n) !== norm(op);
  const same = (n: string) => opRoles(n, side)[0] === role;
  return prefer.find((n) => free(n) && same(n)) ?? sideOps(side).find((n) => free(n) && same(n)) ?? null;
}

/** A strat as the overlay shows it: what it uses that's banned, and the swaps for its lineup. */
function withBans(e: any, side: Side, banned: Set<string>, prefer: string[]): any {
  const uses = usesOf(e, side);
  const blocked = uses.filter((n) => banned.has(norm(n)));
  const taken = new Set<string>((e.lineup || []).map(norm));
  const subs: Record<string, string | null> = {};
  for (const n of blocked) {
    const s = substitute(n, side, banned, taken, prefer);
    subs[n] = s;
    if (s) taken.add(norm(s));
  }
  return {
    id: e.id, name: e.name, summary: e.summary, lineup: e.lineup || [], uses, confidence: e.confidence ?? null, reviewed: Boolean(e.reviewed),
    blocked, subs, runs: blocked.length === 0, swappable: blocked.every((n) => subs[n]),
  };
}

/** The strats in the order to show them. For now the library's, with those that can't run (a banned
 * operator with no swap) moved down. How strats are ranked is decided later. */
export function rankStrats(strats: any[], _ctx: any = {}): any[] {
  return [...strats].sort((a, b) => Number(!a.swappable) - Number(!b.swappable));
}

/** The team's five operators for a defended site: the top strat with a lineup, banned operators
 * swapped by role, filled up to five from the site's other strats. */
export function teamPicks(strats: any[], side: Side, banned: Set<string>, prefer: string[] = []): { op: string; was: string | null }[] {
  const out: { op: string; was: string | null }[] = [];
  const taken = new Set<string>();
  const add = (n: string, was: string | null) => {
    if (out.length >= 5 || taken.has(norm(n))) return;
    out.push({ op: n, was });
    taken.add(norm(n));
  };
  const first = strats.find((s) => s.lineup.length);
  for (const s of first ? [first, ...strats.filter((x) => x !== first)] : strats) {
    for (const n of s.lineup.length ? s.lineup : s.uses) {
      if (!banned.has(norm(n))) add(n, null);
      else {
        const sub = substitute(n, side, banned, taken, prefer);
        if (sub) add(sub, n);
      }
    }
  }
  return out;
}

/**
 * The Strats tab: map, side, the sites (n = the key that picks it), the chosen site, the strats to
 * show and (defense, site chosen) the team's operators. bans: the operators of your side the enemy banned (in effect this round);
 * prefer: the player's own best operators on this side, best first (Pick / Ban).
 */
export function stratsView(map: string | null, side: Side, site: number | null, bans: string[] = [], prefer: string[] = []): any {
  const m = mapEntry(map);
  if (!m) return { map: map ? mapTitle(map) : null, side, known: false, sites: [], site: null, strats: [], team: [] };
  const banned = new Set(bans.map(norm));
  const sites = (m.sites || []).slice(0, 4).map((s: any, i: number) => ({ n: i + 1, site: s.site, floor: s.floor || "" }));
  const chosen = site && site >= 1 && site <= sites.length ? site : null;
  const of = (s: any) => rankStrats((s[side] || []).map((e: any) => withBans(e, side, banned, prefer)));
  let strats: any[];
  if (chosen) strats = of(m.sites[chosen - 1]).map((e) => ({ ...e, site: chosen }));
  else strats = m.sites.slice(0, 4).map((s: any, i: number) => ({ ...(of(s)[0] || null), site: i + 1 })).filter((e: any) => e.id); // one per site
  const team = side === "defense" && chosen ? teamPicks(strats, side, banned, prefer) : [];
  return { map: m.name ? mapTitle(m.name) : mapTitle(map), side, known: true, sites, site: chosen, strats, team, unreviewed: strats.some((e) => !e.reviewed) };
}

export { opSlug };
