/**
 * Scoring weights and the round-level items (a port of r6playbook/score.py; fights are scored as
 * plays in scan/plays.ts). See the Python module for what each check means.
 */
import { readJson } from "../core/files";
import { gameFile, operators } from "../core/gameData";
import { pyFixed } from "../core/py";
import { UTILITY_WINDOW } from "./fights";
import { Loadout } from "./loadout";

export const WEIGHTS: Record<string, number> = {
  info_same_area: 2, info_elsewhere: 1, info_none: -3, utility_used: 2, utility_missed: -2, initiative_player: 1, initiative_enemy: -1,
  outcome_won: 0, outcome_traded: 0, outcome_died: -1, utility_wasted: -1, engagement_clean_kill: 2, engagement_unanswered_death: -3,
  roster_known: 1, roster_unknown: -1, site_found_own: 1, callout_part: 1, refrag_pushed: -2, refrag_repeek: -2, refrag_reset: 1,
  low_hp_with_numbers: -2, cams_same_area: 2, cams_elsewhere: 1, reload_topped_up: 1, reload_low_mag: -1,
  defense_identified: 1, defense_setup: 1, defense_unique: 1, defense_unused_end: -2, defense_unused_death: -4, stale_hold: -1, intel_after_gained: 1,
  // stricter scoring (2026-12-06): skipped steps cost points, results count for less
  intel_after_none: -1, warned_none: -1,
};
export const ROAM_EARLY = 120, EARLY_ROAM_CLOCK = 90, ACTION_CLOCK = 180, SETUP_BUFFER = 15, PAYOFF_WINDOW = 10.0, LOW_CLOCK = 20;
export const HEALTH_TIERS: [number, number][] = [[75, 0], [50, -1], [25, -2], [0, -3]];
const ROSTER_SIDES = new Set(["attack"]);
const WASTE_CHECKED = new Set(["Frag Grenade", "Stun Grenade", "Impact EMP Grenade"]);
const NO_PAYOFF_POPUPS = new Set(["Reinforced", "Enemy Identified"]);
export const GUNFIGHT = new Set(["won", "traded", "died", "survived"]);
export const HOLD_FREE = 30.0, HOLD_STEP = 5.0, LEAVE_WINDOW = 2.0, LEAVE_SHARE = 0.6, UNSEEN_RESET = 3.0;
const HOLD_RESETS = new Set(["shots", "damage", "death", "secondary_gadget_used", "unique_gadget_used", "drone_thrown"]);

const floorDiv = (a: number, b: number) => Math.floor(a / b);
const mod = (a: number, b: number) => a - b * Math.floor(a / b);
/** "1:57" (Python's f"{c // 60}:{c % 60:02d}"), "?" for no clock. */
export const mmss = (c: any) => (c != null ? `${floorDiv(c, 60)}:${String(mod(c, 60)).padStart(2, "0")}` : "?");
export const floorOf = (room: string) => (room ? room.split(" ")[0] : "");
const uniq = (xs: string[]) => [...new Set(xs)];

/** (available, what): the player's pre-fight utility (entry/clear) left; null without a loadout. */
export function utilityAvailable(f: any, lo: Loadout | null | undefined): [boolean | null, string] {
  if (!lo) return [null, "no loadout given"];
  const pre = new Set<string>(operators().pre_fight_categories);
  const tools: string[] = [];
  if (pre.has(lo.gadget_category!) && (f.secondary_left || 0) > 0) tools.push(lo.gadget!);
  if (pre.has(lo.unique_category!) && (f.unique_left || 0) > 0) tools.push(lo.unique!);
  return [tools.length > 0, tools.length ? tools.join(", ") : `${lo.name} had no entry/clear utility left`];
}

/** Names of the player's info gadgets used in the 15 s before the fight, or "". */
export function infoGadgetsUsed(f: any, lo: Loadout | null | undefined): string {
  if (!lo) return "";
  const names: string[] = [];
  if (lo.unique_category === "info" && f.unique_used_info_window) names.push(lo.unique!);
  if (lo.gadget_category === "info" && f.secondary_used_info_window) names.push(lo.gadget!);
  return names.join(", ");
}

