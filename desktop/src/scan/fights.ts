/**
 * The event stream grouped into fights, with what happened around each one (a port of
 * r6playbook/fights.py; see there for the rules). Nothing is judged here: that's the scoring step.
 */
import { pyFixed, pyRound, pySum } from "../core/py";

export const FIGHT_GAP = 8.0, INFO_WINDOW = 15.0, UTILITY_WINDOW = 5.0, MOVE_WINDOW = 5.0, ADVANCE_WINDOW = 3.0, RELOAD_BEFORE = 8.0, TRADE_WINDOW = 2.0;
export const ANCHORS = new Set(["shots", "damage", "death"]);
export const KILL_POPUPS = new Set(["Kill", "Head Shot"]);
export const ASSIST_POPUPS = new Set(["Assist"]);
export const DESTROY_POPUPS = new Set(["Drone Destroyed", "Camera Destroyed", "Gadget Destroyed"]);
export const SPOT_EVENTS = new Set(["enemy_known"]);
export const UTILITY_EVENTS = new Set(["secondary_gadget_used", "unique_gadget_used", "drone_thrown"]);
export const SMALL_AMMO_DROP = 3, SHOT_CONTEXT = 3.0, AFTER_KILL_S = 15.0, MOVED_SHARE = 0.4, KILL_SHOWN = 4.0;
const MOTIONS = new Set(["still", "turning", "moving"]);

/** 'weapon 1: 7->3' or '135->115' -> 4 / 20. */
export function drop(detail: any): number {
  const m = /(\d+)->(\d+)/.exec(detail || "");
  return m ? +m[1] - +m[2] : 0;
}
const isAnchor = (e: any) => ANCHORS.has(e.event) || (e.event === "popup" && KILL_POPUPS.has(e.detail));
/** Python's f"{x:+.{d}f}" (the sign kept on a negative that rounds to 0). */
export const signed = (x: number, d: number) => (x < 0 || Object.is(x, -0) ? "-" : "+") + pyFixed(Math.abs(x), d);

function nearEvent(evs: any[], shot: any, events: Set<string>, details: Set<string> = new Set()): boolean {
  return evs.some((e) => (e.round ?? null) === (shot.round ?? null) && Math.abs(e.video_s - shot.video_s) <= SHOT_CONTEXT && (events.has(e.event) || (e.event === "popup" && details.has(e.detail))));
}

/** Why an ammo drop is not a fight anchor, or null when it stays one. */
function ignoredShot(shot: any, evs: any[], side: string | null): string | null {
  if (shot.phase === "prep" && side === "defense") {
    if (!nearEvent(evs, shot, new Set(), new Set(["Drone Destroyed"]))) return "site prep";
  } else if (shot.phase === "action" && 0 < drop(shot.detail || "") && drop(shot.detail || "") <= SMALL_AMMO_DROP) {
    if (!nearEvent(evs, shot, new Set(["damage"]), new Set([...KILL_POPUPS, ...ASSIST_POPUPS]))) return "destruction";
  }
  return null;
}

/** Seconds since the defuser went down, for a fight with no clock (null when the clock is there). */
function afterPlant(rndRows: any[], start: number, r0: any): number | null {
  if (r0.clock_s != null || r0.clock_est != null) return null;
  const seen = rndRows.filter((r) => r.planted && r.video_s <= start).map((r) => r.video_s);
  if (seen.length) return pyRound(start - seen[0]);
  const action = rndRows.filter((r) => r.phase === "action" && r.clock_s != null);
  const before = action.filter((r) => r.video_s < start);
  if (!before.length || action.some((r) => r.video_s > start)) return null;
  return pyRound(start - before[before.length - 1].video_s);
}

