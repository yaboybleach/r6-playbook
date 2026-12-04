/** Parity with the Python app: Home, History & trends, Scrims. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { data } from "../../src/api/paths";
import { home, matchHistory, scrimsView } from "../../src/api/routes/home";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const plain = (x: any) => JSON.parse(JSON.stringify(x));

describe.runIf(process.env.R6PB_PARITY === "1")("Home, History and Scrims: TypeScript = Python", () => {
  it("every view", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const ctx = { db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json"), settings: data("app_settings.json"), profile: data("profile.json"), playbookDir: data() };
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_home.py"), REPO], { encoding: "utf8", maxBuffer: 1e9 }));
    const diffs: string[] = [];
    for (const m of ["full", "minimal", "off"]) diffs.push(same(plain(home(ctx, m)), py.home[m], `home ${m}`) || "");
    for (const { args, page } of py.history) diffs.push(same(plain(matchHistory(ctx, args[0], args[1], args[2])), page, `history ${args.join(",")}`) || "");
    diffs.push(same(plain(scrimsView(ctx)), py.scrims, "scrims") || "");
    expect(py.history.length).toBeGreaterThan(4);
    expect(diffs.filter(Boolean)).toEqual([]);
  }, 300_000);
});
