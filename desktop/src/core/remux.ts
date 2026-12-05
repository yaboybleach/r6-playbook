/**
 * Fragmented MP4 recordings -> ordinary MP4 (a port of r6playbook/remux.py, without FFmpeg).
 *
 * Overwolf's recorder writes fragmented MP4 (a crash still leaves a playable file), which has no
 * index: the app's player can't seek it over byte ranges, and the scanner needs the sample table.
 * Once a recording is saved its samples are copied, unchanged and in file order, into an MP4 whose
 * index (moov, with full sample tables) comes first ("faststart"); the new file then takes the old
 * one's place. Every track is kept (the video and all four audio tracks).
 */
import * as fs from "fs";
import * as path from "path";

interface Box { type: string; start: number; size: number; head: number }
interface Run { offset: number; sizes: number[]; durations: number[]; flags: number[]; cts: number[] }
interface Track {
  id: number;
  trak: Buffer; // the moov's trak box as it was
  timescale: number;
  handler: string;
  trex: { duration: number; size: number; flags: number };
  runs: Run[];
}

const SYNC = (flags: number) => (flags & 0x10000) === 0; // sample_is_non_sync_sample unset

/** The file's boxes one level down, from start to end (reads only the headers). */
function boxesAt(fd: number, start: number, end: number): Box[] {
  const out: Box[] = [], h = Buffer.alloc(16);
  let pos = start;
  while (pos + 8 <= end) {
    if (fs.readSync(fd, h, 0, 16, pos) < 8) break;
    let size = h.readUInt32BE(0), head = 8;
    const type = h.toString("latin1", 4, 8);
    if (size === 1) {
      size = Number(h.readBigUInt64BE(8));
      head = 16;
    } else if (size === 0) size = end - pos; // to the end of the file
    if (size < head) break;
    out.push({ type, start: pos, size, head });
    pos += size;
  }
  return out;
}

/** The boxes inside a box held in memory. */
function children(b: Buffer, from = 8, to = b.length): Box[] {
  const out: Box[] = [];
  let pos = from;
  while (pos + 8 <= to) {
    let size = b.readUInt32BE(pos), head = 8;
    if (size === 1) {
      size = Number(b.readBigUInt64BE(pos + 8));
      head = 16;
    } else if (size === 0) size = to - pos;
    if (size < head || pos + size > to) break;
    out.push({ type: b.toString("latin1", pos + 4, pos + 8), start: pos, size, head });
    pos += size;
  }
  return out;
}
const child = (b: Buffer, type: string, from = 8, to = b.length) => children(b, from, to).find((x) => x.type === type);
const sub = (b: Buffer, x: Box) => b.subarray(x.start, x.start + x.size);

/** True when the file's first top-level boxes include a movie fragment (moof). */
export function isFragmented(file: string, look = 8): boolean {
  let fd: number;
  try {
    fd = fs.openSync(file, "r");
  } catch {
    return false;
  }
  try {
    const size = fs.fstatSync(fd).size;
    return boxesAt(fd, 0, size).slice(0, look).some((b) => b.type === "moof");
  } finally {
    fs.closeSync(fd);
  }
}

function box(type: string, ...parts: Buffer[]): Buffer {
  const body = Buffer.concat(parts);
  const h = Buffer.alloc(8);
  h.writeUInt32BE(8 + body.length, 0);
  h.write(type, 4, "latin1");
  return Buffer.concat([h, body]);
}
function full(type: string, version: number, flags: number, body: Buffer): Buffer {
  const vf = Buffer.alloc(4);
  vf.writeUInt32BE(((version & 0xff) << 24) | (flags & 0xffffff), 0);
  return box(type, vf, body);
}
function u32s(values: number[]): Buffer {
  const b = Buffer.alloc(4 * values.length);
  values.forEach((v, i) => b.writeUInt32BE(v >>> 0, 4 * i));
  return b;
}

