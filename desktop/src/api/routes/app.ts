/**
 * The routes that were the helper's own (r6playbook/app/server.py): status, settings, scans, the
 * play caller, hotkeys, the graphics card check, diagnostics, the team folder's setup and what the
 * page asks of the window side (the tour, privacy settings, a folder dialog). Answered from
 * api/appService.ts and the Electron side (Shell).
 *
 * The Overwolf app has no phone access, voice recognition or team-folder updater: those routes
 * answer that they're off, as the helper did in the Overwolf app.
 */
import { randomBytes } from "crypto";
import { UserError } from "../../core/errors";
import { cleanLayout } from "../settings";
import { AppService } from "../appService";
import * as ts from "../teamService";
import { ApiServer, HttpError } from "../server";

export interface Shell {
  version: string;
  openCaller(): void;
  tour(on: boolean): void;
  privacy(): boolean;
  pickFolder(start: string): Promise<string | null>;
  openExternal(url: string): void;
  showInFolder(file: string): void;
  playSound(kind: string, volume: number): void;
  gpuStatus(): any;
  gpuCheck(): boolean;
  devices(): Promise<any>;
  diagnostics(): Promise<string>;
}

const names = (body: any): string[] => {
  const n = body?.names ?? [];
  if (!Array.isArray(n)) throw new UserError("names must be a list");
  return n.map(String);
};
const int = (v: any): number => {
  const n = Number.parseInt(String(v), 10);
  if (!Number.isFinite(n)) throw new UserError(`invalid literal for int(): '${v}'`);
  return n;
};

export function appRoutes(api: ApiServer, svc: AppService, shell: Shell): void {
  const b = (req: any) => req.body || {};
  api.on("GET", "/api/status", () => svc.status());
  api.on("POST", "/api/settings", (req) => {
    try {
      return svc.saveSettings(b(req));
    } catch (e) {
      if (e instanceof TypeError) throw new UserError(e.message);
      throw e;
    }
  });
  api.on("GET", "/api/devices", () => shell.devices());

  // scans
  api.on("GET", "/api/scans", () => svc.scanList());
  api.on("POST", "/api/scans/queue", (req) => ({ queued: svc.queueNames(names(b(req))) }));
  api.on("POST", "/api/scans/delete", (req) => svc.deleteScans(names(b(req)), Boolean(b(req).video)));
  api.on("POST", "/api/scans/cancel", (req) => ({ cancelled: svc.cancelScan(String(b(req).name || "")) }));
  api.on("POST", "/api/matches/refresh", () => {
    const added = svc.syncHistory();
    svc.reanalyse();
    return { added };
  });

  // the recorder is Overwolf's: the page's buttons mark the match, as the hotkeys do
  api.on("POST", "/api/recorder/start", () => ({ started: svc.markMatch("start") === "start" }));
  api.on("POST", "/api/recorder/mark", (req) => ({ result: svc.markMatch(String(b(req).what || "toggle")) }));
  api.on("POST", "/api/recorder/stop", () => {
    svc.markMatch("end");
    return { stopping: true };
  });

  // the play caller and hotkeys
  api.on("GET", "/api/caller", () => svc.callerView());
  api.on("GET", "/api/hotkeys", () => svc.hotkeysView());
  api.on("POST", "/api/caller/call", (req) => svc.callerCall(b(req).n ? int(b(req).n) : null, b(req).id ?? null, "click"));
  api.on("POST", "/api/caller/undo", () => ({ undone: svc.callerUndo() }));
  api.on("POST", "/api/caller/side", (req) => ({ side: svc.callerSide(b(req).side ?? null) }));
  api.on("POST", "/api/caller/open", () => {
    shell.openCaller();
    return { opened: true };
  });
  api.on("POST", "/api/sound/test", (req) => {
    shell.playSound(String(b(req).kind || "on"), Math.max(0, Math.min(100, int(b(req).volume ?? 35))));
    return { played: true };
  });

  // the graphics card, diagnostics
  api.on("GET", "/api/gpu", () => shell.gpuStatus());
  api.on("POST", "/api/gpu/check", () => {
    if (svc.hooks.gameRunning()) throw new UserError("close Siege first: the check loads the HUD model on the graphics card");
    return { started: shell.gpuCheck() };
  });
  api.on("POST", "/api/diagnostics", async (req) => {
    const f = await shell.diagnostics();
    if (b(req).show ?? true) shell.showInFolder(f);
    return { file: f, name: require("path").basename(f) };
  });

  // links and the team folder
  api.on("POST", "/api/open", (req) => {
    const url = String(b(req).url || "");
    if (!/^https?:\/\/\S+$/.test(url)) throw new UserError("only web links");
    shell.openExternal(url);
    return { opened: true };
  });
  api.on("POST", "/api/teamfolder/create", (req) => {
    const made = svc.teamfolderCreate(String(b(req).cloud || ""), b(req).name ?? null);
    return { ...ts.teamfolderView(svc.ctx), made };
  });
  api.on("POST", "/api/teamfolder/use", (req) => {
    svc.teamfolderUse(String(b(req).path || ""));
    return ts.teamfolderView(svc.ctx);
  });
  api.on("POST", "/api/teamfolder/open", () => {
    const folder = svc.settings.snapshot_folder;
    if (!folder || !require("fs").existsSync(folder)) return { opened: false };
    shell.showInFolder(folder);
    return { opened: true };
  });
  api.on("POST", "/api/layouts/import", (req) => {
    const doc = ts.readLayout(String(b(req).path || ""));
    const layout = cleanLayout(doc.layout);
    if (layout === null) throw new UserError("that layout is empty");
    svc.saveSettings({ layout });
    svc.say(`layout imported: ${doc.name}`);
    return { layout: svc.settings.layout, name: doc.name ?? null };
  });

  // the window side: the tour pauses the ads, Privacy > Manage, the folder dialog
  api.on("POST", "/api/shell/ui", (req) => {
    shell.tour(Boolean(b(req).tour));
    return { shell: true };
  });
  api.on("POST", "/api/shell/privacy", () => {
    if (!shell.privacy()) throw new HttpError(404, "not in the Overwolf app");
    return { opened: true };
  });
  const picks = new Map<string, { path: string | null }>();
  api.on("POST", "/api/shell/pick-folder", (req) => {
    const id = randomBytes(6).toString("hex");
    void shell.pickFolder(String(b(req).start || "")).then((p) => picks.set(id, { path: p }), () => picks.set(id, { path: null }));
    return { id };
  });
  api.on("GET", "/api/shell/picked", (req) => picks.get(String(req.query.get("id") || "")) || { waiting: true });

  // not in the Overwolf app: phone access and the team-folder updater (Overwolf delivers updates)
  api.on("GET", "/api/phone", () => ({ enabled: false, port: svc.settings.phone_port, transcripts: false, overwolf: true, devices: [] }));
  api.on("POST", "/api/phone/*", () => {
    throw new HttpError(404, "no phone access in the Overwolf app");
  });
  const noUpdate = () => ({ current: shell.version, available: null, installer: null, folder: null, notes: "", error: null, update: { state: "none" }, blocked: null, last: null });
  api.on("GET", "/api/update", noUpdate);
  api.on("POST", "/api/update/check", () => ({ ok: true }));
  api.on("POST", "/api/update/seen", () => ({ ok: true }));
  api.on("POST", "/api/update/install", () => {
    throw new UserError("Overwolf keeps the app up to date");
  });
  api.on("POST", "/api/update/open", () => {
    throw new HttpError(404, "no update");
  });
}
