/** Operators and gadgets from the footage: the lineup cards, the roster icons and the gadget row
 * (the analysis half of r6playbook/lineup.py; the reading half is in the frame reader). */
import { operators } from "../core/gameData";
import { mostCommon } from "../core/py";
import { Loadout, loadout } from "./loadout";

export const OWN_SLOT = 4, EPISODE_GAP = 30;

/** The last pick counts once read twice; otherwise the most common read. */
export function finalPick(reads: string[]): string | null {
  if (!reads.length) return null;
  if (reads.filter((r) => r === reads[reads.length - 1]).length >= 2) return reads[reads.length - 1];
  return mostCommon(reads)[0][0];
}

/** Round -> its first row's time. */
function roundStarts(rows: any[]): Map<number, number> {
  const starts = new Map<number, number>();
  for (const r of rows) if (r.round && !starts.has(r.round)) starts.set(r.round, r.video_s);
  return starts;
}
/** The first round that starts after a between-rounds screen seen from t0. */
export function nextRound(starts: Map<number, number>, t0: number): number | null {
  const later = [...starts].filter(([, s]) => s >= t0 - 1);
  if (!later.length) return null;
  return later.reduce((a, b) => (b[1] < a[1] ? b : a))[0];
}

/** Round -> five operator slugs from the lineup cards (each card's final pick). */
export function roundLineups(rows: any[]): Map<number, (string | null)[]> {
  const episodes: [number, string[][]][] = [];
  let lastT: number | null = null;
  for (const r of rows) {
    const lu: string = r.lineup || "";
    if (!lu.replace(/^,+|,+$/g, "")) continue;
    if (lastT === null || r.video_s - lastT > EPISODE_GAP) episodes.push([r.video_s, [[], [], [], [], []]]);
    lastT = r.video_s;
    lu.split(",").slice(0, 5).forEach((s, i) => s && episodes[episodes.length - 1][1][i].push(s));
  }
  const starts = roundStarts(rows), out = new Map<number, (string | null)[]>();
  for (const [t0, slots] of episodes) {
    const rnd = nextRound(starts, t0);
    if (rnd !== null) out.set(rnd, slots.map(finalPick));
  }
  return out;
}

export const ownOperators = (lineups: Map<number, (string | null)[]>) => new Map([...lineups].filter(([, lu]) => lu[OWN_SLOT]).map(([r, lu]) => [r, lu[OWN_SLOT] as string]));

/** Round -> secondary gadget: the most common icon read on the G row, of gadgets the operator takes. */
export function roundGadgets(rows: any[], own: Map<number, string>): Map<number, string> {
  const d = operators(), votes = new Map<number, string[]>();
  for (const r of rows) {
    const rnd = r.round, rowK = r.secondary_row;
    if (!rnd || !own.has(rnd) || !rowK || r.drone_view) continue;
    const g = r[rowK.replace("row_", "icon_")] || "";
    const op = d.attackers[own.get(rnd)!] || d.defenders[own.get(rnd)!] || {};
    if ((op.gadgets || []).includes(g)) {
      if (!votes.has(rnd)) votes.set(rnd, []);
      votes.get(rnd)!.push(g);
    }
  }
  return new Map([...votes].filter(([, v]) => v.length).map(([r, v]) => [r, mostCommon(v)[0][0]]));
}

/** Round -> five own-team operators from the in-game roster icons (an operator is there once). */
export function roundTeams(rows: any[]): Map<number, (string | null)[]> {
  const votes = new Map<number, string[][]>();
  for (const r of rows) {
    const team: string = r.team || "";
    if (!r.round || !team.replace(/^,+|,+$/g, "")) continue;
    if (!votes.has(r.round)) votes.set(r.round, [[], [], [], [], []]);
    team.split(",").slice(0, 5).forEach((s, i) => s && votes.get(r.round)![i].push(s));
  }
  const out = new Map<number, (string | null)[]>();
  for (const [rnd, slots] of votes) {
    const team: ([string, number] | null)[] = slots.map((c) => (c.length ? mostCommon(c)[0] : null));
    for (let i = 0; i < 5; i++)
      for (let j = 0; j < 5; j++) {
        const a = team[i], b = team[j];
        if (a && b && i !== j && a[0] === b[0] && (b[1] > a[1] || (b[1] === a[1] && j > i))) {
          team[i] = null;
          break;
        }
      }
    out.set(rnd, team.map((x) => (x ? x[0] : null)));
  }
  return out;
}

/** Round -> five own-team operators: the roster where its icons matched, else the lineup's pick. */
export function roundOperators(rows: any[]): Map<number, (string | null)[]> {
  const lineups = roundLineups(rows), teams = roundTeams(rows), out = new Map<number, (string | null)[]>();
  for (const rnd of new Set([...lineups.keys(), ...teams.keys()])) {
    const lu = lineups.get(rnd) || [null, null, null, null, null], tm = teams.get(rnd) || [null, null, null, null, null];
    out.set(rnd, tm.map((t, i) => t || (lu[i] !== null && tm.includes(lu[i]) ? null : lu[i])));
  }
  return out;
}

/** [round -> Loadout, round -> own team's operators] read from the footage. */
export function autoLoadouts(rows: any[]): [Map<number, Loadout>, Map<number, (string | null)[]>] {
  const team = roundOperators(rows), own = ownOperators(team), gadgets = roundGadgets(rows, own);
  return [new Map([...own].map(([r, op]) => [r, loadout(op, gadgets.get(r) ?? null)])), team];
}

/** Round -> the enemy team's operators by roster slot (a vote; never one of your side's). */
export function roundEnemies(rows: any[]): Map<number, (string | null)[]> {
  const d = operators();
  const att = new Set(Object.keys(d.attackers)), def = new Set(Object.keys(d.defenders));
  const own: Record<string, Set<string>> = { attack: new Set([...att].filter((x) => !def.has(x))), defense: new Set([...def].filter((x) => !att.has(x))) };
  const votes = new Map<number, Map<string, number>[]>();
  for (const r of rows) {
    const ops = r.enemy_ops;
    if (!ops || !r.round || r.phase !== "action") continue;
    String(ops).split(",").slice(0, 5).forEach((s, i) => {
      if (s && !(own[r.side]?.has(s) ?? false)) {
        if (!votes.has(r.round)) votes.set(r.round, [new Map(), new Map(), new Map(), new Map(), new Map()]);
        const c = votes.get(r.round)![i];
        c.set(s, (c.get(s) || 0) + 1);
      }
    });
  }
  const out = new Map<number, (string | null)[]>();
  for (const [rnd, slots] of votes) {
    const picks: (string | null)[] = [null, null, null, null, null], taken = new Set<string>();
    const order: [number, number, string][] = [];
    slots.forEach((c, i) => c.forEach((n, s) => order.push([n, i, s])));
    order.sort((a, b) => b[0] - a[0] || b[1] - a[1] || (b[2] < a[2] ? -1 : b[2] > a[2] ? 1 : 0));
    for (const [, i, s] of order)
      if (picks[i] === null && !taken.has(s)) {
        picks[i] = s;
        taken.add(s);
      }
    out.set(rnd, picks);
  }
  return out;
}

/** Round -> attack/defense from the player's own operator, where one was read. */
export function footageSides(rows: any[]): Map<number, string> {
  const d = operators();
  return new Map([...ownOperators(roundOperators(rows))].map(([r, op]) => [r, op in d.attackers ? "attack" : "defense"]));
}
