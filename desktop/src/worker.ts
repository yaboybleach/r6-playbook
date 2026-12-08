/**
 * The scanner window's side: a hidden renderer with Node (assets/worker.html) that runs one job the
 * main process sends, then reports back. A renderer, because WebCodecs (the video decoder) lives in
 * Chromium; one window per job, so a scan stops at once when its window is closed.
 *
 *   job  {kind: "scan", video, out, progress, ...paths}  scans a recording in one pass (scan/scanner.ts)
 *        {kind: "layout", video}                           a parallel scan's parts (scanJob.ts): the layout,
 *        {kind: "read", video, layout, start, end}         one part's rows,
 *        {kind: "finish", video, out, layout, rows}        and the passes after reading
 *        {kind: "gpu", model}                              can the HUD model run on the graphics card?
 *        {kind: "thumb", video, start, out}                a still at start s, as a JPEG (the Home card)
 *        {kind: "gif", video, start, end, out}             start..end s as a small GIF (Share)
 *   back {type: "log", line} | {type: "done", result} | {type: "error", message}
 */
import { ipcRenderer } from "electron";
import { setDataDir } from "./core/gameData";

export interface WorkerJob {
  kind: "scan" | "layout" | "read" | "finish" | "gpu" | "thumb" | "gif";
  dataDir: string; // r6playbook/data (or the app's resources/data)
  model: string; // hud.onnx
  tessdata?: string; // the folder with eng.traineddata
  video?: string;
  out?: string;
  progress?: string;
  useHud?: boolean;
  start?: number; // a part of the recording only
  end?: number;
  layout?: string; // read, finish
  rows?: any[]; // finish: every part's rows
}

const send = (msg: any) => ipcRenderer.send("worker", msg);

async function run(job: WorkerJob): Promise<any> {
  setDataDir(job.dataDir);
  if (job.kind === "thumb") return require("./scan/thumb").thumbnail(job.video!, job.start ?? 0, job.out!);
  if (job.kind === "gif") return require("./scan/gif").playGif(job.video!, job.start ?? 0, job.end ?? 0, job.out!);
  const { HudModel } = require("./scan/read/hud");
  const { loadCv } = require("./scan/read/cv");
  if (job.kind === "gpu") {
    const t0 = Date.now();
    await loadCv();
    const m = await HudModel.load(job.model);
    return { provider: m ? "DmlExecutionProvider" : null, gpu: Boolean(m), error: null, ms: Date.now() - t0 };
  }
  const o = require("./scan/read/ocr");
  const sc = require("./scan/scanner");
  o.setLangPath(job.tessdata || "");
  await loadCv();
  const log = (line: string) => send({ type: "log", line });
  if (job.kind === "layout") return sc.scanLayout(job.video!, { start: job.start, end: job.end, log });
  const hud = job.useHud === false ? null : await HudModel.load(job.model);
  if (job.kind === "read") return sc.readPart(job.video!, job.layout!, job.start!, job.end!, { hud, progress: job.progress || null, log });
  if (job.kind === "finish") return sc.finishScan(job.video!, job.out!, job.rows!, job.layout!, { hud, progress: job.progress || null, log });
  log(hud ? `HUD model: pop-ups and kill feed read by the trained detector (on ${hud.device})` : "HUD model: no graphics card for it, the text readers do its part");
  return sc.scanVideo(job.video!, job.out!, { hud, log, progress: job.progress || null, start: job.start, end: job.end });
}

ipcRenderer.once("job", async (_e, job: WorkerJob) => {
  try {
    send({ type: "done", result: await run(job) });
  } catch (e) {
    send({ type: "error", message: String((e as Error)?.stack || e) });
  }
});
send({ type: "ready" });
