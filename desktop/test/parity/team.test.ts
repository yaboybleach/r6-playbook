/** Parity with the Python app: the Team side. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { data } from "../../src/api/paths";
import * as ts from "../../src/api/teamService";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const plain = (x: any) => JSON.parse(JSON.stringify(x));

describe.runIf(process.env.R6PB_PARITY === "1")("the Team side: TypeScript = Python", () => {
  it("every view", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const c = { db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json"), settings: data("app_settings.json"), profile: data("profile.json"), playbookDir: data() };
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_team.py"), REPO], { encoding: "utf8", maxBuffer: 1e9 }));
    const d: string[] = [];
    const chk = (x: any, want: any, at: string) => d.push(same(plain(x), want, at) || "");
    const byId = (xs: any[]) => [...xs].sort((a, b) => (a.profile_id < b.profile_id ? -1 : 1));
    const tv = plain(ts.teamView(c, false));
    chk({ ...tv, candidates: byId(tv.candidates) }, { ...py.team, candidates: byId(py.team.candidates) }, "team");
    chk(ts.teamFilm(c), py.film, "film");
    chk(ts.teamFocus(c), py.focus, "focus");
    chk(ts.messagesView(c), py.messages, "messages");
    chk(ts.teamfolderView(c), py.teamfolder, "teamfolder");
    chk(ts.layoutsView(c), py.layouts, "layouts");
    for (const { start, page } of py.weeks) chk(ts.teamWeek(c, start), page, `week ${start}`);
    for (const { args, page } of py.overlay) chk(ts.overlayView(c, args[0], args[1]), page, `overlay ${args.join("|")}`);
    const snap = plain(ts.buildSnapshot(c));
    delete snap.made;
    chk(snap, py.snapshot, "snapshot");
    console.log("team matches", py.team.record.matches, "weeks", py.weeks.length, "messages", py.messages.messages?.length, "clips", py.film.clips?.length, "snapshot replays", py.snapshot.replays.length);
    expect(d.filter(Boolean)).toEqual([]);
  }, 600_000);
});
