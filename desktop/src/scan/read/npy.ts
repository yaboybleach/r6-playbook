/** NumPy's .npy and .npz files (the scanner's templates): read without NumPy. */
import * as fs from "fs";
import * as zlib from "zlib";

export interface Arr { shape: number[]; dtype: string; data: Float32Array | Float64Array | Uint8Array | Int32Array | Int16Array | Uint16Array }

export function parseNpy(buf: Buffer): Arr {
  if (buf.toString("latin1", 1, 6) !== "NUMPY") throw new Error("not a .npy file");
  const major = buf[6];
  const hlen = major === 1 ? buf.readUInt16LE(8) : buf.readUInt32LE(8);
  const off = major === 1 ? 10 + hlen : 12 + hlen;
  const header = buf.toString("latin1", major === 1 ? 10 : 12, off);
  const descr = /'descr':\s*'([^']+)'/.exec(header)![1];
  const fortran = /'fortran_order':\s*True/.test(header);
  const shape = (/'shape':\s*\(([^)]*)\)/.exec(header)![1].split(",").map((s) => s.trim()).filter(Boolean).map(Number));
  if (fortran) throw new Error("fortran-order arrays aren't supported");
  const body = buf.subarray(off);
  const copy = (C: any, bytes: number) => new C(body.buffer.slice(body.byteOffset, body.byteOffset + (body.length - (body.length % bytes))));
  const types: Record<string, [any, number]> = { "<f4": [Float32Array, 4], "<f8": [Float64Array, 8], "|u1": [Uint8Array, 1], "|b1": [Uint8Array, 1], "<i4": [Int32Array, 4], "<i2": [Int16Array, 2], "<u2": [Uint16Array, 2] };
  const t = types[descr];
  if (!t) throw new Error(`dtype ${descr} isn't supported`);
  return { shape, dtype: descr, data: copy(t[0], t[1]) };
}

export const loadNpy = (file: string) => parseNpy(fs.readFileSync(file));

/** The arrays in a .npz (a zip of .npy files), in the zip's order (NumPy's z.files order). */
export function loadNpz(file: string): Map<string, Arr> {
  const buf = fs.readFileSync(file), out = new Map<string, Arr>();
  // the central directory: from the end-of-central-directory record
  let eocd = buf.length - 22;
  while (eocd >= 0 && buf.readUInt32LE(eocd) !== 0x06054b50) eocd--;
  if (eocd < 0) throw new Error("not a zip file");
  let p = buf.readUInt32LE(eocd + 16);
  const n = buf.readUInt16LE(eocd + 10);
  for (let i = 0; i < n; i++) {
    const method = buf.readUInt16LE(p + 10), csize = buf.readUInt32LE(p + 20), nlen = buf.readUInt16LE(p + 28), xlen = buf.readUInt16LE(p + 30), clen = buf.readUInt16LE(p + 32);
    const local = buf.readUInt32LE(p + 42), name = buf.toString("utf8", p + 46, p + 46 + nlen);
    const lnlen = buf.readUInt16LE(local + 26), lxlen = buf.readUInt16LE(local + 28);
    const raw = buf.subarray(local + 30 + lnlen + lxlen, local + 30 + lnlen + lxlen + csize);
    const data = method === 0 ? raw : zlib.inflateRawSync(raw);
    out.set(name.replace(/\.npy$/, ""), parseNpy(Buffer.from(data)));
    p += 46 + nlen + xlen + clen;
  }
  return out;
}