export function findFights(rows: any[], events: any[]): any[] {
  const fights: any[] = [];
  const byRound = new Map<number, any[]>();
  for (const e of events)
    if (e.round != null) {
      if (!byRound.has(e.round)) byRound.set(e.round, []);
      byRound.get(e.round)!.push(e);
    }
  for (const [rnd, evs] of [...byRound].sort((a, b) => a[0] - b[0])) {
    const deaths = evs.filter((e) => e.event === "death").map((e) => e.video_s);
    const diedAt = deaths.length ? Math.min(...deaths) : null;
    const side = rows.find((r) => r.round === rnd && r.side)?.side ?? null;
    const anchors: any[] = [];
    for (const e of evs) {
      if (!isAnchor(e) || (diedAt !== null && e.video_s > diedAt)) continue;
      delete e.ignored_as;
      if (e.event === "shots") {
        const why = ignoredShot(e, evs, side);
        if (why) {
          e.ignored_as = why;
          continue;
        }
      }
      if (e.phase === "action") anchors.push(e);
      else if (e.phase === "prep" && side === "defense" && e.event === "shots" && nearEvent(evs, e, new Set(), new Set(["Drone Destroyed"]))) anchors.push(e);
    }
    const droneTs = rows.filter((r) => r.round === rnd && r.drone_view).map((r) => r.video_s);
    const groups: any[][] = [];
    for (const e of anchors) {
      const last = groups.length ? groups[groups.length - 1].slice(-1)[0].video_s : null;
      if (last !== null && e.video_s - last <= FIGHT_GAP && !droneTs.some((t) => last < t && t < e.video_s)) groups[groups.length - 1].push(e);
      else groups.push([e]);
    }
    for (const g of groups) fights.push(describe(rnd, g, evs, rows));
  }
  fights.forEach((f, i) => (f.fight = i + 1));
  afterKills(fights, rows);
  return fights;
}

/** What the player did between their last kill and this fight (hold or rotate, don't swing). */
export function afterKills(fights: any[], rows: any[]): void {
  for (const f of fights) {
    f.after_kill_s = null; // (in Python's order: these keys become CSV columns)
    f.kill_room = null;
    f.moved_after_kill = null;
    const prev = fights.filter((p) => p.round === f.round && p.end_s < f.start_s && p.kills && f.start_s - p.end_s <= AFTER_KILL_S);
    if (!prev.length) continue;
    const p = prev[prev.length - 1];
    f.after_kill_s = pyRound(f.start_s - p.end_s, 1);
    f.kill_room = p.room || "";
    const between = rows.filter((r) => r.round === f.round && p.end_s < r.video_s && r.video_s < f.start_s && MOTIONS.has(r.motion)).map((r) => r.motion);
    const changed = Boolean(f.room && p.room && f.room !== p.room);
    if (between.length) f.moved_after_kill = changed || between.filter((m) => m === "moving").length / between.length >= MOVED_SHARE;
    else if (f.room && p.room) f.moved_after_kill = changed;
  }
}

/** Last row at or before time t. */
export function rowAt(rows: any[], t: number): any {
  let best: any = null;
  for (const r of rows) {
    if (r.video_s > t) break;
    best = r;
  }
  return best;
}

const uniq = (xs: string[]) => [...new Set(xs)];