/** 'secondary_gadget_used(2->1)|...' -> 'Smoke Grenade, Jegeo Payload' with a loadout. */
export function nameUsed(used: string, lo: Loadout | null | undefined): string {
  const names: string[] = [];
  for (const part of used.split("|")) {
    if (part.startsWith("secondary_gadget_used")) names.push(lo && lo.gadget ? lo.gadget : "secondary gadget");
    else if (part.startsWith("unique_gadget_used")) names.push(lo && lo.unique ? lo.unique : "unique gadget");
  }
  return uniq(names).join(", ") || "utility";
}

type Loadouts = Map<number, Loadout>;

/** One item per checked grenade thrown on attack; -1 when it was wasted. */
export function scoreUtility(events: any[], fights: any[], sides: Map<any, string | null>, loadouts: Loadouts): any[] {
  const out: any[] = [];
  for (const e of events) {
    if (e.event !== "secondary_gadget_used" || e.phase !== "action") continue;
    const rnd = e.round, t = e.video_s, lo = loadouts.get(rnd);
    if (sides.get(rnd) !== "attack" || !lo || !WASTE_CHECKED.has(lo.gadget!)) continue;
    const clock = e.clock_s ?? null, when = mmss(clock);
    const pops = events.filter((x) => x.round === rnd && t <= x.video_s && x.video_s <= t + PAYOFF_WINDOW && x.event === "popup" && !NO_PAYOFF_POPUPS.has(x.detail)).map((x) => x.detail);
    const fight = fights.find((f) => f.round === rnd && t <= f.start_s && f.start_s <= t + UTILITY_WINDOW);
    const late = fights.find((f) => f.round === rnd && t + UTILITY_WINDOW < f.start_s && f.start_s <= t + PAYOFF_WINDOW);
    let pts: number, why: string;
    if (pops.length) [pts, why] = [0, `${lo.gadget} at ${when}: paid off (${uniq(pops).join(", ")})`];
    else if (fight) [pts, why] = [0, `${lo.gadget} at ${when}: used before fight #${fight.fight} (scored there)`];
    else if (late) [pts, why] = [WEIGHTS.utility_wasted, `${lo.gadget} at ${when} wasted: fight #${late.fight} came ${pyFixed(late.start_s - t, 0)} s later: too early to help it (within ${pyFixed(UTILITY_WINDOW, 0)} s counts)`];
    else [pts, why] = [WEIGHTS.utility_wasted, `${lo.gadget} at ${when} wasted: no pop-up and no fight within ${pyFixed(PAYOFF_WINDOW, 0)} s`];
    out.push({ round: rnd, video_s: t, clock, item: "utility", gadget: lo.gadget, score: pts, reasons: why });
  }
  return out;
}

/** Attack: enemy operators known from the roster at the start of the action phase. */
export function scoreRoster(rows: any[], sides: Map<any, string | null>): any[] {
  const out: any[] = [], done = new Set<any>();
  for (const r of rows) {
    const rnd = r.round ?? null, e: string = r.enemies_stable || "";
    if (done.has(rnd) || r.phase !== "action" || !ROSTER_SIDES.has(sides.get(rnd) as string)) continue;
    if (r.clock_s != null && r.clock_s < ACTION_CLOCK - 5) {
      done.add(rnd);
      continue;
    }
    if (e.length !== 5) continue;
    done.add(rnd);
    const cnt = (c: string) => [...e].filter((x) => x === c).length;
    const known = cnt("K") + cnt("D"), unknown = cnt("U");
    out.push({
      round: rnd, video_s: r.video_s, clock: r.clock_s ?? null, item: "prep intel", score: known * WEIGHTS.roster_known + unknown * WEIGHTS.roster_unknown,
      reasons: `prep intel: ${known} of 5 enemy operators known, ${unknown} unknown at the start of the round (${e})`,
    });
  }
  return out;
}

/** Attack: +1 when the announcer says your own drone located the bomb (once a round). */
export function scoreSiteFound(events: any[], sides: Map<any, string | null>): any[] {
  const out: any[] = [], done = new Set<any>();
  for (const e of events) {
    const rnd = e.round ?? null;
    if (e.event === "callout" && e.value === "site_found_own" && sides.get(rnd) === "attack" && !done.has(rnd)) {
      done.add(rnd);
      out.push({ round: rnd, video_s: e.video_s, clock: e.clock_s ?? null, item: "site found", score: WEIGHTS.site_found_own, reasons: "your drone located the bomb (announcer)" + (e.phase === "prep" ? " in prep" : ` at ${mmss(e.clock_s)}`) });
    }
  }
  return out;
}

