/**
 * Plays: each fight with what led up to it and what came after, scored in stages (a port of
 * r6playbook/plays.py; see there for the stages and rules). Rules run in the order Python registers
 * them; checks are then grouped by stage, keeping that order within a stage.
 */
import { pyFixed, pyRound } from "../core/py";
import { DESTROY_POPUPS, INFO_WINDOW, duration, signed } from "./fights";
import { Loadout } from "./loadout";
import { EARLY_ROAM_CLOCK, GUNFIGHT, HEALTH_TIERS, LOW_CLOCK, WEIGHTS, floorOf, infoGadgetsUsed, mmss, nameUsed, utilityAvailable } from "./score";

export const STAGES = ["intel_before", "utility", "fight", "intel_after"];
export const STAGE_NAMES: Record<string, string> = { intel_before: "Intel before", utility: "Utility", fight: "Fight", intel_after: "Intel after" };
export const AFTER_WINDOW = 10.0, MIN_DRONE_S = 1.0, REVEAL_GAP = 2.0, LION_PUSH_S = 8.0;
const LION_LIVE: [number, number] = [-4.0, 2.0];

type Check = [string, number, string];
export interface Play { fight: any; loadout: Loadout | null; start_s: number; end_s: number; after: any; events: any[] }
const sideOf = (p: Play) => p.fight.side ?? null;
const rushed = (p: Play) => typeof p.fight.clock === "number" && p.fight.clock < LOW_CLOCK;
const split = (s: any) => String(s || "").split("|").filter(Boolean);
const uniq = (xs: string[]) => [...new Set(xs)];
const f0 = (x: number) => pyFixed(x, 0);