function describe(rnd: number, group: any[], roundEvents: any[], rows: any[]): any {
  const start = group[0].video_s, end = group[group.length - 1].video_s;
  const kinds = group.map((e) => (e.event !== "popup" ? e.event : "kill"));
  const shots = group.filter((e) => e.event === "shots").reduce((a, e) => a + drop(e.detail), 0);
  const damage = group.filter((e) => e.event === "damage").reduce((a, e) => a + drop(e.detail), 0);
  const [killTs, headshots] = killsOf(group, roundEvents);
  const kills = killTs.length;
  const death = group.find((e) => e.event === "death") ?? null;
  const [cleanKills, unanswered] = engagement(killTs, roundEvents, rows, rnd, death);
  let postKillS: number | null = null, postKillMoved: boolean | null = null, postKillHurt: boolean | null = null;
  if (killTs.length) {
    const k0 = Math.min(...killTs);
    // (as Python reads `[d] if cond else [] + kills`: with that death, later kills don't count)
    const later = (death && death.video_s > k0 + 0.8 ? [death.video_s] : killTs.filter((k) => k > k0 + 0.8)).sort((a, b) => a - b);
    if (later.length) {
      postKillS = pyRound(later[0] - k0, 1);
      const seg = rows.filter((r) => r.round === rnd && k0 <= r.video_s && r.video_s <= later[0]);
      const mv = seg.map((r) => r.motion).filter((m) => MOTIONS.has(m));
      const roomsSeen = new Set(seg.filter((r) => r.room_stable && !r.drone_view).map((r) => r.room_stable));
      const moved = mv.length ? mv.filter((m) => m === "moving").length / mv.length >= 0.4 : null;
      postKillMoved = roomsSeen.size > 1 ? true : moved;
      postKillHurt = roundEvents.some((e) => (e.event === "damage" || e.event === "death") && k0 < e.video_s && e.video_s <= later[0] + 0.5);
    }
  }
  const enemyDowns = roundEvents.filter((e) => e.event === "enemy_down" && start - 1 <= e.video_s && e.video_s <= end + 2);
  const destroyed = roundEvents.filter((e) => e.event === "popup" && DESTROY_POPUPS.has(e.detail) && start - SHOT_CONTEXT <= e.video_s && e.video_s <= end + 3).map((e) => e.detail);
  const firstT = group[0].video_s;
  const firsts = new Set(group.map((e, i) => (e.video_s === firstT ? kinds[i] : null)).filter(Boolean));
  const any = (...ks: string[]) => ks.some((k) => firsts.has(k));
  const initiated = any("shots", "kill") && !any("damage", "death") ? "player" : any("damage", "death") && !any("shots", "kill") ? "enemy" : "unclear";
  let outcome: string;
  if (death && kills) outcome = "traded";
  else if (death) outcome = "died";
  else if (kills || enemyDowns.length) outcome = "won";
  else if (destroyed.length) outcome = "destroyed " + destroyed[0].split(/\s+/)[0].toLowerCase();
  else if (damage === 0 && !death) outcome = "no contact";
  else outcome = "survived";

  const r0 = rowAt(rows, start) || {};
  const rndRows = rows.filter((r) => r.round === rnd);
  const room = (r0.round === rnd ? r0.room_stable : null) || "";
  const before = rndRows.filter((r) => start - MOVE_WINDOW <= r.video_s && r.video_s <= start && !r.drone_view);
  const roomsBefore = before.map((r) => r.room_stable).filter(Boolean);
  const movedIn = new Set(roomsBefore).size > 1;
  const cameFrom = movedIn ? [...roomsBefore].reverse().find((x) => x !== room) ?? "" : "";
  const hp = rndRows.filter((r) => r.video_s <= start && r.health_stable != null).map((r) => r.health_stable);
  const motion = rndRows.filter((r) => start - ADVANCE_WINDOW <= r.video_s && r.video_s < start && MOTIONS.has(r.motion)).map((r) => r.motion);
  const infoRows = rows.filter((r) => start - INFO_WINDOW <= r.video_s && r.video_s < start && r.drone_view);
  const droneRooms = uniq(infoRows.map((r) => r.callout).filter(Boolean)).sort();
  const droneTimes = rows.filter((r) => r.drone_view && r.video_s < start).map((r) => r.video_s);
  const lastDrone = droneTimes.length ? Math.max(...droneTimes) : null;
  const inInfo = (e: any) => start - INFO_WINDOW <= e.video_s && e.video_s < start;
  const spots = roundEvents.filter((e) => inInfo(e) && (SPOT_EVENTS.has(e.event) || (e.event === "popup" && e.detail === "Enemy Identified")));
  const gadgetUses = roundEvents.filter((e) => inInfo(e) && (e.event === "unique_gadget_used" || e.event === "secondary_gadget_used"));
  const cleared = roundEvents.filter((e) => start - INFO_WINDOW <= e.video_s && e.video_s < start - 1 && e.event === "popup" && DESTROY_POPUPS.has(e.detail));
  const lost = roundEvents.filter((e) => inInfo(e) && e.event === "drone_lost").map((e) => e.detail);
  const utility = roundEvents.filter((e) => start - UTILITY_WINDOW <= e.video_s && e.video_s <= start && UTILITY_EVENTS.has(e.event));
  const heard = roundEvents.filter((e) => inInfo(e) && e.event === "callout" && e.source === "team" && e.enemy);
  const mag = rndRows.filter((r) => r.video_s <= start && r.ammo_1_stable != null).map((r) => r.ammo_1_stable);
  const reloaded = roundEvents.some((e) => e.event === "reload" && start - RELOAD_BEFORE <= e.video_s && e.video_s < start);
  return {
    round: rnd, side: r0.side ?? null, start_s: start, end_s: end, clock: r0.clock_s != null ? r0.clock_s : r0.clock_est ?? null,
    after_plant_s: afterPlant(rndRows, start, r0), room, moved_in: movedIn, came_from: cameFrom, health_before: hp.length ? hp[hp.length - 1] : null,
    advancing: motion.length ? motion.includes("moving") : null, initiated, outcome, shots, damage_taken: damage, kills, headshots,
    enemy_downs: enemyDowns.length, clean_kills: cleanKills, died_unanswered: unanswered, post_kill_s: postKillS, post_kill_moved: postKillMoved,
    post_kill_hurt: postKillHurt, killed_by: death ? String(death.detail).replace(/^killed by /, "") : "", destroyed: destroyed.join("|"),
    enemies_alive: r0.enemies_alive ?? null, ammo_before: mag.length ? mag[mag.length - 1] : null, mag_size: mag.length ? Math.max(...mag) : null,
    reloaded_before: reloaded, team_alive: r0.team_alive ?? null, drone_s_before: pyRound(duration(infoRows, rows), 1),
    drone_rooms_before: droneRooms.join("|"), last_drone_ago_s: lastDrone !== null ? pyRound(start - lastDrone, 1) : null,
    round_from_start: rndRows.some((r) => r.phase === "prep" || (r.clock_s || 0) >= 170),
    seen_before_s: rndRows.length ? pyRound(start - rndRows[0].video_s, 1) : null, spots_before: spots.length, cleared_before: cleared.length,
    unique_used_info_window: gadgetUses.filter((e) => e.event === "unique_gadget_used").length,
    secondary_used_info_window: gadgetUses.filter((e) => e.event === "secondary_gadget_used").length,
    drone_lost_before: lost.map((r) => r || "?").join("|"),
    team_callouts_before: uniq(heard.flatMap((e) => [...(e.operators || "").split("|"), ...(e.locations || "").split("|")]).filter(Boolean)).join("|"),
    team_callout_rooms_before: uniq(heard.flatMap((e) => (e.rooms || "").split("|")).filter(Boolean)).join("|"),
    lion_scans: roundEvents.filter((e) => e.event === "lion_scan" && start - INFO_WINDOW <= e.video_s && e.video_s <= end).map((e) => `${signed(e.video_s - start, 1)}s`).join("|"),
    utility_before: utility.map((e) => `${e.event}(${e.detail})`).join("|"),
    drones_left: r0.drones_stable ?? null, secondary_left: r0.secondary_stable ?? null, unique_left: r0.unique_stable ?? null,
  };
}

