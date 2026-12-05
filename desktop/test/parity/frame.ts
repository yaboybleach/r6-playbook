/** A saved test frame (PNG) as the BGR image the readers take. */
import sharp from "sharp";
import { Img, img } from "../../src/scan/read/cv";

export async function loadFrame(file: string): Promise<Img> {
  const { data, info } = await sharp(file).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  const out = img(info.width, info.height, 3);
  for (let i = 0; i < info.width * info.height; i++) {
    out.data[i * 3] = data[i * 3 + 2];
    out.data[i * 3 + 1] = data[i * 3 + 1];
    out.data[i * 3 + 2] = data[i * 3];
  }
  return out;
}
