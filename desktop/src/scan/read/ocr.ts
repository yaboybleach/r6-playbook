/**
 * OCR for the HUD's text (a port of r6playbook/ocr.py and the OCR readers in detectors.py and
 * lineup.py): Tesseract compiled to WebAssembly (tesseract.js), with the same English data the
 * Python scanner uses, read from the app's own files (nothing is downloaded).
 */
import sharp from "sharp";
import { ratio } from "../../core/difflib";
import { operators } from "../../core/gameData";
import { matchMapName } from "../callouts";
import { Img, cropBox, crop, cv, fromMat, gray, img, median, withMats } from "./cv";
import { CARDS_X, CARD_W, isLineup, resizeBy, VERSUS_BOX, x720, y720 } from "./detectors";
import { Layout } from "./layout";

let api: any = null, core: any = null, curPsm: string | null = null, curWl: string | null = null;
let langPath = "";
/** Where eng.traineddata is (the app's resources, or an installed Tesseract's tessdata). */
export const setLangPath = (p: string) => (langPath = p);

/** Tesseract's WebAssembly core run in this process (no worker: the scanner window, a renderer,
 * can't start Node workers). It does what tesseract.js's worker does, with the same core build
 * its Node worker picks, so reads match the ones the parity tests measured. */
export async function startOcr(): Promise<void> {
  if (api) return;
  const { simd, relaxedSimd } = require("wasm-feature-detect");
  // tesseract.js passes its "LSTM only" flag where getCore expects an OEM, so it loads the full core
  const name = (await relaxedSimd()) ? "tesseract-core-relaxedsimd" : (await simd()) ? "tesseract-core-simd" : "tesseract-core";
  const Core = require(`tesseract.js-core/${name}`);
  core = await Core({ TesseractProgress() {} });
  const fs = require("fs"), path = require("path");
  core.FS.writeFile("eng.traineddata", fs.readFileSync(path.join(langPath, "eng.traineddata")));
  api = new core.TessBaseAPI();
  if (api.Init(null, "eng", 3) === -1) {
    api = null;
    throw new Error("Tesseract could not start (eng.traineddata)");
  }
}
export async function stopOcr(): Promise<void> {
  api?.End();
  api = null;
  curPsm = curWl = null;
}

const recent: [string, Img, string][] = [];
const key = (a: Img, psm: number, wl: string | null) => `${psm}|${wl}|${a.w}x${a.h}x${a.c}`;
const same = (a: Img, b: Img) => a.data.length === b.data.length && a.data.every((v, i) => v === b.data[i]);

/** Tesseract on a prepared (dark text on light) image; "" with no OCR. Identical images read
 * moments ago get that read again (as the Python scanner's cache does). */
/** Time spent in Tesseract (ms) and calls that ran it, for the scan log's time breakdown. */
export const ocrTime = { ms: 0, calls: 0 };

export async function ocr(a: Img, psm = 7, whitelist: string | null = null): Promise<string> {
  if (!api) return "";
  const t0 = performance.now();
  try {
    return await ocrRun(a, psm, whitelist);
  } finally {
    ocrTime.ms += performance.now() - t0;
  }
}

async function ocrRun(a: Img, psm: number, whitelist: string | null): Promise<string> {
  const k = key(a, psm, whitelist);
  for (let i = recent.length - 1; i >= 0; i--) if (recent[i][0] === k && same(recent[i][1], a)) return recent[i][2];
  if (curPsm !== String(psm) || curWl !== (whitelist || "")) {
    api.SetVariable("tessedit_pageseg_mode", String(psm));
    api.SetVariable("tessedit_char_whitelist", whitelist || "");
    [curPsm, curWl] = [String(psm), whitelist || ""];
  }
  // as tesseract.js's setImage: a PNG written to the core's files, read by Leptonica
  const png = await sharp(Buffer.from(a.data.buffer, a.data.byteOffset, a.data.byteLength), { raw: { width: a.w, height: a.h, channels: a.c as 1 | 3 } }).png().toBuffer();
  core.FS.writeFile("/input", png);
  if (api.SetImageFile(1, 0) === 1) throw new Error("Tesseract could not read an image");
  api.Recognize(null);
  const text = String(api.GetUTF8Text() || "").trim();
  recent.push([k, a, text]);
  if (recent.length > 48) recent.shift();
  return text;
}

