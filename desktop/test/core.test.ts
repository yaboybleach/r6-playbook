import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { say } from "../src/api/routes/matches";
import { parseCsv } from "../src/core/csv";
import { matchLine } from "../src/core/matchStats";
import { mp4Duration } from "../src/core/mp4";
import { mostCommon, pyRound, pySum, pyTitle } from "../src/core/py";
import { queueOf } from "../src/core/replays";
import * as scrims from "../src/core/scrims";

describe("Python-compatible helpers", () => {
  it("rounds exact halves to the even digit, like Python", () => {
    expect(pyRound(1.125, 2)).toBe(1.12);
    expect(pyRound(1.375, 2)).toBe(1.38);
    expect(pyRound(7 / 6, 2)).toBe(1.17);
    expect(pyRound(0.5)).toBe(0);
    expect(pyRound(1.5)).toBe(2);
    expect(pyRound(2 / 3, 3)).toBe(0.667);
  });
  it("title case and most_common", () => {
    expect(pyTitle("QUICK MATCH")).toBe("Quick Match");
    expect(pyTitle("kafe_dostoyevsky".replace(/_/g, " "))).toBe("Kafe Dostoyevsky");
    expect(mostCommon(["b", "a", "b", "a", "c"])).toEqual([["b", 2], ["a", 2], ["c", 1]]);
  });
  it("reads CSV like DictReader, quotes and all", () => {
    expect(parseCsv('a,b\n1,"x, ""y"""\r\n2,\n')).toEqual([["a", "b"], ["1", 'x, "y"'], ["2", ""]]);
  });
});

describe("an MP4's length from its header", () => {
  it("reads mvhd, with the moov after a big mdat", () => {
    const box = (type: string, body: Buffer) => Buffer.concat([Buffer.from([0, 0, 0, 0]), Buffer.from(type, "latin1"), body]).fill(0, 0, 0);
    const sized = (type: string, body: Buffer) => { const b = box(type, body); b.writeUInt32BE(b.length, 0); return b; };
    const mvhd = Buffer.alloc(100); mvhd.writeUInt32BE(1000, 12); mvhd.writeUInt32BE(529_366, 16);   // v0: timescale, duration
    const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-mp4-")), "a.mp4");
    fs.writeFileSync(file, Buffer.concat([sized("ftyp", Buffer.alloc(16)), sized("mdat", Buffer.alloc(5000)), sized("moov", sized("mvhd", mvhd))]));
    expect(mp4Duration(file)).toBeCloseTo(529.366, 3);
    expect(mp4Duration(file + ".missing")).toBe(0);
  });
});

describe("the replay store's queues and the stats line", () => {
  it("names queues like replays.queue_of", () => {
    expect(queueOf(2, 245225348570, null, "Y11S3")).toEqual(["Ranked", true]);
    expect(queueOf(2, 245225348570, null, "Y11S4")).toEqual(["Ranked Flex", true]);
    expect(queueOf(22, 459529061869, null, "Y11S4")).toEqual(["Ranked Solo/Duo", true]);
    expect(queueOf(2, 999, null, "Y11S4")).toEqual(["Ranked (new queue)", false]);
    expect(queueOf(2, 999, { p999: "Ranked Flex" }, "Y11S4")).toEqual(["Ranked Flex", true]);
    expect(scrims.isDefaultScrim("Quick Match")).toBe(true);
    expect(scrims.isDefaultScrim("Ranked Solo/Duo")).toBe(false);
  });
  it("counts K/D, headshots and openings from the scoreboard or the feed", () => {
    const rep = {
      key: "k", rounds: [{ round: 1, side: "attack", won: true }, { round: 2, side: "defense", won: false }],
      team: [{ name: "me", me: true, operators: { 1: "Ash", 2: "Jäger" } }],
      intel: { team_stats: [], rounds: [
        { round: 1, first_blood: { by: "You" }, events: [{ type: "kill", by: "You", target: "Enemy", headshot: true }, { type: "kill", by: "You", target: "Enemy" }] },
        { round: 2, first_blood: { by: "Enemy", target: "You" }, events: [{ type: "kill", by: "Enemy", target: "You" }], plant: { by: "You", by_team: "us" } }] },
    };
    const x = matchLine(rep);
    expect([x.kills, x.deaths, x.headshots, x.kd, x.hs_pct, x.source]).toEqual([2, 1, 1, 2, 0.5, "feed"]);
    expect(x.opening).toEqual({ won: 1, lost: 1 });
    expect(x.sides).toEqual({ attack: [1, 1], defense: [0, 1] });
    expect(x.operators.map((o: any) => o.name)).toEqual(["Ash", "Jäger"]);
    expect([x.plants, x.team_plants]).toEqual([1, 1]);
  });
});

describe("callout transcripts as the callouts setting shows them", () => {
  const t = '"Game room." at 1:57: location Game Room, action rotate; "push" in prep: action push';
  it("full keeps them, minimal drops the words said, off keeps only that there was a callout", () => {
    expect(say(t, "full")).toBe(t);
    expect(say(t, "minimal")).toBe("Callout at 1:57: location Game Room, action rotate; Callout in prep: action push");
    expect(say(t, "off")).toBe("Callout at 1:57");
    expect(say("<li>&quot;stairs&quot; at 0:41: location Stairs</li>", "off", true)).toBe("<li>Callout at 0:41</li>");
  });
});

describe("Python's round and sum, exactly", () => {
  it("rounds the double's true value", () => {
    expect(pyRound(2.675, 2)).toBe(2.67);
    expect(pyRound(-1.125, 2)).toBe(-1.12);
    expect(pyRound(2.5)).toBe(2);
    expect(pyRound(0.125, 2)).toBe(0.12);
    expect(pyRound(0.375, 2)).toBe(0.38);
    expect(pyRound(1.0005, 3)).toBe(1.0);   // 1.0005 is really 1.000499999...
  });
  it("sums floats like Python 3.12+", () => {
    expect(pySum([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1])).toBe(1);
    expect(pySum([1e100, 1, -1e100])).toBe(1);
  });
});

describe("writing scrim tags and queue names, like the Python app", () => {
  it("sets, cleans and clears a scrim tag; names a queue", async () => {
    const { setTag, load } = await import("../src/core/scrims");
    const { learnQueue, learnedQueues } = await import("../src/core/replays");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-scrim-")), f = path.join(dir, "scrims.json");
    const o = setTag(" Match-1 ", { scrim: 1, opponent: "  Team   Liquid ", note: "" }, f);
    expect([o.scrim, o.opponent, "note" in o, typeof o.updated]).toEqual([true, "Team Liquid", false, "string"]);
    expect(Object.keys(load(f))).toEqual(["Match-1"]);
    setTag("Match-1", { scrim: null, opponent: "" }, f);
    expect(load(f)).toEqual({});
    expect(() => setTag("", {}, f)).toThrow("no match");
    learnQueue("p123", "  Ranked   Flex ", dir);
    expect(learnedQueues(dir)).toEqual({ p123: "Ranked Flex" });
    expect(() => learnQueue("x1", "a", dir)).toThrow("no such queue");
    expect(fs.existsSync(path.join(dir, "scrims.tmp"))).toBe(false);
  });
});
