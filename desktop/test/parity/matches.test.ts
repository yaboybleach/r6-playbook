/** Parity with the Python app: the match list on the player's real data. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { matchList } from "../../src/api/routes/matches";
import { data } from "../../src/api/paths";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");

describe.runIf(process.env.R6PB_PARITY === "1")("the match list: TypeScript = Python", () => {
  it("every match", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_matches.py"), REPO], { encoding: "utf8", maxBuffer: 200e6 }));
    const ts = JSON.parse(JSON.stringify(matchList({ db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json") })));
    expect(ts.length).toBe(py.length);
    for (let i = 0; i < py.length; i++) expect(same(ts[i], py[i], `[${i}] ${py[i].name}`)).toBeNull();
  });
});
