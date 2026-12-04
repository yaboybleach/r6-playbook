/** The team folder's player folders (a port of the naming in r6playbook/snapshot.py). */
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { loadTeam } from "./team";
import { pySlice } from "./py";

export const NAME = "snapshot.json", APP = "r6playbook", DRIVE_DIR = "R6 Playbook", VERSION = 1;

export function safeDir(name: string | null | undefined): string {
  const s = (name || "").replace(/[^\p{L}\p{N}_.-]+/gu, "_").replace(/^[._]+|[._]+$/g, "");
  return pySlice(s, 40) || "me";
}

/** A player's folder: from their Ubisoft account id, which never changes. */
export const playerDir = (profileId: string | null | undefined, name?: string | null) => (profileId ? "player-" + pySlice(safeDir(String(profileId)), 8) : safeDir(name));

/** Your name in the game, from the newest match report. */
export function playerName(reps: any[]): string | null {
  for (const r of [...reps].sort((a, b) => ((b.started || "") < (a.started || "") ? -1 : (b.started || "") > (a.started || "") ? 1 : 0))) {
    const me = (r.team || []).find((p: any) => p.me);
    if (me && me.name) return me.name;
  }
  return null;
}

// ---- the team folder on this PC (Google Drive, OneDrive) --------------------------------------

const isDir = (p: string) => {
  try {
    return fs.statSync(p).isDirectory();
  } catch {
    return false;
  }
};
const isFile = (p: string) => {
  try {
    return fs.statSync(p).isFile();
  } catch {
    return false;
  }
};
const byName = (a: string, b: string) => (a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0);
function subdirs(folder: string, hidden = true): string[] {
  try {
    return fs.readdirSync(folder, { withFileTypes: true }).filter((d) => d.isDirectory() && (hidden || !d.name.startsWith("."))).map((d) => path.join(folder, d.name)).sort(byName);
  } catch {
    return [];
  }
}

/** Google Drive for desktop's "My Drive" (a drive letter, or the older folder in your user folder). */
export function findGoogleDrive(): string | null {
  const cands = [..."CDEFGHIJKLMNOPQRSTUVWXYZ"].map((d) => path.win32.join(`${d}:/`, "My Drive"));
  const home = os.homedir();
  cands.push(path.join(home, "Google Drive", "My Drive"), path.join(home, "Google Drive"), path.join(home, "My Drive"));
  return cands.find(isDir) ?? null;
}

/** A shared team folder: it has the roster (team.json) or the releases (Releases/latest.json). */
export const isTeamFolder = (folder: string) => isFile(path.join(folder, "team.json")) || isFile(path.join(folder, "Releases", "latest.json"));

export function findTeamFolders(drive = findGoogleDrive()): string[] {
  if (!drive) return [];
  const shared = path.join(path.dirname(drive), "Shared drives");
  const roots = [drive, shared, ...subdirs(shared)];
  return roots.flatMap((r) => subdirs(r).filter(isTeamFolder));
}

/** The team folder when Drive has one on this PC, else a new "R6 Playbook" folder in My Drive. */
export function suggestedFolder(): string | null {
  const d = findGoogleDrive();
  if (!d) return null;
  const teams = findTeamFolders(d);
  return teams.length ? teams[0] : path.join(d, DRIVE_DIR);
}

/** OneDrive's folders on this PC (personal and work). */
export function findOneDrive(): string[] {
  const out: string[] = [];
  for (const v of ["OneDriveConsumer", "OneDrive", "OneDriveCommercial"]) if (process.env[v]) out.push(process.env[v]!);
  out.push(...subdirs(os.homedir()).filter((p) => path.basename(p).startsWith("OneDrive")));
  const seen = new Set<string>(), found: string[] = [];
  for (const p of out) {
    let key: string;
    try {
      key = fs.realpathSync(p).toLowerCase();
    } catch {
      continue;
    }
    if (!seen.has(key) && isDir(p)) {
      seen.add(key);
      found.push(p);
    }
  }
  return found;
}

export const SHARE_HELP = { google: "https://drive.google.com/drive/my-drive", onedrive: "https://onedrive.live.com/" };
export const INSTALL = { google: "https://www.google.com/drive/download/", onedrive: "https://www.microsoft.com/microsoft-365/onedrive/download" };

/** The cloud folders on this PC: [{id, name, root}]. */
export function clouds(): { id: string; name: string; root: string }[] {
  const out: { id: string; name: string; root: string }[] = [];
  const g = findGoogleDrive();
  if (g) out.push({ id: "google", name: "Google Drive", root: g });
  findOneDrive().forEach((o, i) => {
    const n = path.basename(o);
    out.push({ id: i === 0 ? "onedrive" : `onedrive${i + 1}`, name: n.replace("OneDrive - ", "OneDrive (") + (n.includes(" - ") ? ")" : ""), root: o });
  });
  return out;
}

/** Team folders on this PC (with a roster), in any cloud folder, up to two levels down. */
export function teamFolders(): { path: string; cloud: string; name: string }[] {
  const out: { path: string; cloud: string; name: string }[] = [], seen = new Set<string>();
  for (const c of clouds()) {
    const roots = [c.root, ...(c.id === "google" ? [path.join(path.dirname(c.root), "Shared drives")] : [])];
    const cands: string[] = [];
    for (const r of roots)
      for (const d of subdirs(r, false)) {
        cands.push(d);
        cands.push(...subdirs(d, false));
      }
    for (const d of cands) {
      if (!isTeamFolder(d) || seen.has(d.toLowerCase())) continue;
      seen.add(d.toLowerCase());
      out.push({ path: d, cloud: c.name, name: loadTeam(d)?.name || path.basename(d) });
    }
  }
  return out.sort((a, b) => (a.cloud < b.cloud ? -1 : a.cloud > b.cloud ? 1 : byName(a.name, b.name)));
}
