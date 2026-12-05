/** Motion (still / turning / moving) against the Python scanner's on saved frame pairs (dump_motion.py). R6PB_PARITY=1 only. */
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { setDataDir } from "../../src/core/gameData";
import { gray, loadCv, resize } from "../../src/scan/read/cv";
import { loadLayout } from "../../src/scan/read/layout";
import { _mask, estimate, goodFeatures } from "../../src/scan/read/motion";
import { loadFrame } from "./frame";

const REPO = path.resolve(__dirname, "../../..");
const DIR = process.env.R6PB_FRAMES || path.join(process.env.TEMP || "", "r6pb-frames");

describe.runIf(process.env.R6PB_PARITY === "1" && fs.existsSync(path.join(DIR, "motion.json")))("motion: TypeScript = Python", () => {
  it("every saved pair", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    await loadCv();
    const py = JSON.parse(fs.readFileSync(path.join(DIR, "motion.json"), "utf8"));
    const frames = new Map(JSON.parse(fs.readFileSync(path.join(DIR, "frames.json"), "utf8")).map((f: any) => [f.file, f]));
    let same = 0, n = 0, cornersSame = 0, maxFlow = 0;
    const bad: string[] = [];
    for (const [file, want] of Object.entries<any>(py)) {
      const fr: any = frames.get(file), lay = loadLayout(fr.layout || "16x9");
      const a = await loadFrame(path.join(DIR, file)), b = await loadFrame(path.join(DIR, want.b));
      const m = estimate(a, b, lay);
      n++;
      if (m.state === want.motion) same++;
      else bad.push(`${file}: ${m.state} (flow ${m.flow.toFixed(3)}, parallax ${m.parallax.toFixed(3)}, div ${m.divergence.toFixed(3)}, ${m.points} pts) != ${want.motion} (${want.flow}, ${want.parallax}, ${want.divergence}, ${want.points})`);
      if (want.points) maxFlow = Math.max(maxFlow, Math.abs(m.flow - want.flow));
      // the corners themselves (before tracking): OpenCV's algorithm, so the same points
      const sa = resize(gray(a), 320, Math.round((a.h * 320) / a.w), "area");
      const c = goodFeatures(sa, 200, 0.01, 6, _mask(sa.w, sa.h, lay, a.w, a.h));
      if (JSON.stringify(c) === JSON.stringify(want.corners)) cornersSame++;
    }
    console.log("pairs", n, "same state", same, "same corners", cornersSame, "max flow diff", maxFlow, "\n" + bad.join("\n"));
    expect(same).toBeGreaterThanOrEqual(n - 2);
  }, 900_000);
});
