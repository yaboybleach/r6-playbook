/** The in-game Pick / Ban panel (core/pickban.ts): best maps by match win %, bans by loss % against
 * an enemy operator, picks by your round win % with an operator. */
import { describe, expect, it } from "vitest";
import { distinct, pickBan, topMaps } from "../src/core/pickban";

let day = 0;
/** A match: rounds as [side, won, my operator, enemy operators]. */
function match(map: string, won: boolean | null, rounds: [string, boolean, string, string[]][] = [], source?: string): any {
  day += 1;
  return {
    map, won, source, started: new Date(Date.UTC(2026, 10, 1) + day * 86_400_000).toISOString().slice(0, 19),
    rounds: rounds.map(([side, w, mine, enemy], i) => ({ round: i + 1, side, won: w, my_operator: mine, enemy_operators: enemy })),
  };
}
const times = <T>(n: number, f: (i: number) => T): T[] => Array.from({ length: n }, (_, i) => f(i));

describe("the Pick / Ban panel", () => {
  it("maps: the 5 best by match win %, with enough matches", () => {
    const reps = [
      ...times(4, (i) => match("Bank", i < 3)), // 75 %
      ...times(3, () => match("Lair", true)), // 100 %
      ...times(2, () => match("Villa", true)), // too few
      ...times(5, (i) => match("Oregon", i < 1)), // 20 %
      ...times(3, (i) => match("Kanal", i < 2)), ...times(3, (i) => match("Chalet", i < 1)), ...times(3, () => match("Border", false)),
      match("Bank", null), // unfinished: not counted
    ];
    const maps = topMaps(reps);
    expect(maps.map((m) => m.name)).toEqual(["Lair", "Bank", "Kanal", "Chalet", "Oregon"]);
    expect(maps[1]).toEqual({ name: "Bank", n: 4, pct: 75 });
    // only maps in the ranked pool
    expect(topMaps([...reps, ...times(3, () => match("House", true))], ["Bank", "Oregon"]).map((m) => m.name)).toEqual(["Bank", "Oregon"]);
  });

  it("bans: the enemy operators you lose most rounds against; picks: your round win % with an operator", () => {
    const reps = times(6, (i) => match("Bank", true, [
      ["attack", i < 1, "Ash", ["Jager", "Mute"]], // Jager on defence: you lost 5 of 6
      ["attack", true, "Zofia", ["Mute"]],
      ["defense", i < 3, "Smoke", ["Ash", "Thermite", "thermite"]], // (one operator counts once a round)
    ]));
    const v = pickBan(reps, "Bank", "attack", null);
    expect(v.ban_defense.rows[0]).toEqual({ name: "Jager", n: 6, pct: 83 });
    expect(v.ban_defense.rows[1]).toMatchObject({ name: "Mute", n: 12, pct: 42 });
    expect(v.ban_attack.rows.map((r: any) => [r.name, r.pct])).toEqual([["Ash", 50], ["Thermite", 50]]);
    expect(v.pick.rows.map((r: any) => [r.name, r.pct])).toEqual([["Zofia", 100], ["Ash", 17]]);
    expect(v.pick.here).toBe(false); // fewer than 3 operators on Bank's own list: every map's
    expect(pickBan(reps, "Bank", "defense", null).pick.rows).toEqual([{ name: "Smoke", n: 6, pct: 50 }]);
  });

  it("an operator needs 5 rounds; a match stored twice counts once", () => {
    const a = match("Kanal", true, times(4, () => ["attack", true, "Ash", []] as any));
    const b = { ...a, source: "gep", started: a.started.slice(0, 17) + "59" };
    expect(distinct([a, b])).toHaveLength(1);
    expect(pickBan([a, b], null, "attack", null).pick.rows).toEqual([]);
  });
});
