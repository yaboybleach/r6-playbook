/**
 * Strategy tips from your own match history (a port of r6playbook/tips.py): each tip compares
 * your fights in one situation with your other fights of the same kind, and only shows when your
 * own numbers back it. See the Python module for the rules.
 */
import { erf } from "./erf";
import { MAP_NAMES } from "./maps";
import { roleName } from "./profile";
import { cmpTuple, pyFloat, pyRound, pyStr, pyTitle } from "./py";

export const MIN_N = 5, WATCH_N = 3, MIN_GAP = 0.15, MIN_SHRUNK = 0.1, SURE = 0.8, PRIOR = 4, INFO_WINDOW = 20, LOW_HP = 50, LOW_AMMO = 0.25;
const CONTACT = new Set(["won", "died", "traded", "survived"]);
const f = (v: any, d: number | null = null) => {
  const x = pyFloat(v);
  return x === null ? d : x;
};

export const contact = (r: any) => CONTACT.has(r.outcome);
export const died = (r: any) => r.outcome === "died" || r.outcome === "traded";
const started = (r: any) => r.initiated === "player";
const pushing = (r: any) => pyStr(r.advancing) === "True";
const freshInfo = (r: any) => {
  const ago = f(r.last_drone_ago_s);
  return (f(r.spots_before, 0) || 0) > 0 || (ago !== null && ago <= INFO_WINDOW) || (f(r.drone_s_before, 0) || 0) > 0 || (f(r.team_callouts_before, 0) || 0) > 0 || (f(r.lion_scans, 0) || 0) > 0;
};
const lowHp = (r: any) => {
  const hp = f(r.health_before);
  return hp !== null && hp < LOW_HP;
};
const lowAmmo = (r: any) => {
  const ammo = f(r.ammo_before), mag = f(r.mag_size);
  return ammo !== null && Boolean(mag) && ammo / mag! <= LOW_AMMO;
};
const numbersUp = (r: any) => {
  const team = f(r.team_alive), enemies = f(r.enemies_alive);
  return team !== null && enemies !== null && team > enemies;
};
const usedUtility = (r: any) => Boolean(r.utility_before);
const plays = (r: any, ...roles: string[]) => (r._roles || []).some((x: string) => roles.includes(x));
const mainRole = (r: any) => (r._roles || [null])[0] ?? null;
const uniqueUnused = (r: any) => (f(r.unique_left, 0) || 0) > 0;
const uniqueNotJustUsed = (r: any) => !(f(r.unique_used_info_window, 0) || 0);
const openingFight = (r: any) => f(r.team_alive) === 5 && f(r.enemies_alive) === 5;

/** Stages of the action phase (the user's, 2026-12-07; tips.STAGES): by the round clock at the fight's
 * start. After the plant the clock is the defuser's, so a fight then is in the Plant stage. */
