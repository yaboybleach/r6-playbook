import * as fs from "fs";
import * as path from "path";
import { it } from "vitest";
const { createWorker, OEM } = require("tesseract.js");
const DIR = path.join(process.env.TEMP || "", "r6pb-frames");
it("tesseract.js on Python's exact OCR images", async () => {
  const ocr = JSON.parse(fs.readFileSync(path.join(DIR, "ocr.json"), "utf8"));
  const calls = Object.values<any>(ocr).flatMap((v) => v.calls);
  for (const oem of [OEM.DEFAULT, OEM.LSTM_ONLY]) {
    const w = await createWorker("eng", oem, { langPath: "C:/Program Files/Tesseract-OCR/tessdata", gzip: false, cacheMethod: "none" });
    let same = 0, n = 0;
    const bad: string[] = [];
    const t0 = Date.now();
    for (const c of calls) {
      await w.setParameters({ tessedit_pageseg_mode: String(c.psm), tessedit_char_whitelist: c.whitelist || "" });
      const { data } = await w.recognize(path.join(DIR, c.file));
      const got = data.text.trim();
      n++;
      if (got === c.text) same++;
      else if (bad.length < 8) bad.push(`${c.file} psm${c.psm}: ${JSON.stringify(got)} != ${JSON.stringify(c.text)}`);
    }
    console.log("oem", oem, "same", same, "of", n, "in", Date.now() - t0, "ms\n" + bad.join("\n"));
    await w.terminate();
  }
}, 1_800_000);
