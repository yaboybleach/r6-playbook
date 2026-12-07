/**
 * Frames in, a scored match out (a port of r6playbook/pipeline.compute_match). The Overwolf app
 * has no voice recognition, so there are no heard callouts here.
 */
import { correctEvents } from "../core/dissect";
import { resolveRows, roundSites } from "./callouts";
import { build } from "./events";
import { findFights } from "./fights";
import { autoLoadouts, footageSides, roundEnemies } from "./lineup";
import { Loadout } from "./loadout";
import { buildPlays } from "./plays";
import { roundTotals, scoreDefense, scoreDetections, scoreHolds, scoreOperatorRules, scoreRoster, scoreSiteFound, scoreUtility } from "./score";

const ROLES: Record<string, string> = { attacker: "attack", attack: "attack", defender: "defense", defense: "defense" };
const byKey = (a: [any, any], b: [any, any]) => (a[0] ?? -1) - (b[0] ?? -1);

/** rows: frame readings (changed in place). replay: the match's round intel (its kills and deaths
 * correct the scan's, and its round roles fill sides the HUD couldn't tell). */
export function computeMatch(rows: any[], map: string | null = null, side: string | null = null, given: Map<number, Loadout> | null = null, replay: any = null, log: (l: string) => void = () => {}): any {
  map = resolveRows(rows, map);
  let events: any[];
  [rows, events] = build(rows, side);
  if (side === null) {
    const fix = new Map([...footageSides(rows)].filter(([rnd, s]) => s !== (rows.find((r) => r.round === rnd)?.side ?? null)));
    if (fix.size) {
      log("side from the operator played: " + [...fix].sort(byKey).map(([k, v]) => `R${k} ${v}`).join(", "));
      [rows, events] = build(rows, side, fix);
    }
  }
  if (side === null && replay && replay.rounds && replay.rounds.length) {
    const roles = new Map<string, string | undefined>(replay.rounds.map((x: any) => [String(x.round), ROLES[String(x.role || "").toLowerCase()]]));
    const seen = new Map<string, any>();
    for (const r of rows) if (r.round && !seen.has(String(r.round))) seen.set(String(r.round), r.side ?? null);
    const gaps = new Map<any, string>();
    for (const [k, s] of seen) if (!s && roles.get(k)) gaps.set(/^\d+$/.test(k) ? Number(k) : k, roles.get(k)!);
    if (gaps.size) {
      log("side from the match record: " + [...gaps].sort(byKey).map(([k, v]) => `R${k} ${v}`).join(", "));
      [rows, events] = build(rows, side, new Map([...footageSides(rows), ...gaps]));
    }
  }
  let fixes: string[] = [];
  if (replay && replay.rounds && replay.rounds.length) [events, fixes] = correctEvents(events, rows, replay.rounds, log);
  const [auto, lineups] = autoLoadouts(rows);
  const loadouts = new Map([...auto, ...(given || [])]);
  const fights = findFights(rows, events);
  const sites = roundSites(rows, map);
  for (const f of fights) f.site = f.side === "defense" ? (sites.get(f.round) || []).join("|") : "";
  const plays = buildPlays(rows, events, fights, loadouts);
  const seenRounds = new Map<string, [any, any]>();
  for (const r of rows) if (r.round) seenRounds.set(`${r.round}|${r.side}`, [r.round, r.side ?? null]);
  const rounds = [...seenRounds.values()].sort((a, b) => a[0] - b[0] || String(a[1] ?? "") .localeCompare(String(b[1] ?? "")));
  const sides = new Map<any, any>(rounds);
  const utility = scoreUtility(events, fights, sides, loadouts);
  const intel = [...scoreRoster(rows, sides), ...scoreDefense(rows, events, sides, loadouts), ...scoreHolds(rows, events), ...scoreSiteFound(events, sides), ...scoreOperatorRules(rows, events, sides, loadouts)];
  const won = new Map<any, any>();
  for (const x of (replay && replay.rounds) || []) if (x.round != null) won.set(typeof x.round === "string" && /^\d+$/.test(x.round) ? Number(x.round) : x.round, x.won);
  intel.push(...scoreDetections(rows, events, fights, sides, lineups, won, sites));
  const items = [...intel, ...utility].sort((a, b) => a.video_s - b.video_s);
  const totals = roundTotals(fights, rounds, items);
  const enemies = roundEnemies(rows);
  return { map_name: map, rows, events, fights, plays, enemies, items, rounds, totals, loadouts, lineups, sites, replay_fixes: fixes };
}