export const STAGES: [string, string, string, number | null][] = [
  ["opening", "Opening", "the first 30 s", 150],
  ["early", "Early", "2:30–2:00", 120],
  ["mid", "Mid", "2:00–1:00", 60],
  ["late", "Late", "1:00–0:30", 30],
  ["plant", "Plant", "the last 30 s", null],
];
const STAGE_ADVICE: Record<string, string> = {
  "opening|attack":
    "The Opening is for quick picks that give your team the numbers. Take those duels with a teammate ready to trade, and drone first so the pick is on your terms.",
  "opening|defense":
    "The Opening is for quick picks that give your team the numbers. Take early duels only from a spot you've prepared, with an escape, so a lost one doesn't hand them the advantage.",
  "early|attack":
    "Early is for finding out how they plan to win: where the anchors and roamers are. Learn that before you commit, and if you lost someone in the Opening, win the numbers back with picks you're sure of.",
  "early|defense":
    "Early is for reading their win condition: where they're droning and breaching. If you lost a player in the Opening, pick fights that win the numbers back instead of trading evenly.",
  "mid|attack":
    "Mid is for building pressure and angles for the late push, not for forcing the round: take space with utility and keep the team alive.",
  "mid|defense":
    "Mid is for building pressure and angles to set up your hold: deny their space with utility instead of taking risky duels.",
  "late|attack":
    "Late is when the pressure turns into an opening for the plant: fight for the plant spot, not for kills away from it.",
  "late|defense":
    "Late is when the pressure turns into plays: kill the defuser carrier and deny the pickup.",
  "plant|attack":
    "In the Plant stage, if your team opened angles for the plant, take it: play the plant, not the duel.",
  "plant|defense":
    "In the Plant stage, if you denied the carrier, hold the case and play for time: they have to come to you. If they still have the defuser, keep them out of site until the timer forces a rushed plant, then take the initiative and kill them.",
};
/** The fight's stage ("opening" ... "plant"), or null without a clock. */
export function stage(r: any): string | null {
  if (r.after_plant_s != null && r.after_plant_s !== "") return "plant";
  const c = f(r.clock);
  if (c === null) return null;
  return STAGES.find(([, , , lo]) => lo === null || c >= lo)![0];
}
/** Your team's players alive minus theirs when the fight started. */
export function margin(r: any): number | null {
  const team = f(r.team_alive), enemies = f(r.enemies_alive);
  return team === null || enemies === null ? null : team - enemies;
}
/** The fight's stage and the numbers for the match timeline: "Late, 4v2" ("" when unknown). */
export function stageTag(r: any): string {
  const sid = stage(r), name = STAGES.find(([s]) => s === sid)?.[1] ?? null;
  const team = f(r.team_alive), enemies = f(r.enemies_alive);
  const nums = team !== null && enemies !== null ? `${Math.trunc(team)}v${Math.trunc(enemies)}` : null;
  return [name, nums].filter(Boolean).join(", ");
}

interface Kind { id: string; title: string; subset: (r: any) => boolean; situation: (r: any) => boolean; bad: (r: any) => boolean; evidence: string; advice: string; good_label: string }

