/** The live tips window's data (core/liveStage.ts) from a made-up game-event log. */
import { describe, expect, it } from "vitest";
import { liveStage } from "../src/core/liveStage";

const T0 = Date.parse("2026-12-07T20:00:00Z") / 1000;
const at = (s: number) => new Date((T0 + s) * 1000).toISOString();
const player = (i: number, team: string, role: string, deaths = 0, local = false) => ({
  t: 0, type: "info", feature: "roster", key: `roster_${i}`,
  value: JSON.stringify({ player: `${team}${i}`, team, role, deaths, is_local: local, operator: "NONE" }),
});
const roster = (s: number, deaths: Record<number, number> = {}) =>
  [0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => ({ ...player(i, i < 5 ? "Blue" : "Orange", i < 5 ? "defender" : "attacker", deaths[i] || 0, i === 0), t: at(s) }));
const ev = (s: number, key: string, value: any = null, feature = "match") => ({ t: at(s), type: "event", feature, key, value });
const info = (s: number, key: string, value: any) => ({ t: at(s), type: "info", feature: "game_info", key, value });

const base = [ev(0, "match_start", null, "match_info"), ...roster(1), info(5, "phase", "preparation"), ev(5, "roundStart")];

describe("live stage", () => {
  it("is idle with no match", () => {
    expect(liveStage([], T0).active).toBe(false);
  });
  it("prep: the Opening is next", () => {
    const v = liveStage(base, T0 + 20);
    expect(v).toMatchObject({ state: "round", stage: "prep", side: "defense", numbers: "5v5", clock: null });
    expect(v.reminders[0].text).toMatch(/Coming up, the Opening/);
  });
  it("the clock runs from the action phase; deaths count from the round's start", () => {
    const recs = [...base, info(50, "phase", "action"), ...roster(70, { 6: 1 })];
    const v = liveStage(recs, T0 + 50 + 20); // 2:40
    expect(v).toMatchObject({ stage: "opening", clock: 160, numbers: "5v4" });
  });
  it("up two on defense in Mid, with the player's own tip", () => {
    const recs = [...base, info(50, "phase", "action"), ...roster(90, { 6: 1, 7: 1 }),
      ev(95, "kill_feed", { attacker: "Blue1", victim: "Orange8" }, "match_info")];
    const personal = new Map([["defense_up_two", { status: "watching", title: "Starting fights when up two on defense", evidence: "3 of 33" }]]);
    const v = liveStage(recs, T0 + 50 + 100, personal); // 1:20
    expect(v).toMatchObject({ stage: "mid", numbers: "5v2" });
    expect(v.reminders.map((r: any) => r.kind)).toEqual(["numbers", "stage", "watching"]);
    expect(v.reminders[0].text).toMatch(/^Up 3: Play safer/);
  });
  it("a plant switches to Plant and counts the defuser down", () => {
    const recs = [...base, info(50, "phase", "action"), ev(120, "defuser_planted", null, "defuser")];
    const v = liveStage(recs, T0 + 130);
    expect(v).toMatchObject({ stage: "plant", defuser: { planted: true, left: 35 } });
    expect(v.reminders[0].text).toMatch(/Defuser down/);
  });
  it("after the plant, down two has no rule: only the Planted reminder", () => {
    const recs = [...base, info(50, "phase", "action"), ...roster(90, { 0: 1, 1: 1 }), ev(120, "defuser_planted", null, "defuser")];
    const v = liveStage(recs, T0 + 130);
    expect(v).toMatchObject({ numbers: "3v5", defuser: { planted: true } });
    expect(v.reminders.map((r: any) => r.kind)).toEqual(["stage"]);
    expect(v.reminders[0].text).toMatch(/Defuser down/);
  });
  it("after the plant, up two on defense: the retake rule, not the pre-plant one", () => {
    const recs = [...base, info(50, "phase", "action"), ...roster(90, { 5: 1, 6: 1 }), ev(120, "defuser_planted", null, "defuser")];
    const personal = new Map([["defense_up_two", { status: "tip", title: "x", evidence: "y" }]]);
    const v = liveStage(recs, T0 + 130, personal);
    expect(v.reminders.map((r: any) => r.kind)).toEqual(["numbers", "stage"]);
    expect(v.reminders[0].text).toMatch(/^Up 2: Retake fast with utility: one player disables the defuser/);
  });
  it("after the plant, up two on attack: watch the defuser and the flanks", () => {
    const att = (s: number, deaths: Record<number, number> = {}) =>
      [0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => ({ ...player(i, i < 5 ? "Blue" : "Orange", i < 5 ? "attacker" : "defender", deaths[i] || 0, i === 0), t: at(s) }));
    const recs = [ev(0, "match_start", null, "match_info"), ...att(1), info(5, "phase", "preparation"), ev(5, "roundStart"),
      info(50, "phase", "action"), ...att(90, { 7: 1, 8: 1 }), ev(120, "defuser_planted", null, "defuser")];
    const v = liveStage(recs, T0 + 130);
    expect(v).toMatchObject({ side: "attack", numbers: "5v3" });
    expect(v.reminders[0].text).toMatch(/^Up 2: One player watches the defuser; the rest watch the flanks/);
    expect(v.reminders[1].text).toMatch(/Defuser down: protect it/);
  });
  it("between rounds", () => {
    expect(liveStage([...base, info(50, "phase", "action"), ev(150, "roundEnd")], T0 + 155).state).toBe("between");
  });
  it("deaths from earlier rounds don't count", () => {
    const recs = [...base, info(50, "phase", "action"), ...roster(90, { 1: 1 }), ev(150, "roundEnd"),
      info(170, "phase", "preparation"), ev(170, "roundStart"), info(215, "phase", "action")];
    expect(liveStage(recs, T0 + 220).numbers).toBe("5v5");
  });
});
