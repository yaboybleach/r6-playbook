/**
 * A still from a recording, for the Home card's "Best play" picture (Service.thumbnail): the frame
 * on screen at t s, at most 960 x 540, as a JPEG. Runs in a scanner window (worker.ts), where the
 * video decoder is.
 */
import * as fs from "fs";
import * as path from "path";
import { VideoFrames } from "./video";

export async function thumbnail(video: string, t: number, out: string): Promise<boolean> {
  const src = new VideoFrames(video);
  try {
    const f = await src.at(Math.max(0, t));
    if (!f) return false;
    // BGR to RGB for sharp
    const rgb = Buffer.alloc(f.w * f.h * 3);
    for (let i = 0; i < rgb.length; i += 3) {
      rgb[i] = f.data[i + 2];
      rgb[i + 1] = f.data[i + 1];
      rgb[i + 2] = f.data[i];
    }
    const sharp = require("sharp");
    fs.mkdirSync(path.dirname(out), { recursive: true });
    await sharp(rgb, { raw: { width: f.w, height: f.h, channels: 3 } })
      .resize(960, 540, { fit: "inside", withoutEnlargement: true })
      .jpeg({ quality: 82 })
      .toFile(out + ".tmp");
    fs.renameSync(out + ".tmp", out);
    return true;
  } finally {
    src.close();
  }
}
