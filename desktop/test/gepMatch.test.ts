/** A port of tests/test_gep_match.py: the same synthetic log, the same expectations. */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { beforeAll, describe, expect, it } from "vitest";
import { setDataDir } from "../src/core/gameData";
import { importLogs, mapName, matches, operatorName, recordingsOf, toRecord } from "../src/core/gepMatch";

const T0 = Date.UTC(2026, 11, 4, 0, 0, 0) / 1000;
const at = (s: number) => new Date((T0 + s) * 1000).toISOString();
const ros = (name: string, team: string, op: string, o: any = {}) => JSON.stringify({ player: name, is_anonymous: false, suffix: "", player_id: o.pid || `id-${name}`,
  is_local: Boolean(o.local), team, role: o.role || "attacker", operator: op, kills: o.kills || 0, deaths: o.deaths || 0, score: 0, assists: 0, ping: 0, health: "100" });
const info = (s: number, feature: string, key: string, value: any) => ({ t: at(s), type: "info", feature, category: feature, key, value });
const event = (s: number, feature: string, key: string, value: any = null) => ({ t: at(s), type: "event", feature, key, value });
const feed = (s: number, a: string, v: string, hs = false) => event(s, "match_info", "kill_feed", { attacker: a, victim: v, weapon_type: "smg", headshot: hs });

function logLines(rec?: { base: string; start: number }) {
  const lines: any[] = [
    info(0, "game_info", "phase", "lobby"), info(0, "match", "score", { blue: "3", orange: "5" }), info(0, "match_info", "map_id", "OUTBACK"),
    info(0, "match_info", "game_mode", { playlist: "RANKED_SOLO_DUO", game_type: "ESSENTIALS", mode_name: "BOMB" }),
    info(100, "game_info", "phase", "loading"), info(100, "match", "score", { blue: "0", orange: "0" }),
    info(110, "match_info", "game_mode", { playlist: "QUICK MATCH", game_type: "ESSENTIALS", mode_name: "HOSTAGE" }),
    info(110, "match_info", "map_id", "NIGHTHAVEN_LABS"), info(110, "match_info", "match_id", "m-1"), event(110, "match_info", "match_start"),
    event(120, "match", "roundStart"),
    info(121, "roster", "roster_0", ros("me", "Blue", "NONE", { local: true, role: "defender" })),
    info(130, "roster", "roster_0", ros("me", "Blue", "JAGER", { local: true, role: "defender" })),
    info(130, "roster", "roster_1", ros("mate", "Blue", "SMOKE", { role: "defender" })),
    info(130, "roster", "roster_5", ros("foe1", "Orange", "NONE")), info(130, "roster", "roster_6", ros("foe2", "Orange", "NONE")),
    feed(200, "mate", "foe1", true), event(200.4, "kill", "kill"), feed(230, "me", "foe2"), event(230.2, "kill", "kill"),
    event(260, "match", "roundOutcome", "victory"), event(260, "match", "roundEnd"), info(261, "match", "score", { blue: "1", orange: "0" }),
    event(300, "match", "roundStart"),
    info(305, "roster", "roster_0", ros("me", "Blue", "ASH", { local: true, kills: 2, deaths: 1 })),
    info(305, "roster", "roster_1", ros("mate", "Blue", "THERMITE")),
    event(350, "death", "death"), info(380, "match", "score", { blue: "1", orange: "1" }),
    event(380, "match", "roundOutcome", "defeat"), event(380, "match", "roundEnd"), event(390, "match", "matchOutcome", "defeat"),
    event(395, "match_info", "match_end"), info(395, "game_info", "phase", "loading"),
  ];
  if (rec) lines.splice(5, 0, { t: at(rec.start), type: "note", key: "recording-start", value: { file: rec.base, why: "loading", epoch: (T0 + rec.start) * 1000 } });
  return lines;
}

beforeAll(() => setDataDir(path.resolve(__dirname, "../../r6playbook/data")));