export const CALL_PARTS = ["operator", "location", "action", "health"];

/** The parts of the player's call that count: operator, location, action, health. */
export function calloutParts(e: any): Record<string, string> {
  if (e.self || !(e.operators || e.locations)) return {};
  let actions = (e.actions || "").split("|").filter(Boolean);
  const early = e.phase === "prep" || (typeof e.clock_s === "number" && e.clock_s >= ROAM_EARLY);
  if (!early) actions = actions.filter((a: string) => !a.startsWith("roam"));
  const parts: Record<string, string> = { operator: e.operators || "", location: e.locations || "", action: actions.join("|"), health: e.health || "" };
  return Object.fromEntries(Object.entries(parts).filter(([, v]) => v).map(([k, v]) => [k, v.replaceAll("|", ", ")]));
}

/** Your callouts, both sides: 1 point per part; a ping-only call is listed with 0. */
export function scoreCallouts(events: any[]): any[] {
  const out: any[] = [];
  for (const e of events) {
    if (e.event !== "callout" || !["mic", "mix"].includes(e.source) || e.kind !== "call" || String(e.live ?? true) === "False" || e.live === false) continue;
    const parts = calloutParts(e);
    const said = e.text ? `"${e.text}"` : (e.value || "") + (e.source === "mix" ? " (any voice)" : "");
    const when = e.phase === "prep" ? "in prep" : `at ${mmss(e.clock_s)}`;
    if (!Object.keys(parts).length) {
      if (e.ping && !e.self) out.push({ round: e.round, video_s: e.video_s, clock: e.clock_s ?? null, item: "callout", score: 0, reasons: `${said} ${when}: ping only, no operator or location` });
      continue;
    }
    const missing = CALL_PARTS.filter((p) => !(p in parts));
    out.push({
      round: e.round, video_s: e.video_s, clock: e.clock_s ?? null, item: "callout", score: Object.keys(parts).length * WEIGHTS.callout_part, parts: Object.keys(parts).join("|"),
      reasons: `${said} ${when}: ` + Object.entries(parts).map(([k, v]) => `${k} ${v}`).join(", ") + (missing.length ? ` (missing ${missing.join(", ")})` : " (all four parts)"),
    });
  }
  return out;
}

const setupTime = (e: any) => e.phase === "prep" || (e.phase === "action" && e.clock_s != null && e.clock_s >= ACTION_CLOCK - SETUP_BUFFER);

/** Defense: attackers identified, gadgets placed in setup time, unique uses, unused secondaries. */
export function scoreDefense(rows: any[], events: any[], sides: Map<any, string | null>, loadouts: Loadouts): any[] {
  let out: any[] = [];
  const seen = new Set<string>();
  for (const e of events) {
    const rnd = e.round ?? null;
    if (sides.get(rnd) !== "defense") continue;
    const lo = loadouts.get(rnd), clock = e.clock_s ?? null;
    if (e.event === "enemy_known" && e.phase === "action" && clock !== null && !seen.has(`${rnd}|${e.detail}`)) {
      seen.add(`${rnd}|${e.detail}`);
      out.push({ round: rnd, video_s: e.video_s, clock, item: "intel", score: WEIGHTS.defense_identified, reasons: `attacker identified (${e.detail}) at ${mmss(clock)}` });
    } else if (e.event === "secondary_gadget_used" && setupTime(e)) {
      const what = lo && lo.gadget ? lo.gadget : "secondary gadget";
      const when = e.phase === "prep" ? "in prep" : `at ${mmss(clock)} (setup buffer)`;
      out.push({ round: rnd, video_s: e.video_s, clock, item: "setup", gadget: what, score: WEIGHTS.defense_setup, reasons: `${what} placed ${when} (${e.detail} left)` });
    } else if (e.event === "unique_gadget_used") {
      const what = lo && lo.unique ? lo.unique : "unique gadget";
      out.push({ round: rnd, video_s: e.video_s, clock, item: "unique", gadget: what, score: WEIGHTS.defense_unique, reasons: `${what} used ` + (e.phase === "action" ? `at ${mmss(clock)}` : "in prep") + ` (${e.detail} left)` });
    }
  }
  out = [...out, ...unusedSecondaries(rows, events, sides, loadouts)];
  return out.sort((a, b) => a.video_s - b.video_s);
}