/** The sample tables of one track, chunk offsets from base (where its first chunk will be). */
function stbl(t: Track, stsd: Buffer, chunkOffsets: number[]): Buffer {
  const runs = t.runs.filter((r) => r.sizes.length);
  const sizes = runs.flatMap((r) => r.sizes), durs = runs.flatMap((r) => r.durations), flags = runs.flatMap((r) => r.flags), cts = runs.flatMap((r) => r.cts);
  const n = sizes.length;
  // stts: runs of equal durations
  const stts: number[] = [];
  for (const d of durs) {
    if (stts.length && stts[stts.length - 1] === d) stts[stts.length - 2]++;
    else stts.push(1, d);
  }
  const parts = [stsd, full("stts", 0, 0, Buffer.concat([u32s([stts.length / 2]), u32s(stts)]))];
  // ctts (version 1: offsets may be negative) when any sample's composition time differs
  if (cts.some((c) => c !== 0)) {
    const ct: number[] = [];
    for (const c of cts) {
      if (ct.length && ct[ct.length - 1] === c) ct[ct.length - 2]++;
      else ct.push(1, c);
    }
    const b = Buffer.alloc(4 + 4 * ct.length);
    b.writeUInt32BE(ct.length / 2, 0);
    for (let i = 0; i < ct.length; i += 2) {
      b.writeUInt32BE(ct[i], 4 + 4 * i);
      b.writeInt32BE(ct[i + 1], 8 + 4 * i);
    }
    parts.push(full("ctts", cts.some((c) => c < 0) ? 1 : 0, 0, b));
  }
  // stss: only when some samples aren't sync samples (audio: all are)
  const sync = flags.map((f, i) => (SYNC(f) ? i + 1 : 0)).filter(Boolean);
  if (sync.length !== n) parts.push(full("stss", 0, 0, Buffer.concat([u32s([sync.length]), u32s(sync)])));
  // stsc: one chunk per run; entries only where the samples-per-chunk changes
  const stsc: number[] = [];
  runs.forEach((r, i) => {
    if (!stsc.length || stsc[stsc.length - 2] !== r.sizes.length) stsc.push(i + 1, r.sizes.length, 1);
  });
  parts.push(full("stsc", 0, 0, Buffer.concat([u32s([stsc.length / 3]), u32s(stsc)])));
  parts.push(full("stsz", 0, 0, Buffer.concat([u32s([0, n]), u32s(sizes)])));
  const co = Buffer.alloc(4 + 8 * chunkOffsets.length);
  co.writeUInt32BE(chunkOffsets.length, 0);
  chunkOffsets.forEach((o, i) => co.writeBigUInt64BE(BigInt(o), 4 + 8 * i));
  parts.push(full("co64", 0, 0, co));
  return box("stbl", ...parts);
}

/** A box with its duration field set (mvhd, tkhd, mdhd: version 0 or 1). */
function withDuration(b: Buffer, type: string, duration: number): Buffer {
  const out = Buffer.from(b);
  const v = out[8];
  // mvhd/mdhd: [created, modified, timescale, duration]; tkhd: [created, modified, id, reserved, duration]
  const at = type === "tkhd" ? (v === 1 ? 12 + 8 + 8 + 4 + 4 : 12 + 4 + 4 + 4 + 4) : v === 1 ? 12 + 8 + 8 + 4 : 12 + 4 + 4 + 4;
  if (v === 1) out.writeBigUInt64BE(BigInt(Math.round(duration)), at);
  else out.writeUInt32BE(Math.min(0xffffffff, Math.round(duration)), at);
  return out;
}