describe("matches from game events", () => {
  it("a match becomes a replay-shaped record", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-gep-"));
    const base = path.join(dir, "R6Playbook_12-03-2026_19-01-40");
    fs.writeFileSync(base + ".json", JSON.stringify({ start_epoch: (T0 + 101) * 1000 }));      // the recorder's own start
    const recs = logLines({ base, start: 100 });
    const [m] = matches(recs);
    const r = toRecord(m, "log.jsonl", recordingsOf(recs, dir), "Y11S4");
    expect([r.source, r.key.endsWith("-gep"), r.id]).toEqual(["gep", true, "m-1"]);
    expect([r.map, r.match_type, r.queue_known, r.mode, r.final, r.won]).toEqual(["Nighthaven Labs", "Quick Match", true, "Hostage", [1, 1], false]);
    expect(r.rounds.map((x: any) => x.side)).toEqual(["defense", "attack"]);
    expect(r.rounds.map((x: any) => x.won)).toEqual([true, false]);
    expect(r.rounds[0].score_after).toEqual([1, 0]);
    expect(r.rounds.map((x: any) => x.my_operator)).toEqual(["Jäger", "Ash"]);
    expect(r.rounds[0].enemy_operators).toEqual([]);
    const [i1, i2] = r.intel.rounds;
    expect(i1.me).toEqual({ kills: 2, died: false, headshots: 1, score: null, assists: null });
    const mine = i1.events.filter((e: any) => e.by_me);
    expect(mine.map((e: any) => e.target)).toEqual(["Enemy", "Enemy"]);
    expect(i1.events.some((e: any) => e.by === "mate")).toBe(false);
    expect(mine[0].video_s).toBeCloseTo(99.4, 2);
    expect(i2.me.died).toBe(true);
    expect(i2.events[0].type).toBe("death");
    expect(r.video.endsWith(".mp4")).toBe(true);
    expect(r.team.map((p: any) => p.name)).toEqual(["me", "mate"]);
    expect(r.team[0].operators).toEqual({ 1: "Jäger", 2: "Ash" });
    expect(new Set(r.intel.team_stats.map((s: any) => s.name))).toEqual(new Set(["You", "mate"]));
    expect(JSON.stringify(r)).not.toMatch(/foe1|foe2/);
  });

  it("a lobby or an unfinished match gives nothing", () => {
    const lines = logLines();
    expect(matches(lines.slice(0, 4))).toEqual([]);
    expect(matches(lines.filter((x) => x.key !== "match_end"))).toEqual([]);
  });

  it("rounds are numbered by Siege even when the log starts late", () => {
    let lines = logLines();
    const i = lines.findIndex((x) => x.key === "match_start");
    lines.splice(i, 0, info(109.99, "match", "number", 1), event(109.995, "match", "roundStart"));
    lines = lines.filter((x) => !(x.key === "roundStart" && x.t === at(120)));
    expect(matches(lines)[0].rounds.map((r) => r.n)).toEqual([1, 2]);
    const l2 = logLines();
    const j = l2.findIndex((x) => x.key === "roundStart" && x.t === at(300));
    l2.splice(j, 0, info(299, "match", "number", 3));
    const r = toRecord(matches(l2)[0]);
    expect(r.rounds.map((x: any) => x.round)).toEqual([1, 3]);
    expect(r.intel.rounds.map((x: any) => x.round)).toEqual([1, 3]);
  });

  it("imports once, and again only when the record changes", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-gep-"));
    fs.mkdirSync(path.join(dir, "gep"));
    fs.writeFileSync(path.join(dir, "gep", "a.jsonl"), logLines().map((x) => JSON.stringify(x)).join("\n") + "\nnot json\n");
    const store = path.join(dir, "replays");
    expect(importLogs(path.join(dir, "gep"), store, dir, null)).toHaveLength(1);
    expect(importLogs(path.join(dir, "gep"), store, dir, null)).toHaveLength(0);
    expect(fs.readdirSync(store)[0]).toMatch(/^Match-.*-gep\.json$/);
  });

  it("names", () => {
    expect(operatorName("JAGER")).toBe("Jäger");
    expect(operatorName("NONE")).toBeNull();
    expect(mapName("KAFE")).toBe("Kafe Dostoyevsky");
    expect(mapName("OUTBACK")).toBe("Outback");
  });
});
