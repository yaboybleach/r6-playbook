/**
 * Pictures from the page (board screenshots, blueprints): decoded, resized to at most maxW wide
 * (Lanczos, like the Python app's PIL) and kept as JPEG quality 88. sharp decodes PNG, JPEG and WebP;
 * BMP (which its libvips doesn't read) is decoded here: uncompressed 24- and 32-bit, either way up.
 */
import sharp from "sharp";

function bmp(raw: Buffer): { data: Buffer; width: number; height: number; channels: 3 } | null {
  if (raw.length < 54 || raw.toString("latin1", 0, 2) !== "BM") return null;
  const off = raw.readUInt32LE(10), w = raw.readInt32LE(18), h0 = raw.readInt32LE(22), bpp = raw.readUInt16LE(28), comp = raw.readUInt32LE(30);
  if (w <= 0 || h0 === 0 || (bpp !== 24 && bpp !== 32) || (comp !== 0 && comp !== 3)) return null;
  const h = Math.abs(h0), bytes = bpp / 8, stride = Math.ceil((w * bytes) / 4) * 4;
  if (off + stride * h > raw.length) return null;
  const out = Buffer.alloc(w * h * 3);
  for (let y = 0; y < h; y++) {
    const row = off + (h0 > 0 ? h - 1 - y : y) * stride;
    for (let x = 0; x < w; x++) {
      const s = row + x * bytes, d = (y * w + x) * 3;
      out[d] = raw[s + 2];
      out[d + 1] = raw[s + 1];
      out[d + 2] = raw[s];
    }
  }
  return { data: out, width: w, height: h, channels: 3 };
}

/** Raw picture bytes -> {JPEG bytes, width, height}; throws when they aren't a picture. */
export async function toJpeg(raw: Buffer, maxW: number): Promise<{ data: Buffer; w: number; h: number }> {
  const b = bmp(raw);
  let img = b ? sharp(b.data, { raw: { width: b.width, height: b.height, channels: b.channels } }) : sharp(raw, { failOn: "error" });
  const meta = b ? { width: b.width, height: b.height } : await img.metadata();
  if (!meta.width || !meta.height) throw new Error("not a picture");
  img = img.removeAlpha();
  let [w, h] = [meta.width, meta.height];
  if (w > maxW) {
    h = Math.round((h * maxW) / w);
    w = maxW;
    img = img.resize(w, h, { kernel: "lanczos3", fit: "fill" });
  }
  const data = await img.jpeg({ quality: 88 }).toBuffer();
  return { data, w, h };
}