/** Reads a fragmented file's moov and every fragment's sample runs. */
function readFragments(fd: number, size: number): { ftyp: Buffer | null; moov: Buffer; tracks: Map<number, Track>; movieScale: number } {
  const top = boxesAt(fd, 0, size);
  const read = (b: Box) => {
    const buf = Buffer.alloc(b.size);
    fs.readSync(fd, buf, 0, b.size, b.start);
    return buf;
  };
  const ftypBox = top.find((b) => b.type === "ftyp"), moovBox = top.find((b) => b.type === "moov");
  if (!moovBox) throw new Error("no moov box: not an MP4 the recorder finished starting");
  const moov = read(moovBox);
  const mvhd = sub(moov, child(moov, "mvhd")!);
  const movieScale = mvhd[8] === 1 ? mvhd.readUInt32BE(12 + 16) : mvhd.readUInt32BE(12 + 8);
  const trex = new Map<number, Track["trex"]>();
  const mvex = child(moov, "mvex");
  if (mvex) {
    for (const x of children(moov, mvex.start + 8, mvex.start + mvex.size).filter((c) => c.type === "trex")) {
      const o = x.start + 12;
      trex.set(moov.readUInt32BE(o), { duration: moov.readUInt32BE(o + 8), size: moov.readUInt32BE(o + 12), flags: moov.readUInt32BE(o + 16) });
    }
  }
  const tracks = new Map<number, Track>();
  for (const tb of children(moov).filter((c) => c.type === "trak")) {
    const trak = sub(moov, tb);
    const tkhd = sub(trak, child(trak, "tkhd")!);
    const id = tkhd.readUInt32BE(tkhd[8] === 1 ? 12 + 16 : 12 + 8);
    const mdia = child(trak, "mdia")!;
    const mdhd = sub(trak, child(trak, "mdhd", mdia.start + 8, mdia.start + mdia.size)!);
    const hdlr = sub(trak, child(trak, "hdlr", mdia.start + 8, mdia.start + mdia.size)!);
    tracks.set(id, {
      id, trak, timescale: mdhd[8] === 1 ? mdhd.readUInt32BE(12 + 16) : mdhd.readUInt32BE(12 + 8), handler: hdlr.toString("latin1", 16, 20),
      trex: trex.get(id) || { duration: 0, size: 0, flags: 0 }, runs: [],
    });
  }
  for (const mb of top.filter((b) => b.type === "moof")) {
    const moof = read(mb);
    for (const tf of children(moof).filter((c) => c.type === "traf")) {
      const traf = sub(moof, tf);
      const th = child(traf, "tfhd")!;
      let o = th.start + 8;
      const tflags = traf.readUInt32BE(o) & 0xffffff;
      const t = tracks.get(traf.readUInt32BE(o + 4));
      if (!t) continue;
      o += 8;
      let base = mb.start; // default-base-is-moof (and the usual default for the first traf)
      if (tflags & 0x1) (base = Number(traf.readBigUInt64BE(o))), (o += 8);
      if (tflags & 0x2) o += 4; // sample description index
      let dDur = t.trex.duration, dSize = t.trex.size, dFlags = t.trex.flags;
      if (tflags & 0x8) (dDur = traf.readUInt32BE(o)), (o += 4);
      if (tflags & 0x10) (dSize = traf.readUInt32BE(o)), (o += 4);
      if (tflags & 0x20) (dFlags = traf.readUInt32BE(o)), (o += 4);
      let next = -1; // where the next run starts when a trun has no data offset
      for (const tr of children(traf).filter((c) => c.type === "trun")) {
        let p = tr.start + 8;
        const vf = traf.readUInt32BE(p), version = vf >>> 24, f = vf & 0xffffff;
        const count = traf.readUInt32BE(p + 4);
        p += 8;
        let offset = next >= 0 ? next : base;
        if (f & 0x1) (offset = base + traf.readInt32BE(p)), (p += 4);
        let first: number | null = null;
        if (f & 0x4) (first = traf.readUInt32BE(p)), (p += 4);
        const run: Run = { offset, sizes: [], durations: [], flags: [], cts: [] };
        for (let i = 0; i < count; i++) {
          let d = dDur, s = dSize, fl = i === 0 && first !== null ? first : dFlags, c = 0;
          if (f & 0x100) (d = traf.readUInt32BE(p)), (p += 4);
          if (f & 0x200) (s = traf.readUInt32BE(p)), (p += 4);
          if (f & 0x400) (fl = traf.readUInt32BE(p)), (p += 4);
          if (f & 0x800) (c = version === 1 ? traf.readInt32BE(p) : traf.readUInt32BE(p)), (p += 4);
          run.sizes.push(s);
          run.durations.push(d);
          run.flags.push(fl);
          run.cts.push(c);
        }
        next = offset + run.sizes.reduce((a, b) => a + b, 0);
        if (next > size) {
          // the last fragment was cut short (the recorder stopped mid-write): keep the whole samples
          let end = offset, k = 0;
          while (k < run.sizes.length && end + run.sizes[k] <= size) end += run.sizes[k++];
          for (const a of ["sizes", "durations", "flags", "cts"] as const) run[a] = run[a].slice(0, k);
        }
        if (run.sizes.length) t.runs.push(run);
      }
    }
  }
  return { ftyp: ftypBox ? read(ftypBox) : null, moov, tracks, movieScale };
}

