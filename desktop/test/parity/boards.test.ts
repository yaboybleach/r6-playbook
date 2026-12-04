/** Parity with the Python app: strat boards and blueprints. R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as path from "path";
import { describe, expect, it } from "vitest";
import * as coach from "../../src/api/coach";
import { data } from "../../src/api/paths";
import * as boards from "../../src/core/boards";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const plain = (x: any) => JSON.parse(JSON.stringify(x));

describe.runIf(process.env.R6PB_PARITY === "1")("boards and blueprints: TypeScript = Python", () => {
  it("every board, the library, name matching, cleaning", () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const c = { db: data("history.db"), replayStore: data("replays"), scrimStore: data("scrims.json"), settings: data("app_settings.json"), profile: data("profile.json"), playbookDir: data() };
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_boards.py"), REPO], { encoding: "utf8", maxBuffer: 1e9 }));
    const d: string[] = [];
    const chk = (x: any, want: any, at: string) => d.push(same(plain(x), want, at) || "");
    for (const g of py.gets) {
      let got: any;
      try {
        got = { args: g.args, page: coach.boardGet(c, g.args[0], g.args[1]) };
      } catch (e: any) {
        got = { args: g.args, error: e.message };
      }
      chk(got, g, `board ${g.args.join("|")}`);
    }
    chk(coach.blueprintsView(c), py.view, "view");
    chk(coach.blueprintsMatch(c, py.match.map((m: any) => m.name).concat(["__MACOSX/._bank.png"])), py.match, "match");
    const board = {
      floors: [{ id: "f1", name: "  1F  ", image: "x.jpg", w: "1920" }, { id: "bad id!" }, { id: "f1" }], steps: [{ id: "s1", title: "Prep", text: "  go  " }],
      items: [{ kind: "path", floor: "f1", pts: [[0.123456, 2], [-1, "0.5"]], step: "s1", label: " a  b ", id: "p1" }, { kind: "path", floor: "f1", pts: [[0.1, 0.1]] },
        { kind: "op", floor: "f9", pts: [[0, 0]] }, { kind: "drone", floor: "f1", pts: [["x", 1], [0.3, 0.7]], id: "d1" }],
    };
    chk(boards.clean(board, "p-1", "Bank"), py.clean, "clean");
    console.log("boards", py.gets.length, "library maps", py.view.library.length);
    expect(d.filter(Boolean)).toEqual([]);
  }, 300_000);
});
