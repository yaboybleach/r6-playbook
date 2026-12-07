/**
 * Frames of a recording by their real time, decoded by Chromium's WebCodecs (runs in the scanner
 * window, a renderer). A port of r6playbook/frames.FrameReader: at(t) is the frame on screen at t (the
 * last frame that starts at or before t), decoding forward and seeking only to go back or far ahead.
 *
 * The MP4's sample table (mp4box.js) gives each frame's bytes and time; times include the edit
 * list's shift, as FFmpeg reports them (checked against PyAV on the recordings). Each frame is turned
 * into BGR from its YUV planes exactly as the Python scanner's frames are (yuv.ts), so the readers see
 * the same pixels.
 */
import * as fs from "fs";
import { Img, img } from "./read/cv";
import { avcColor } from "./sps";
import { i420ToBgr } from "./yuv";

export const SEEK_AHEAD_S = 4.0, EPS = 1e-6, FLUSH_WAIT_MS = 10000;
/** The decoder: software by default (bit-exact like FFmpeg; GPU decoders aren't always). */
/** The graphics card's video decoder when there is one (about 3x faster than software here, and the
 * game's own GPU work doesn't use it; WebCodecs falls back to software by itself). H.264 decoding is
 * exact either way; R6PB_DECODER=prefer-software forces software (the parity checks). */
export let HW = (typeof process !== "undefined" && process.env.R6PB_DECODER) || "prefer-hardware";
/** Time converting decoded frames to BGR (ms), for the scan log's time breakdown. */
export const convertTime = { ms: 0, copy: 0 };
export const setDecoder = (hw: string) => (HW = hw);
interface Sample { offset: number; size: number; time: number; sync: boolean; duration: number }

declare const VideoDecoder: any, EncodedVideoChunk: any;

/** The video track's samples (decode order), codec config and length, from the MP4's boxes. */
export function readTrack(file: string): { samples: Sample[]; config: any; width: number; height: number; duration: number; color: { matrix: number; fullRange: boolean } } {
  const MP4Box = require("mp4box");
  const f = MP4Box.createFile();
  let info: any = null;
  f.onReady = (i: any) => (info = i);
  const fd = fs.openSync(file, "r"), size = fs.fstatSync(fd).size;
  try {
    let pos = 0;
    while (!info && pos < size) {
      const n = Math.min(8 << 20, size - pos), buf = Buffer.alloc(n);
      fs.readSync(fd, buf, 0, n, pos);
      const ab: any = buf.buffer.slice(buf.byteOffset, buf.byteOffset + n);
      ab.fileStart = pos;
      const next = f.appendBuffer(ab);
      pos = typeof next === "number" && next > pos ? next : pos + n;
    }
  } finally {
    fs.closeSync(fd);
  }
  if (!info || !info.videoTracks.length) throw new Error(`could not open video: ${file} (it has no video, or it isn't a complete MP4)`);
  const tr = info.videoTracks[0], trak = f.getTrackById(tr.id);
  // the edit list as FFmpeg applies it: an empty edit (media_time -1) delays the track, and the
  // first real edit's media_time is where it starts
  const elst = trak.edts?.elst?.entries || [];
  const movieScale = f.moov?.mvhd?.timescale || 1, mediaScale = trak.mdia.mdhd.timescale;
  let delay = 0;
  for (const e of elst) {
    if (e.media_time >= 0) break;
    delay += (e.segment_duration * mediaScale) / movieScale;
  }
  const shift = (elst.find((e: any) => e.media_time >= 0)?.media_time ?? 0) - delay;
  const samples: Sample[] = trak.samples.map((s: any) => ({ offset: s.offset, size: s.size, time: (s.cts - shift) / s.timescale, sync: s.is_sync, duration: s.duration / s.timescale }));
  // the codec's own configuration box (avcC / hvcC) is the decoder's description
  const entry = trak.mdia.minf.stbl.stsd.entries[0];
  const box = entry.avcC || entry.hvcC || entry.vpcC || entry.av1C;
  let description: Uint8Array | undefined;
  if (box) {
    const ds = new MP4Box.DataStream(undefined, 0, MP4Box.Endianness?.BIG_ENDIAN ?? false);
    box.write(ds);
    description = new Uint8Array(ds.buffer, 8);
  }
  const duration = info.duration && info.timescale ? info.duration / info.timescale : samples.length ? Math.max(...samples.map((s) => s.time + s.duration)) : 0;
  // the colour matrix and range FFmpeg converts with: the stream's own (WebCodecs reports BT.709 for all)
  const color = avcColor(entry.avcC ? description : undefined);
  return { samples, config: { codec: tr.codec, codedWidth: tr.track_width, codedHeight: tr.track_height, description }, width: tr.track_width, height: tr.track_height, duration, color };
}

/** A decoded frame's planes as the BGR image the readers take. */
export async function toBgr(frame: any, color = { matrix: 1, fullRange: false }): Promise<Img> {
  const rect = frame.visibleRect, w = rect.width, h = rect.height;
  const buf = new Uint8Array(frame.allocationSize({ rect }));
  const tc = performance.now();
  const layout = await frame.copyTo(buf, { rect });
  convertTime.copy += performance.now() - tc;
  const fmt = frame.format;
  const Y = buf.subarray(layout[0].offset);
  let U: Uint8Array, V: Uint8Array, cs: number;
  let step = 1;
  if (fmt === "NV12") {
    // interleaved U and V (a hardware decoder's frames): read in place, every other byte
    const uv = buf.subarray(layout[1].offset);
    [U, V, cs, step] = [uv, uv.subarray(1), layout[1].stride, 2];
  } else if (fmt === "I420" || fmt === "I420A") {
    U = buf.subarray(layout[1].offset);
    V = buf.subarray(layout[2].offset);
    cs = layout[1].stride;
  } else throw new Error(`frames in ${fmt} aren't supported`);
  // swscale: BT.709 when the stream says so, else its default BT.601
  return img(w, h, 3, i420ToBgr(Y, U, V, w, h, layout[0].stride, cs, color.matrix === 1 ? "bt709" : "bt601", color.fullRange, step));
}

