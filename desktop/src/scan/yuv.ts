/**
 * Decoded video (I420: Y, U, V planes) to the BGR frames the readers see, byte for byte as the
 * Python scanner gets them (PyAV's to_ndarray("bgr24"), which is FFmpeg's swscale on x86): the
 * frame's own matrix (BT.709 when the video says so, else BT.601, swscale's default) and range,
 * chroma by nearest sample, and swscale's SIMD fixed-point arithmetic (13-bit coefficients, pmulhw:
 * the high 16 bits of each product, then saturation). Checked on every pixel of 1080p frames from the
 * recordings. H.264 decoding itself is exact in a conformant decoder.
 */
const r16 = (f: number) => Math.floor((f + 32768) / 65536);
const mulhi = (a: number, b: number) => Math.floor((a * b) / 65536);
// swscale's ff_yuv2rgb_coeffs: crv, cbu, cgu, cgv (16.16)
const INV: Record<string, number[]> = { bt709: [117489, 138438, 13975, 34925], bt601: [104597, 132201, 25675, 53279] };

/** The coefficients as swscale's yuv2rgb tables set them (ff_yuv2rgb_c_init_tables, x86 path). */
function coeffs(matrix: string, fullRange: boolean) {
  let [crv, cbu, cgu, cgv] = INV[matrix === "bt709" ? "bt709" : "bt601"];
  let cy = 65536, oy = 0;
  if (!fullRange) {
    cy = Math.floor((cy * 255) / 219);
    oy = 16 << 16;
  } else {
    [crv, cbu, cgu, cgv] = [crv, cbu, cgu, cgv].map((c) => Math.floor((c * 224) / 255));
  }
  return { yC: r16(cy * 8192), vrC: r16(crv * 8192), ubC: r16(cbu * 8192), ugC: r16(-cgu * 8192), vgC: r16(-cgv * 8192), yOff: r16(oy * 8) };
}

/** BGR bytes (w * h * 3) from I420 planes with the given row strides (cStep 2: NV12's interleaved
 * U and V, passed as the UV plane and the same plane one byte on). matrix: "bt709" or anything
 * else (BT.601); fullRange: the video's range. */
export function i420ToBgr(Y: Uint8Array, U: Uint8Array, V: Uint8Array, w: number, h: number, yStride = w, cStride = w >> 1, matrix = "bt709", fullRange = false, cStep = 1): Uint8Array {
  const k = coeffs(matrix, fullRange);
  const out = new Uint8Array(w * h * 3);
  const ub = new Int32Array(256), ug = new Int32Array(256), vg = new Int32Array(256), vr = new Int32Array(256), yy = new Int32Array(256);
  for (let i = 0; i < 256; i++) {
    const c = i * 8 - 1024;
    ub[i] = mulhi(c, k.ubC);
    ug[i] = mulhi(c, k.ugC);
    vg[i] = mulhi(c, k.vgC);
    vr[i] = mulhi(c, k.vrC);
    yy[i] = mulhi(i * 8 - k.yOff, k.yC); // signed: luma below 16 goes negative (psubsw)
  }
  for (let y = 0; y < h; y++) {
    const yRow = y * yStride, cRow = (y >> 1) * cStride;
    let o = y * w * 3;
    for (let x = 0; x < w; x++) {
      const c = cRow + (x >> 1) * cStep, l = yy[Y[yRow + x]], u = U[c], v = V[c];
      const b = l + ub[u], g = l + ug[u] + vg[v], r = l + vr[v];
      out[o++] = b < 0 ? 0 : b > 255 ? 255 : b;
      out[o++] = g < 0 ? 0 : g > 255 ? 255 : g;
      out[o++] = r < 0 ? 0 : r > 255 ? 255 : r;
    }
  }
  return out;
}