function unusedSecondaries(rows: any[], events: any[], sides: Map<any, string | null>, loadouts: Loadouts): any[] {
  const out: any[] = [];
  const rounds = [...new Set(rows.filter((r) => sides.get(r.round ?? null) === "defense").map((r) => r.round ?? null))].sort((a, b) => (a ?? -1) - (b ?? -1));
  for (const rnd of rounds) {
    const death = events.find((e) => e.round === rnd && e.event === "death") ?? null;
    let last: any = null;
    for (const r of rows) {
      if ((r.round ?? null) !== rnd || (death && r.video_s > death.video_s)) continue;
      if (r.secondary_stable != null && r.phase === "action") last = r;
    }
    if (!last || !last.secondary_stable) continue;
    const n = last.secondary_stable, lo = loadouts.get(rnd);
    const what = lo && lo.gadget ? lo.gadget : "secondary gadget";
    const t = death || last;
    out.push({ round: rnd, video_s: t.video_s, clock: t.clock_s ?? null, item: "unused", gadget: what, score: n * (death ? WEIGHTS.defense_unused_death : WEIGHTS.defense_unused_end), reasons: `${n} ${what}(s) never used: ` + (death ? "died with them" : "round ended") });
  }
  return out;
}

// ---- per-operator gadget rules (data/operator_rules.json, a draft) -------------------------------

export const operatorRules = () => readJson<any>(gameFile("operator_rules.json"), {});

export function operatorRule(lo: Loadout | null | undefined, rules = operatorRules()): any | null {
  if (!lo) return null;
  if ((rules.uncounted || []).includes(lo.operator)) return null;
  if (lo.operator in (rules.operators || {})) return rules.operators[lo.operator];
  return (rules.by_category || {})[`${lo.side}:${lo.unique_category}`] ?? null;
}

/** One item per round where the operator's gadget rule applies (only where its counter was read). */
export function scoreOperatorRules(rows: any[], events: any[], sides: Map<any, string | null>, loadouts: Loadouts): any[] {
  const rules = operatorRules(), out: any[] = [];
  for (const [rnd, lo] of [...loadouts].sort((a, b) => a[0] - b[0])) {
    const rule = operatorRule(lo, rules);
    if (!rule || sides.get(rnd) !== lo.side) continue;
    const rr = rows.filter((r) => r.round === rnd);
    if (!rr.some((r) => r.unique_stable != null)) continue;
    const ev = events.filter((e) => e.round === rnd);
    const uses = ev.filter((e) => e.event === "unique_gadget_used");
    const death = ev.find((e) => e.event === "death") ?? null;
    const name = lo.unique || "unique gadget", why = rule.why || "";
    const clocks = rr.filter((r) => r.phase === "action").map((r) => (r.clock_est != null ? r.clock_est : r.clock_s ?? null)).filter((c) => typeof c === "number");
    const low = clocks.length ? Math.min(...clocks) : null;
    const end = rr.length ? rr[rr.length - 1] : null;
    const item = (t: number, clock: any, pts: number, text: string) =>
      out.push({ round: rnd, video_s: t, clock: clock ?? null, item: "operator", gadget: name, score: pts, reasons: why ? `${lo.name}: ${text} (${why})` : `${lo.name}: ${text}` });
    if (rule.kind === "use_by") {
      const by = rule.clock;
      const first = uses.find((e) => e.phase === "prep" || (e.clock_s || 0) >= by);
      if (first) item(first.video_s, first.clock_s, rule.used, `${name} used by ${mmss(by)}`);
      else if (uses.length) item(uses[0].video_s, uses[0].clock_s, 0, `${name} used late (${mmss(uses[0].clock_s)})`);
      else if (death && (death.clock_s == null || death.clock_s > by)) continue;
      else if (low !== null && low <= by) {
        const at = rr.find((r) => r.phase === "action" && typeof r.clock_est === "number" && r.clock_est <= by) ?? end;
        item(at.video_s, by, rule.unused, `${name} not used by ${mmss(by)}`);
      }
    } else if (rule.kind === "setup") {
      const setup = uses.filter(setupTime);
      if (setup.length && rule.placed) item(setup[0].video_s, setup[0].clock_s, rule.placed, `${name} placed in setup time (${setup.length})`);
      else if (!setup.length && rule.none && !(death && setupTime(death))) {
        const t = rr.find((r) => r.phase === "action") ?? end;
        item(t.video_s, ACTION_CLOCK - SETUP_BUFFER, rule.none, `no ${name} placed in setup time`);
      }
      if (rule.leftover && !death && end) {
        const left = rr.filter((r) => r.phase === "action" && r.unique_stable != null).map((r) => r.unique_stable);
        if (left.length && Math.min(...left)) item(end.video_s, null, rule.leftover, `${Math.min(...left)} ${name} still unused at the round's end`);
      }
    }
  }
  return out;
}

