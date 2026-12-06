/** The in-game scoreboard's data (api/scoreboard.ts), from a synthetic game-event log of a match
 * still being played, and Overwolf's Siege rules: names as the game shows them, nothing beyond the
 * game's own numbers for enemies, nothing for a player in private mode. */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { beforeAll, describe, expect, it } from "vitest";
import { scoreboardView, seasonFilter, seasonLine } from "../src/api/scoreboard";
import { setDataDir } from "../src/core/gameData";

const at = (t0: number, s: number) => new Date((t0 + s) * 1000).toISOString();
const ros = (name: string, team: string, op: string, o: any = {}) => JSON.stringify({
  player: name, is_anonymous: Boolean(o.anon), suffix: o.suffix || "", player_id: o.pid || `id-${name}`, is_local: Boolean(o.local), team,
  role: o.role || "defender", operator: op, kills: o.kills || 0, deaths: o.deaths || 0, score: o.score || 0, assists: o.assists || 0, ping: 0, health: "100",
});

/** A match in progress: round 1 won, round 2 under way. t0: seconds since 1970 of its start. */
function liveLog(t0: number, ended = false): string {
  const info = (s: number, feature: string, key: string, value: any) => ({ t: at(t0, s), type: "info", feature, category: feature, key, value });
  const event = (s: number, feature: string, key: string, value: any = null) => ({ t: at(t0, s), type: "event", feature, key, value });
  const lines: any[] = [
    info(0, "game_info", "phase", "loading"),
    info(1, "match_info", "game_mode", { playlist: "RANKED", game_type: "ESSENTIALS", mode_name: "BOMB" }), info(1, "match_info", "map_id", "OUTBACK"),
    event(2, "match_info", "match_start"), event(10, "match", "roundStart"),
    info(11, "roster", "roster_0", ros("me", "Blue", "JAGER", { local: true })),
    info(11, "roster", "roster_1", ros("mate", "Blue", "SMOKE", { suffix: "#42", kills: 1 })),
    info(11, "roster", "roster_2", ros("ghost", "Blue", "MUTE", { anon: true, pid: "id-hidden" })),
    info(11, "roster", "roster_5", ros("foe1", "Orange", "NONE", { kills: 2, score: 900 })),
    info(11, "roster", "roster_6", ros("foe2", "Orange", "NONE")),
    event(40, "match_info", "kill_feed", { attacker: "mate", victim: "foe2", weapon_type: "smg", headshot: true }),
    event(60, "match", "roundOutcome", "victory"), event(60, "match", "roundEnd"), info(61, "match", "score", { blue: "1", orange: "0" }),
    event(70, "match", "roundStart"), info(71, "match", "round", 2),
    info(72, "roster", "roster_6", null), // foe2 left
  ];
  if (ended) lines.push(event(90, "match", "matchOutcome", "victory"), event(91, "match_info", "match_end"));
  return lines.map((x) => JSON.stringify(x)).join("\n") + "\n";
}

let dir = "";
const ctx = () => ({
  db: path.join(dir, "history.db"), replayStore: path.join(dir, "replays"), scrimStore: path.join(dir, "scrims.json"), settings: path.join(dir, "app_settings.json"),
  profile: path.join(dir, "profile.json"), playbookDir: dir,
});

beforeAll(() => {
  setDataDir(path.resolve(__dirname, "../../r6playbook/data"));
  dir = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-sb-"));
  // a team folder where the private-mode teammate shares their stats: still nothing for them in game
  const tf = path.join(dir, "team"), ghost = path.join(tf, "ghost");
  fs.mkdirSync(ghost, { recursive: true });
  const rep = { key: "Match-g", started: new Date().toISOString().slice(0, 19), won: true, team: [{ name: "ghost", profile_id: "id-hidden", me: true }], rounds: [] };
  fs.writeFileSync(path.join(ghost, "snapshot.json"), JSON.stringify({ app: "r6playbook", replays: [rep] }));
  fs.writeFileSync(path.join(dir, "app_settings.json"), JSON.stringify({ snapshot_folder: tf }));
});

