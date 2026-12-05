/**
 * Player motion from two frames 0.1 s apart: still, turning or moving (a port of
 * r6playbook/motion.py, a prototype the scoring uses for holds and re-frags). Corner points are
 * tracked between two shrunken frames (HUD and weapon masked), the pure rotation that best maps
 * them is fitted, and what it can't explain is the player moving.
 */
import { Img, cv, gray, img, median, resize, withMats } from "./cv";
import { Layout } from "./layout";

export const WIDTH = 320, STILL_FLOW = 0.6, MIN_POINTS = 25, VFOV = 90.0, MOVE_DIVERGENCE = 0.3, MOVE_PARALLAX = 4.8, MOTION_GAP = 0.1;
const VIEWMODEL = [[0.45, 0.55, 1.0, 1.0], [0.3, 0.7, 0.6, 1.0]];
const pyRound = (x: number) => {
  const f = Math.floor(x), d = x - f;
  return d > 0.5 ? f + 1 : d < 0.5 ? f : f % 2 === 0 ? f : f + 1;
};

export interface Motion { state: string; flow: number; parallax: number; divergence: number; points: number }

export function _mask(w: number, h: number, layout: Layout, fullW: number, fullH: number): Img {
  const m = img(w, h, 1);
  m.data.fill(255);
  const zero = (x0: number, y0: number, x1: number, y1: number) => {
    for (let y = Math.max(0, y0); y < Math.min(h, y1); y++) m.data.fill(0, y * w + Math.max(0, x0), y * w + Math.max(0, Math.min(w, x1)));
  };
  const sx = w / fullW, sy = h / fullH;
  for (const name of layout.elements) {
    const [x0, y0, x1, y1] = layout.box(name, fullW, fullH);
    zero(Math.max(0, Math.trunc(x0 * sx) - 2), Math.max(0, Math.trunc(y0 * sy) - 2), Math.trunc(x1 * sx) + 2, Math.trunc(y1 * sy) + 2);
  }
  for (const [fx0, fy0, fx1, fy1] of VIEWMODEL) zero(Math.trunc(fx0 * w), Math.trunc(fy0 * h), Math.trunc(fx1 * w), Math.trunc(fy1 * h));
  zero(0, 0, w, Math.trunc(0.1 * h));
  return m;
}

const small = (frame: Img) => resize(gray(frame), WIDTH, pyRound((frame.h * WIDTH) / frame.w), "area");

/** OpenCV's goodFeaturesToTrack (Shi-Tomasi, blockSize 3, Sobel 3), as its source does it. */
export function goodFeatures(a: Img, maxCorners: number, quality: number, minDistance: number, m: Img): [number, number][] {
  const c = cv();
  const eig = withMats([a], (src) => {
    const o = new c.Mat();
    try {
      c.cornerMinEigenVal(src, o, 3, 3);
      return Float32Array.from(o.data32F);
    } finally {
      o.delete();
    }
  });
  const { w, h } = a;
  let maxVal = 0;
  for (let i = 0; i < eig.length; i++) if (m.data[i] && eig[i] > maxVal) maxVal = eig[i];
  const thr = maxVal * quality;
  for (let i = 0; i < eig.length; i++) if (!(eig[i] > thr)) eig[i] = 0;
  // 3 x 3 dilation (the border replicated, as dilate's default border does for a maximum)
  const at = (x: number, y: number) => eig[Math.min(h - 1, Math.max(0, y)) * w + Math.min(w - 1, Math.max(0, x))];
  const cand: number[] = [];
  for (let y = 1; y < h - 1; y++)
    for (let x = 1; x < w - 1; x++) {
      const v = eig[y * w + x];
      if (v === 0 || !m.data[y * w + x]) continue;
      let mx = v;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) mx = Math.max(mx, at(x + dx, y + dy));
      if (v === mx) cand.push(y * w + x);
    }
  // strongest first; on a tie the later pixel (higher address) first
  cand.sort((p, q) => eig[q] - eig[p] || q - p);
  const cell = pyRound(minDistance), gw = Math.floor((w + cell - 1) / cell), gh = Math.floor((h + cell - 1) / cell);
  const grid: [number, number][][] = Array.from({ length: gw * gh }, () => []);
  const md2 = minDistance * minDistance, out: [number, number][] = [];
  for (const p of cand) {
    const y = Math.floor(p / w), x = p - y * w, xc = Math.floor(x / cell), yc = Math.floor(y / cell);
    let good = true;
    for (let yy = Math.max(0, yc - 1); good && yy <= Math.min(gh - 1, yc + 1); yy++)
      for (let xx = Math.max(0, xc - 1); good && xx <= Math.min(gw - 1, xc + 1); xx++)
        for (const [qx, qy] of grid[yy * gw + xx]) {
          const dx = Math.fround(x - qx), dy = Math.fround(y - qy);
          if (Math.fround(Math.fround(dx * dx) + Math.fround(dy * dy)) < md2) {
            good = false;
            break;
          }
        }
    if (good) {
      grid[yc * gw + xc].push([x, y]);
      out.push([x, y]);
      if (maxCorners > 0 && out.length === maxCorners) break;
    }
  }
  return out;
}