export const KINDS: Kind[] = [
  { id: "push_without_info", title: "Pushing without fresh info", subset: (r) => contact(r) && r.side === "attack" && pushing(r), situation: (r) => !freshInfo(r), bad: died,
    evidence: `On attack you died in {a_bad} of {a_n} fights you pushed into with no drone, spot or callout in the ${INFO_WINDOW} s before ({ra}). With fresh info: {b_bad} of {b_n} ({rb}).`,
    advice: "Drone the room or wait for a callout before you commit to the push.", good_label: "pushes after fresh info that you won" },
  { id: "push_without_utility", title: "Pushing without utility", subset: (r) => contact(r) && r.side === "attack" && pushing(r), situation: (r) => !usedUtility(r), bad: died,
    evidence: "You died in {a_bad} of {a_n} attacking pushes with no gadget or grenade in the 5 s before ({ra}). With utility first: {b_bad} of {b_n} ({rb}).",
    advice: "Clear or blind the angle with your gadget or a grenade before you swing.", good_label: "pushes with utility first that you won" },
  { id: "fight_on_low_health", title: "Taking fights on low health", subset: (r) => contact(r) && started(r), situation: lowHp, bad: died,
    evidence: `In fights you started under ${LOW_HP} HP you died {a_bad} of {a_n} times ({ra}). With more health: {b_bad} of {b_n} ({rb}).`,
    advice: "Under 50 HP, hold an angle and let the enemy come to you, or let a teammate entry.", good_label: "fights you started with healthy HP and won" },
  { id: "fight_on_low_ammo", title: "Starting fights on an almost empty magazine", subset: (r) => contact(r) && started(r), situation: lowAmmo, bad: died,
    evidence: "Starting a fight on a quarter of the magazine or less, you died {a_bad} of {a_n} times ({ra}). With more ammo: {b_bad} of {b_n} ({rb}).",
    advice: "Reload in the quiet moment before you peek.", good_label: "fights you started after a reload and won" },
  { id: "peek_with_numbers", title: "Peeking when your team has the numbers", subset: (r) => contact(r) && started(r) && pushing(r), situation: numbersUp, bad: died,
    evidence: "When your team had more players alive, you still pushed into fights and died {a_bad} of {a_n} times ({ra}). In even or losing numbers: {b_bad} of {b_n} ({rb}).",
    advice: "With the numbers, play for the trade: hold, crossfire with a teammate, and let the enemy peek you.", good_label: "pushes you won when the numbers were even or against you" },
  { id: "roaming_on_defense", title: "Moving into fights on defense", subset: (r) => contact(r) && r.side === "defense", situation: pushing, bad: died,
    evidence: "On defense you died {a_bad} of {a_n} times when you moved into the fight ({ra}). Holding a spot: {b_bad} of {b_n} ({rb}).",
    advice: "On defense, let them come to you: pick a spot with an escape and hold it.", good_label: "defensive fights you held and won" },
  { id: "breach_unused", title: "Fighting before you've breached", subset: (r) => contact(r) && r.side === "attack" && plays(r, "hard_breach", "soft_breach"), situation: uniqueUnused, bad: died,
    evidence: "On a breaching operator you died in {a_bad} of {a_n} fights you took with breach charges still unused ({ra}). Once they were used: {b_bad} of {b_n} ({rb}).",
    advice: "Your breach is the team's way in: get it on the wall before you take fights, and let a teammate entry first.", good_label: "fights after your breach that you won" },
  { id: "intel_unused", title: "Fighting before using your intel gadget", subset: (r) => contact(r) && plays(r, "intel"), situation: uniqueNotJustUsed, bad: died,
    evidence: `On an intel operator you died in {a_bad} of {a_n} fights with no use of your gadget in the ${INFO_WINDOW} s before ({ra}). Right after using it: {b_bad} of {b_n} ({rb}).`,
    advice: "Use the gadget first and call what it shows; the fight goes better once someone knows where they are.", good_label: "fights right after your gadget that you won" },
  { id: "opening_off_entry", title: "Taking the opening fight when you're not the entry",
    subset: (r) => contact(r) && started(r) && r.side === "attack" && mainRole(r) !== null && !["fragger", "flex"].includes(mainRole(r)), situation: openingFight, bad: died,
    evidence: "On a support, breach or intel operator you started the round's first fight {a_n} times and died in {a_bad} ({ra}). Later fights you started: {b_bad} of {b_n} ({rb}).",
    advice: "Let the entry take the first fight and be ready to trade it; your utility matters more alive.", good_label: "later fights you started and won" },
];

const KIND_SIDE: Record<string, string> = { push_without_info: "attack", push_without_utility: "attack", roaming_on_defense: "defense", breach_unused: "attack", opening_off_entry: "attack" };
const ROLE_FOCUS: Record<string, Record<string, number>> = {
  push_without_info: { fragger: 1.5, flank: 1.3, intel: 1.3 }, push_without_utility: { fragger: 1.5, soft_breach: 1.3, support: 1.3 },
  fight_on_low_health: { roamer: 1.3, fragger: 1.2 }, fight_on_low_ammo: { fragger: 1.3 }, peek_with_numbers: { support: 1.3, anchor: 1.3, fragger: 1.2 },
  roaming_on_defense: { anchor: 1.6, support: 1.4, trapper: 1.4, anti_gadget: 1.4, roamer: 0.5 }, breach_unused: { hard_breach: 1.6, soft_breach: 1.4 },
  intel_unused: { intel: 1.6 }, opening_off_entry: { support: 1.5, hard_breach: 1.5, intel: 1.3 },
};
// one kind per stage and side: your fights in that stage vs your other fights on that side
for (const [sid, name, when] of STAGES)
  for (const side of ["attack", "defense"]) {
    KINDS.push({
      id: `stage_${sid}_${side}`, title: `${name} stage on ${side}`, subset: (r) => contact(r) && r.side === side && stage(r) !== null, situation: (r) => stage(r) === sid, bad: died,
      evidence: `On ${side} in the ${name} stage (${when}) you died in {a_bad} of {a_n} fights ({ra}). In your other ${side} fights: {b_bad} of {b_n} ({rb}).`,
      advice: STAGE_ADVICE[`${sid}|${side}`], good_label: `${side} fights in other stages that you won`,
    });
    KIND_SIDE[`stage_${sid}_${side}`] = side;
  }

