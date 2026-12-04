/** Parity with the Python app: Playbook, Profile, Tips, caller slots, team. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import * as coach from "../../src/api/coach";
import { data } from "../../src/api/paths";
import { ratio } from "../../src/core/difflib";
import { setDataDir } from "../../src/core/gameData";
import * as profile from "../../src/core/profile";
import { stored } from "../../src/core/replays";
import * as team from "../../src/core/team";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const plain = (x: any) => JSON.parse(JSON.stringify(x));

describe.runIf(process.env.R6PB_PARITY === "1")("the coaching tabs: TypeScript = Python", () => {
  it("every view", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const c = { db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json"), settings: data("app_settings.json"), profile: data("profile.json"), playbookDir: data() };
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_coach.py"), REPO], { encoding: "utf8", maxBuffer: 1e9 }));
    const d: string[] = [];
    const chk = (ts: any, want: any, at: string) => d.push(same(plain(ts), want, at) || "");
    for (const { args, page } of py.playbook) chk(coach.playbookView(c, ...(args as [any, any, any])), page, `playbook ${args.join("|")}`);
    chk(coach.profileView(c), py.profile, "profile");
    chk(coach.tips(c), py.tips, "tips");
    chk(coach.callTips(c), py.call_tips, "call tips");
    chk(coach.callerSlots(c), py.slots, "slots");
    for (const [pid, t] of Object.entries(py.threads)) chk(coach.teamPlayThread(c, pid), t, `thread ${pid}`);
    const tv = plain(team.view(coach.teamFolder(c), stored(c.replayStore), profile.load(c.profile).name || null));
    const byId = (xs: any[]) => [...xs].sort((a, b) => (a.profile_id < b.profile_id ? -1 : 1));
    chk({ ...tv, candidates: byId(tv.candidates) }, { ...py.team, candidates: byId(py.team.candidates) }, "team");
    for (const [a, b, r] of py.ratios) if (ratio(a, b) !== r) d.push(`ratio ${a}|${b}: ${ratio(a, b)} != ${r}`);
    console.log("playbook views", py.playbook.length, "tips", py.tips.tips.length, "watching", py.tips.watching.length, "threads", Object.keys(py.threads).length, "team matches", py.team.record.matches);
    expect(d.filter(Boolean)).toEqual([]);
  }, 300_000);
});