describe("the in-game scoreboard", () => {
  it("shows the match being played: score, rounds, every player", () => {
    const f = path.join(dir, "live.jsonl");
    fs.writeFileSync(f, liveLog(Date.now() / 1000 - 100));
    const v = scoreboardView(ctx(), f);
    expect(v.active && v.live).toBe(true);
    expect(v.map).toBe("Outback");
    expect(v.round).toBe(2);
    expect(v.score).toEqual({ us: 1, them: 0 });
    expect(v.rounds[0]).toMatchObject({ round: 1, won: true });
    expect(v.us.map((p: any) => p.name)).toEqual(["me", "mate#42", "ghost"]); // you first; the name as the game shows it, suffix and all
    expect(v.them.map((p: any) => p.name)).toEqual(["foe1"]); // a player who left isn't listed
    expect(v.them[0]).toMatchObject({ kills: 2, score: 900, operator: null, season: null, ok: 0, od: 0, srv_pct: 100 }); // enemies: no operator or season; this match's numbers from the kill feed
    expect(v.us.find((p: any) => p.name === "mate#42")).toMatchObject({ ok: 1, od: 0 }); // the round's first kill
    expect(v.us.find((p: any) => p.name === "ghost").season).toBeNull(); // private mode: nothing looked up by their account
    expect(typeof v.us.find((p: any) => p.me).impact).toBe("number");
  });

  it("is empty with no match, and a while after one ends", () => {
    expect(scoreboardView(ctx(), null).active).toBe(false);
    const f = path.join(dir, "ended.jsonl");
    fs.writeFileSync(f, liveLog(Date.now() / 1000 - 600, true));
    expect(scoreboardView(ctx(), f).active).toBe(false);
  });

  it("season numbers: the season when known, else the last 90 days", () => {
    const reps = [
      { season: "Y11S4", started: "2026-12-01T20:00:00", won: true, rounds: [] },
      { season: "Y11S4", started: "2026-12-02T20:00:00", won: false, rounds: [] },
      { season: "Y11S3", started: "2026-09-01T20:00:00", won: true, rounds: [] },
      { season: "Y11S4", started: "2026-12-03T20:00:00", won: null, rounds: [] }, // unfinished: not counted
    ];
    expect(seasonLine(reps, seasonFilter("Y11S4").keep)).toMatchObject({ matches: 2, win_pct: 50 });
    const recent = seasonFilter(null, Date.parse("2026-12-05T00:00:00"));
    expect(recent.label).toBe("last 90 days");
    expect(seasonLine(reps, recent.keep)?.matches).toBe(2);
    expect(seasonLine([], seasonFilter("Y11S4").keep)).toBeNull();
  });
});

describe("the other team's numbers", () => {
  it("come from the kill feed: opening kills and deaths, survival, KOST, clutches", async () => {
    const { sideLines } = await import("../src/api/scoreboard");
    const p = (player: string, team: string) => ({ player, team });
    const roster = { a: p("me", "Blue"), b: p("mate", "Blue"), c: p("x", "Orange"), d: p("y", "Orange") };
    const m = {
      roster, end: null,
      rounds: [{ n: 1, start: 0, end: 60, snap: roster }, { n: 2, start: 70, end: 130, snap: roster }],
      feed: [
        { epoch: 10, attacker: "x", victim: "mate" }, // round 1: x opens; y dies; x wins it alone
        { epoch: 20, attacker: "me", victim: "y" },
        { epoch: 30, attacker: "x", victim: "me" },
        { epoch: 80, attacker: "me", victim: "x" }, // round 2: x is the opening death
        { epoch: 81, attacker: "me", victim: "x" }, // (shown twice: counted once)
      ],
    };
    const lines = sideLines(m, "Orange", (n) => n === 1);
    expect(lines.get("x")).toMatchObject({ rounds: 2, kills: 2, deaths: 1, survived: 1, opening_kills: 1, opening_deaths: 1, clutches: 1, kost: 1, multi: 2 });
    expect(lines.get("y")).toMatchObject({ rounds: 2, kills: 0, deaths: 1, survived: 1, opening_kills: 0, clutches: 0 });
  });
});

describe("the damage report", () => {
  it("groups hits by head, body and limbs, and marks who got the kill", async () => {
    const { damageReports, partGroup } = await import("../src/api/scoreboard");
    expect(["head", "neck", "body", "left_forearm", "right_hand", "left_upper_leg", "foot"].map(partGroup)).toEqual(["head", "head", "body", "limbs", "limbs", "limbs", "limbs"]);
    const t = (s: number) => new Date((1000 + s) * 1000).toISOString();
    const report = { round_number: 1, opponents: [
      { player_name: "foe1", operator: "MUTE", outgoing: { total_damage: 120, hit_locations: { head: { hits: 1, damage: 100 }, body: { hits: 1, damage: 20 } } }, incoming: { total_damage: 0, hit_locations: {} } },
      { player_name: "foe2", operator: "NONE", outgoing: { total_damage: 0, hit_locations: {} }, incoming: { total_damage: 130, hit_locations: { left_forearm: { hits: 2, damage: 52 } } } },
    ] };
    const recs = [{ t: t(50), type: "info", feature: "damage", key: "round_damage_report", value: JSON.stringify(report) }];
    const feed = [{ epoch: 1020, attacker: "me", victim: "foe1" }, { epoch: 1040, attacker: "foe2", victim: "me" }];
    const got = damageReports(recs, 1000, feed, [{ n: 1, start: 1000, end: 1045 }], "me")[1];
    expect(got[0]).toMatchObject({ name: "foe1", operator: "MUTE", killed: true, killed_me: false });
    expect(got[0].dealt).toMatchObject({ total: 120, head: { hits: 1, damage: 100 }, body: { hits: 1, damage: 20 }, limbs: { hits: 0, damage: 0 } });
    expect(got[1]).toMatchObject({ operator: null, killed: false, killed_me: true });
    expect(got[1].taken.limbs).toEqual({ hits: 2, damage: 52 });
  });
});