/** cv2.threshold, Otsu (thresh null) or fixed, as 0/255. */
function threshold(g: Img, thresh: number | null): Img {
  const c = cv();
  return withMats([g], (m) => {
    const o = new c.Mat();
    try {
      if (thresh === null) c.threshold(m, o, 0, 255, c.THRESH_BINARY + c.THRESH_OTSU);
      else c.threshold(m, o, thresh, 255, c.THRESH_BINARY);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}
function border(a: Img, n: number, value = 255): Img {
  const out = img(a.w + 2 * n, a.h + 2 * n, a.c);
  out.data.fill(value);
  for (let y = 0; y < a.h; y++) out.data.set(a.data.subarray(y * a.w * a.c, (y + 1) * a.w * a.c), ((y + n) * out.w + n) * a.c);
  return out;
}
const meanOf = (a: Img) => {
  let s = 0;
  for (let i = 0; i < a.data.length; i++) s += a.data[i];
  return s / a.data.length;
};
const invert = (a: Img) => img(a.w, a.h, a.c, a.data.map((v) => 255 - v) as Uint8Array);

/** Grayscale, upscale, binarise, dark text on light, a white border (ocr.prep). */
export function prep(a: Img, scale = 4, thresh: number | null = null): Img {
  let g = resizeBy(gray(a), scale, scale, "cubic");
  g = threshold(g, thresh);
  if (meanOf(g) < 127) g = invert(g);
  return border(g, 10);
}

const roi = (frame: Img, layout: Layout, name: string) => cropBox(frame, layout.box(name, frame.w, frame.h));
const empty = (a: Img) => a.w * a.h * a.c === 0;
const trunc = Math.trunc;

/** Raw reads of the room callout, one per preprocessing. */
export async function readCallout(frame: Img, layout: Layout): Promise<string[]> {
  const r = roi(frame, layout, "callout");
  if (empty(r)) return [];
  const g = resizeBy(gray(r), 4, 4, "cubic");
  const white = border(img(g.w, g.h, 1, g.data.map((v) => (v > 190 ? 0 : 255)) as Uint8Array), 10);
  const reads: string[] = [];
  for (const im of [white, prep(r, 4)]) {
    const t = (await ocr(im, 7)).replace(/[^A-Za-z0-9' ]/g, "").trim();
    if (t.length >= 4) reads.push(t);
  }
  return reads;
}

/** Map slug from the operator-select screen, else null. */
export async function readMapName(frame: Img, layout: Layout): Promise<string | null> {
  const r = roi(frame, layout, "map_name");
  if (empty(r)) return null;
  const g = gray(r);
  let bright = 0;
  for (let i = 0; i < g.data.length; i++) if (g.data[i] > 200) bright++;
  const share = bright / g.data.length;
  if (!(0.02 < share && share < 0.5 && median(g.data) < 90)) return null;
  return matchMapName(await ocr(prep(r, 3), 7));
}

/** First username-like token. */
export const cleanName = (t: string) => /[A-Za-z0-9][A-Za-z0-9._-]{2,}/.exec(t)?.[0] ?? "";

/** The killer's name when the KILLED BY card is on screen, else "". */
export async function readDeath(frame: Img, layout: Layout): Promise<string> {
  const t = await ocr(prep(roi(frame, layout, "death"), 3), 6);
  const m = /killed\s*by\s*(.+)/i.exec(t.replaceAll("\n", " "));
  return m ? cleanName(m[1]) : "";
}

export async function readRoundLabel(frame: Img, layout: Layout): Promise<string> {
  const t = (await ocr(prep(roi(frame, layout, "round_label"), 3), 7)).replace(/[^A-Za-z0-9 ]/g, "").trim().toUpperCase();
  return t.length >= 5 ? t : "";
}

/** '4v3' from the banner after each death (your team first), or "". */
export async function readVersus(frame: Img): Promise<string> {
  const [x0, y0, x1, y1] = VERSUS_BOX;
  const r = crop(frame, trunc(x0 * frame.w), trunc(y0 * frame.h), trunc(x1 * frame.w), trunc(y1 * frame.h));
  const t = (await ocr(prep(r, 2, 200), 7)).toUpperCase();
  const m = /(?<!\d)([0-5])\s*V\s*[S5]\s*([0-5])(?!\d)/.exec(t);
  return m ? `${m[1]}v${m[2]}` : "";
}

const POPUP_TOKENS: [string, string[]][] = [
  ["Drone Destroyed", ["drone"]], ["Camera Destroyed", ["camera"]], ["Gadget Destroyed", ["gadget"]], ["Razorbloom", ["razor", "bloom"]],
  ["Head Shot", ["headshot", "head sh"]], ["Center Denied", ["denied", "center"]], ["Enemy Identified", ["identif", "enemy id"]], ["Reinforced", ["reinforc"]],
  ["Kill", ["kill"]], ["Assist", ["assist"]],
];
const KILL_LINE = /^[^a-z]*k[a-z]?[il1|]{1,2}[^a-z]*$/;

/** Score pop-up labels, one per line, top to bottom ("Kill" once per line, others once). */
export async function readPopups(frame: Img, layout: Layout): Promise<string[]> {
  let g = resizeBy(gray(roi(frame, layout, "popups")), 3, 3, "cubic");
  g = threshold(g, 200);
  const found: string[] = [];
  for (const line of (await ocr(invert(g), 6)).toLowerCase().split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/)) {
    if (!line.trim()) continue;
    let label: string | null;
    if (line.includes("assist")) label = "Assist";
    else if (KILL_LINE.test(line) || line.includes("kill")) label = "Kill";
    else label = POPUP_TOKENS.find(([lab, toks]) => lab !== "Kill" && lab !== "Assist" && toks.some((t) => line.includes(t)))?.[0] ?? null;
    if (label && (label === "Kill" || !found.includes(label))) found.push(label);
  }
  return found;
}

// ---- the lineup screen -------------------------------------------------------------------------

const NAME_Y = [468, 498], NAME_X = [44, -4], OBJ_X = [600, 900], OBJ_LINES = [[571, 586], [586, 601]], MIN_MATCH = 0.7;
const nameRoi = (frame: Img, slot: number) => {
  const x = CARDS_X[slot];
  return crop(frame, x720(x + NAME_X[0], frame.w), y720(NAME_Y[0], frame.h), x720(x + CARD_W + NAME_X[1], frame.w), y720(NAME_Y[1], frame.h));
};
const objectiveRoi = (frame: Img, line: number) => crop(frame, x720(OBJ_X[0], frame.w), y720(OBJ_LINES[line][0], frame.h), x720(OBJ_X[1], frame.w), y720(OBJ_LINES[line][1], frame.h));

let names: [string, string][] | null = null;
/** Operator slug for an OCR read of a card name, or null. */
export function matchOperator(raw: string): string | null {
  names ||= Object.entries<any>({ ...operators().attackers, ...operators().defenders }).map(([k, v]) => [String(v.name).toUpperCase(), k]);
  const r = (raw || "").toUpperCase().replace(/^[ \-_~|.]+|[ \-_~|.]+$/g, "");
  if (r.length < 3) return null;
  let best: [number, string] = [-1, ""];
  for (const [n] of names) {
    const s = ratio(r, n);
    if (s > best[0] || (s === best[0] && n > best[1])) best = [s, n];
  }
  return best[0] >= MIN_MATCH ? names.find(([n]) => n === best[1])![1] : null;
}

const maskOf = (a: Img, t: number) => {
  const g = gray(a);
  return Uint8Array.from(g.data, (v) => (v > t ? 1 : 0));
};

/** 'slug,slug,,slug,slug' on the lineup screen, else "". Re-reads a card when its name changes. */
export class LineupReader {
  masks: (Uint8Array | null)[] = [null, null, null, null, null];
  reads: (string | null)[] = [null, null, null, null, null];
  async read(frame: Img): Promise<string> {
    if (!isLineup(frame)) return "";
    const out: string[] = [];
    for (let i = 0; i < 5; i++) {
      const r = nameRoi(frame, i), m = maskOf(r, 200), prev = this.masks[i];
      let isSame = false;
      if (prev && prev.length === m.length) {
        let inter = 0, uni = 0;
        for (let k = 0; k < m.length; k++) {
          inter += m[k] & prev[k];
          uni += m[k] | prev[k];
        }
        isSame = uni === 0 || inter / uni >= 0.9;
      }
      if (!isSame) {
        this.masks[i] = m;
        const share = m.reduce((s, v) => s + v, 0) / m.length;
        this.reads[i] = share > 0.02 ? matchOperator(await ocr(prep(r, 3, 200), 7)) : null;
      }
      out.push(this.reads[i] || "");
    }
    return out.join(",");
  }
}

/** 'line 1|line 2' of the objective bar on the lineup screen, else "". */
export class ObjectiveReader {
  mask: Uint8Array | null = null;
  text = "";
  async read(frame: Img): Promise<string> {
    if (!isLineup(frame)) return "";
    const m = Uint8Array.from([...maskOf(objectiveRoi(frame, 0), 170), ...maskOf(objectiveRoi(frame, 1), 170)]);
    const p = this.mask;
    let changed = true;
    if (p && p.length === m.length) {
      let x = 0;
      for (let k = 0; k < m.length; k++) x += m[k] ^ p[k];
      changed = x / m.length > 0.01;
    }
    if (!p || p.length !== m.length || changed) {
      this.mask = m;
      const share = m.reduce((s, v) => s + v, 0) / m.length;
      if (share > 0.01) {
        const lines: string[] = [];
        for (const i of [0, 1]) lines.push(await ocr(prep(objectiveRoi(frame, i), 4, 170), 7));
        this.text = lines.join("|");
      } else this.text = "";
    }
    return this.text;
  }
}

