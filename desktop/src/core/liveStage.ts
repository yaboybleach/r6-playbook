/**
 * The live tips window (docs/plan_live_tips.md): the round's Stage, the players alive on each team
 * and a short reminder of what the Stage and the numbers call for, while a round is played.
 *
 * Everything comes from Siege's game events (Overwolf), nothing from the screen:
 *   the clock   180 s from the moment the action phase starts (game_info.phase = "action");
 *   the plant   the defuser feature's plant event (then the Plant stage, and the defuser's 45 s);
 *   alive       each roster player's deaths against their deaths when the round started, and the
 *               kill feed: the same numbers the top of the game's HUD shows to everyone.
 * The defuser being carried or dropped isn't in the game events (and a defender's HUD never shows
 * it), so it isn't shown.
 *
 * The reminders are the user's own Stage and man-advantage rules (2026-12-07, docs/plan_stages.md),
 * shortened to read at a glance; the player's own tip for the moment is added when their numbers
 * back it (core/tips.ts).
 */
import { matches } from "./gepMatch";
import { STAGES, stage } from "./tips";

export const ROUND_S = 180, DEFUSER_S = 45;

const LIVE: Record<string, string> = {
  "prep|attack": "Coming up, the Opening: quick picks to get the numbers. Drone the site first.",
  "prep|defense": "Coming up, the Opening: quick picks to get the numbers, from spots you've prepared.",
  "opening|attack": "Quick picks to get the numbers. Drone first, swing with a teammate ready to trade.",
  "opening|defense": "Quick picks to get the numbers, only from a prepared spot with an escape.",
  "early|attack": "Find their win condition: anchors and roamers. Lost one? Win the numbers back with sure picks.",
  "early|defense": "Read their win condition: where they drone and breach. Lost one? Win the numbers back.",
  "mid|attack": "Build pressure and angles for the late push. Take space with utility and stay alive.",
  "mid|defense": "Build pressure and angles for the hold. Deny space with utility, skip risky duels.",
  "late|attack": "Turn the pressure into an opening for the plant. Fight for the plant spot, not kills.",
  "late|defense": "Kill the defuser carrier and deny the pickup.",
  "plant|attack": "Take the plant if the angles are open. Play the plant, not the duel.",
  "plant|defense": "Carrier denied: hold the case and play for time. They still have it: keep them out of site until the timer forces a rush, then take the initiative.",
  "planted|attack": "Defuser down: protect it and play the timer.",
  "planted|defense": "Defuser down: get to it before the timer runs out.",
};

const ADVANTAGE: Record<string, [string, string]> = {
  "defense|up": ["defense_up_two", "Play safer and make them move."],
  "defense|down": ["defense_down_two", "Take the initiative: isolate one attacker at a time and close the gap."],
  "attack|up": ["attack_up_two", "Flood the site with utility and go for a fast, controlled plant."],
  "attack|down": ["attack_down_two", "Use the time: set traps, let them come, punish the ones who leave site to hunt."],
};

// after the plant (the user's rules, 2026-12-07); down two after the plant has no rule yet
const ADVANTAGE_PLANTED: Record<string, string> = {
  "defense|up": "Retake fast with utility: one player disables the defuser, the rest block anyone who could kill them.",
  "attack|up": "One player watches the defuser; the rest watch the flanks or set up to re-frag if they go down.",
};

const parse = (v: any) => {
  if (typeof v !== "string") return v;
  try {
    return JSON.parse(v);
  } catch {
    return v;
  }
};
const epochOf = (r: any) => (typeof r.t === "string" ? Date.parse(r.t) / 1000 : NaN);
const sideOf = (role: any) => ({ attacker: "attack", defender: "defense" } as any)[String(role || "").toLowerCase()] ?? null;

/** The player's own tips and watching patterns, by tip id (api/coach.ts allTips). */
export type Personal = Map<string, { status: string; title: string; evidence: string }>;

