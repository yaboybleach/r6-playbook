/**
 * A scan read in parts at once (cli scan --jobs, reader.scan_parallel): one scanner window finds the
 * layout, `jobs` windows each read a consecutive part of the recording, and one more runs the passes
 * after reading (drone losses, fights re-read, motion, the analysis) on all the rows. Each part has
 * its own window, so the parts run on separate CPU cores; stopping closes every window.
 *
 * Progress: <progress> says the stage; while reading, each part keeps <progress>.p<n> (the app sums
 * them, appService.overall).
 */
import * as fs from "fs";
import { scanParts } from "./scan/scanner";
import type { WorkerJob } from "./worker";
import { Running, runJob } from "./workers";

const STALL_MS = 5 * 60 * 1000;

export interface ScanPaths { dataDir: string; model: string; tessdata: string }

function writeProgress(file: string, stage: string): void {
  try {
    fs.writeFileSync(file + ".tmp", JSON.stringify({ stage, done: 0, total: 0 }));
    fs.renameSync(file + ".tmp", file);
  } catch {
    /* a nicety */
  }
}

export function scanInParts(video: string, out: string, progress: string, jobs: number, paths: ScanPaths, log: (line: string) => void, range: { start?: number; end?: number } = {}): Running {
  const running = new Set<Running>();
  let stopped = false;
  const start = (job: Partial<WorkerJob>, tag: string, name: string): Promise<any> => {
    if (stopped) return Promise.reject(new Error("stopped"));
    const r = runJob({ ...paths, ...job } as WorkerJob, (l) => log(tag + l), name);
    running.add(r);
    return r.done.finally(() => running.delete(r));
  };
  const stopAll = () => {
    stopped = true;
    for (const r of running) r.cancel();
  };
  const done = (async () => {
    const t0 = Date.now();
    writeProgress(progress, "starting");
    const lay = await start({ kind: "layout", video, start: range.start, end: range.end }, "", "scan-layout");
    const parts = scanParts(lay.start, lay.end, 2.0, Math.max(1, jobs));
    log(`reading in ${parts.length} part${parts.length > 1 ? "s" : ""} at once`);
    writeProgress(progress, "reading");
    let chunks: any[][];
    // a part whose progress hasn't moved for STALL_MS is stuck (a decoder that never answers): the
    // scan fails instead of holding the queue forever
    let stalled = "";
    const seen = new Map<number, [string, number]>();
    const watch = setInterval(() => {
      parts.forEach((_, i) => {
        let now = "";
        try {
          now = fs.readFileSync(`${progress}.p${i}`, "utf8");
        } catch {
          /* not written yet */
        }
        const was = seen.get(i);
        if (!was || was[0] !== now) seen.set(i, [now, Date.now()]);
        else if (!stalled && Date.now() - was[1] > STALL_MS) {
          stalled = `part ${i + 1} stopped moving (${now.trim() || "no progress"}) for ${STALL_MS / 60000} minutes`;
          log(stalled);
          stopAll();
        }
      });
    }, 15000);
    try {
      chunks = await Promise.all(parts.map(([a, b], i) => start({ kind: "read", video, layout: lay.layout, start: a, end: b, progress: `${progress}.p${i}` }, parts.length > 1 ? `part ${i + 1}: ` : "", `scan-part-${i + 1}`)));
    } catch (e) {
      stopAll(); // one part failed: the others stop too
      throw stalled ? new Error(stalled) : e;
    } finally {
      clearInterval(watch);
    }
    for (let i = 0; i < parts.length; i++) fs.rmSync(`${progress}.p${i}`, { force: true });
    const rows = chunks.flat().sort((a, b) => a.video_s - b.video_s);
    log(`read ${rows.length} frames in ${((Date.now() - t0) / 1000).toFixed(1)}s`);
    return start({ kind: "finish", video, out, layout: lay.layout, rows, progress }, "", "scan-finish");
  })();
  return { done, cancel: stopAll };
}