/** Penalty for holding one spot too long without anything happening (needs the motion column). */
export function scoreHolds(rows: any[], events: any[]): any[] {
  const resets = events.filter((e) => HOLD_RESETS.has(e.event) || (e.event === "popup" && e.detail === "Kill")).map((e) => e.video_s).sort((a, b) => a - b);
  const out: any[] = [];
  const byRound = new Map<any, any[]>();
  for (const r of rows)
    if (r.phase === "action" && r.motion) {
      const k = r.round ?? null;
      if (!byRound.has(k)) byRound.set(k, []);
      byRound.get(k)!.push(r);
    }
  for (const [rnd, rr] of byRound) {
    const raw = rr.map((r) => r.motion);
    const states = rr.map((r, i) => {
      if (raw[i] === "unclear" || raw[i] === "drone") return raw[i];
      const w = rr.slice(0, i + 1).map((r2, j) => [r2, raw[j]] as [any, string]).filter(([r2, x]) => r.video_s - r2.video_s < LEAVE_WINDOW && x !== "unclear" && x !== "drone").map(([, x]) => x);
      return w.length && w.filter((x) => x === "moving").length / w.length >= LEAVE_SHARE && w.length >= 3 ? "moving" : "holding";
    });
    let start: any = null, last: any = null, unseenSince: number | null = null, ri = 0;
    const close = () => {
      if (!start) return;
      const dur = last.video_s - start.video_s;
      const ticks = Math.floor((dur - HOLD_FREE) / HOLD_STEP);
      if (ticks > 0) {
        const room = start.room_stable || last.room_stable || "one spot";
        out.push({ round: rnd, video_s: start.video_s, clock: start.clock_s ?? null, item: "stale hold", score: ticks * WEIGHTS.stale_hold, reasons: `held ${room} for ${pyFixed(dur, 0)} s from ${mmss(start.clock_s)} with no movement, kill, shots or utility` });
      }
    };
    rr.forEach((r, i) => {
      const st = states[i], t = r.video_s;
      let hit = false;
      while (ri < resets.length && resets[ri] <= t) {
        hit = hit || (start !== null && resets[ri] >= start.video_s);
        ri++;
      }
      const planted = r.clock_s == null;
      if (st === "unclear") {
        unseenSince = unseenSince ?? t;
        if (t - unseenSince! <= UNSEEN_RESET && !planted) return;
      } else unseenSince = null;
      if (st === "moving" || st === "drone" || st === "unclear" || hit || planted || r.drone_view) {
        close();
        start = last = null;
        return;
      }
      if (start === null) start = r;
      last = r;
    });
    close();
  }
  return out;
}

/** Point total per round: its scored fights plus other scored items; null when nothing scored. */
export function roundTotals(fights: any[], rounds: [any, any][], extras: any[] = []): any[] {
  return rounds.map(([rnd, side]) => {
    const scored = [...fights.filter((f) => f.round === rnd && f.score != null).map((f) => f.score), ...extras.filter((u) => u.round === rnd).map((u) => u.score)];
    return { round: rnd, side, fights: fights.filter((f) => f.round === rnd).length, scored: scored.length, total: scored.length ? scored.reduce((a, b) => a + b, 0) : null };
  });
}