/** (kill times, headshots) for a fight, from the points pop-ups (a kill dated by its roster death). */
function killsOf(group: any[], roundEvents: any[]): [number[], number] {
  const pops = group.filter((e) => e.event === "popup" && KILL_POPUPS.has(e.detail));
  let killPops = pops.filter((e) => e.detail === "Kill");
  const heads = pops.filter((e) => e.detail === "Head Shot");
  killPops = [...killPops, ...heads.filter((h) => !killPops.some((k) => -1.5 <= h.video_s - k.video_s && h.video_s - k.video_s <= KILL_SHOWN))];
  const downs = roundEvents.filter((e) => e.event === "enemy_down").map((e) => e.video_s).sort((a, b) => a - b);
  const used = new Set<number>(), times: number[] = [];
  for (const k of [...killPops].sort((a, b) => a.video_s - b.video_s)) {
    let t = k.video_s;
    const near = downs.filter((d) => t - 1.5 <= d && d <= t + 1.0 && !used.has(d));
    if (near.length) {
      used.add(near[0]);
      t = near[0];
    }
    times.push(t);
  }
  return [times, heads.length];
}

/** (clean kills, died without returning fire: null when the ammo couldn't be read then). */
function engagement(killTs: number[], roundEvents: any[], rows: any[], rnd: number, death: any): [number, boolean | null] {
  const w = TRADE_WINDOW;
  const hurt = roundEvents.filter((e) => e.event === "damage" || e.event === "death").map((e) => e.video_s);
  const clean = killTs.filter((k) => !hurt.some((t) => k - w <= t && t <= k + w)).length;
  if (!death) return [clean, false];
  const t = death.video_s;
  if (roundEvents.some((e) => e.event === "shots" && !e.ignored_as && t - w <= e.video_s && e.video_s <= t)) return [clean, false];
  const readable = rows.some((r) => r.round === rnd && t - w <= r.video_s && r.video_s <= t && (r.ammo_1 != null || r.ammo_2 != null));
  return [clean, readable ? true : null];
}

/** Seconds covered by `subset` (rows of `rows`), each row lasting until the next (at most 1 s). */
export function duration(subset: any[], rows: any[]): number {
  const nxt = new Map<any, number>();
  for (let i = 0; i + 1 < rows.length; i++) nxt.set(rows[i], rows[i + 1].video_s - rows[i].video_s);
  return pySum(subset.map((r) => Math.min(1.0, nxt.get(r) ?? 0.5)));
}
