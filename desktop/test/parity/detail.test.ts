/** Parity with the Python app: every match page, in every callouts mode. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { data } from "../../src/api/paths";
import { matchDetail, replayDetail } from "../../src/api/routes/matchDetail";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");

describe.runIf(process.env.R6PB_PARITY === "1")("the match pages: TypeScript = Python", () => {
  it("every match, every callouts mode", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const ctx = { db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json"), settings: data("app_settings.json"), profile: data("profile.json"), playbookDir: data() };
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_detail.py"), REPO], { encoding: "utf8", maxBuffer: 1e9 }));
    expect(py.length).toBeGreaterThan(0);
    const diffs: string[] = [];
    for (const { id, mode, page } of py) {
      const ts = typeof id === "number" ? matchDetail(ctx, id, mode) : replayDetail(ctx, id.slice(1), mode);
      const d = same(JSON.parse(JSON.stringify(ts)), page, `[${id} ${mode}]`);
      if (d) diffs.push(d);
    }
    expect(diffs.slice(0, 15)).toEqual([]);
  }, 300_000);
});
