/**
 * A video's length from its MP4 header (moov/mvhd), without a video library. Reads a few small
 * pieces of the file: the top-level boxes are walked by their sizes (the moov can be at the end,
 * after a multi-GB mdat), and the length is mvhd's duration / timescale. Fragmented files can have
 * 0 there: then the mvex/mehd fragment duration, else 0.
 */
import * as fs from "fs";

function readAt(fd: number, pos: number, n: number): Buffer {
  const b = Buffer.alloc(n);
  const got = fs.readSync(fd, b, 0, n, pos);
  return b.subarray(0, got);
}

function boxes(fd: number, start: number, end: number): { type: string; pos: number; size: number; head: number }[] {
  const out = [];
  let pos = start;
  while (pos + 8 <= end) {
    const h = readAt(fd, pos, 16);
    if (h.length < 8) break;
    let size = h.readUInt32BE(0), head = 8;
    const type = h.toString("latin1", 4, 8);
    if (size === 1) {
      if (h.length < 16) break;
      size = Number(h.readBigUInt64BE(8));
      head = 16;
    } else if (size === 0) size = end - pos;
    if (size < head) break;
    out.push({ type, pos, size, head });
    pos += size;
  }
  return out;
}

/** Seconds, or 0 when it can't be read. */
export function mp4Duration(file: string): number {
  let fd: number;
  try {
    fd = fs.openSync(file, "r");
  } catch {
    return 0;
  }
  try {
    const end = fs.fstatSync(fd).size;
    const moov = boxes(fd, 0, end).find((b) => b.type === "moov");
    if (!moov || moov.size > 64e6) return 0;
    const inner = boxes(fd, moov.pos + moov.head, moov.pos + moov.size);
    const mvhd = inner.find((b) => b.type === "mvhd");
    let seconds = 0;
    if (mvhd) {
      const b = readAt(fd, mvhd.pos + mvhd.head, 32);
      const v1 = b[0] === 1;
      const scale = v1 ? b.readUInt32BE(20) : b.readUInt32BE(12);
      const dur = v1 ? Number(b.readBigUInt64BE(24)) : b.readUInt32BE(16);
      if (scale) seconds = dur / scale;
      if (!seconds) {
        const mvex = inner.find((x) => x.type === "mvex");
        const mehd = mvex && boxes(fd, mvex.pos + mvex.head, mvex.pos + mvex.size).find((x) => x.type === "mehd");
        if (mehd && scale) {
          const m = readAt(fd, mehd.pos + mehd.head, 12);
          seconds = (m[0] === 1 ? Number(m.readBigUInt64BE(4)) : m.readUInt32BE(4)) / scale;
        }
      }
    }
    return seconds;
  } catch {
    return 0;
  } finally {
    fs.closeSync(fd);
  }
}