export class VideoFrames {
  samples: Sample[];
  width: number;
  height: number;
  duration: number;
  color = { matrix: 1, fullRange: false };
  private config: any;
  private fd: number;
  private decoder: any = null;
  private outputs: any[] = [];
  private feedIdx = 0;
  private flushed = false;
  private wake: (() => void) | null = null;
  private error: any = null;
  private cur: any = null;
  private curImg: Img | null = null;
  private next: any = null;
  private ended = false;
  private started = false;
  lastFormat = "";

  constructor(public file: string) {
    const t = readTrack(file);
    [this.samples, this.config, this.width, this.height, this.duration, this.color] = [t.samples, t.config, t.width, t.height, t.duration, t.color];
    this.fd = fs.openSync(file, "r");
  }

  close(): void {
    this.reset();
    this.decoder?.close?.();
    fs.closeSync(this.fd);
  }

  private reset(): void {
    for (const f of this.outputs) f.close();
    this.outputs = [];
    this.cur?.close();
    this.next?.close();
    [this.cur, this.next, this.curImg] = [null, null, null];
    if (this.decoder && this.decoder.state !== "closed") this.decoder.reset();
  }

  private ensureDecoder(): void {
    if (!this.decoder || this.decoder.state === "closed") {
      this.decoder = new VideoDecoder({
        output: (f: any) => {
          this.outputs.push(f);
          this.wake?.();
        },
        error: (e: any) => {
          this.error = e;
          this.wake?.();
        },
      });
    }
    if (this.decoder.state !== "configured") this.decoder.configure({ ...this.config, hardwareAcceleration: HW, optimizeForLatency: true });
  }

  /** The next decoded frame in presentation order, or null at the end. */
  private async decoded(): Promise<any> {
    while (!this.outputs.length) {
      if (this.error) throw this.error;
      if (this.feedIdx < this.samples.length) {
        let fed = 0;
        while (this.feedIdx < this.samples.length && this.decoder.decodeQueueSize < 8 && fed < 8) {
          const s = this.samples[this.feedIdx++], data = Buffer.alloc(s.size);
          fs.readSync(this.fd, data, 0, s.size, s.offset);
          this.decoder.decode(new EncodedVideoChunk({ type: s.sync ? "key" : "delta", timestamp: Math.round(s.time * 1e6), duration: Math.round(s.duration * 1e6), data }));
          fed++;
        }
        if (!this.outputs.length) await new Promise<void>((res) => {
          this.wake = res;
          setTimeout(res, 50);
        });
        continue;
      }
      if (!this.flushed) {
        this.flushed = true;
        // at the end of the file the decoder hands back its last frames; its flush can also never
        // settle (seen 2026-12-06 with the hardware decoder while Siege ran: a scan hung 4 frames from
        // the end), so after FLUSH_WAIT_MS whatever came out is the end
        let timer: NodeJS.Timeout | undefined;
        await Promise.race([this.decoder.flush().catch(() => {}), new Promise<void>((res) => (timer = setTimeout(res, FLUSH_WAIT_MS)))]);
        clearTimeout(timer);
        continue;
      }
      return null;
    }
    return this.outputs.shift();
  }

  private async seek(t: number): Promise<void> {
    this.reset();
    this.ensureDecoder();
    // the last keyframe that starts at or before t (decode from there)
    // (a recording cut mid-group starts with frames that need an earlier keyframe: the decoder
    // refuses them, so before the first keyframe start at the first keyframe)
    let k = Math.max(0, this.samples.findIndex((s) => s.sync));
    for (let i = k; i < this.samples.length; i++) if (this.samples[i].sync && this.samples[i].time <= t + EPS) k = i;
    this.feedIdx = k;
    this.flushed = false;
    this.ended = false;
    this.started = true;
    this.next = await this.decoded();
    if (!this.next) this.ended = true;
  }

  /** The frame on screen at t s (BGR), the first frame for a time before it, null past the end. */
  async at(t: number): Promise<Img | null> {
    const curT = this.cur ? this.cur.timestamp / 1e6 : null;
    if (!this.started || (curT !== null && (t < curT - EPS || t - curT > SEEK_AHEAD_S))) await this.seek(t);
    while (this.next && this.next.timestamp / 1e6 <= t + EPS) {
      this.cur?.close();
      [this.cur, this.curImg] = [this.next, null];
      this.next = await this.decoded();
      if (!this.next) this.ended = true;
    }
    if (!this.cur) {
      if (!this.next) return null;
      [this.cur, this.curImg] = [this.next, null];
      this.next = await this.decoded();
      if (!this.next) this.ended = true;
    }
    if (!this.next && this.ended && t > this.cur.timestamp / 1e6 + 1.0) return null;
    if (!this.curImg) {
      this.lastFormat = `${this.cur.format} matrix ${this.color.matrix}`;
      const t0 = performance.now();
      this.curImg = await toBgr(this.cur, this.color);
      convertTime.ms += performance.now() - t0;
    }
    return this.curImg;
  }

  /** Start time of the frame at() returned last. */
  get time(): number | null {
    return this.cur ? this.cur.timestamp / 1e6 : null;
  }
}
