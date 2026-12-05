/**
 * The scanner window's side: a hidden renderer with Node (assets/worker.html) that runs one job the
 * main process sends, then reports back. A renderer, because WebCodecs (the video decoder) lives in
 * Chromium; one window per job, so a scan stops at once when its window is closed.
 *
 *   job  {kind: "scan", video, out, progress, ...paths}  scans a recording (scan/scanner.ts)
 *        {kind: "gpu", model}                              can the HUD model run on the graphics card?
 *   back {type: "log", line} | {type: "done", result} | {type: "error", message}
 */
import { ipcRenderer } from "electron";
import { setDataDir } from "./core/gameData";

export interface WorkerJob {
  kind: "scan" | "gpu";
  dataDir: string; // r6playbook/data (or the app's resources/data)
  model: string; // hud.onnx
  tessdata?: string; // the folder with eng.traineddata
  video?: string;
  out?: string;
  progress?: string;
  useHud?: boolean;
  start?: number; // a part of the recording only (tests)
  end?: number;
}

const send = (msg: any) => ipcRenderer.send("worker", msg);

async function run(job: WorkerJob): Promise<any> {
  setDataDir(job.dataDir);
  const { HudModel } = require("./scan/read/hud");
  const { loadCv } = require("./scan/read/cv");
  if (job.kind === "gpu") {
    const t0 = Date.now();
    await loadCv();
    const m = await HudModel.load(job.model);
    return { provider: m ? "DmlExecutionProvider" : null, gpu: Boolean(m), error: null, ms: Date.now() - t0 };
  }
  const o = require("./scan/read/ocr");
  const { scanVideo } = require("./scan/scanner");
  o.setLangPath(job.tessdata || "");
  await loadCv();
  const log = (line: string) => send({ type: "log", line });
  const hud = job.useHud === false ? null : await HudModel.load(job.model);
  log(hud ? `HUD model: pop-ups and kill feed read by the trained detector (on ${hud.device})` : "HUD model: no graphics card for it, the text readers do its part");
  return scanVideo(job.video!, job.out!, { hud, log, progress: job.progress || null, start: job.start, end: job.end });
}

ipcRenderer.once("job", async (_e, job: WorkerJob) => {
  try {
    send({ type: "done", result: await run(job) });
  } catch (e) {
    send({ type: "error", message: String((e as Error)?.stack || e) });
  }
});
send({ type: "ready" });
