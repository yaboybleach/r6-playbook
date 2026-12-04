/** Parity with the Python app: the play inbox, with Claude stood in for (no API calls). R6PB_PARITY=1 only. */
import { execFileSync } from "child_process";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { describe, expect, it, vi } from "vitest";
import * as inbox from "../../src/core/inbox";
import { setDataDir } from "../../src/core/gameData";
import { same } from "./same";

const REPO = path.resolve(__dirname, "../../..");
const CASES = path.resolve(__dirname, "../fixtures/inbox_cases.json");
const plain = (x: any) => JSON.parse(JSON.stringify(x));

describe.runIf(process.env.R6PB_PARITY === "1")("the play inbox: TypeScript = Python", () => {
  it("transcripts, pages, the prompt, drafts and whole runs", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const cases = JSON.parse(fs.readFileSync(CASES, "utf8"));
    const py = JSON.parse(execFileSync(path.join(REPO, ".venv", "Scripts", "python.exe"), [path.join(__dirname, "dump_inbox.py"), REPO, CASES], { encoding: "utf8" }));
    const d: string[] = [];
    const chk = (x: any, want: any, at: string) => d.push(same(plain(x), want, at) || "");
    cases.transcripts.forEach((t: string, i: number) => {
      const segs = inbox.parseTranscript(t);
      chk({ segs, text: segs ? inbox.transcriptText(segs) : null }, py.transcripts[i], `transcript ${i}`);
    });
    cases.pages.forEach((p: string, i: number) => chk(inbox.pageText(p), py.pages[i], `page ${i}`));
    chk(inbox.prompt("TEXT", "Title", "Bank", true), py.prompt, "prompt");
    chk(inbox.schema(), py.schema, "schema");
    cases.plays.forEach((p: any, i: number) => chk(inbox.cleanDraft(p, { title: "t", url: null }), py.drafts[i], `draft ${i}`));
    vi.stubGlobal("fetch", async () => new Response(JSON.stringify({ title: "A video", author_name: "Chan" })));
    const fake: inbox.Ask = async (text, title, mapHint, video = false) => ({ plays: cases.plays, skipped: "x", usage: { input: 1, output: 2, cost: 0.1 }, model: "m", _got: [text, title, mapHint, video] });
    const runs: [string, string | null][] = [[cases.transcripts[0], "https://youtu.be/abcdefghijk"], ["word ".repeat(60), null], ["short", null]];
    for (const [i, [text, url]] of runs.entries()) {
      const store = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "r6pb-inbox-")), "inbox.json");
      const item = inbox.start(store, "", url);
      const { id, created, ...r } = await inbox.run(store, item.id, text, url, "Bank", fake);
      chk(r, py.runs[i], `run ${i}`);
    }
    vi.unstubAllGlobals();
    expect(d.filter(Boolean)).toEqual([]);
  });
});
