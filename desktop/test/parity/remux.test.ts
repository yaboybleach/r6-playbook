/** The remuxer against r6playbook/remux.py (dump_remux.py): a real recording is fragmented with
 * PyAV, then made ordinary by each side; FFmpeg must read the same packets (bytes and times) from
 * both, and the scanner's frame times must be FFmpeg's. R6PB_PARITY=1, with R6PB_REMUX_SRC (an MP4)
 * or a recording in <repo>/replays/Overwolf. */
import { execFile } from "child_process";
import { promisify } from "util";
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { isFragmented, remux } from "../../src/core/remux";
import { readTrack } from "../../src/scan/video";

const REPO = path.resolve(__dirname, "../../..");
const PY = path.join(REPO, ".venv", "Scripts", "python.exe");
const DUMP = path.join(__dirname, "dump_remux.py");
const ow = path.join(REPO, "replays", "Overwolf");
const SRC = process.env.R6PB_REMUX_SRC || (fs.existsSync(ow) ? fs.readdirSync(ow).filter((f) => f.endsWith(".mp4")).map((f) => path.join(ow, f)).sort((a, b) => fs.statSync(a).size - fs.statSync(b).size).find((f) => fs.statSync(f).size > 50e6) : undefined);
// asynchronous: a blocked event loop starves vitest's own messages
const py = async (...a: string[]) => (await promisify(execFile)(PY, [DUMP, ...a], { cwd: REPO, encoding: "utf8", maxBuffer: 1 << 26 })).stdout;

describe.runIf(process.env.R6PB_PARITY === "1" && SRC)("remux: TypeScript = Python", () => {
  for (const flags of ["frag_keyframe+empty_moov+default_base_moof", "frag_keyframe+empty_moov"]) {
    it(flags, async () => {
      const dir = fs.mkdtempSync(path.join(process.env.TEMP || "", "r6pb-remux-"));
      try {
        const frag = path.join(dir, "frag.mp4"), ts = path.join(dir, "ts.mp4"), pyf = path.join(dir, "py.mp4");
        await py("frag", SRC!, frag, flags);
        expect(isFragmented(frag)).toBe(true);
        fs.copyFileSync(frag, ts);
        fs.copyFileSync(frag, pyf);
        expect(await remux(ts)).toBe(true);
        expect((await py("remux", pyf)).trim().split(String.fromCharCode(10)).pop()!.trim()).toBe("True");
        expect(isFragmented(ts)).toBe(false);
        const got = JSON.parse(await py("packets", ts, pyf));
        expect(got[ts].streams).toEqual(got[pyf].streams);
        expect(got[ts].packets).toEqual(got[pyf].packets);
        // the scanner's frame times (the edit list as FFmpeg applies it), on both files
        for (const f of [ts, pyf]) {
          const times = readTrack(f).samples.map((s) => s.time).sort((a, b) => a - b).slice(0, 5);
          times.forEach((t, i) => expect(t).toBeCloseTo(got[f].first_frames[i], 9));
        }
      } finally {
        fs.rmSync(dir, { recursive: true, force: true });
      }
    }, 600_000);
  }
  it("leaves an ordinary MP4 alone", async () => {
    expect(isFragmented(SRC!)).toBe(false);
    expect(await remux(SRC!)).toBe(false);
  });
});
