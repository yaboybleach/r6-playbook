/**
 * Images for the frame readers: BGR bytes in rows (as OpenCV/NumPy hold a frame), crops, and
 * opencv.js (OpenCV 5.0 compiled to WebAssembly: the same code the Python scanner's cv2 runs) for
 * the operations where matching cv2 to the last bit matters (resizing, colour conversion,
 * connected components, template matching, optical flow).
 */
export interface Img { w: number; h: number; c: number; data: Uint8Array | Float32Array }

let cvMod: any = null;
/** opencv.js, loaded once (about a quarter second). */
export async function loadCv(): Promise<any> {
  if (cvMod) return cvMod;
  const m = require("@techstark/opencv-js");
  cvMod = m instanceof Promise ? await m : await new Promise((res) => (m.Mat ? res(m) : (m.onRuntimeInitialized = () => res(m))));
  return cvMod;
}
/** opencv.js once loaded (the readers call loadCv() before the first frame). */
export function cv(): any {
  if (!cvMod) throw new Error("opencv.js isn't loaded: await loadCv() first");
  return cvMod;
}

export const img = (w: number, h: number, c: number, data?: Uint8Array | Float32Array): Img => ({ w, h, c, data: data ?? new Uint8Array(w * h * c) });
export const size = (a: Img) => a.w * a.h * a.c;

/** frame[y0:y1, x0:x1] with NumPy's slicing rules (clamped; empty when it falls outside). */
export function crop(a: Img, x0: number, y0: number, x1: number, y1: number): Img {
  const cl = (v: number, n: number) => (v < 0 ? Math.max(0, n + v) : Math.min(v, n));
  x0 = cl(x0, a.w);
  x1 = cl(x1, a.w);
  y0 = cl(y0, a.h);
  y1 = cl(y1, a.h);
  const w = Math.max(0, x1 - x0), h = Math.max(0, y1 - y0);
  const out = img(w, h, a.c, a.data instanceof Float32Array ? new Float32Array(w * h * a.c) : new Uint8Array(w * h * a.c));
  for (let y = 0; y < h; y++) out.data.set(a.data.subarray(((y0 + y) * a.w + x0) * a.c, ((y0 + y) * a.w + x0 + w) * a.c), y * w * a.c);
  return out;
}
/** layout.crop: frame[max(0,y0):min(h,y1), max(0,x0):min(w,x1)]. */
export const cropBox = (a: Img, b: [number, number, number, number]) => crop(a, Math.max(0, b[0]), Math.max(0, b[1]), Math.min(a.w, b[2]), Math.min(a.h, b[3]));

/** An Img as an opencv.js Mat (the caller deletes it). */
export function toMat(a: Img): any {
  const c = cv();
  const t = a.data instanceof Float32Array ? (a.c === 1 ? c.CV_32FC1 : c.CV_32FC3) : a.c === 1 ? c.CV_8UC1 : c.CV_8UC3;
  const m = new c.Mat(a.h, a.w, t);
  if (a.data instanceof Float32Array) m.data32F.set(a.data);
  else m.data.set(a.data);
  return m;
}
export function fromMat(m: any): Img {
  const ch = m.channels(), f = m.type() === cv().CV_32FC1 || m.type() === cv().CV_32FC3;
  return img(m.cols, m.rows, ch, f ? new Float32Array(m.data32F) : new Uint8Array(m.data));
}
/** Run f on Mats made from the images, then free them. */
export function withMats<T>(imgs: Img[], f: (...m: any[]) => T): T {
  const ms = imgs.map(toMat);
  try {
    return f(...ms);
  } finally {
    for (const m of ms) m.delete();
  }
}

export function gray(a: Img): Img {
  if (a.c === 1) return a;
  return withMats([a], (m) => {
    const o = new (cv().Mat)();
    try {
      cv().cvtColor(m, o, cv().COLOR_BGR2GRAY);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}
export function hsv(a: Img): Img {
  return withMats([a], (m) => {
    const o = new (cv().Mat)();
    try {
      cv().cvtColor(m, o, cv().COLOR_BGR2HSV);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}
/** cv2.resize to (w, h) with an interpolation name. */
export function resize(a: Img, w: number, h: number, interp: "area" | "linear" | "cubic"): Img {
  const c = cv();
  return withMats([a], (m) => {
    const o = new c.Mat();
    try {
      c.resize(m, o, new c.Size(w, h), 0, 0, { area: c.INTER_AREA, linear: c.INTER_LINEAR, cubic: c.INTER_CUBIC }[interp]);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}
/** cv2.resize(a, None, fx, fy): the output size as OpenCV rounds it. */
export const resizeBy = (a: Img, fx: number, fy: number, interp: "area" | "linear" | "cubic") => resize(a, Math.round(a.w * fx), Math.round(a.h * fy), interp);

/** cv2.connectedComponentsWithStats(mask, 8): [n, stats rows of (x, y, w, h, area)]. */
export function components(mask: Img): [number, number[][]] {
  const c = cv();
  return withMats([mask], (m) => {
    const lab = new c.Mat(), st = new c.Mat(), ce = new c.Mat();
    try {
      const n = c.connectedComponentsWithStats(m, lab, st, ce, 8, c.CV_32S);
      const s = st.data32S, rows: number[][] = [];
      for (let i = 0; i < n; i++) rows.push([s[i * 5], s[i * 5 + 1], s[i * 5 + 2], s[i * 5 + 3], s[i * 5 + 4]]);
      return [n, rows];
    } finally {
      lab.delete();
      st.delete();
      ce.delete();
    }
  });
}
/** max of cv2.matchTemplate(image, template, TM_CCOEFF_NORMED), or the whole result. */
export function matchTemplate(image: Img, tpl: Img): Img {
  const c = cv();
  return withMats([image, tpl], (a, b) => {
    const o = new c.Mat();
    try {
      c.matchTemplate(a, b, o, c.TM_CCOEFF_NORMED);
      return fromMat(o);
    } finally {
      o.delete();
    }
  });
}
export const maxOf = (a: Img) => {
  let m = -Infinity;
  for (let i = 0; i < a.data.length; i++) if (a.data[i] > m) m = a.data[i];
  return m;
};

/** np.median (the mean of the two middle values for an even count). */
export function median(xs: ArrayLike<number>): number {
  const s = Float64Array.from(xs).sort();
  const n = s.length;
  if (!n) return NaN;
  return n % 2 ? s[(n - 1) >> 1] : (s[n / 2 - 1] + s[n / 2]) / 2;
}
export function mean(xs: ArrayLike<number>): number {
  let s = 0;
  for (let i = 0; i < xs.length; i++) s += xs[i];
  return xs.length ? s / xs.length : NaN;
}