/** Pyramidal Lucas-Kanade (opencv.js): [new points, status]. */
function flowLK(a: Img, b: Img, pts: [number, number][]): [[number, number][], number[]] {
  const c = cv();
  return withMats([a, b], (ma, mb) => {
    const p0 = c.matFromArray(pts.length, 1, c.CV_32FC2, pts.flat()), p1 = new c.Mat(), st = new c.Mat(), err = new c.Mat();
    try {
      c.calcOpticalFlowPyrLK(ma, mb, p0, p1, st, err, new c.Size(15, 15), 3, new c.TermCriteria(c.TermCriteria_COUNT + c.TermCriteria_EPS, 30, 0.01));
      const d = p1.data32F, s = st.data;
      return [pts.map((_, i) => [d[i * 2], d[i * 2 + 1]] as [number, number]), Array.from(s)];
    } finally {
      p0.delete();
      p1.delete();
      st.delete();
      err.delete();
    }
  });
}

/** Matched points in shrunken-frame pixels, forward-backward checked; null with too little texture. */
export function trackedPoints(fa: Img, fb: Img, layout: Layout): [[number, number][], [number, number][], [number, number]] | null {
  const a = small(fa), b = small(fb);
  const p0 = goodFeatures(a, 200, 0.01, 6, _mask(a.w, a.h, layout, fa.w, fa.h));
  if (p0.length < MIN_POINTS) return null;
  const [p1, st] = flowLK(a, b, p0);
  const [back, st2] = flowLK(b, a, p1);
  const keep = p0.map((p, i) => st[i] === 1 && st2[i] === 1 && Math.hypot(back[i][0] - p[0], back[i][1] - p[1]) < 1.0);
  const q0 = p0.filter((_, i) => keep[i]), q1 = p1.filter((_, i) => keep[i]);
  return q0.length >= MIN_POINTS ? [q0, q1, [a.h, a.w]] : null;
}

type V3 = [number, number, number];
function rays(p: [number, number][], [h, w]: [number, number], focal: number, stretch: number): V3[] {
  return p.map(([px, py]) => {
    const x = (px - w / 2) / stretch, y = py - h / 2, n = Math.hypot(x, y, focal);
    return [x / n, y / n, focal / n];
  });
}

/** The 3 x 3 rotation R with R u0 ~ u1 (Kabsch, via the SVD of H = u0^T u1). */
function kabsch(u0: V3[], u1: V3[]): number[][] {
  const H = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (let k = 0; k < u0.length; k++) for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) H[i][j] += u0[k][i] * u1[k][j];
  // SVD of H through the eigenvectors of H^T H (Jacobi), then U from H V / s
  const A = [0, 1, 2].map((i) => [0, 1, 2].map((j) => H[0][i] * H[0][j] + H[1][i] * H[1][j] + H[2][i] * H[2][j]));
  const V = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  for (let sweep = 0; sweep < 60; sweep++) {
    let off = 0;
    for (let p = 0; p < 3; p++) for (let q = p + 1; q < 3; q++) off += A[p][q] * A[p][q];
    if (off < 1e-30) break;
    for (let p = 0; p < 3; p++)
      for (let q = p + 1; q < 3; q++) {
        if (Math.abs(A[p][q]) < 1e-300) continue;
        const theta = (A[q][q] - A[p][p]) / (2 * A[p][q]);
        const t = Math.sign(theta || 1) / (Math.abs(theta) + Math.sqrt(theta * theta + 1)), c = 1 / Math.sqrt(t * t + 1), s = t * c;
        for (let k = 0; k < 3; k++) {
          const akp = A[k][p], akq = A[k][q];
          A[k][p] = c * akp - s * akq;
          A[k][q] = s * akp + c * akq;
        }
        for (let k = 0; k < 3; k++) {
          const apk = A[p][k], aqk = A[q][k];
          A[p][k] = c * apk - s * aqk;
          A[q][k] = s * apk + c * aqk;
        }
        for (let k = 0; k < 3; k++) {
          const vkp = V[k][p], vkq = V[k][q];
          V[k][p] = c * vkp - s * vkq;
          V[k][q] = s * vkp + c * vkq;
        }
      }
  }
  const order = [0, 1, 2].sort((i, j) => A[j][j] - A[i][i]);
  const Vs = [0, 1, 2].map((r) => order.map((c) => V[r][c]));
  const sv = order.map((c) => Math.sqrt(Math.max(0, A[c][c])));
  const U = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
  for (let c = 0; c < 2; c++) for (let r = 0; r < 3; r++) U[r][c] = sv[c] > 1e-300 ? (H[r][0] * Vs[0][c] + H[r][1] * Vs[1][c] + H[r][2] * Vs[2][c]) / sv[c] : 0;
  // the third column: orthogonal to the first two (keeps U a rotation-or-reflection like LAPACK's)
  const c0 = [U[0][0], U[1][0], U[2][0]], c1 = [U[0][1], U[1][1], U[2][1]];
  let u2 = [c0[1] * c1[2] - c0[2] * c1[1], c0[2] * c1[0] - c0[0] * c1[2], c0[0] * c1[1] - c0[1] * c1[0]];
  if (sv[2] > 1e-12) {
    const hv = [0, 1, 2].map((r) => (H[r][0] * Vs[0][2] + H[r][1] * Vs[1][2] + H[r][2] * Vs[2][2]) / sv[2]);
    if (hv[0] * u2[0] + hv[1] * u2[1] + hv[2] * u2[2] < 0) u2 = u2.map((x) => -x);
  }
  for (let r = 0; r < 3; r++) U[r][2] = u2[r];
  // R = V D U^T with D = diag(1, 1, sign(det(V U^T)))
  const VUt = [0, 1, 2].map((i) => [0, 1, 2].map((j) => Vs[i][0] * U[j][0] + Vs[i][1] * U[j][1] + Vs[i][2] * U[j][2]));
  const det = VUt[0][0] * (VUt[1][1] * VUt[2][2] - VUt[1][2] * VUt[2][1]) - VUt[0][1] * (VUt[1][0] * VUt[2][2] - VUt[1][2] * VUt[2][0]) + VUt[0][2] * (VUt[1][0] * VUt[2][1] - VUt[1][1] * VUt[2][0]);
  const D = [1, 1, Math.sign(det) || 0];
  return [0, 1, 2].map((i) => [0, 1, 2].map((j) => Vs[i][0] * D[0] * U[j][0] + Vs[i][1] * D[1] * U[j][1] + Vs[i][2] * D[2] * U[j][2]));
}