// ---- detected by an enemy ability (docs/plan_detection_scoring.md; score.score_detections) -------
Object.assign(WEIGHTS, {
  lion_moved_unforced: -2, snake_killed: 2, snake_still_died: -2, dokkaebi_survived: 1, dokkaebi_followup_win: 1,
  dokkaebi_blew_low: -1, dokkaebi_died_unhealed: -2, mute_jammer_death: -1, spotted_still_died: -1,
  grim_killed_on_site: 1, grim_marked_off_site: -1, grim_fight_off_site: -2, jackal_still_died: -2, jackal_moved_died: -1,
});
export const JACKAL_AFTER = 5.0;
export const GRIM_ROOM_S = 5.0, GRIM_AFTER = 1.0;
export const LION_PING_PAD = [0.5, 1.0], LION_FORCED_S = 0.5, SNAKE_WINDOW = 10.0, DOKK_BLOW = [-1.0, 2.0], DOKK_MIN_HP = 60, DOKK_SURVIVE = 3.0, DOKK_FOLLOWUP = 30.0;
export const SPOT_ACT = 5.0, SPOT_DIED = 15.0, JAMMED = ["deimos", "dokkaebi", "snake"];
export const STATUS_OP: Record<string, string> = { snake: "solid-snake", kona: "thunderbird" };
const STATUS_NAME: Record<string, string> = { lion: "Lion", snake: "Snake", dokkaebi: "Dokkaebi", deimos: "Deimos" };
const statusOp = (n: string) => STATUS_OP[n] ?? n;

/** Two "moving" motion readings in a row between a and b. */
function moved(rows: any[], a: number, b: number): boolean {
  let prev = false;
  for (const r of rows)
    if (a <= r.video_s && r.video_s <= b && r.motion) {
      const m = r.motion === "moving";
      if (m && prev) return true;
      prev = m;
    }
  return false;
}

/** Operators whose enemy roster slot turned dead between a and b ("" when unknown). */
function enemiesDied(rows: any[], a: number, b: number): string[] {
  let before: string | null = null;
  const out: [number, string][] = [];
  for (const r of rows) {
    const st = String(r.enemies || "");
    if (st.length !== 5) continue;
    if (r.video_s < a) {
      before = st;
      continue;
    }
    if (r.video_s > b) break;
    if (before !== null) {
      const ops = String(r.enemy_ops || "").split(",");
      for (let i = 0; i < 5; i++) if (before[i] !== "D" && st[i] === "D" && !out.some((x) => x[0] === i)) out.push([i, i < ops.length ? ops[i] : ""]);
    }
    before = st;
  }
  return out.map((x) => x[1]);
}

const revealed = (rows: any[], op: string, before: number) => rows.some((r) => r.video_s < before && String(r.enemy_ops || "").split(",").includes(op));

/** The room the player was in at t (the last one read in the GRIM_ROOM_S before it). */
function roomAt(rows: any[], t: number): string {
  let room = "";
  for (const r of rows) if (t - GRIM_ROOM_S <= r.video_s && r.video_s <= t + 0.5 && r.room_stable) room = r.room_stable;
  return room;
}

