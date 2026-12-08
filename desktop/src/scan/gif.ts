/**
 * A GIF of a play for Share (docs/plan_share.md): start..end s of a recording at 10 frames a second,
 * 480 px wide, 128 colours, no sound. About 3.5 MB for 15 s (measured on a 1080p recording,
 * 2026-12-07; 256 colours made it three times bigger). Runs in a scanner window (worker.ts), where
 * the video decoder is.
 *
 * sharp writes one frame at a time as a GIF; the frames' palettes and image data are then put
 * together into one looping animation, each frame with its own (local) palette.
 */
import * as fs from "fs";
import * as path from "path";
import { VideoFrames } from "./video";

export const GIF = { width: 480, fps: 10, colours: 128, maxS: 15 };

interface Frame { pal: Buffer; bits: number; data: Buffer; w: number; h: number }

/** A one-frame GIF -> its palette and its image (LZW) data. */
export function gifFrame(g: Buffer): Frame {
  if (g.toString("latin1", 0, 3) !== "GIF") throw new Error("not a GIF");
  let p = 6;
  const flags = g[p + 4], gctBits = flags & 7, gctSize = flags & 0x80 ? 3 * (1 << (gctBits + 1)) : 0;
  p += 7;
  let pal = g.subarray(p, p + gctSize), bits = gctBits;
  p += gctSize;
  while (g[p] === 0x21) {
    p += 2; // extension: label, then sub-blocks
    while (g[p]) p += g[p] + 1;
    p++;
  }
  if (g[p] !== 0x2c) throw new Error("no image in the GIF");
  const w = g.readUInt16LE(p + 5), h = g.readUInt16LE(p + 7), lflags = g[p + 9];
  p += 10;
  if (lflags & 0x80) {
    bits = lflags & 7;
    const n = 3 * (1 << (bits + 1));
    pal = g.subarray(p, p + n);
    p += n;
  }
  const start = p;
  p++; // LZW minimum code size
  while (g[p]) p += g[p] + 1;
  p++;
  return { pal, bits, data: g.subarray(start, p), w, h };
}

/** Frames -> one looping GIF; delay in 1/100 s. */
export function joinGif(frames: Frame[], delayCs: number): Buffer {
  const w = Math.max(...frames.map((f) => f.w)), h = Math.max(...frames.map((f) => f.h));
  const out: Buffer[] = [Buffer.from("GIF89a")];
  const lsd = Buffer.alloc(7);
  lsd.writeUInt16LE(w, 0);
  lsd.writeUInt16LE(h, 2);
  out.push(lsd, Buffer.from([0x21, 0xff, 0x0b, ...Buffer.from("NETSCAPE2.0"), 3, 1, 0, 0, 0]));
  for (const f of frames) {
    out.push(Buffer.from([0x21, 0xf9, 4, 0, delayCs & 255, delayCs >> 8, 0, 0]));
    const id = Buffer.alloc(10);
    id[0] = 0x2c;
    id.writeUInt16LE(f.w, 5);
    id.writeUInt16LE(f.h, 7);
    id[9] = 0x80 | f.bits;
    out.push(id, f.pal, f.data);
  }
  out.push(Buffer.from([0x3b]));
  return Buffer.concat(out);
}

/** The part of a play to show: 6 s of lead-up, the fight, 3 s after; at most 15 s, keeping the end. */
export function clipSpan(fightStart: number, fightEnd: number | null): [number, number] {
  const end = (fightEnd ?? fightStart) + 3;
  return [Math.max(0, fightStart - 6, end - GIF.maxS), end];
}

export async function playGif(video: string, start: number, end: number, out: string): Promise<boolean> {
  const sharp = require("sharp");
  const src = new VideoFrames(video);
  const frames: Frame[] = [];
  try {
    for (let t = start; t < end; t += 1 / GIF.fps) {
      const f = await src.at(t);
      if (!f) break;
      const rgb = Buffer.alloc(f.w * f.h * 3); // BGR to RGB
      for (let i = 0; i < rgb.length; i += 3) {
        rgb[i] = f.data[i + 2];
        rgb[i + 1] = f.data[i + 1];
        rgb[i + 2] = f.data[i];
      }
      const g: Buffer = await sharp(rgb, { raw: { width: f.w, height: f.h, channels: 3 } })
        .resize(GIF.width)
        .gif({ colours: GIF.colours, effort: 7, dither: 0 })
        .toBuffer();
      frames.push(gifFrame(g));
    }
  } finally {
    src.close();
  }
  if (!frames.length) return false;
  fs.mkdirSync(path.dirname(out), { recursive: true });
  fs.writeFileSync(out + ".tmp", joinGif(frames, Math.round(100 / GIF.fps)));
  fs.renameSync(out + ".tmp", out);
  return true;
}