/** What the live tips window shows now. `now` in epoch seconds. */
export function liveStage(recs: any[], now: number, personal: Personal = new Map()): any {
  const all = matches(recs, true);
  const m = all[all.length - 1];
  if (!m || m.end !== null) return { active: false };
  // the roster now, and each player's deaths when the round started
  const r = m.rounds[m.rounds.length - 1] ?? null;
  const slots = new Map<string, any>(), before = new Map<string, number>();
  let phase: string | null = null, action: number | null = null;
  for (const x of recs) {
    const at = epochOf(x);
    if (!(at >= m.start - 1)) continue;
    if (x.type === "info" && x.key === "phase") {
      phase = String(parse(x.value));
      if (r && phase === "action" && at >= r.start && action === null) action = at;
    } else if (x.type === "info" && String(x.key).startsWith("roster_")) {
      const v = parse(x.value);
      if (!v || typeof v !== "object" || !v.player) {
        slots.set(x.key, null);
        continue;
      }
      slots.set(x.key, v);
      if (!r || at < r.start) before.set(String(v.player), Number(v.deaths) || 0);
    }
  }
  const players = [...slots.values()].filter(Boolean);
  const me = players.find((p) => p.is_local) ?? m.local() ?? {};
  const side = sideOf(me.role);
  const base = { active: true, map: m.map, round: r?.n ?? null, side, phase };
  if (!r || r.end !== null) return { ...base, state: "between" };

  const victims = new Set(m.feed.filter((f) => f.epoch >= r.start).map((f) => f.victim));
  const dead = (p: any) => victims.has(p.player) || (before.has(String(p.player)) && (Number(p.deaths) || 0) > before.get(String(p.player))!);
  const ours = players.filter((p) => p.team === me.team), theirs = players.filter((p) => p.team !== me.team);
  const alive = { us: ours.filter((p) => !dead(p)).length, them: theirs.filter((p) => !dead(p)).length };
  const plant = m.objective.filter((o) => o.epoch >= r.start && o.type === "plant").pop() ?? null;
  const defused = m.objective.some((o) => o.epoch >= r.start && o.type === "defuse");

  let clock: number | null = null, sid: string | null = null, key: string;
  if (action === null) {
    sid = "prep";
    key = "prep";
  } else {
    clock = Math.max(0, ROUND_S - (now - action));
    sid = stage({ clock, after_plant_s: plant ? now - plant.epoch : null });
    key = plant && !defused ? "planted" : sid!;
  }
  const name = sid === "prep" ? "Prep" : STAGES.find(([s]) => s === sid)?.[1] ?? null;
  const defuser = plant && !defused ? { planted: true, left: Math.max(0, Math.round(DEFUSER_S - (now - plant.epoch))) } : { planted: false, left: null };
  const reminders: any[] = [];
  if (side && LIVE[`${key}|${side}`]) reminders.push({ kind: "stage", text: LIVE[`${key}|${side}`] });
  const margin = ours.length && theirs.length ? alive.us - alive.them : null;
  let adv: string | null = null;
  // once the defuser is down the rules before the plant no longer fit: the post-plant ones do, where
  // there is one (the player's own tips are for fights before the plant, so none is added then)
  if (side && margin !== null && Math.abs(margin) >= 2 && sid !== "prep") {
    const ud = margin > 0 ? "up" : "down";
    let text: string | undefined;
    if (key === "planted") text = ADVANTAGE_PLANTED[`${side}|${ud}`];
    else [adv, text] = ADVANTAGE[`${side}|${ud}`];
    if (text) reminders.unshift({ kind: "numbers", text: `${margin > 0 ? "Up" : "Down"} ${Math.abs(margin)}: ${text}` });
  }
  // the player's own numbers for this moment, when a tip (or a pattern being watched) matches
  for (const id of [adv, sid && sid !== "prep" && side ? `stage_${sid}_${side}` : null]) {
    const t = id ? personal.get(id) : undefined;
    if (t) reminders.push({ kind: t.status === "tip" ? "yours" : "watching", text: t.evidence, title: t.title });
  }
  return {
    ...base, state: "round", stage: sid, stage_name: name, clock: clock === null ? null : Math.round(clock),
    alive, numbers: `${alive.us}v${alive.them}`, defuser, reminders,
  };
}