/** Man advantage (the user's rules): two or more players up or down. [id, title, side, up/down, situation, evidence, advice, good label] */
export const ADVANTAGE: string[][] = [
  ["defense_up_two", "Starting fights when up two on defense", "defense", "up", "started",
    "Up two or more on defense, you died in {a_bad} of {a_n} fights you started ({ra}). Fights they started: {b_bad} of {b_n} ({rb}).",
    "Up two on defense, play safer and make the attackers move: hold your angles and let them come to you.",
    "fights they started that you won"],
  ["defense_down_two", "Waiting when down two on defense", "defense", "down", "waited",
    "Down two or more on defense, you died in {a_bad} of {a_n} fights you let them start ({ra}). Fights you started: {b_bad} of {b_n} ({rb}).",
    "Down two on defense, waiting lets them take the site on their terms: take the initiative, isolate one attacker at a time and close the gap.",
    "fights you started that you won"],
  ["attack_up_two", "Fighting without utility when up two on attack", "attack", "up", "no_utility",
    "Up two or more on attack, you died in {a_bad} of {a_n} fights with no utility first ({ra}). With utility: {b_bad} of {b_n} ({rb}).",
    "Up two on attack, flood the site with utility and go for a fast plant with as much control as you can.",
    "fights with utility first that you won"],
  ["attack_down_two", "Starting fights when down two on attack", "attack", "down", "started",
    "Down two or more on attack, you died in {a_bad} of {a_n} fights you started ({ra}). Fights they started: {b_bad} of {b_n} ({rb}).",
    "Down two on attack, use the time: set traps, let the defenders come to you, and pick off the ones who leave site to hunt you.",
    "fights they started that you won"],
];
const ACTS: Record<string, (r: any) => boolean> = { started, waited: (r) => !started(r), no_utility: (r) => !usedUtility(r) };
for (const [id, title, side, way, act, evidence, advice, good] of ADVANTAGE) {
  KINDS.push({
    id, title, subset: (r) => {
      const m = margin(r);
      return contact(r) && r.side === side && m !== null && (way === "up" ? m >= 2 : m <= -2);
    }, situation: ACTS[act], bad: died, evidence, advice, good_label: good,
  });
  KIND_SIDE[id] = side;
}

const OFF_ROLE_FOCUS = 1.2;
const ROLE_ADVICE: Record<string, string> = {
  "push_without_info|fragger": "As the entry, ask for a drone or a callout on the room before you go: your trade can't save a push into a crossfire nobody saw.",
  "push_without_utility|fragger": "Entry behind a flash, smoke or frag, or ask your support to clear the angle for you first.",
  "peek_with_numbers|support": "Up in numbers your job is the trade: stay behind the entry and let them peek you.",
  "peek_with_numbers|anchor": "Up in numbers the site is yours: hold your angle and make them come.",
  "fight_on_low_health|roamer": "Hurt as a roamer, fall back towards site and heal or play for time; don't take another fight alone.",
  "roaming_on_defense|anchor": "Your job is the site: hold an angle with an escape route and let the roamers take the fights outside.",
  "roaming_on_defense|roamer": "Roaming is your job, so keep at it, but take one fight and move: re-peeking the same spot is what gets roamers caught.",
};

