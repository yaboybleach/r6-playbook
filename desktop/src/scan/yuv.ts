/**
 * Decoded video (I420: Y, U, V planes) to the BGR frames the readers see, byte for byte as the
 * Python scanner gets them (PyAV's to_ndarray("bgr24"), which is FFmpeg's swscale on x86): BT.709,
 * limited range, chroma by nearest sample, and swscale's SIMD fixed-point arithmetic (13-bit
 * coefficients, pmulhw: the high 16 bits of each product, then saturation). Checked on every pixel
 * of 1080p frames from the recordings: identical. H.264 decoding itself is exact in any decoder.
 */
const r16 = (f: number) => Math.floor((f + 32768) / 65536);
const CY = Math.floor((65536 * 255) / 219);
const INV709 = [117489, 138438, 13975, 34925];
const Y_C = r16(CY * 8192), VR_C = r16(INV709[0] * 8192), UB_C = r16(INV709[1] * 8192), UG_C = r16(-INV709[2] * 8192), VG_C = r16(-INV709[3] * 8192);
const Y_OFF = r16((16 << 16) * 8);
const mulhi = (a: number, b: number) => Math.floor((a * b) / 65536);

/** BGR bytes (w * h * 3) from I420 planes with the given row strides. */
export function i420ToBgr(Y: Uint8Array, U: Uint8Array, V: Uint8Array, w: number, h: number, yStride = w, cStride = w >> 1): Uint8Array {
  const out = new Uint8Array(w * h * 3);
  // the chroma terms only depend on (U, V): tabulate them once
  const ub = new Int32Array(256), ug = new Int32Array(256), vg = new Int32Array(256), vr = new Int32Array(256), yy = new Int32Array(256);
  for (let i = 0; i < 256; i++) {
    const c = i * 8 - 1024;
    ub[i] = mulhi(c, UB_C);
    ug[i] = mulhi(c, UG_C);
    vg[i] = mulhi(c, VG_C);
    vr[i] = mulhi(c, VR_C);
    yy[i] = mulhi(Math.max(0, i * 8 - Y_OFF), Y_C);
  }
  for (let y = 0; y < h; y++) {
    const yRow = y * yStride, cRow = (y >> 1) * cStride;
    let o = y * w * 3;
    for (let x = 0; x < w; x++) {
      const l = yy[Y[yRow + x]], u = U[cRow + (x >> 1)], v = V[cRow + (x >> 1)];
      const b = l + ub[u], g = l + ug[u] + vg[v], r = l + vr[v];
      out[o++] = b < 0 ? 0 : b > 255 ? 255 : b;
      out[o++] = g < 0 ? 0 : g > 255 ? 255 : g;
      out[o++] = r < 0 ? 0 : r > 255 ? 255 : r;
    }
  }
  return out;
}
