/** The Strats and Bans tabs' data (core/sitestrats.ts, core/matchBans.ts): the library for the
 * map, one strat per site until a site is chosen, bans marking strats and swapping operators by role,
 * the team's operators on defense, and bans kept per match. */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { beforeAll, describe, expect, it } from "vitest";
import { setDataDir } from "../src/core/gameData";
import { MatchBans, firstSideFrom, likelyBans, sideFor } from "../src/core/matchBans";
import { library, mapEntry, stratsView, substitute, usesOf } from "../src/core/sitestrats";

beforeAll(() => setDataDir(path.resolve(__dirname, "../../r6playbook/data")));

describe("the site strats library", () => {
  it("covers every map of the ranked pool with its four sites", () => {
    const pool = JSON.parse(fs.readFileSync(path.resolve(__dirname, "../../r6playbook/data/maps.json"), "utf8")).ranked_pool.maps;
    for (const m of pool) {
      const e = mapEntry(m);
      expect(e, m).toBeTruthy();
      expect(e.sites.length, m).toBe(4);
    }
    expect(mapEntry("KAFE DOSTOYEVSKY")?.name).toBe("Kafe Dostoyevsky"); // Siege's map id
    expect(Object.keys(library().maps).length).toBe(15);
  });

  it("attack: one strat per site until a site is chosen, then that site's", () => {
    const all = stratsView("BANK", "attack", null);
    expect(all.sites.map((s: any) => s.n)).toEqual([1, 2, 3, 4]);
    expect(all.strats.map((e: any) => e.site)).toEqual([1, 2, 3, 4]);
    expect(all.team).toEqual([]);
    const one = stratsView("BANK", "attack", 4);
    expect(one.site).toBe(4);
    expect(one.strats.length).toBeGreaterThan(1);
    expect(new Set(one.strats.map((e: any) => e.site))).toEqual(new Set([4]));
  });

  it("bans: a strat that needs a banned operator is marked, with a swap of the same role", () => {
    const v = stratsView("BANK", "attack", 4, ["Thatcher"]);
    const hit = v.strats.find((e: any) => e.lineup.includes("Thatcher"));
    expect(hit.runs).toBe(false);
    expect(hit.blocked).toEqual(["Thatcher"]);
    expect(hit.subs.Thatcher).toBeTruthy();
    expect(hit.subs.Thatcher).not.toBe("Thatcher");
    expect(usesOf({ lineup: [], summary: "Tachanka in Lockers, Echo below." }, "defense").sort()).toEqual(["Echo", "Tachanka"]);
    expect(substitute("Mira", "defense", new Set(["mira"]), new Set())).not.toBe("Mira");
  });

  it("defense: the team's five operators for the chosen site, banned ones swapped", () => {
    const v = stratsView("BANK", "defense", 4, ["Kaid"]);
    expect(v.team.length).toBe(5);
    expect(v.team.map((t: any) => t.op)).not.toContain("Kaid");
    const swap = v.team.find((t: any) => t.was === "Kaid");
    expect(swap?.op).toBeTruthy();
    expect(stratsView("BANK", "defense", null).team).toEqual([]); // no site chosen: no team picks
    expect(stratsView("NOT A MAP", "attack", null).known).toBe(false);
  });
});

describe("the match's bans (each round, the user's rules of 2026-12-08)", () => {
  const tmp = () => path.join(fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-bans-")), "match_bans.json");
  it("sides: rounds 4-6 swap, round 7 keeps round 6's, then they swap every round", () => {
    expect([1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((n) => sideFor(n, "attack"))).toEqual(
      ["attack", "attack", "attack", "defense", "defense", "defense", "defense", "attack", "defense", "attack"]);
    for (const n of [1, 4, 7, 8]) expect(firstSideFrom(n, sideFor(n, "defense"))).toBe("defense");
  });
  it("add up through a half, clear at the swap, and only the enemy's stop your team", () => {
    const f = tmp(), b = new MatchBans(f);
    b.set("m1", 1, "attack", "theirs", "Thatcher", { map: "BANK", mode: "RANKED" });
    b.set("m1", 1, "attack", "ours", "Mira");
    b.set("m1", 2, "attack", "theirs", "Ace");
    b.set("m1", 2, "attack", "ours", "Kaid");
    expect(new MatchBans(f).inEffect("m1", 2, "attack")).toEqual({ against: ["Thatcher", "Ace"], ours: ["Mira", "Kaid"] }); // survives a restart
    expect(b.inEffect("m1", 1, "attack").against).toEqual(["Thatcher"]); // round 1 before round 2's
    b.set("m1", 4, "defense", "theirs", "Mira");
    expect(b.inEffect("m1", 4, "defense")).toEqual({ against: ["Mira"], ours: [] }); // the swap clears them
    expect(b.done("m1", 4)).toBe(true);
    expect(b.done("m1", 5)).toBe(false);
    expect(b.done("m1", 7)).toBe(true); // overtime has no ban phase
  });
  it("overtime: each round uses the bans of the half with the same sides", () => {
    const b = new MatchBans(tmp());
    for (const [n, side, theirs, ours] of [[1, "attack", "Ace", "Mira"], [2, "attack", "Thatcher", "Kaid"], [3, "attack", "Deimos", "Bandit"],
      [4, "defense", "Mira", "Ash"], [5, "defense", "Azami", "Sledge"], [6, "defense", "Echo", "Nomad"]] as const) {
      b.set("m1", n, side, "theirs", theirs);
      b.set("m1", n, side, "ours", ours);
    }
    expect(b.inEffect("m1", 7, "defense")).toEqual({ against: ["Mira", "Azami", "Echo"], ours: ["Ash", "Sledge", "Nomad"] });
    expect(b.inEffect("m1", 8, "attack")).toEqual({ against: ["Ace", "Thatcher", "Deimos"], ours: ["Mira", "Kaid", "Bandit"] });
  });
  it("still read a match saved with one ban each", () => {
    const f = tmp();
    fs.writeFileSync(f, JSON.stringify({ matches: { old: { ours: { attack: "Thatcher", defense: "Mira" }, theirs: { attack: "Ace", defense: "Kaid" }, map: "BANK" } } }));
    const b = new MatchBans(f);
    expect(b.inEffect("old", 3, "attack")).toEqual({ against: ["Ace"], ours: ["Mira"] });
    expect(b.history().filter((h) => h.team === "theirs").map((h) => h.op).sort()).toEqual(["Ace", "Kaid"]);
  });
  it("likeliest next: this map's history first, then the extra and common ones, never one already banned", () => {
    const hist = [
      { team: "theirs" as const, op: "Ace", side: "attack" as const, map: "CLUBHOUSE" },
      { team: "theirs" as const, op: "Ace", side: "attack" as const, map: "CLUBHOUSE" },
      { team: "theirs" as const, op: "Thatcher", side: "attack" as const, map: "BANK" },
      { team: "ours" as const, op: "Mira", side: "defense" as const, map: "BANK" },
    ];
    expect(likelyBans(hist, "theirs", "attack", "BANK", [], ["Thermite"]).slice(0, 3)).toEqual(["Thatcher", "Ace", "Thermite"]);
    expect(likelyBans(hist, "theirs", "attack", "BANK", ["Thatcher"], ["Thermite"])).toEqual(["Ace", "Thermite"]);
    expect(likelyBans(hist, "ours", "defense", "BANK", [], ["Kaid"], ["Azami"])).toEqual(["Mira", "Azami", "Kaid"]);
  });
});
