/**
 * The trained HUD detector (a port of r6playbook/onnx_yolo.py and hud_model.py): YOLO run with
 * onnxruntime on the GPU (DirectML), for HUD elements only: score pop-ups and the kill feed. As in
 * the Python scanner it's used only with a GPU; without one the OCR readers do the work.
 */
import * as fs from "fs";
import { Img, cv, fromMat, withMats } from "./cv";
import { encodeBoxes } from "../killfeed";

export const IOU = 0.7, MAX_DET = 300, STRIDE = 32, MIN_CONF = 0.35, SLOT_CONF = 0.2;
export const POPUP_LABEL: Record<string, string> = {
  popup_kill: "Kill", popup_headshot: "Head Shot", popup_assist: "Assist", popup_enemy_identified: "Enemy Identified", popup_reinforced: "Reinforced",
  popup_camera_destroyed: "Camera Destroyed", popup_drone_destroyed: "Drone Destroyed", popup_gadget_destroyed: "Gadget Destroyed", popup_other: "Other",
};
const SLOT: Record<string, string> = { enemy_unknown: "U", enemy_known: "K", enemy_dead: "D" };
type Det = [string, number, [number, number, number, number]];

/** Class names from the model's metadata ("{0: 'popup_kill', ...}", as Ultralytics exports it). */
function namesOf(file: string): Map<number, string> {
  const s = fs.readFileSync(file).toString("latin1");
  const m = /\{0: '[^}]*\}/.exec(s);
  const out = new Map<number, string>();
  if (m) for (const [, k, v] of m[0].matchAll(/(\d+): '([^']*)'/g)) out.set(Number(k), v);
  return out;
}

/** OpenCV's NMSBoxes: best score first, keep a box unless it overlaps a kept one by more than iou. */
function nms(boxes: number[][], scores: number[], thr: number, iou: number, topK: number): number[] {
  const order = scores.map((s, i) => [s, i] as [number, number]).filter(([s]) => s > thr).sort((a, b) => b[0] - a[0]);
  const keep: number[] = [];
  for (const [, i] of order) {
    const [x, y, w, h] = boxes[i];
    const ok = keep.every((j) => {
      const [x2, y2, w2, h2] = boxes[j];
      const iw = Math.min(x + w, x2 + w2) - Math.max(x, x2), ih = Math.min(y + h, y2 + h2) - Math.max(y, y2);
      if (iw <= 0 || ih <= 0) return true;
      const inter = iw * ih;
      return inter / (w * h + w2 * h2 - inter) <= iou;
    });
    if (ok) {
      keep.push(i);
      if (topK > 0 && keep.length >= topK) break;
    }
  }
  return keep;
}

export class HudModel {
  session: any;
  names = new Map<number, string>();
  device = "";
  constructor(public file: string, public imgsz = 1280) {}

  /** Starts the model on the GPU (DirectML); null when there's no GPU for it (OCR does the work). */
  static async load(file: string, allowCpu = false): Promise<HudModel | null> {
    if (!fs.existsSync(file)) return null;
    const ort = require("onnxruntime-node");
    const m = new HudModel(file);
    m.names = namesOf(file);
    for (const ep of allowCpu ? ["dml", "cpu"] : ["dml"]) {
      try {
        m.session = await ort.InferenceSession.create(file, { executionProviders: [ep], logSeverityLevel: 3 });
        m.device = ep;
        break;
      } catch {
        /* no such device here */
      }
    }
    if (!m.session) return null;
    await m.detect({ w: 1280, h: 720, c: 3, data: new Uint8Array(1280 * 720 * 3) });   // the GPU's start-up, now
    return m;
  }

  /** The frame scaled to fit imgsz and padded to a multiple of 32 with grey, as Ultralytics does. */
  letterbox(frame: Img): [Img, number, [number, number]] {
    const r = Math.min(this.imgsz / frame.h, this.imgsz / frame.w);
    const nw = Math.round(frame.w * r), nh = Math.round(frame.h * r);
    const dw = ((this.imgsz - nw) % STRIDE) / 2, dh = ((this.imgsz - nh) % STRIDE) / 2;
    const c = cv();
    const pyR = (x: number) => {
      const f = Math.floor(x), d = x - f;
      return d > 0.5 ? f + 1 : d < 0.5 ? f : f % 2 === 0 ? f : f + 1;
    };
    const [top, bottom, left, right] = [pyR(dh - 0.1), pyR(dh + 0.1), pyR(dw - 0.1), pyR(dw + 0.1)];
    const out = withMats([frame], (m) => {
      const a = new c.Mat(), b = new c.Mat();
      try {
        const src = nw !== frame.w || nh !== frame.h ? (c.resize(m, a, new c.Size(nw, nh), 0, 0, c.INTER_LINEAR), a) : m;
        c.copyMakeBorder(src, b, top, bottom, left, right, c.BORDER_CONSTANT, new c.Scalar(114, 114, 114, 0));
        return fromMat(b);
      } finally {
        a.delete();
        b.delete();
      }
    });
    return [out, r, [left, top]];
  }

  /** [class name, confidence, box in frame pixels], above each class's confidence. */
  async detect(frame: Img): Promise<Det[]> {
    const ort = require("onnxruntime-node");
    const [im, r, [px, py]] = this.letterbox(frame);
    const n = im.w * im.h, x = new Float32Array(3 * n);
    for (let i = 0; i < n; i++) {
      x[i] = im.data[i * 3 + 2] / 255;
      x[n + i] = im.data[i * 3 + 1] / 255;
      x[2 * n + i] = im.data[i * 3] / 255;
    }
    const res = await this.session.run({ [this.session.inputNames[0]]: new ort.Tensor("float32", x, [1, 3, im.h, im.w]) });
    const out = res[this.session.outputNames[0]];
    const [, rowsN, k] = out.dims as number[];
    const d = out.data as Float32Array;
    const nc = rowsN - 4, boxes: number[][] = [], best: number[] = [], cls: number[] = [];
    for (let j = 0; j < k; j++) {
      let c = 0, s = d[4 * k + j];
      for (let q = 1; q < nc; q++) if (d[(4 + q) * k + j] > s) [c, s] = [q, d[(4 + q) * k + j]];
      if (s > SLOT_CONF) {
        const cx = d[j], cy = d[k + j], bw = d[2 * k + j], bh = d[3 * k + j];
        boxes.push([cx - bw / 2, cy - bh / 2, bw, bh]);
        best.push(s);
        cls.push(c);
      }
    }
    if (!boxes.length) return [];
    // batched NMS: per class (OpenCV shifts each class's boxes apart)
    const keep: number[] = [];
    for (const c of [...new Set(cls)]) {
      const idx = cls.map((v, i) => (v === c ? i : -1)).filter((i) => i >= 0);
      for (const i of nms(idx.map((i) => boxes[i]), idx.map((i) => best[i]), SLOT_CONF, IOU, MAX_DET)) keep.push(idx[i]);
    }
    keep.sort((a, b) => best[b] - best[a]);
    const dets: Det[] = [];
    for (const i of keep.slice(0, MAX_DET)) {
      const [x0, y0, bw, bh] = boxes[i];
      const fx0 = (x0 - px) / r, fy0 = (y0 - py) / r, fx1 = fx0 + bw / r, fy1 = fy0 + bh / r;
      const cl = (v: number, m: number) => Math.min(Math.max(v, 0), m);
      const name = this.names.get(cls[i]) ?? String(cls[i]);
      if (best[i] < (name in SLOT ? SLOT_CONF : MIN_CONF)) continue;
      dets.push([name, best[i], [Math.trunc(cl(fx0, frame.w)), Math.trunc(cl(fy0, frame.h)), Math.trunc(cl(fx1, frame.w)), Math.trunc(cl(fy1, frame.h))]]);
    }
    return dets;
  }

  /** The reader's fields: popups, killfeed (E/A letters), kf_boxes. */
  async read(frame: Img): Promise<{ popups: string; killfeed: string; kf_boxes: string }> {
    const dets = await this.detect(frame);
    const pops = dets.filter((d) => d[0] in POPUP_LABEL).sort((a, b) => a[2][1] - b[2][1]);
    const feed = dets.filter((d) => d[0].startsWith("kf_")).sort((a, b) => a[2][1] - b[2][1]);
    return {
      popups: pops.map((d) => POPUP_LABEL[d[0]]).join("|"),
      killfeed: feed.map((d) => (d[0] === "kf_enemy_died" ? "E" : "A")).join(""),
      kf_boxes: encodeBoxes(feed.map((d) => [d[0] === "kf_enemy_died" ? "E" : "A", d[1], d[2][0] / frame.w, d[2][1] / frame.h, d[2][2] / frame.w, d[2][3] / frame.h])),
    };
  }
}
