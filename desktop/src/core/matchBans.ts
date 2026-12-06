/**
 * The operator bans of each match, as the player entered them on the in-game playbook's Bans tab:
 * one attacker and one defender banned by your team, and one of each by theirs.
 *
 * <data>/match_bans.json: {matches: {<game's match id>: {ours: {attack, defense}, theirs: {attack,
 * defense}, map, mode, at}}}. The id is Siege's match id (game events' match_info/match_id), which
 * is also the saved match record's id (gepMatch.toRecord), so a match's bans join its record. They
 * hold for the whole match, across rounds and app restarts.
 */
import * as fs from "fs";
import * as path from "path";

export type Team = "ours" | "theirs";
export type Side = "attack" | "defense";
export interface Bans { ours: Record<Side, string | null>; theirs: Record<Side, string | null>; map?: string | null; mode?: string | null; at?: string }

const empty = (): Bans => ({ ours: { attack: null, defense: null }, theirs: { attack: null, defense: null } });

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
    return (id && this.read().matches[id]) || empty();
  }

  /** One ban (op null: clear it). Returns the match's bans. */
  set(id: string, team: Team, side: Side, op: string | null, meta: { map?: string | null; mode?: string | null } = {}): Bans {
    const d = this.read();
    const b = d.matches[id] || empty();
    b[team][side] = op || null;
    if (meta.map) b.map = meta.map;
    if (meta.mode) b.mode = meta.mode;
    b.at = new Date().toISOString();
    d.matches[id] = b;
    this.write(d);
    return b;
  }

  /** Every banned operator of a match (both teams': a ban holds for everyone). */
  banned(id: string | null): string[] {
    const b = this.get(id);
    return [b.ours.attack, b.ours.defense, b.theirs.attack, b.theirs.defense].filter((x): x is string => Boolean(x));
  }

  /** How often each operator was banned, by your team and by theirs, over every match: the ban
   * list's order, and the start of the ban history. */
  counts(): { ours: Record<string, number>; theirs: Record<string, number> } {
    const out = { ours: {} as Record<string, number>, theirs: {} as Record<string, number> };
    for (const b of Object.values(this.read().matches))
      for (const t of ["ours", "theirs"] as Team[])
        for (const s of ["attack", "defense"] as Side[]) {
          const op = b?.[t]?.[s];
          if (op) out[t][op] = (out[t][op] || 0) + 1;
        }
    return out;
  }
}