/** The ordinary MP4's moov, for chunk offsets that start at mdatData (the first sample byte). */
function buildMoov(src: ReturnType<typeof readFragments>, order: { track: Track; run: Run }[], mdatData: number): Buffer {
  const { moov, tracks, movieScale } = src;
  const offsets = new Map<number, number[]>();
  let pos = mdatData;
  for (const { track, run } of order) {
    (offsets.get(track.id) || offsets.set(track.id, []).get(track.id)!).push(pos);
    pos += run.sizes.reduce((a, b) => a + b, 0);
  }
  let movieDur = 0;
  const traks: Buffer[] = [];
  for (const t of tracks.values()) {
    const mediaDur = t.runs.reduce((a, r) => a + r.durations.reduce((x, y) => x + y, 0), 0);
    const trackDur = (mediaDur * movieScale) / t.timescale;
    const trak = t.trak, parts: Buffer[] = [];
    for (const c of children(trak)) {
      if (c.type === "tkhd") parts.push(withDuration(sub(trak, c), "tkhd", trackDur));
      else if (c.type === "edts") {
        // an edit whose length was left 0 (unknown while fragmenting) gets the track's length
        const e = Buffer.from(sub(trak, c)), el = child(e, "elst");
        if (el) {
          const v = e[el.start + 8], n = e.readUInt32BE(el.start + 12), w = v === 1 ? 20 : 12;
          let mediaShift = 0;
          for (let i = 0; i < n; i++) {
            const at = el.start + 16 + i * w;
            const segDur = v === 1 ? Number(e.readBigUInt64BE(at)) : e.readUInt32BE(at);
            const mt = v === 1 ? Number(e.readBigInt64BE(at + 8)) : e.readInt32BE(at + 4);
            if (mt >= 0) mediaShift = mt;
            if (segDur === 0 && mt >= 0) {
              const d = Math.max(0, Math.round(((mediaDur - mediaShift) * movieScale) / t.timescale));
              if (v === 1) e.writeBigUInt64BE(BigInt(d), at);
              else e.writeUInt32BE(d, at);
            }
          }
        }
        parts.push(e);
      } else if (c.type === "mdia") parts.push(mdia(sub(trak, c), t, mediaDur, offsets.get(t.id) || []));
      else parts.push(sub(trak, c));
    }
    movieDur = Math.max(movieDur, trackDur);
    traks.push(box("trak", ...parts));
  }
  const top: Buffer[] = [];
  let trakDone = false;
  for (const c of children(moov)) {
    if (c.type === "mvex") continue; // no fragments any more
    if (c.type === "mvhd") top.push(withDuration(sub(moov, c), "mvhd", movieDur));
    else if (c.type === "trak") {
      if (!trakDone) top.push(...traks);
      trakDone = true;
    } else top.push(sub(moov, c));
  }
  return box("moov", ...top);
}

