import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { describe, expect, it } from "vitest";
import * as messages from "../src/core/messages";
import * as team from "../src/core/team";
import * as teamroom from "../src/core/teamroom";

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-team-"));
const igl = { profile_id: "aaaaaaaa-1", name: "Igl" }, mate = { profile_id: "bbbbbbbb-2", name: "Mate" }, stranger = { profile_id: "cccccccc-3", name: "X" };
const roster = { igl: igl.profile_id, backups: [], members: [{ ...igl, main: true }, { ...mate, main: true }] };

describe("the roster", () => {
  it("anyone writes the first roster; then only the IGL", () => {
    const f = tmp();
    const t = team.saveTeam(f, { name: "Squad", members: [igl, mate, igl], igl: igl.profile_id }, mate.profile_id);
    expect([t.members.length, t.igl, t.updated_by]).toEqual([2, igl.profile_id, mate.profile_id]);
    expect(() => team.saveTeam(f, { name: "Mine" }, mate.profile_id)).toThrow("only the IGL");
    expect(team.loadTeam(f)!.name).toBe("Squad");
  });
});

describe("team messages", () => {
  it("sends, sends to one player, edits, hides, counts unread", () => {
    const f = tmp(), read = path.join(f, "read.json");
    expect(() => messages.send(f, roster, stranger, { text: "hi" })).toThrow("not on the team's roster");
    const a = messages.send(f, roster, mate, { text: " hello " });
    const b = messages.send(f, roster, igl, { text: "for mate", to: [mate.profile_id, "nobody"] });
    expect(() => messages.send(f, roster, igl, { kind: "link", url: "javascript:alert(1)" })).toThrow("only web links");
    expect(messages.visible(f, roster, mate).map((m) => m.text)).toEqual(["hello", "for mate"]);
    expect(messages.teamview(f, roster, mate, read).unread).toBe(1);
    messages.markRead(read, [b.id]);
    expect(messages.teamview(f, roster, mate, read).unread).toBe(0);
    expect(messages.edit(f, roster, mate, a.id, "hello again").text).toBe("hello again");
    expect(() => messages.edit(f, roster, igl, a.id, "x")).toThrow("your own messages");
    expect(messages.remove(f, roster, igl, a.id)).toBe(true);
    expect(messages.everything(f, roster).map((m) => m.id)).toEqual([b.id]);
  });
});

describe("the film room and the practice focus", () => {
  it("adds, comments and marks moments; sets and removes a focus", () => {
    const f = tmp();
    const c = teamroom.addClip(f, roster, mate, { at: "1764800000.26", title: " Clutch ", round: 3, side: "attack" });
    expect([c.at, c.title, c.round]).toEqual([1764800000.3, "Clutch", 3]);
    teamroom.commentClip(f, roster, igl, c.id, "nice");
    expect(() => teamroom.markClip(f, roster, mate, c.id, "reviewed")).toThrow("only the IGL");
    teamroom.markClip(f, roster, igl, c.id, "reviewed");
    const film = teamroom.film(f, roster);
    expect([film.length, film[0].state, film[0].comments.length]).toEqual([1, "reviewed", 1]);
    expect(teamroom.deleteClip(f, roster, igl, c.id)).toBe(true);
    expect(teamroom.film(f, roster)).toEqual([]);
    const x = teamroom.setFocus(f, roster, igl, { metric: "opening", target: "150", since: "2026-11-30" });
    expect([x.target, x.since, x.title]).toEqual([100, "2026-11-30", "Win the opening duel"]);
    expect(teamroom.focus(f, roster).length).toBe(1);
    expect(teamroom.removeFocus(f, roster, igl, x.id)).toBe(true);
    expect(teamroom.focus(f, roster)).toEqual([]);
  });
  it("counts weeks from Monday", () => {
    expect(teamroom.weekStart("2026-12-04")).toBe("2026-11-30");
    expect(teamroom.weekStart("2026-11-30")).toBe("2026-11-30");
    expect(teamroom.day("2026-02-30T10:00:00")).toBe(teamroom.DAY_MIN);
  });
});
