/**
 * The colour description in an H.264 stream's sequence parameter set (VUI): the matrix and range
 * FFmpeg converts frames with. Chromium's WebCodecs reports BT.709 for every HD frame whatever the
 * stream says, so the scanner reads the stream's own header (from the MP4's avcC box).
 */
class Bits {
  pos = 0;
  constructor(private b: Uint8Array) {}
  bit(): number {
    const v = (this.b[this.pos >> 3] >> (7 - (this.pos & 7))) & 1;
    this.pos++;
    return v;
  }
  bits(n: number): number {
    let v = 0;
    for (let i = 0; i < n; i++) v = v * 2 + this.bit();
    return v;
  }
  ue(): number {
    let z = 0;
    while (!this.bit() && z < 32) z++;
    return (2 ** z - 1) + this.bits(z);
  }
  se(): number {
    const k = this.ue();
    return k & 1 ? (k + 1) / 2 : -(k / 2);
  }
}

/** The NAL unit's payload with emulation-prevention bytes (00 00 03) removed. */
function rbsp(nal: Uint8Array): Uint8Array {
  const out: number[] = [];
  for (let i = 0; i < nal.length; i++) {
    if (i >= 2 && nal[i] === 3 && nal[i - 1] === 0 && nal[i - 2] === 0) continue;
    out.push(nal[i]);
  }
  return Uint8Array.from(out);
}

function skipScalingList(b: Bits, size: number): void {
  let last = 8, next = 8;
  for (let j = 0; j < size; j++) {
    if (next !== 0) next = (last + b.se() + 256) % 256;
    last = next === 0 ? last : next;
  }
}

/** {matrix (H.264 matrix_coefficients, 2 = unspecified), fullRange} of an avcC box's first SPS. */
export function avcColor(avcc: Uint8Array | undefined): { matrix: number; fullRange: boolean } {
  const none = { matrix: 2, fullRange: false };
  if (!avcc || avcc.length < 8 || (avcc[5] & 31) < 1) return none;
  const len = (avcc[6] << 8) | avcc[7];
  const b = new Bits(rbsp(avcc.subarray(9, 8 + len)));   // after the 1-byte NAL header
  try {
    const profile = b.bits(8);
    b.bits(16); // constraint flags, level
    b.ue(); // seq_parameter_set_id
    if ([100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135].includes(profile)) {
      const chroma = b.ue();
      if (chroma === 3) b.bit();
      b.ue();
      b.ue();
      b.bit();
      if (b.bit()) for (let i = 0; i < (chroma !== 3 ? 8 : 12); i++) if (b.bit()) skipScalingList(b, i < 6 ? 16 : 64);
    }
    b.ue(); // log2_max_frame_num
    const poc = b.ue();
    if (poc === 0) b.ue();
    else if (poc === 1) {
      b.bit();
      b.se();
      b.se();
      const n = b.ue();
      for (let i = 0; i < n; i++) b.se();
    }
    b.ue(); // max_num_ref_frames
    b.bit();
    b.ue();
    b.ue(); // width, height in macroblocks
    if (!b.bit()) b.bit(); // frame_mbs_only, mb_adaptive
    b.bit(); // direct_8x8
    if (b.bit()) for (let i = 0; i < 4; i++) b.ue(); // cropping
    if (!b.bit()) return none; // no VUI
    if (b.bit()) if (b.bits(8) === 255) b.bits(32); // aspect ratio
    if (b.bit()) b.bit(); // overscan
    if (!b.bit()) return none; // no video signal type
    b.bits(3); // video_format
    const fullRange = Boolean(b.bit());
    if (!b.bit()) return { matrix: 2, fullRange };
    b.bits(8);
    b.bits(8); // primaries, transfer
    return { matrix: b.bits(8), fullRange };
  } catch {
    return none;
  }
}
