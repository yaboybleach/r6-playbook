import sharp from "sharp";
import { describe, expect, it } from "vitest";
import { toJpeg } from "../src/core/images";

const bmp24 = (w: number, h: number) => {
  const stride = Math.ceil((w * 3) / 4) * 4, b = Buffer.alloc(54 + stride * h);
  b.write("BM", 0, "latin1");
  b.writeUInt32LE(b.length, 2);
  b.writeUInt32LE(54, 10);
  b.writeUInt32LE(40, 14);
  b.writeInt32LE(w, 18);
  b.writeInt32LE(h, 22);
  b.writeUInt16LE(1, 26);
  b.writeUInt16LE(24, 28);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) b[54 + y * stride + x * 3 + 2] = 255; // red, bottom-up
  return b;
};

describe("pictures from the page", () => {
  it("PNG, WebP and BMP become JPEG, resized to the width limit", async () => {
    const png = await sharp({ create: { width: 3000, height: 1500, channels: 4, background: { r: 0, g: 0, b: 255, alpha: 0.5 } } }).png().toBuffer();
    const a = await toJpeg(png, 1920);
    expect([a.w, a.h, a.data.subarray(0, 2).toString("hex")]).toEqual([1920, 960, "ffd8"]);
    const webp = await sharp({ create: { width: 100, height: 50, channels: 3, background: "#0f0" } }).webp().toBuffer();
    expect((await toJpeg(webp, 1920)).w).toBe(100);
    const b = await toJpeg(bmp24(5, 3), 1920);
    const { data } = await sharp(b.data).raw().toBuffer({ resolveWithObject: true });
    expect([b.w, b.h, data[0] > 200, data[1] < 60]).toEqual([5, 3, true, true]);
    await expect(toJpeg(Buffer.from("not a picture"), 1920)).rejects.toThrow();
  });
});