function mdia(m: Buffer, t: Track, mediaDur: number, offsets: number[]): Buffer {
  const parts: Buffer[] = [];
  for (const c of children(m)) {
    if (c.type === "mdhd") parts.push(withDuration(sub(m, c), "mdhd", mediaDur));
    else if (c.type === "minf") {
      const mi = sub(m, c), mp: Buffer[] = [];
      for (const d of children(mi)) {
        if (d.type === "stbl") {
          const st = sub(mi, d), stsd = child(st, "stsd");
          if (!stsd) throw new Error("a track has no sample description");
          mp.push(stbl(t, sub(st, stsd), offsets));
        } else mp.push(sub(mi, d));
      }
      parts.push(box("minf", ...mp));
    } else parts.push(sub(m, c));
  }
  return box("mdia", ...parts);
}

/**
 * Rewrites a fragmented MP4 in place as an ordinary MP4 with its index first. false when it isn't
 * fragmented, or the copy failed (the original is then left as it was). The fragments' headers are
 * read at once (small); the samples are copied without blocking the app (recordings run to GBs).
 */
export async function remux(file: string, log: (l: string) => void = () => {}): Promise<boolean> {
  if (!isFragmented(file)) return false;
  const tmp = path.join(path.dirname(file), path.parse(file).name + ".remux.mp4");
  let src: fs.promises.FileHandle | null = null, out: fs.promises.FileHandle | null = null;
  try {
    let frags: ReturnType<typeof readFragments>;
    const fd = fs.openSync(file, "r");
    try {
      frags = readFragments(fd, fs.fstatSync(fd).size);
    } finally {
      fs.closeSync(fd);
    }
    // runs in file order: the mdat is the old one's samples, in the order they were written
    const order = [...frags.tracks.values()].flatMap((track) => track.runs.map((run) => ({ track, run }))).sort((a, b) => a.run.offset - b.run.offset);
    const dataLen = order.reduce((a, { run }) => a + run.sizes.reduce((x, y) => x + y, 0), 0);
    if (!dataLen) throw new Error("no samples");
    const ftyp = frags.ftyp ?? box("ftyp", Buffer.from("isom"), u32s([0x200]), Buffer.from("isomiso2avc1mp41"));
    // the moov's size doesn't depend on the offsets (co64 is fixed width): build it once to measure
    const mdatHead = 16; // a 64-bit size: recordings can pass 4 GB
    const dataAt = ftyp.length + buildMoov(frags, order, 0).length + mdatHead;
    const moov = buildMoov(frags, order, dataAt);
    const mh = Buffer.alloc(16);
    mh.writeUInt32BE(1, 0);
    mh.write("mdat", 4, "latin1");
    mh.writeBigUInt64BE(BigInt(16 + dataLen), 8);
    src = await fs.promises.open(file, "r");
    out = await fs.promises.open(tmp, "w");
    let w = 0;
    for (const b of [ftyp, moov, mh]) {
      await out.write(b, 0, b.length, w);
      w += b.length;
    }
    const buf = Buffer.alloc(8 << 20);
    for (const { run } of order) {
      let left = run.sizes.reduce((a, b) => a + b, 0), at = run.offset;
      while (left > 0) {
        const { bytesRead: n } = await src.read(buf, 0, Math.min(buf.length, left), at);
        if (n <= 0) throw new Error("the recording ended early");
        await out.write(buf, 0, n, w);
        (w += n), (at += n), (left -= n);
      }
    }
    await out.close();
    out = null;
    await src.close();
    src = null;
    if (isFragmented(tmp) || fs.statSync(tmp).size !== dataAt + dataLen) throw new Error("the copy is incomplete");
    fs.renameSync(tmp, file);
    log(`recording made seekable: ${path.basename(file)}`);
    return true;
  } catch (e) {
    log(`couldn't rewrite ${path.basename(file)} for the player: ${(e as Error).message}`);
    await out?.close().catch(() => {});
    fs.rmSync(tmp, { force: true });
    return false;
  } finally {
    await src?.close().catch(() => {});
  }
}
