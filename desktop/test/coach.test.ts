import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { beforeAll, describe, expect, it } from "vitest";
import { setDataDir } from "../src/core/gameData";
import * as playbook from "../src/core/playbook";
import * as teamplay from "../src/core/teamplay";

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-coach-"));
beforeAll(() => setDataDir(path.resolve(__dirname, "../../r6playbook/data")));

describe("your playbook", () => {
  it("adds the starters, saves, hides a starter, removes your own, stars and calls", () => {
    const d = tmp(), store = path.join(d, "playbook.json"), calls = path.join(d, "play_calls.json");
    const starters = playbook.load(store);
    expect(starters.length).toBeGreaterThan(0);
    expect(fs.existsSync(store)).toBe(true);
    const p = playbook.save({ name: "  Split   push ", side: "attack", map: "Bank", site: "B Lockers", steps: "go\nthen this\n", aliases: "split, Split Push" }, store);
    expect([p.name, p.origin, p.steps, p.aliases, p.id.startsWith("p-")]).toEqual(["Split push", "mine", ["go", "then this"], ["split", "split push"], true]);
    expect(() => playbook.save({ name: "x", map: "Atlantis" }, store)).toThrow("unknown map: Atlantis");
    expect(() => playbook.save({ id: "p-nope", name: "x" }, store)).toThrow("no such play");
    const changed = playbook.save({ id: p.id, name: "Split push 2", side: "attack" }, store);
    expect([changed.name, changed.created]).toEqual(["Split push 2", p.created]);
    expect(playbook.remove(starters[0].id, store)).toBe(true);
    expect(playbook.load(store).find((x) => x.id === starters[0].id).hidden).toBe(true);
    expect(playbook.remove(p.id, store)).toBe(true);
    expect(playbook.removedNames(store)).toEqual({ [p.id]: "Split push 2" });
    expect(playbook.setFavorite(starters[1].id, true, store)).toEqual([starters[1].id]);
    const c = playbook.call(starters[1].id, { map: "Bank", side: "attack", t: 1000.123, calls, store });
    expect([c.t, c.source, c.id.startsWith("c-")]).toEqual([1000.12, "click", true]);
    expect(() => playbook.call("nope", { calls, store })).toThrow("no such play");
    expect(playbook.uncall(c.id, calls)).toBe(true);
    expect(playbook.uncall(c.id, calls)).toBe(false);
  });
});

describe("the team playbook", () => {
  const igl = { profile_id: "aaaaaaaa-1111", name: "Igl" }, mate = { profile_id: "bbbbbbbb-2222", name: "Mate" };
  const team = { igl: igl.profile_id, backups: [], members: [igl, mate] };
  it("the IGL publishes, a teammate suggests, the IGL accepts; marks and deletes", () => {
    const f = tmp();
    expect(() => teamplay.publish(f, team, mate, { name: "x" })).toThrow("only the IGL");
    const p = teamplay.publish(f, team, igl, { name: "Default", side: "defense" });
    expect(p.id.startsWith("t-")).toBe(true);
    expect(fs.existsSync(path.join(f, "player-aaaaaaaa", "team_plays.json"))).toBe(true);
    const sug = teamplay.comment(f, team, mate, p.id, "  try   this ", { name: "Default 2", side: "defense" });
    expect(teamplay.thread(f, team, p.id).map((c) => [c.text, c.status])).toEqual([["try this", "pending"]]);
    expect(teamplay.counts(f, team)).toEqual({ [p.id]: { comments: 1, pending: 1 } });
    teamplay.decide(f, team, igl, sug.id, "accepted");
    expect(teamplay.plays(f, team)[0].name).toBe("Default 2");
    expect(teamplay.thread(f, team)[0].status).toBe("accepted");
    teamplay.mark(f, team, igl, sug.id, "done");
    expect(teamplay.thread(f, team)[0].done_by).toBe("Igl");
    expect(teamplay.deleteComment(f, team, igl, sug.id)).toBe(true);
    expect(teamplay.thread(f, team)).toEqual([]);
    expect(teamplay.unpublish(f, team, igl, p.id)).toBe(true);
    expect(teamplay.plays(f, team)).toEqual([]);
    expect(teamplay.names(f, team)).toEqual({ [p.id]: "Default 2" });
  });
});
