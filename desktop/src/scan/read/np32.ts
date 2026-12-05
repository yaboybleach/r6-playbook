/**
 * NumPy's float32 arithmetic, to the bit: sums use NumPy's pairwise summation (8 accumulators in
 * blocks of up to 128, halves above that) with every step rounded to float32, and a mean is the
 * float32 sum divided in double precision, then rounded to float32 (np.mean on float32 arrays).
 */
const f = Math.fround;

export function sum32(a: ArrayLike<number>, start = 0, n = a.length - start): number {
  if (n < 8) {
    let res = 0;
    for (let i = 0; i < n; i++) res = f(res + a[start + i]);
    return res;
  }
  if (n <= 128) {
    const r = [0, 1, 2, 3, 4, 5, 6, 7].map((j) => f(a[start + j]));
    let i = 8;
    for (; i < n - (n % 8); i += 8) for (let j = 0; j < 8; j++) r[j] = f(r[j] + a[start + i + j]);
    let res = f(f(f(r[0] + r[1]) + f(r[2] + r[3])) + f(f(r[4] + r[5]) + f(r[6] + r[7])));
    for (; i < n; i++) res = f(res + a[start + i]);
    return res;
  }
  let n2 = Math.floor(n / 2);
  n2 -= n2 % 8;
  return f(sum32(a, start, n2) + sum32(a, start + n2, n - n2));
}

export const mean32 = (a: ArrayLike<number>) => f(sum32(a) / a.length);

/** Normalised cross-correlation as digits._ncc and lineup.classify_icon compute it in NumPy. */
export function ncc32(a: ArrayLike<number>, b: ArrayLike<number>): number {
  const n = a.length, ma = mean32(a), mb = mean32(b);
  const da = new Float32Array(n), db = new Float32Array(n), ab = new Float32Array(n), aa = new Float32Array(n), bb = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    da[i] = f(a[i] - ma);
    db[i] = f(b[i] - mb);
  }
  for (let i = 0; i < n; i++) {
    ab[i] = f(da[i] * db[i]);
    aa[i] = f(da[i] * da[i]);
    bb[i] = f(db[i] * db[i]);
  }
  const d = f(Math.sqrt(f(sum32(aa) * sum32(bb))));
  return d > 0 ? f(sum32(ab) / d) : 0.0;
}
