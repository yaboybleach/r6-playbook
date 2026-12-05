/** The OCR readers against the Python scanner's on saved frames (dump_frames.py, dump_ocr.py).
 * Tesseract in WebAssembly doesn't read every image exactly as the native build does (its LSTM
 * dot products round differently), so this reports how often each reader's final value agrees.
 * R6PB_PARITY=1 only. */
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { setDataDir } from "../../src/core/gameData";
import { loadCv } from "../../src/scan/read/cv";
import * as d from "../../src/scan/read/detectors";
import { loadLayout } from "../../src/scan/read/layout";
import * as o from "../../src/scan/read/ocr";
import { loadFrame } from "./readers.test";
import { data } from "../../src/api/paths";
import * as history from "../../src/core/history";
import { bestOf, loadRooms } from "../../src/scan/callouts";

const REPO = path.resolve(__dirname, "../../..");
const DIR = process.env.R6PB_FRAMES || path.join(process.env.TEMP || "", "r6pb-frames");

describe.runIf(process.env.R6PB_PARITY === "1" && fs.existsSync(path.join(DIR, "ocr.json")))("OCR readers: TypeScript vs Python", () => {
  it("every saved frame", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    await loadCv();
    await d.loadReaderAssets();
    o.setLangPath(process.env.R6PB_TESSDATA || "C:/Program Files/Tesseract-OCR/tessdata");
    await o.startOcr();
    const frames = JSON.parse(fs.readFileSync(path.join(DIR, "frames.json"), "utf8"));
    const py = JSON.parse(fs.readFileSync(path.join(DIR, "ocr.json"), "utf8"));
    const agree: Record<string, [number, number]> = {}, bad: string[] = [];
    const mapOf = new Map(history.matches(data("history.db")).map((m) => [String(m.id), m.map]));
    for (const fr of frames) {
      const want = py[fr.file]?.res;
      if (!want) continue;
      const f = await loadFrame(path.join(DIR, fr.file)), lay = loadLayout(fr.layout || "16x9");
      const got: any = {
        callout: await o.readCallout(f, lay), round_label: await o.readRoundLabel(f, lay), death: await o.readDeath(f, lay), popups: await o.readPopups(f, lay),
        map_name: (await o.readMapName(f, lay)) || "", versus: d.versusPresent(f) ? await o.readVersus(f) : "",
        lineup: await new o.LineupReader().read(f), objective: await new o.ObjectiveReader().read(f),
      };
      // what the analysis keeps: the room a callout resolves to on its map, a "ROUND N" label
      const rooms = loadRooms(String(mapOf.get(fr.file.split("_")[0]) || ""));
      const room = (reads: string[]) => (rooms.length ? bestOf(reads, rooms)[0] || "" : "");
      const label = (t: string) => (/^ROUND \d{1,2}$|^MATCH POINT$/.test(t) ? t : "");
      got.room = room(got.callout);
      want.room = room(want.callout);
      got.label = label(got.round_label);
      want.label = label(want.round_label);
      for (const k of Object.keys(want)) {
        const a = agree[k] || (agree[k] = [0, 0]);
        const nothing = JSON.stringify(k === "callout" || k === "popups" ? [] : "");
        if (JSON.stringify(want[k]) === nothing && JSON.stringify(got[k]) === nothing) continue;
        a[1]++;
        if (JSON.stringify(got[k]) === JSON.stringify(want[k])) a[0]++;
        else if (bad.length < 30) bad.push(`${fr.file} ${k}: ${JSON.stringify(got[k])} != ${JSON.stringify(want[k])}`);
      }
    }
    await o.stopOcr();
    console.log("agreement where either read something:", JSON.stringify(agree), "\n" + bad.join("\n"));
    expect(Object.keys(agree).length).toBeGreaterThan(0);
  }, 1_800_000);
});
