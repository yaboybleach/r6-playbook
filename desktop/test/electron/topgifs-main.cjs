// One-off: GIFs of chosen plays via the app's gif worker job. Args: JSON list in env TOPGIFS.
const { app } = require("electron");
const fs = require("fs"), path = require("path");
const dist = (m) => require(path.join(__dirname, "..", "..", "dist", m));
const { runJob } = dist("workers.js");
const { clipSpan } = dist("scan/gif.js");
const REPO = path.join(__dirname, "..", "..", "..");
app.on("window-all-closed", () => {}); // the job windows closing mustn't quit the app
app.whenReady().then(async () => {
  const jobs = JSON.parse(process.env.TOPGIFS);
  for (const j of jobs) {
    const [start, end] = clipSpan(j.fs, j.fe);
    const ok = await runJob({ kind: "gif", video: j.video, start, end, out: j.out, dataDir: path.join(REPO, "r6playbook", "data"), model: "" }, () => {}, "gif").done.catch((e) => (console.log("err " + e.message), false));
    console.log(`${ok && fs.existsSync(j.out) ? "ok" : "FAIL"} ${path.basename(j.out)} ${start}-${end} ${fs.existsSync(j.out) ? (fs.statSync(j.out).size / 1048576).toFixed(1) + " MB" : ""}`);
  }
  app.exit(0);
});
