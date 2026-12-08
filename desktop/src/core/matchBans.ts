/**
 * The operator bans of each match, as the player entered them on the in-game playbook's Bans tab
 * (docs/plan_ban_phase_flow.md).
 *
 * The ban rules (the user's, 2026-12-08):
 *   - before each of rounds 1-3, each team bans one operator of the other side: the attackers ban a
 *     defender, the defenders ban an attacker. They add up: by round 3, three of each.
 *   - a ban only stops the OTHER team. Your team's bans never limit who your team can play, so your
 *     strats only care about the enemy's bans ("against").
 *   - at the side swap after round 3 the bans clear, and rounds 4-6 do the same again.
 *   - overtime (from round 7): no ban phase. Round 7 keeps round 6's sides, then the sides swap every
 *     round, and each round uses the bans of the half in which the teams had those sides.
 *
 * <data>/match_bans.json: {matches: {<game's match id>: {rounds: {<n>: {side, ours, theirs}}, map,
 * mode, at}}}: side is your team's side that round, ours the operator your team banned (one of the
 * other side's), theirs the one they banned (one of yours). Matches saved before 2026-12-08 have
 * one ban each instead ({ours: {attack, defense}, theirs: {attack, defense}}); they still count.
 * The id is Siege's match id, which is also the saved match record's id (gepMatch.toRecord).
 */
import * as fs from "fs";
import * as path from "path";

export type Team = "ours" | "theirs";
export type Side = "attack" | "defense";
export interface RoundBans { side: Side | null; ours: string | null; theirs: string | null }
export interface Bans {
  rounds?: Record<string, RoundBans>;
  ours?: Record<Side, string | null>; // before 2026-12-08: one ban per team and side for the match
  theirs?: Record<Side, string | null>;
  map?: string | null;
  mode?: string | null;
  at?: string;
}

export const BAN_ROUNDS = 6; // rounds 1-6 have a ban phase; overtime doesn't
export const opposite = (s: Side): Side => (s === "attack" ? "defense" : "attack");

/** Your team's side in a round, from its side in round 1: rounds 4-6 swap, round 7 keeps round 6's,
 * then the sides swap every round. */
export function sideFor(round: number, first: Side): Side {
  if (round <= 3) return first;
  if (round <= 6) return opposite(first);
  return (round - 7) % 2 === 0 ? opposite(first) : first;
}

/** Round 1's side from the side seen in some round (the inverse of sideFor). */
export const firstSideFrom = (round: number, side: Side): Side => (sideFor(round, "attack") === side ? "attack" : "defense");

/** The rounds whose bans are in effect in a round: this half's so far; in overtime, the whole half
 * in which your team had this side. */
export function banRounds(round: number, side: Side, rounds: Record<string, RoundBans> = {}): number[] {
  if (round <= 3) return Array.from({ length: round }, (_, i) => i + 1);
  if (round <= 6) return Array.from({ length: round - 3 }, (_, i) => i + 4);
  const seen = (n: number) => rounds[String(n)]?.side ?? null;
  const firstHalf = [1, 2, 3].some((n) => seen(n) === side) || ![4, 5, 6].some((n) => seen(n) === side);
  return firstHalf ? [1, 2, 3] : [4, 5, 6];
}

export class MatchBans {
  constructor(private file: string) {}

  private read(): { matches: Record<string, Bans> } {
    try {
      const d = JSON.parse(fs.readFileSync(this.file, "utf8"));
      return d && typeof d.matches === "object" ? d : { matches: {} };
    } catch {
      return { matches: {} };
    }
  }

  private write(d: { matches: Record<string, Bans> }): void {
    fs.mkdirSync(path.dirname(this.file), { recursive: true });
    fs.writeFileSync(this.file + ".tmp", JSON.stringify(d, null, 1));
    fs.renameSync(this.file + ".tmp", this.file);
  }

  get(id: string | null): Bans {
    return (id && this.read().matches[id]) || {};
  }

  /** One round's ban (op null: clear it), with your side that round. Returns the match's bans. */
  set(id: string, round: number, side: Side, team: Team, op: string | null, meta: { map?: string | null; mode?: string | null } = {}): Bans {
    const d = this.read();
    const b = d.matches[id] || {};
    const rounds = (b.rounds = b.rounds || {});
    const r = (rounds[String(round)] = rounds[String(round)] || { side, ours: null, theirs: null });
    r.side = side;
    r[team] = op || null;
    if (meta.map) b.map = meta.map;
    if (meta.mode) b.mode = meta.mode;
    b.at = new Date().toISOString();
    d.matches[id] = b;
    this.write(d);
    return b;
  }

  /** The bans in effect in a round where your team plays `side`: against (the enemy's: operators of
   * your side you can't play) and ours (your team's: operators of theirs they can't play). */
  inEffect(id: string | null, round: number | null, side: Side): { against: string[]; ours: string[] } {
    const b = this.get(id);
    if (!b.rounds) {
      // a match saved before the per-round bans: one ban each, for the whole match
      return { against: [b.theirs?.[side]].filter(Boolean) as string[], ours: [b.ours?.[opposite(side)]].filter(Boolean) as string[] };
    }
    const out = { against: [] as string[], ours: [] as string[] };
    for (const n of banRounds(round || 1, side, b.rounds)) {
      const r = b.rounds[String(n)];
      if (r?.theirs) out.against.push(r.theirs);
      if (r?.ours) out.ours.push(r.ours);
    }
    return out;
  }

  /** The ban a round needs during its ban phase is in: the enemy's (the one that changes your
   * strats). Overtime rounds have no ban phase. */
  done(id: string | null, round: number | null): boolean {
    if (!id || !round || round > BAN_ROUNDS) return true;
    return Boolean(this.get(id).rounds?.[String(round)]?.theirs);
  }

  /** Every ban ever entered: by team, the operator banned, its side (the side it belongs to), and the
   * map: the start of the ban history, and what the Bans tab expects next. */
  history(): { team: Team; op: string; side: Side; map: string | null }[] {
    const out: { team: Team; op: string; side: Side; map: string | null }[] = [];
    for (const b of Object.values(this.read().matches)) {
      const map = b?.map || null;
      if (b?.rounds)
        for (const r of Object.values(b.rounds)) {
          if (!r?.side) continue;
          if (r.theirs) out.push({ team: "theirs", op: r.theirs, side: r.side, map });
          if (r.ours) out.push({ team: "ours", op: r.ours, side: opposite(r.side), map });
        }
      for (const t of ["ours", "theirs"] as Team[])
        for (const s of ["attack", "defense"] as Side[]) {
          const op = b?.[t]?.[s];
          if (op) out.push({ team: t, op, side: s, map });
        }
    }
    return out;
  }
}

/** The likeliest bans next, best first: the team's earlier bans of that side's operators (on this map
 * counted three times), then `extra` (e.g. the operators you lose most rounds against), then the
 * common bans; never one already banned this half. */
export function likelyBans(
  hist: { team: Team; op: string; side: Side; map: string | null }[],
  team: Team,
  side: Side,
  map: string | null,
  taken: string[],
  common: string[],
  extra: string[] = [],
  allowed: (op: string) => boolean = () => true,
): string[] {
  const score = new Map<string, number>();
  for (const h of hist) if (h.team === team && h.side === side) score.set(h.op, (score.get(h.op) || 0) + (map && h.map === map ? 3 : 1));
  const seen = [...score.entries()].sort((a, b) => b[1] - a[1]).map(([op]) => op);
  const no = new Set(taken);
  return [...new Set([...seen, ...extra, ...common])].filter((op) => !no.has(op) && allowed(op));
}