/** Lion scans around a fight, in s from its start (negative: before). */
function scanTimes(f: any): number[] {
  const out: number[] = [];
  for (const x of String(f.lion_scans || "").split("|")) {
    const v = x.replace(/s+$/, "");
    if (/^\s*[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i.test(v)) out.push(Number(v));
  }
  return out.sort((a, b) => a - b);
}

function warnedBefore(p: Play): Check {
  const f = p.fight;
  const called = uniq(split(f.team_callouts_before)), calledRooms = split(f.team_callout_rooms_before), cams = split(f.drone_rooms_before);
  if (f.room && calledRooms.includes(f.room)) return ["info", WEIGHTS.info_same_area, `a teammate called out ${f.room} in the 15 s before`];
  if (f.room && cams.includes(f.room)) return ["info", WEIGHTS.cams_same_area, `watched ${f.room} on cameras in the 15 s before`];
  if (called.length) return ["info", WEIGHTS.info_elsewhere, `a teammate called out ${called.join(", ")} in the 15 s before`];
  if (cams.length) return ["info", WEIGHTS.cams_elsewhere, `checked cameras (${cams.join(", ")}) in the 15 s before`];
  return ["info", WEIGHTS.warned_none, "no camera check in the 15 s before"];
}

function intelBefore(p: Play): Check {
  const f = p.fight, lo = p.loadout, c = "info";
  const gadgetInfo = infoGadgetsUsed(f, lo);
  if (!f.moved_in) return [c, 0, "n/a: holding a position, not entering"];
  if (rushed(p)) return [c, 0, `n/a: ${f.clock} s left`];
  const rooms = split(f.drone_rooms_before), spots = f.spots_before || 0, cleared = f.cleared_before || 0, lost = split(f.drone_lost_before);
  const called = split(f.team_callouts_before), scans = split(f.lion_scans).filter((x) => x.startsWith("-")), calledRooms = split(f.team_callout_rooms_before);
  if (f.room && calledRooms.includes(f.room)) return [c, WEIGHTS.info_same_area, `a teammate called out ${f.room} in the 15 s before`];
  const fresh = scanTimes(f).filter((s) => -LION_PUSH_S <= s && s <= 0.5);
  if (fresh.length) {
    const whose = p.loadout && p.loadout.operator === "lion" ? "your" : "a teammate's";
    return [c, WEIGHTS.info_same_area, `pushed on ${whose} Lion scan (${f0(-fresh[fresh.length - 1])} s after it)`];
  }
  if (f.room && lost.includes(f.room)) return [c, WEIGHTS.info_same_area, `drone destroyed in ${f.room} in the 15 s before: knew an enemy was there`];
  if (f.room && rooms.includes(f.room)) return [c, WEIGHTS.info_same_area, `droned ${f.room} in the 15 s before`];
  if (rooms.length && rooms.some((r) => floorOf(r) === floorOf(f.room))) return [c, WEIGHTS.info_same_area, `droned the same floor (${rooms.join(", ")}) in the 15 s before`];
  if (rooms.length || spots || cleared || lost.length || gadgetInfo || called.length || scans.length) {
    const what = [rooms.length ? `droned ${rooms.join(", ")}` : "", gadgetInfo ? `used ${gadgetInfo}` : "", lost.length ? `drone destroyed (${lost.join(", ")})` : "",
      spots ? `${spots} spot(s)` : "", cleared ? `cleared ${cleared} camera(s)/drone(s)` : "", called.length ? `teammate called out ${uniq(called).join(", ")}` : "",
      scans.length ? "a teammate's Lion scan" : ""].filter(Boolean).join(", ");
    return [c, WEIGHTS.info_elsewhere, `some info: ${what}, not on this area`];
  }
  if (f.drones_left === 0 && f.last_drone_ago_s == null) return [c, 0, "n/a: no drones left"];
  const ago = f.last_drone_ago_s ?? null, seen = f.seen_before_s ?? null;
  if (f.round_from_start === false && seen !== null && seen < 15) return [c, 0, `n/a: the footage starts ${f0(seen)} s before the fight (droning before it can't be seen)`];
  const last = ago !== null ? `last drone ${f0(ago)} s earlier` : f.round_from_start !== false ? "no drone this round" : "no drone in the footage before it";
  return [c, WEIGHTS.info_none, `entered ${f.room || "the room"} with no info (${last})`];
}

function enemyScan(p: Play): Check | null {
  const f = p.fight;
  if (!scanTimes(f).some((s) => LION_LIVE[0] <= -s && -s <= LION_LIVE[1])) return null;
  if (f.moved_in && f.outcome === "died") return ["lion", -1, "moved during the enemy's Lion scan and died: stay still while it's live"];
  if (!f.moved_in && f.outcome === "won") return ["lion", 1, "held still through the enemy's Lion scan and won the fight"];
  return null;
}

function utilityBefore(p: Play): Check {
  const f = p.fight, lo = p.loadout, c = "utility", used = f.utility_before || "";
  const [avail, what] = utilityAvailable(f, lo);
  if (rushed(p)) return [c, 0, `n/a: ${f.clock} s left`];
  if (!f.moved_in && !used) return [c, 0, "n/a: holding a position, not entering"];
  if (used.includes("secondary_gadget_used") || used.includes("unique_gadget_used")) return [c, WEIGHTS.utility_used, `used ${nameUsed(used, lo)} first`];
  if (avail === null) return [c, 0, "n/a: no loadout given"];
  if (!avail) return [c, 0, `n/a: ${what}`];
  return [c, WEIGHTS.utility_missed, `${what} available, not used`];
}

function engagement(p: Play): Check[] {
  const f = p.fight, out: Check[] = [], n = f.clean_kills || 0;
  if (n) out.push(["engagement", n * WEIGHTS.engagement_clean_kill, `${n} clean kill(s): no damage taken within 2 s`]);
  if (f.died_unanswered === true) out.push(["engagement", WEIGHTS.engagement_unanswered_death, "died without returning fire (no shots in the 2 s before)"]);
  else if (f.died_unanswered == null && (f.outcome === "died" || f.outcome === "traded")) out.push(["engagement", 0, "unclear if fire was returned (ammo unreadable)"]);
  return out;
}

function initiative(p: Play): Check {
  const i = p.fight.initiated;
  if (i === "player") return ["initiative", WEIGHTS.initiative_player, "shot first"];
  if (i === "enemy") return ["initiative", WEIGHTS.initiative_enemy, "caught: took damage before firing"];
  return ["initiative", 0, "unclear who shot first"];
}

function outcome(p: Play): Check {
  const f = p.fight, o = f.outcome;
  const text: Record<string, string> = { won: `won (${f.kills ?? 0} kill(s))`, traded: "traded", died: "died", survived: "survived" };
  return ["outcome", WEIGHTS[`outcome_${o}`] ?? 0, text[o]];
}

function afterKill(p: Play): Check | null {
  const f = p.fight;
  if (f.post_kill_moved && f.post_kill_s != null) {
    if (f.post_kill_hurt || f.outcome === "died" || f.outcome === "traded") {
      const what = f.outcome === "died" || f.outcome === "traded" ? "died" : "took damage";
      return ["refrag", WEIGHTS.refrag_pushed, `pushed on after your kill and ${what} ${f0(f.post_kill_s)} s later: expect a re-frag, hold or reset`];
    }
    return ["refrag", WEIGHTS.refrag_reset, `rotated after your kill and took the next fight cleanly ${f0(f.post_kill_s)} s later`];
  }
  const t = f.after_kill_s;
  if (t == null) return null;
  const moved = f.moved_after_kill, room = f.room || "", killroom = f.kill_room || "";
  if (room && room === killroom && (f.outcome === "died" || f.outcome === "traded")) return ["refrag", WEIGHTS.refrag_repeek, `re-peeked ${room} ${f0(t)} s after your kill there: the enemy knew the angle`];
  if (moved && (f.initiated === "player" || f.outcome === "died" || f.outcome === "traded")) {
    if (room && killroom && room !== killroom && f.outcome === "won" && f.initiated === "player") return ["refrag", WEIGHTS.refrag_reset, `changed angle after your kill (${killroom} -> ${room}) and won`];
    return ["refrag", WEIGHTS.refrag_pushed, `pushed on ${f0(t)} s after a kill: expect a re-frag, hold or reset`];
  }
  if (moved === false && f.initiated === "enemy" && (f.outcome === "won" || f.outcome === "survived")) return ["refrag", WEIGHTS.refrag_reset, `held for the re-frag ${f0(t)} s after your kill and won it`];
  return ["refrag", 0, `${f0(t)} s after a kill`];
}

function lowHpEntry(p: Play): Check | null {
  const f = p.fight, hp = f.health_before ?? null, team = f.team_alive ?? null, enemy = f.enemies_alive ?? null;
  if (!f.moved_in || f.advancing === false || hp === null || team === null || enemy === null) return null;
  if (hp < 50 && team > enemy) return ["numbers", WEIGHTS.low_hp_with_numbers, `took the entry on ${hp} HP while up ${team}v${enemy}: let a healthy teammate go first`];
  return null;
}

function magazine(p: Play): Check | null {
  const f = p.fight;
  if (f.initiated !== "player" || f.ammo_before == null || (f.mag_size || 0) < 8) return null;
  if (f.reloaded_before) return ["reload", WEIGHTS.reload_topped_up, "reloaded before taking the fight"];
  if (f.ammo_before <= 0.25 * f.mag_size) return ["reload", WEIGHTS.reload_low_mag, `started the fight with ${f.ammo_before} of ${f.mag_size} rounds`];
  return null;
}

/** [offensive play?, why not]: walked in, still moving, and shot first. */
export function offensive(f: any): [boolean | null, string] {
  if (!f.moved_in) return [false, "holding a position"];
  if (f.advancing === false) return [false, "standing still when the fight started"];
  if (f.initiated === "enemy") return [false, "reacting: the enemy shot first"];
  if (f.initiated !== "player") return [null, "unclear who shot first"];
  return [true, ""];
}

function healthPush(p: Play): Check {
  const f = p.fight;
  const [off, why] = offensive(f);
  if (!off) return ["health", 0, `n/a: ${why}`];
  const hp = f.health_before;
  if (hp == null) return ["health", 0, "n/a: health not read before the fight"];
  if (rushed(p) && sideOf(p) === "attack") return ["health", 0, `n/a: ${f.clock} s left, had to push`];
  const site = split(f.site), clock = f.clock;
  if (sideOf(p) === "defense" && site.includes(f.came_from) && typeof clock === "number" && clock >= EARLY_ROAM_CLOCK)
    return ["health", 0, `n/a: early roam from site (${f.came_from}) into ${f.room || "the next room"} at ${mmss(clock)}`];
  const pts = HEALTH_TIERS.find(([floor]) => hp >= floor)![1];
  const where = f.room ? `into ${f.room}` : "into a new room";
  return ["health", pts, `pushed ${where} at ${hp} health` + (pts ? "" : " (healthy)")];
}

function intelAfter(p: Play): Check | null {
  const a = p.after;
  if (!a || !Object.keys(a).length) return null;
  if (p.fight.outcome === "died" || p.fight.outcome === "traded") return ["intel_after", 0, "n/a: died in the fight"];
  const lo = p.loadout;
  const infoGadgets = (a.gadgets || []).filter((e: any) => lo && ((e.event === "unique_gadget_used" && lo.unique_category === "info") || (e.event === "secondary_gadget_used" && lo.gadget_category === "info")));
  let summary = a.summary || "";
  if (infoGadgets.length) {
    const names = uniq(infoGadgets.map((e: any) => (e.event === "unique_gadget_used" ? lo!.unique : lo!.gadget)));
    summary = [summary, `used ${names.join(", ")}`].filter(Boolean).join(", ");
  }
  if ((a.drone_s || 0) >= MIN_DRONE_S || a.spots || a.drone_lost || a.cleared || infoGadgets.length) return ["intel_after", WEIGHTS.intel_after_gained, `${summary} in the ${f0(a.window_s)} s after`];
  return ["intel_after", WEIGHTS.intel_after_none, `none in the ${f0(a.window_s)} s after`];
}

const BOTH = ["attack", "defense"];
interface Rule { stage: string; name: string; fn: (p: Play) => Check | Check[] | null; sides: string[] }
export const RULES: Rule[] = [
  { stage: "intel_before", name: "warned_before", fn: warnedBefore, sides: ["defense"] },
  { stage: "intel_before", name: "intel_before", fn: intelBefore, sides: ["attack"] },
  { stage: "fight", name: "enemy_scan", fn: enemyScan, sides: ["defense"] },
  { stage: "utility", name: "utility_before", fn: utilityBefore, sides: ["attack"] },
  { stage: "fight", name: "engagement", fn: engagement, sides: BOTH },
  { stage: "fight", name: "initiative", fn: initiative, sides: BOTH },
  { stage: "fight", name: "outcome", fn: outcome, sides: BOTH },
  { stage: "fight", name: "after_kill", fn: afterKill, sides: BOTH },
  { stage: "fight", name: "low_hp_entry", fn: lowHpEntry, sides: BOTH },
  { stage: "fight", name: "magazine", fn: magazine, sides: BOTH },
  { stage: "fight", name: "health_push", fn: healthPush, sides: BOTH },
  { stage: "intel_after", name: "intel_after", fn: intelAfter, sides: ["attack"] },
];

/** {score, stages, checks, reasons}; plays whose fight isn't a gunfight aren't scored. */
export function scorePlay(p: Play): any {
  const f = p.fight, side = sideOf(p);
  if ((side !== "attack" && side !== "defense") || !GUNFIGHT.has(f.outcome)) return { score: null, stages: {}, checks: [], reasons: `not scored (${f.outcome ?? "?"})` };
  let checks: [string, string, number, string][] = [];
  for (const r of RULES) {
    if (!r.sides.includes(side)) continue;
    const got = r.fn(p);
    if (got === null) continue;
    const list: Check[] = typeof got[0] === "string" ? [got as Check] : (got as Check[]);
    for (const c of list) checks.push([r.stage, ...c]);
  }
  checks = checks.map((c, i) => [c, i] as const).sort((a, b) => STAGES.indexOf(a[0][0]) - STAGES.indexOf(b[0][0]) || a[1] - b[1]).map(([c]) => c);
  const stages: Record<string, number> = {};
  for (const [s, , pts] of checks) stages[s] = (stages[s] || 0) + pts;
  return { score: checks.reduce((a, c) => a + c[2], 0), stages, checks, reasons: checks.map(([, c, pts, r]) => `${c} ${pts >= 0 ? "+" : ""}${pts}: ${r}`).join("; ") };
}

/** What the player learned between the end of the fight and `end`. */
export function afterContext(f: any, end: number, rows: any[], events: any[]): any {
  const t0 = f.end_s;
  const winRows = rows.filter((r) => t0 < r.video_s && r.video_s <= end), winEv = events.filter((e) => t0 < e.video_s && e.video_s <= end);
  const downs = events.filter((e) => e.event === "enemy_down").map((e) => e.video_s);
  const drone = winRows.filter((r) => r.drone_view);
  const rooms = uniq(drone.map((r) => r.callout).filter(Boolean)).sort();
  const spots = winEv.filter((e) => (e.event === "popup" && e.detail === "Enemy Identified") || (e.event === "enemy_known" && !downs.some((d) => Math.abs(e.video_s - d) <= REVEAL_GAP)));
  const gadgets = winEv.filter((e) => e.event === "unique_gadget_used" || e.event === "secondary_gadget_used");
  const lost = winEv.filter((e) => e.event === "drone_lost"), cleared = winEv.filter((e) => e.event === "popup" && DESTROY_POPUPS.has(e.detail));
  const droneS = duration(drone, rows);
  const parts = [droneS >= MIN_DRONE_S ? `droned ${rooms.join(", ") || "somewhere"} (${f0(droneS)} s)` : "", spots.length ? `${spots.length} spot(s)` : "",
    lost.length ? `drone destroyed (${lost.map((e) => e.detail || "?").join(", ")})` : "", cleared.length ? `cleared ${cleared.length} camera(s)/drone(s)` : ""];
  return { window_s: pyRound(end - t0, 1), drone_s: pyRound(droneS, 1), drone_rooms: rooms, spots: spots.length, gadgets, drone_lost: lost.length, cleared: cleared.length, summary: parts.filter(Boolean).join(", ") };
}

const timelineItem = (e: any, t0: number) => `${signed(e.video_s - t0, 1)}s ${e.event}${e.detail ? ` ${e.detail}` : ""}`;

/** One scored play per fight, in time order; also writes the score onto each fight. */
export function buildPlays(rows: any[], events: any[], fights: any[], loadouts: Map<number, Loadout>): any[] {
  const plays: Play[] = [];
  const byRound = new Map<any, any[]>();
  for (const f of fights) {
    if (!byRound.has(f.round)) byRound.set(f.round, []);
    byRound.get(f.round)!.push(f);
  }
  for (const [rnd, ff0] of byRound) {
    const ff = [...ff0].sort((a, b) => a.start_s - b.start_s);
    const rr = rows.filter((r) => r.round === rnd), ev = events.filter((e) => e.round === rnd);
    const roundEnd = rr.length ? rr[rr.length - 1].video_s : Math.max(...ff.map((f) => f.end_s));
    ff.forEach((f, i) => {
      const prevEnd = i ? ff[i - 1].end_s : null, nxt = i + 1 < ff.length ? ff[i + 1].start_s : null;
      let start = f.start_s - INFO_WINDOW;
      if (prevEnd !== null) start = Math.max(start, prevEnd);
      let end = Math.min(...[f.end_s + AFTER_WINDOW, nxt, roundEnd].filter((x): x is number => x !== null));
      end = Math.max(end, f.end_s);
      const p: Play = { fight: f, loadout: loadouts.get(rnd) ?? null, start_s: start, end_s: end, after: {}, events: ev.filter((e) => start <= e.video_s && e.video_s <= end) };
      p.after = afterContext(f, end, rr, ev);
      plays.push(p);
    });
  }
  plays.sort((a, b) => a.fight.start_s - b.fight.start_s);
  return plays.map((p, i) => {
    const res = scorePlay(p), f = p.fight;
    f.score = res.score;
    f.reasons = res.reasons;
    return {
      play: i + 1, round: f.round, side: f.side ?? null, fight: f.fight ?? null, start_s: pyRound(p.start_s, 2), fight_start_s: f.start_s, fight_end_s: f.end_s,
      end_s: pyRound(p.end_s, 2), clock: f.clock ?? null, after_plant_s: f.after_plant_s ?? null, room: f.room ?? null, outcome: f.outcome ?? null, kills: f.kills ?? null,
      ...Object.fromEntries(STAGES.map((s) => [`score_${s}`, res.stages[s] ?? null])), score: res.score, reasons: res.reasons,
      intel_after: p.after.summary || "", timeline: p.events.map((e) => timelineItem(e, f.start_s)).join(" | "),
    };
  });
}

/** Rule name -> the check name it reports (for stage_of: which stage a check belongs to). */
export const CHECK_OF: Record<string, string> = {
  intel_before: "info", warned_before: "info", after_kill: "refrag", low_hp_entry: "numbers", magazine: "reload", utility_before: "utility",
  engagement: "engagement", initiative: "initiative", outcome: "outcome", intel_after: "intel_after", health_push: "health", enemy_scan: "lion",
};
