/** The Strats and Bans tabs' data (core/sitestrats.ts, core/matchBans.ts): the library for the
 * map, one strat per site until a site is chosen, bans marking strats and swapping operators by role,
 * the team's operators on defense, and bans kept per match. */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { beforeAll, describe, expect, it } from "vitest";
import { setDataDir } from "../src/core/gameData";
import { MatchBans } from "../src/core/matchBans";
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

describe("the match's bans", () => {
  it("are kept per match, for both teams, and counted over matches", () => {
    const f = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-bans-")), "match_bans.json");
    const b = new MatchBans(f);
    b.set("m1", "ours", "attack", "Thatcher", { map: "BANK", mode: "RANKED" });
    b.set("m1", "theirs", "defense", "Mira");
    b.set("m2", "theirs", "defense", "Mira");
    expect(new MatchBans(f).banned("m1").sort()).toEqual(["Mira", "Thatcher"]); // survives a restart
    expect(b.get("m1")).toMatchObject({ ours: { attack: "Thatcher", defense: null }, theirs: { defense: "Mira" }, map: "BANK" });
    b.set("m1", "ours", "attack", null);
    expect(b.banned("m1")).toEqual(["Mira"]);
    expect(b.counts().theirs.Mira).toBe(2);
    expect(b.banned(null)).toEqual([]);
  });
});
