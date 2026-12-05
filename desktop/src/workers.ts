/**
 * Jobs in hidden scanner windows (worker.ts runs inside them): one window per job, closed when the
 * job ends, so stopping a scan is closing its window. They load only the app's own page and can't
 * navigate or open anything.
 */
import { BrowserWindow } from "electron";
import * as path from "path";
import type { WorkerJob } from "./worker";

export interface Running { done: Promise<any>; cancel(): void }

export function runJob(job: WorkerJob, onLog: (line: string) => void = () => {}): Running {
  const win = new BrowserWindow({
    ...({ name: "scanner" } as object), // Overwolf's window name
    show: false,
    webPreferences: { nodeIntegration: true, contextIsolation: false, sandbox: false, backgroundThrottling: false },
  });
  win.webContents.on("will-navigate", (e) => e.preventDefault());
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  let settle: ((ok: boolean, v: any) => void) | null = null;
  const done = new Promise<any>((res, rej) => {
    settle = (ok, v) => {
      settle = null;
      if (!win.isDestroyed()) win.destroy();
      if (ok) res(v);
      else rej(v instanceof Error ? v : new Error(String(v)));
    };
  });
  win.webContents.ipc.on("worker", (_e, msg: any) => {
    if (msg?.type === "ready") win.webContents.send("job", job);
    else if (msg?.type === "log") onLog(String(msg.line));
    else if (msg?.type === "done") settle?.(true, msg.result);
    else if (msg?.type === "error") settle?.(false, msg.message);
  });
  win.webContents.on("render-process-gone", (_e, d) => settle?.(false, `the scanner stopped (${d.reason})`));
  win.on("closed", () => settle?.(false, "stopped"));
  void win.loadFile(path.join(__dirname, "..", "assets", "worker.html")).catch((e) => settle?.(false, e));
  return { done, cancel: () => settle?.(false, "stopped") };
}