const rotate = (R: number[][], u: V3): V3 => [R[0][0] * u[0] + R[0][1] * u[1] + R[0][2] * u[2], R[1][0] * u[0] + R[1][1] * u[1] + R[1][2] * u[2], R[2][0] * u[0] + R[2][1] * u[1] + R[2][2] * u[2]];

/** The rotation, refit on the best `keep` share of points; [R, per-point angular error]. */
function fitRotation(u0: V3[], u1: V3[], keep = 0.7, rounds = 3): [number[][], number[]] {
  let idx = u0.map((_, i) => i), R: number[][] = [], err: number[] = [];
  for (let k = 0; k < rounds; k++) {
    R = kabsch(idx.map((i) => u0[i]), idx.map((i) => u1[i]));
    err = u0.map((u, i) => {
      const r = rotate(R, u), d = r[0] * u1[i][0] + r[1] * u1[i][1] + r[2] * u1[i][2];
      return Math.acos(Math.min(1, Math.max(-1, d)));
    });
    idx = err.map((e, i) => [e, i]).sort((a, b) => a[0] - b[0]).slice(0, Math.max(MIN_POINTS, Math.trunc(err.length * keep))).map(([, i]) => i);
  }
  return [R, err];
}

/** np.percentile with linear interpolation. */
function percentile(xs: number[], q: number): number {
  const s = [...xs].sort((a, b) => a - b), pos = ((s.length - 1) * q) / 100, lo = Math.floor(pos), hi = Math.ceil(pos);
  return s[lo] + (s[hi] - s[lo]) * (pos - lo);
}

/** Still / turning / moving for two frames about 0.1 s apart. */
export function estimate(fa: Img, fb: Img, layout: Layout): Motion {
  const tp = trackedPoints(fa, fb, layout);
  if (!tp) return { state: "unclear", flow: 0, parallax: 0, divergence: 0, points: 0 };
  const [p0, p1, shape] = tp;
  const flow = median(p0.map((p, i) => Math.hypot(p1[i][0] - p[0], p1[i][1] - p[1])));
  if (flow < STILL_FLOW) return { state: "still", flow, parallax: 0, divergence: 0, points: p0.length };
  const [h, w] = shape, focal = h / 2 / Math.tan((VFOV * Math.PI) / 180 / 2);
  const u0 = rays(p0, shape, focal, layout.stretch), u1 = rays(p1, shape, focal, layout.stretch);
  const [R, err] = fitRotation(u0, u1);
  const div = p0.map((p, i) => {
    const ur = rotate(R, u0[i]);
    const pred = [(ur[0] / ur[2]) * focal * layout.stretch + w / 2, (ur[1] / ur[2]) * focal + h / 2];
    const ox = p[0] - w / 2, oy = p[1] - h / 2, n = Math.hypot(ox, oy) + 1e-6;
    return (p1[i][0] - pred[0]) * (ox / n) + (p1[i][1] - pred[1]) * (oy / n);
  });
  const divergence = median(div), parallax = percentile(err, 90) * focal;
  return { state: divergence > MOVE_DIVERGENCE || parallax > MOVE_PARALLAX ? "moving" : "turning", flow, parallax, divergence, points: p0.length };
}