export interface Tip {
  id: string; title: string; status: string; evidence: string; advice: string; n: number; rate: number; base: number; sure: number; saved: number;
  bad_examples: string[]; good_examples: string[]; good_label: string; bad_refs: [any, any][]; good_refs: [any, any][]; role: string | null;
}

export function shrink(bad: number, n: number, p0: number): [number, number] {
  const a = bad + PRIOR * p0 + 0.5, b = n - bad + PRIOR * (1 - p0) + 0.5, m = a / (a + b);
  return [m, (m * (1 - m)) / (a + b + 1)];
}

/** (shrunk rate in the situation, shrunk rate otherwise, P(situation is worse)). */
export function compare(aBad: number, aN: number, bBad: number, bN: number): [number, number, number] {
  const p0 = (aBad + bBad) / Math.max(1, aN + bN);
  const [ma, va] = shrink(aBad, aN, p0), [mb, vb] = shrink(bBad, bN, p0);
  const z = va + vb > 0 ? (ma - mb) / Math.sqrt(va + vb) : 0.0;
  return [ma, mb, 0.5 * (1 + erf(z / Math.SQRT2))];
}

const mapSlug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
/** 'Bank 2026-11-25 R3 12:41': match, round and time in the recording. */
export function where(r: any): string {
  const t = f(r.start_s, 0) || 0;
  const day = r._played ? ` ${r._played}` : "";
  let m = r._map || "?";
  m = MAP_NAMES.find((n) => mapSlug(n) === mapSlug(m)) ?? m;
  const mod = t - 60 * Math.floor(t / 60);
  return `${m}${day} R${"round" in r ? pyStr(r.round) : "?"} ${Math.trunc(Math.floor(t / 60))}:${String(Math.trunc(mod)).padStart(2, "0")}`;
}
const ref = (r: any): [any, any] => [r._match ?? null, f(r.start_s, null)];
export const pct = (x: number) => `${pyRound(100 * x)}%`;
const fill = (s: string, v: Record<string, any>) => s.replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));

function tip(id: string, title: string, evidence: string, advice: string, goodLabel: string, a: any[], b: any[], bad: (r: any) => boolean): Tip | null {
  const aBad = a.filter(bad).length, bBad = b.filter(bad).length;
  if (a.length < WATCH_N || !b.length) return null;
  const ra = aBad / a.length, rb = bBad / b.length;
  const [ma, mb, sure] = compare(aBad, a.length, bBad, b.length);
  const gap = ma - mb;
  if (gap <= 0 || ra - rb < MIN_GAP) return null;
  const isTip = a.length >= MIN_N && b.length >= MIN_N && gap >= MIN_SHRUNK && sure >= SURE;
  return {
    id, title, status: isTip ? "tip" : "watching", evidence: fill(evidence, { a_bad: aBad, a_n: a.length, ra: pct(ra), b_bad: bBad, b_n: b.length, rb: pct(rb) }), advice,
    n: a.length, rate: ra, base: rb, sure: pyRound(sure, 2), saved: pyRound(a.length * gap * sure, 1),
    bad_examples: a.filter(bad).map(where).slice(0, 3), good_examples: b.filter((r) => r.outcome === "won").map(where).slice(0, 2), good_label: goodLabel,
    bad_refs: a.filter(bad).map(ref).slice(0, 3), good_refs: b.filter((r) => r.outcome === "won").map(ref).slice(0, 2), role: null,
  };
}

