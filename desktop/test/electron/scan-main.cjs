// The in-app scanner end to end, as the app runs it: a hidden scanner window (dist/workers.js ->
// assets/worker.html -> dist/worker.js) scans a part of a recording, and the graphics card check
// runs. Compare $TEMP/scan-ts/seg_* with the Python scanner's output. The recording's path is in
// $TEMP/scanvideo.txt. Run: npx ow-electron test/electron/scan-main.cjs
const { app } = require("electron");
const fs = require("fs");
const path = require("path");
const root = path.resolve(__dirname, "../..");
app.on("window-all-closed", () => {});
app.whenReady().then(async () => {
  const { runJob } = require(path.join(root, "dist/workers.js"));
  const dataDir = path.join(root, "..", "r6playbook", "data"), model = path.join(root, "..", "r6playbook", "models", "hud.onnx");
  try {
    console.log("gpu:", JSON.stringify(await runJob({ kind: "gpu", dataDir, model }).done));
    const video = fs.readFileSync(path.join(process.env.TEMP, "scanvideo.txt"), "utf8").trim();
    const out = path.join(process.env.TEMP, "scan-ts");
    fs.mkdirSync(out, { recursive: true });
    const t0 = Date.now();
    const job = { kind: "scan", dataDir, model, tessdata: "C:/Program Files/Tesseract-OCR/tessdata", video, out: path.join(out, "seg"), progress: path.join(out, "seg_progress.json"), start: 150, end: 270 };
    const n = await runJob(job, (l) => console.log("scan:", l)).done;
    console.log(`scanned: ${n} match(es) in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
    // stopping: a second scan closed after 5 s must end with "stopped"
    const r = runJob({ ...job, out: path.join(out, "stop") });
    setTimeout(() => r.cancel(), 5000);
    await r.done.then(() => console.log("stop: finished?!"), (e) => console.log("stop:", e.message));
  } catch (e) {
    console.log("error:", (e && e.stack) || e);
  }
  app.exit(0);
});