/** One "detected" item per time an enemy ability found the player, scored on the response. */
export function scoreDetections(rows: any[], events: any[], fights: any[], sides: Map<any, any>, lineups?: Map<any, any[]>, won?: Map<any, any>, sites?: Map<any, any[]>): any[] {
  const out: any[] = [];
  const byRound = new Map<any, any[]>(), rowsBy = new Map<any, any[]>();
  for (const e of events) (byRound.get(e.round ?? null) || byRound.set(e.round ?? null, []).get(e.round ?? null)!).push(e);
  for (const r of rows) (rowsBy.get(r.round ?? null) || rowsBy.set(r.round ?? null, []).get(r.round ?? null)!).push(r);
  const item = (rnd: any, e: any, name: string, pts: number, text: string) =>
    out.push({ round: rnd, video_s: e.video_s, clock: e.clock_s ?? null, item: "detected", gadget: name, score: pts, reasons: text });
  const title = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
  for (const [rnd, ev] of [...byRound].sort((a, b) => (a[0] === null ? 1 : 0) - (b[0] === null ? 1 : 0) || (a[0] || 0) - (b[0] || 0))) {
    if (!rnd) continue;
    const rr = rowsBy.get(rnd) || [];
    const endT = rr.length ? rr[rr.length - 1].video_s : null;
    const death = ev.find((e) => e.event === "death") || null, deathT = death ? death.video_s : null;
    const damage = ev.filter((e) => e.event === "damage");
    const team = new Set((lineups?.get(rnd) || []).filter(Boolean));
    const segs: [any, number][] = [];
    for (const e of ev)
      if (e.event === "debuff") {
        const end = ev.find((x) => x.event === "debuff_end" && x.detail === e.detail && x.video_s >= e.video_s);
        segs.push([e, end ? end.video_s : e.video_s]);
      }
    for (const [e, end] of segs) {
      const name = e.detail, s = e.video_s;
      if (name === "lion") {
        const ping = ev.find((x) => x.event === "lion_pinged" && s - LION_PING_PAD[0] <= x.video_s && x.video_s <= end + LION_PING_PAD[1]);
        if (!ping) item(rnd, e, "lion", 0, "held still through Lion's scan");
        else if (damage.some((d) => s - 1.0 <= d.video_s && d.video_s <= ping.video_s + LION_FORCED_S)) item(rnd, ping, "lion", 0, "forced to move by damage during Lion's scan");
        else item(rnd, ping, "lion", WEIGHTS.lion_moved_unforced, "moved during Lion's scan without being forced: you were detected");
      } else if (name === "snake") {
        const w1 = s + SNAKE_WINDOW;
        const kills = ev.filter((x) => x.event === "popup" && x.detail === "Kill" && s <= x.video_s && x.video_s <= w1);
        const reacted = moved(rr, s, w1) || ev.some((x) => x.event === "shots" && s <= x.video_s && x.video_s <= w1);
        const victims = kills.length ? enemiesDied(rr, s, w1 + 1.0) : [];
        if (kills.length && victims.includes("solid-snake")) item(rnd, e, "snake", WEIGHTS.snake_killed, "played off Snake's radar cue and killed him");
        else if (kills.length) item(rnd, e, "snake", 0, victims.length && victims.every(Boolean) ? "kill after Snake's radar cue, but not on Snake" : "kill after Snake's radar cue; the victim couldn't be confirmed");
        else if (deathT !== null && s <= deathT && deathT <= w1 && !reacted) item(rnd, e, "snake", WEIGHTS.snake_still_died, "stood still after Snake's radar cue and died");
        else if (deathT !== null && s <= deathT && deathT <= w1) item(rnd, e, "snake", 0, "reacted to Snake's radar cue, but died");
        else item(rnd, e, "snake", 0, "survived Snake's radar cue");
      } else if (name === "dokkaebi") {
        const blow = damage.find((d) => end + DOKK_BLOW[0] <= d.video_s && d.video_s <= end + DOKK_BLOW[1]);
        if (!blow) {
          item(rnd, e, "dokkaebi", 0, "hung up Dokkaebi's call");
          continue;
        }
        const hp = rr.filter((r) => s - 3.0 <= r.video_s && r.video_s <= s && r.health_stable != null).map((r) => r.health_stable);
        const hpBefore = hp.length ? Math.max(...hp) : null, bt = blow.video_s;
        const healers = ["doc", "thunderbird"].filter((x) => team.has(x));
        const ctx = healers.length ? ` (${healers.map(title).join(" and ")} on your team)` : "";
        const at = hpBefore !== null ? ` at ${hpBefore} HP` : "";
        const after = rr.filter((r) => r.video_s > bt && r.health_stable != null && (deathT === null || r.video_s < deathT)).map((r) => r.health_stable);
        const healed = after.some((b, i) => i > 0 && b > after[i - 1]);
        if (deathT !== null && deathT >= bt && !healed) item(rnd, blow, "dokkaebi", WEIGHTS.dokkaebi_died_unhealed, `let Dokkaebi's phone blow${at} and died without regaining HP${ctx}`);
        else if (hpBefore !== null && hpBefore < DOKK_MIN_HP) item(rnd, blow, "dokkaebi", WEIGHTS.dokkaebi_blew_low, `let Dokkaebi's phone blow${at}: below ${DOKK_MIN_HP} HP it isn't worth the risk`);
        else if (deathT !== null && deathT - bt <= DOKK_SURVIVE) item(rnd, blow, "dokkaebi", 0, `let Dokkaebi's phone blow${at}, but didn't survive it`);
        else {
          let pts = WEIGHTS.dokkaebi_survived, why = `let Dokkaebi's phone blow${at} and survived: no more calls${ctx}`;
          const fw = fights.some((f) => f.round === rnd && f.outcome === "won" && bt <= f.start_s && f.start_s <= bt + DOKK_FOLLOWUP);
          const rw = Boolean(won?.get(rnd)) && endT !== null && endT - bt <= DOKK_FOLLOWUP;
          if (fw || rw) {
            pts += WEIGHTS.dokkaebi_followup_win;
            why += "; then won " + (fw ? "a fight" : "the round") + ` within ${DOKK_FOLLOWUP.toFixed(0)} s`;
          }
          item(rnd, blow, "dokkaebi", pts, why);
        }
      } else if (name === "deimos") item(rnd, e, "deimos", 0, "marked by Deimos (not scored yet)");
      else if (name === "grim") {
        const w1 = end + GRIM_AFTER, room = roomAt(rr, s), site = (sites?.get(rnd) || []).filter(Boolean).map((x: string) => x.toLowerCase());
        // fights going on while marked: already under way, or started during it
        const started = fights.filter((f) => f.round === rnd && f.start_s <= w1 && (f.end_s != null ? f.end_s : f.start_s) >= s);
        if (!room || !site.length) item(rnd, e, "grim", 0, "marked by Grim's bees (where you were vs the site wasn't read)");
        else if (site.includes(room.toLowerCase())) {
          const kills = ev.filter((x) => x.event === "popup" && x.detail === "Kill" && s <= x.video_s && x.video_s <= w1);
          if (kills.length && enemiesDied(rr, s, w1 + 1.0).includes("grim")) item(rnd, e, "grim", WEIGHTS.grim_killed_on_site, `killed Grim while marked by his bees, holding the site (${room})`);
          else item(rnd, e, "grim", 0, `marked by Grim's bees on site (${room}): no cost while anchoring`);
        } else if (started.some((f) => f.initiated === "player" && f.start_s >= s)) item(rnd, e, "grim", WEIGHTS.grim_fight_off_site, `started a fight while marked by Grim's bees, off site (${room}): your position was given away`);
        else if (started.length) item(rnd, e, "grim", 0, `marked by Grim's bees off site (${room}), and they came to you`);
        else item(rnd, e, "grim", WEIGHTS.grim_marked_off_site, `marked by Grim's bees off site (${room}) outside a fight: stay out of the bees when roaming`);
      }
      else if (name === "jackal") {
        // like Lion's scan: his pings show where you are, so keep moving while tracked
        const mv = moved(rr, s, end), died = deathT !== null && s <= deathT && deathT <= end + JACKAL_AFTER;
        if (died && !mv) item(rnd, e, "jackal", WEIGHTS.jackal_still_died, "stayed still while Jackal tracked you, and died");
        else if (died) item(rnd, e, "jackal", WEIGHTS.jackal_moved_died, "moved while Jackal tracked you, but died");
        else if (mv) item(rnd, e, "jackal", 0, "moved while Jackal tracked you, and survived");
        else item(rnd, e, "jackal", 0, "tracked by Jackal, and survived");
      }
    }
    // Mute's jammers cancel these detections: dying to one of them after their ability hit you
    const killer = ev.find((x) => x.event === "killer" && deathT !== null && deathT <= x.video_s && x.video_s <= deathT + 5.0);
    if (killer && sides.get(rnd) === "defense" && team.has("mute")) {
      const name = JAMMED.find((n) => statusOp(n) === killer.detail);
      if (name && segs.some(([e]) => e.detail === name && e.video_s <= deathT) && revealed(rr, killer.detail, deathT))
        item(rnd, death, name, WEIGHTS.mute_jammer_death, `died to ${STATUS_NAME[name]} after their ability found you, with Mute on your team: play around the jammers`);
    }
    for (const a of ev.filter((x) => x.event === "spotted_by_scan")) {
      const t = a.video_s;
      const shot = ev.some((x) => x.event === "shots" && t <= x.video_s && x.video_s <= t + SPOT_ACT);
      const mv = moved(rr, t, t + SPOT_ACT);
      const died = deathT !== null && t <= deathT && deathT <= t + SPOT_DIED;
      if (shot && mv) item(rnd, a, "scan", 0, "spotted by scan: shot the drone and moved");
      else if (died) {
        const miss = !(shot || mv) ? "didn't shoot the drone or move" : shot ? "shot the drone but stayed put" : "moved but left the drone alive";
        item(rnd, a, "scan", WEIGHTS.spotted_still_died, `spotted by scan, ${miss}, and died`);
      } else item(rnd, a, "scan", 0, "spotted by scan");
    }
  }
  return out;
}