function placeTips(rows: any[]): Tip[] {
  const out: Tip[] = [];
  const fights = rows.filter((r) => contact(r) && r.room);
  const keys = new Map<string, any[]>();
  for (const r of fights) keys.set(JSON.stringify([r._map, r.side ?? null, r.room]), [r._map, r.side ?? null, r.room]);
  for (const key of [...keys.values()].sort(cmpTuple)) {
    const [map, side, room] = key;
    const a = fights.filter((r) => r._map === map && (r.side ?? null) === side && r.room === room);
    const b = fights.filter((r) => (r.side ?? null) === side && !(r._map === map && r.room === room));
    const t = tip(`room:${map}:${pyStr(side)}:${room}`, `${room} on ${pyTitle(map)} (${pyStr(side)})`,
      "In " + room + " you died in {a_bad} of {a_n} fights ({ra}). In your other " + pyStr(side) + " fights: {b_bad} of {b_n} ({rb}).",
      `Review those fights: check how you enter ${room}, and which angle keeps getting you.`, `${pyStr(side)} fights elsewhere that you won`, a, b, died);
    if (t) out.push(t);
  }
  return out;
}

function offRoleTips(rows: any[], profile: any): Tip[] {
  const out: Tip[] = [];
  for (const side of ["attack", "defense"]) {
    const role = profile[side];
    if (!role || role === "flex") continue;
    const name = roleName(side, role) || role;
    const sub = rows.filter((r) => contact(r) && r.side === side && r._roles && r._roles.length);
    const a = sub.filter((r) => !r._roles.includes(role)), b = sub.filter((r) => r._roles.includes(role));
    const t = tip(`off_role:${side}`, `Off-role operators on ${side}`,
      `On ${side} you died in {a_bad} of {a_n} fights on operators outside your role, ${name} ({ra}). On ${name} operators: {b_bad} of {b_n} ({rb}).`,
      `Pick a ${name} operator when the lineup allows it, or agree the swap with the team before the round.`, `${name} fights you won`, a, b, died);
    if (t) {
      t.role = name;
      out.push(t);
    }
  }
  return out;
}

function focus(t: Tip, profile: any): [number, string | null, string | null] {
  const kid = t.id.split(":")[0];
  if (kid === "off_role") return [OFF_ROLE_FOCUS, profile[t.id.split(":")[1]] ?? null, t.role];
  if (kid === "room") return [1.0, null, null];
  const table = ROLE_FOCUS[kid] || {};
  const sides = kid in KIND_SIDE ? [KIND_SIDE[kid]] : ["attack", "defense"];
  const got: [number, string, string][] = sides.filter((s) => profile[s]).map((s) => [table[profile[s]] ?? 1.0, profile[s], s]);
  if (!got.length) return [1.0, null, null];
  const pick = got.some((g) => g[0] > 1) ? got.reduce((x, y) => (y[0] > x[0] ? y : x)) : got.reduce((x, y) => (y[0] < x[0] ? y : x));
  const [w, role, side] = pick;
  if (w === 1.0) return [1.0, null, null];
  return [w, role, roleName(side, role)];
}

/** Every tip and watched pattern in the history, best first; profile: role ids to rank them for. */
export function findTips(rows: any[], profile?: any): Tip[] {
  let out: Tip[] = [];
  for (const k of KINDS) {
    const sub = rows.filter(k.subset);
    const t = tip(k.id, k.title, k.evidence, k.advice, k.good_label, sub.filter(k.situation), sub.filter((r) => !k.situation(r)), k.bad);
    if (t) out.push(t);
  }
  out = [...out, ...placeTips(rows)];
  const rank = (w: (t: Tip) => number) => out.sort((a, b) => Number(a.status !== "tip") - Number(b.status !== "tip") || -a.saved * w(a) - -b.saved * w(b));
  if (!profile) return rank(() => 1);
  out = [...out, ...offRoleTips(rows, profile)];
  const weight = new Map<string, number>();
  for (const t of out) {
    const [w, role, name] = focus(t, profile);
    weight.set(t.id, w);
    t.role = w > 1 ? name : null;
    if (role && `${t.id}|${role}` in ROLE_ADVICE) t.advice = ROLE_ADVICE[`${t.id}|${role}`];
  }
  return rank((t) => weight.get(t.id)!);
}
