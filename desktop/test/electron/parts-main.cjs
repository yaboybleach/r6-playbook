// A scan read in parts at once (dist/scanJob.js), as the app runs it: the same part of a recording
// with 1, 2 and 4 parts (R6PB_JOBS="1,2,4"; R6PB_RANGE="150,270"), timed, into
// $TEMP/scan-parts-<n>/seg_*. The recording's path is in $TEMP/scanvideo.txt.
// Run: npx ow-electron test/electron/parts-main.cjs
const { app } = require("electron");
const fs = require("fs");
const path = require("path");
const root = path.resolve(__dirname, "../..");
app.on("window-all-closed", () => {});
app.whenReady().then(async () => {
  const { scanInParts } = require(path.join(root, "dist/scanJob.js"));
  const paths = { dataDir: path.join(root, "..", "r6playbook", "data"), model: path.join(root, "..", "r6playbook", "models", "hud.onnx"), tessdata: "C:/Program Files/Tesseract-OCR/tessdata" };
  const video = fs.readFileSync(path.join(process.env.TEMP, "scanvideo.txt"), "utf8").trim();
  const [start, end] = (process.env.R6PB_RANGE || "150,270").split(",").map(Number);
  for (const jobs of (process.env.R6PB_JOBS || "1,2,4").split(",").map(Number)) {
    const out = path.join(process.env.TEMP, `scan-parts-${jobs}`);
    fs.rmSync(out, { recursive: true, force: true });
    fs.mkdirSync(out, { recursive: true });
    const t0 = Date.now();
    try {
      const n = await scanInParts(video, path.join(out, "seg"), path.join(out, "seg_progress.json"), jobs, paths, (l) => { if (!/Invalid resolution/.test(l)) console.log(`[${jobs}] ${l}`); }, { start, end }).done;
      console.log(`jobs ${jobs}: ${n} match(es) in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
    } catch (e) {
      console.log(`jobs ${jobs}: error`, (e && e.stack) || e);
    }
  }
  app.exit(0);
});
