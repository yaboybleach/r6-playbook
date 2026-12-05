/** The HUD model against the Python scanner's on saved frames (dump_hud.py). R6PB_PARITY=1 only. */
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { loadCv } from "../../src/scan/read/cv";
import { HudModel } from "../../src/scan/read/hud";
import { loadFrame } from "./frame";

const REPO = path.resolve(__dirname, "../../..");
const DIR = process.env.R6PB_FRAMES || path.join(process.env.TEMP || "", "r6pb-frames");

describe.runIf(process.env.R6PB_PARITY === "1" && fs.existsSync(path.join(DIR, "hud.json")))("HUD model: TypeScript = Python", () => {
  it("every saved frame", async () => {
    await loadCv();
    const m = await HudModel.load(path.join(REPO, "r6playbook", "models", "hud.onnx"));
    expect(m).not.toBeNull();
    const py = JSON.parse(fs.readFileSync(path.join(DIR, "hud.json"), "utf8"));
    const frames = JSON.parse(fs.readFileSync(path.join(DIR, "frames.json"), "utf8"));
    const agree: Record<string, [number, number]> = { popups: [0, 0], killfeed: [0, 0], kf_boxes: [0, 0], dets: [0, 0] }, bad: string[] = [];
    let maxConf = 0, maxPx = 0;
    for (const fr of frames) {
      const want = py[fr.file];
      if (!want) continue;
      const f = await loadFrame(path.join(DIR, fr.file));
      const dets = await m!.detect(f), got = await m!.read(f);
      for (const k of ["popups", "killfeed", "kf_boxes"]) {
        agree[k][1]++;
        if ((got as any)[k] === want[k]) agree[k][0]++;
        else if (bad.length < 20) bad.push(`${fr.file} ${k}: ${(got as any)[k]} != ${want[k]}`);
      }
      agree.dets[1]++;
      if (dets.length === want.dets.length && dets.every((d, i) => d[0] === want.dets[i][0])) {
        agree.dets[0]++;
        dets.forEach((d, i) => {
          maxConf = Math.max(maxConf, Math.abs(d[1] - want.dets[i][1]));
          d[2].forEach((v, j) => (maxPx = Math.max(maxPx, Math.abs(v - want.dets[i][2][j]))));
        });
      } else if (bad.length < 20) bad.push(`${fr.file} dets: ${JSON.stringify(dets.map((d) => d[0]))} != ${JSON.stringify(want.dets.map((d: any) => d[0]))}`);
    }
    console.log("on", m!.device, JSON.stringify(agree), "max conf diff", maxConf, "max px diff", maxPx, "\n" + bad.join("\n"));
    expect(agree.popups[0]).toBe(agree.popups[1]);
    expect(agree.killfeed[0]).toBe(agree.killfeed[1]);
  }, 900_000);
});
