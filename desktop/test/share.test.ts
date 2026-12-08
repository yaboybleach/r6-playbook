/** Share (core/share.ts): the report of picked rounds and plays, from a made-up match. */
import { describe, expect, it } from "vitest";
import { enemyOps, parseSel, partCount, reasons, shareData, shareHtml, timeline, unmangle } from "../src/core/share";

const ev = (round: string, clock: string, event: string, detail = "", phase = "action") => ({ round, clock_s: clock, phase, event, detail, video_s: "0" });
const events = [
  ev("1", "136", "enemy_down", "slot 2, 4 alive"),
  ev("1", "136", "popup", "Kill"),
  ev("1", "108", "death", "killed by SomeEnemy"),
  ev("1", "108", "killer", "vigil"),
  ev("1", "106", "ally_down", "slot 5, 4 alive"),
  ev("1", "60", "plant"),
  ev("1", "", "ally_down", "slot 1, 3 alive"),
  ev("2", "150", "enemy_down", "slot 1, 4 alive"),
];
const frames = [...Array(12)].map(() => ({ round: "1", enemy_ops: ",smoke,aruni,,bandit" }));
const plays = [
  { round: "1", play: "1", clock: "149", room: "EXT DJ Booth", outcome: "no contact", kills: "0", score: "", fight_start_s: "" },
  { round: "1", play: "2", clock: "138", room: "EXT PS Booth", outcome: "won", kills: "1", score: "-7", fight_start_s: "221.75", reasons: "info -3: entered with no info; utility -2: Frag Grenade available, not used" },
  { round: "2", play: "1", clock: "111", room: "1F Lobby", outcome: "won", kills: "1", score: "5", fight_start_s: "500" },
];
const detail = {
  id: 7, map: "Calypso Casino", played: "2026-12-06 22:07", video: true, result: { won: true, final: [5, 4], match_type: "Unranked" },
  replay: [
    { round: 1, won: true, side: "attack", my_operator: "Solid Snake", score_after: [1, 0], team_operators: ["CapitÃ£o", "Glaz", "Finka", "Amaru", "Solid Snake"], enemy_operators: [] },
    { round: 2, won: false, side: "attack", my_operator: "Deimos", score_after: [1, 1], team_operators: [], enemy_operators: ["Warden"] },
  ],
  playlist: [{ round: "1", me: { kills: 1, died: true } }, { round: "2", me: { kills: 1, died: true } }],
  rounds: [{ round: "1", side: "attack", total: -14 }, { round: "2", side: "attack", total: -4 }],
};
const data = shareData(detail, events, frames, plays);
const sel = (q: string) => parseSel(new URLSearchParams(q));

describe("share", () => {
  it("fixes names saved in the wrong encoding", () => {
    expect(unmangle("CapitÃ£o")).toBe("Capitão");
    expect(unmangle("Tubarão")).toBe("Tubarão");
    expect(data.rounds[0].team[0]).toBe("Capitão");
  });
  it("splits a play's reasons into their parts", () => {
    expect(reasons("info -3: entered with no info; outcome +0: won")).toEqual([
      { label: "info", pts: -3, text: "entered with no info" },
      { label: "outcome", pts: 0, text: "won" },
    ]);
  });
  it("reads the round from the scan: kills, deaths, players alive at the plant", () => {
    const t = timeline(events, "1");
    expect(t.plant).toBe("1:00");
    expect(t.plantNumbers).toBe("4v4");
    expect(t.rows.map((r) => r.text)).toEqual(["Enemy down: your kill", "You died", "Teammate down", "Defuser planted", "Teammate down"]);
    expect(t.rows[1].note).toBe("to Vigil");
    expect(t.rows[4].clock).toBe("after plant");
  });
  it("enemy operators: the HUD's when the match report has none", () => {
    expect(enemyOps(frames).get("1")).toEqual(["Smoke", "Aruni", "Bandit"]);
    expect(data.rounds[1].enemies).toEqual(["Warden"]);
  });
  it("only scored plays can be picked", () => {
    expect(data.rounds[0].plays.map((p) => p.id)).toEqual(["1:2"]);
    expect(data.rounds[0].plays[0].t).toBe(221.75);
  });
  it("one picture per round, and a summary when there's more than one", () => {
    expect(partCount(data, sel("r=1"))).toBe(1);
    expect(partCount(data, sel("r=1&p=2:1"))).toBe(3);
    expect(partCount(data, sel(""))).toBe(0);
  });
  it("a play on its own: just the play, no round timeline", () => {
    const h = shareHtml(data, sel("p=1:2"));
    expect(h).toContain("Frag Grenade available");
    expect(h).not.toContain("What happened");
    const whole = shareHtml(data, sel("r=1"));
    expect(whole).toContain("What happened");
    expect(whole).toContain("Your plays");
  });
  it("no one else's name, and stills only when asked for", () => {
    const h = shareHtml(data, sel("r=1,2&pics=1"));
    expect(h).not.toContain("SomeEnemy");
    expect(h).toContain("/thumb/7/221.8");
    expect(shareHtml(data, sel("r=1"))).not.toContain("/thumb/");
  });
  it("ignores selections that aren't round or play ids", () => {
    expect(sel("r=1,<script>&p=1:2,../x").rounds).toEqual(["1"]);
    expect(sel("r=1,<script>&p=1:2,../x").plays).toEqual(["1:2"]);
  });
});

describe("share: the match line", () => {
  it("shows the day it was played, without a time zone shift", () => {
    expect(shareHtml(data, sel("r=1"))).toContain("Calypso Casino · 6 Dec 2026 · Unranked · won 5–4");
  });
});

describe("share: GIFs", () => {
  it("are on unless turned off", () => {
    expect(sel("r=1").gifs).toBe(true);
    expect(sel("r=1&gifs=0").gifs).toBe(false);
  });
  it("cover the fight, at most 15 s, keeping its end", async () => {
    const { clipSpan } = await import("../src/scan/gif");
    expect(clipSpan(100, 104)).toEqual([94, 107]);
    expect(clipSpan(100, 130)).toEqual([118, 133]);
    expect(clipSpan(1, null)).toEqual([0, 4]);
  });
  it("a play keeps its fight's end", () => {
    expect(data.rounds[0].plays[0].end).toBe(null);
  });
});

describe("share: joining GIF frames", () => {
  it("makes one looping animation sharp can read back", async () => {
    const sharp = require("sharp");
    const { gifFrame, joinGif } = await import("../src/scan/gif");
    const one = (r: number) => sharp({ create: { width: 48, height: 27, channels: 3, background: { r, g: 40, b: 90 } } }).gif({ colours: 128 }).toBuffer();
    const frames = await Promise.all([10, 120, 240].map(async (r) => gifFrame(await one(r))));
    const g = joinGif(frames, 10);
    const meta = await sharp(g, { animated: true }).metadata();
    expect(meta).toMatchObject({ format: "gif", width: 48, pages: 3, pageHeight: 27, loop: 0 });
    expect(meta.delay).toEqual([100, 100, 100]);
  });
});
