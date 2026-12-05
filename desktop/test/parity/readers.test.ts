/** Parity with the Python app: the image-only HUD readers on saved frames (dump_frames.py). R6PB_PARITY=1 only. */
import * as fs from "fs";
import * as path from "path";
import sharp from "sharp";
import { describe, expect, it } from "vitest";
import { setDataDir } from "../../src/core/gameData";
import { Img, img, loadCv } from "../../src/scan/read/cv";
import * as d from "../../src/scan/read/detectors";
import { loadLayout } from "../../src/scan/read/layout";

const REPO = path.resolve(__dirname, "../../..");
const DIR = process.env.R6PB_FRAMES || path.join(process.env.TEMP || "", "r6pb-frames");

export async function loadFrame(file: string): Promise<Img> {
  const { data, info } = await sharp(file).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const out = img(info.width, info.height, 3);
  for (let i = 0; i < info.width * info.height; i++) {
    out.data[i * 3] = data[i * 3 + 2];
    out.data[i * 3 + 1] = data[i * 3 + 1];
    out.data[i * 3 + 2] = data[i * 3];
  }
  return out;
}

describe.runIf(process.env.R6PB_PARITY === "1" && fs.existsSync(path.join(DIR, "frames.json")))("HUD readers: TypeScript = Python", () => {
  it("every saved frame", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    await loadCv();
    await d.loadReaderAssets();
    const frames = JSON.parse(fs.readFileSync(path.join(DIR, "frames.json"), "utf8"));
    const diffs: string[] = [];
    const counts: Record<string, number> = {};
    for (const fr of frames) {
      const f = await loadFrame(path.join(DIR, fr.file));
      const lay = loadLayout(fr.layout || "16x9");
      d.clearIconCache();
      const rows = d.weaponRows(f, lay);
      const ts: any = {
        clock_s: d.readClock(f, lay), unique: d.readCounter(f, lay, "unique"), row_upper: d.readCounter(f, lay, "row_upper"), row_lower: d.readCounter(f, lay, "row_lower"),
        health: d.readHealth(f, lay), weapon_rows: Object.fromEntries([...rows].map(([k, v]) => [String(k), v])), ammo_1: d.readAmmo(f, lay, 1), ammo_2: d.readAmmo(f, lay, 2),
        enemies: d.readRoster(f, lay, "enemy"), team_roster: d.readRoster(f, lay, "own"), drone_view: d.isDroneView(f, lay), drone_lost_score: d.droneLostScore(f, lay),
        lion: d.lionScanScore(f, lay), planted: d.isPlanted(f, lay), lineup: d.isLineup(f), versus_present: d.versusPresent(f), ...d.readIcons(f, lay),
        team: d.readTeam(f, lay), enemy_ops: d.readTeam(f, lay, "enemy"),
      };
      for (const [k, want] of Object.entries<any>(fr.res)) {
        const got = ts[k];
        // template-match scores: OpenCV in WASM rounds floats a little differently from the native build
        const tol = k === "lion" ? 1e-4 : 1e-6;
        const ok = typeof want === "number" && typeof got === "number" ? Math.abs(want - got) < tol : JSON.stringify(got) === JSON.stringify(want);
        if (!ok) diffs.push(`${fr.file} (${fr.why}) ${k}: ${JSON.stringify(got)} != ${JSON.stringify(want)}`);
        if (want !== null && want !== false && want !== "" && want !== 0) counts[k] = (counts[k] || 0) + 1;
      }
    }
    console.log("frames", frames.length, "non-empty values per reader", JSON.stringify(counts));
    expect(diffs.slice(0, 25)).toEqual([]);
  }, 600_000);
});
