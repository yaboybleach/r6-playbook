/**
 * The player's settings (a port of r6playbook/app/service.py: DEFAULTS, load_settings,
 * clean_settings). The file is <data>/app_settings.json, the same one the desktop edition uses.
 */
import * as fs from "fs";
import * as path from "path";
import { writeJson } from "../core/files";
import { clean as cleanHotkeys } from "../core/hotkeys";
import { data } from "./paths";

/** Where recordings go by default: <Videos>/R6 Playbook (paths.VIDEOS). Set at start (Electron
 * knows the Videos folder, wherever the player moved it). */
let videos = path.join(process.env.USERPROFILE || "", "Videos", "R6 Playbook");
export const setVideos = (dir: string) => (videos = dir);
export const VIDEOS = () => videos;

export const SETTINGS_FILE = () => data("app_settings.json");

export const DEFAULTS: Record<string, any> = {
  replays: null, // where recordings go (null: <Videos>/R6 Playbook)
  watch: true,
  monitor: null,
  mic: null,
  fps: 60,
  quality: 23,
  auto_scan: true,
  mode: "match",
  scan_while_playing: false,
  replay_folder: null,
  window_monitor: null,
  window_start: "normal",
  callouts: "full",
  phone: false,
  phone_port: 8767,
  phone_transcripts: false,
  snapshot_folder: null,
  notify_messages: true,
  hotkeys: null,
  numpad_calls: "game",
  call_sound: true,
  sound_volume: 35,
  caller_side: "attack",
  layout: null,
  tour_done: false,
  overlay: true,
  overlay_auto: true, // the in-game playbook opens by itself when the map arrives (overlay.ts)
  scoreboard_key: "Backquote", // the in-game scoreboard, held to show (scoreboard.ts SCOREBOARD_KEYS)
  live_tips: true, // the live tips window opens when a match starts (core/liveStage.ts; a desktop window, never on the game)
};

/** The keys the in-game scoreboard can be held on (KeyboardEvent.code). */
export const SCOREBOARD_KEYS = ["Backquote", "Tab", "Backslash", ...Array.from({ length: 12 }, (_, i) => `F${i + 1}`), "off"];

/** The settings file over the defaults (unknown keys ignored); callouts "off" without voice. */
export function loadSettings(file = SETTINGS_FILE(), voice = false): Record<string, any> {
  const s: Record<string, any> = { ...DEFAULTS };
  try {
    const got = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const k of Object.keys(got)) if (k in DEFAULTS) s[k] = got[k];
  } catch {
    /* no file yet, or half-written: the defaults */
  }
  if (!s.replays) s.replays = videos;
  if (!voice) s.callouts = "off"; // the Overwolf app has no voice recognition
  return s;
}

export const WINDOW_STARTS = ["normal", "minimized", "tray"];
export const CALLOUT_MODES = ["full", "minimal", "hidden", "off"];

const pyIntArg = (v: any): number => {
  // int(v) as Python takes it: an int, a float (truncated) or a whole-number string
  if (typeof v === "boolean") return v ? 1 : 0;
  if (typeof v === "number" && Number.isFinite(v)) return Math.trunc(v);
  if (typeof v === "string" && /^\s*[-+]?\d+\s*$/.test(v)) return Number.parseInt(v, 10);
  throw new TypeError(`invalid literal for int(): ${JSON.stringify(v)}`);
};
/** Python's bool(v): empty lists, dicts and strings, 0 and None are false. */
export const truthy = (v: any): boolean =>
  Array.isArray(v) ? v.length > 0 : v && typeof v === "object" ? Object.keys(v).length > 0 : Boolean(v);
const pathSetting = (v: any): string | null => (truthy(v) ? String(v).trim().replace(/^"+|"+$/g, "").trim() || null : null);

/** Only known keys, with sane types and ranges (service.clean_settings). Throws TypeError for a
 * number that isn't one (the API answers 400). */
export function cleanSettings(next: Record<string, any>, old: Record<string, any>, voice = false): Record<string, any> {
  const s: Record<string, any> = { ...old };
  for (const [k, v] of Object.entries(next || {})) {
    if (!(k in DEFAULTS)) continue;
    if (k === "mode") s[k] = v === "match" || v === "session" ? v : "match";
    else if (["watch", "auto_scan", "scan_while_playing", "phone", "phone_transcripts", "notify_messages", "overlay", "overlay_auto", "call_sound", "tour_done", "live_tips"].includes(k)) s[k] = truthy(v);
    else if (k === "fps") s[k] = pyIntArg(v) <= 30 ? 30 : 60;
    else if (k === "quality") s[k] = Math.max(15, Math.min(35, pyIntArg(v)));
    else if (k === "monitor" || k === "window_monitor") s[k] = v === null || v === "" || v === 0 || v === "0" ? null : Math.max(1, pyIntArg(v));
    else if (k === "mic") s[k] = truthy(v) ? String(v).trim() || null : null;
    else if (k === "replays") s[k] = String(v ?? "").trim() || videos;
    else if (k === "window_start") s[k] = WINDOW_STARTS.includes(v) ? v : "normal";
    else if (k === "callouts") s[k] = CALLOUT_MODES.includes(v) ? v : "full";
    else if (k === "replay_folder" || k === "snapshot_folder") s[k] = pathSetting(v); // "Copy as path" adds quotes
    else if (k === "hotkeys") s[k] = cleanHotkeys(v);
    else if (k === "numpad_calls") s[k] = ["game", "always", "off"].includes(v) ? v : "game";
    else if (k === "sound_volume") s[k] = Math.max(0, Math.min(100, pyIntArg(v)));
    else if (k === "caller_side") s[k] = v === "attack" || v === "defense" ? v : "attack";
    else if (k === "phone_port") {
      try {
        s[k] = Math.min(65535, Math.max(1024, pyIntArg(v)));
      } catch {
        s[k] = DEFAULTS.phone_port;
      }
    } else if (k === "layout") s[k] = cleanLayout(v);
    else if (k === "scoreboard_key") s[k] = typeof v === "string" && SCOREBOARD_KEYS.includes(v) ? v : "Backquote";
  }
  if (!voice) s.callouts = "off";
  return s;
}

/** Writes the settings file (as the desktop edition does: indent 1). */
export function writeSettings(s: Record<string, any>, file = SETTINGS_FILE()): void {
  writeJson(file, s, 1);
}

const IDENT = /^(?=.{1,40}$)[A-Za-z0-9._-]+$/;
const ident = (x: unknown): x is string => typeof x === "string" && IDENT.test(x);
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));

/** The player's layout (Edit +), checked like service.clean_layout. null: the defaults. */
export function cleanLayout(v: any): any | null {
  if (!v || typeof v !== "object" || Array.isArray(v)) return null;
  const tabs = v.tabs && typeof v.tabs === "object" ? v.tabs : {};
  const uniq = (a: string[]) => [...new Set(a)];
  const order = uniq((Array.isArray(tabs.order) ? tabs.order : []).filter(ident)).slice(0, 30);
  const hidden = uniq((Array.isArray(tabs.hidden) ? tabs.hidden : []).filter((t: any) => ident(t) && t !== "settings" && t !== "home")).slice(0, 30);
  const pages: Record<string, any[]> = {};
  for (const [page, boxes] of Object.entries(v.pages && typeof v.pages === "object" ? v.pages : {}).slice(0, 40)) {
    if (!ident(page) || !Array.isArray(boxes)) continue;
    const out: any[] = [];
    for (const b of (boxes as any[]).slice(0, 40)) {
      if (!b || typeof b !== "object" || !ident(b.id)) continue;
      const n = ["x", "y", "w", "h"].map((k) => Number.parseInt(b[k] ?? 0, 10));
      if (n.some((x) => !Number.isFinite(x))) continue;
      out.push({ id: b.id, x: clamp(n[0], 0, 11), y: clamp(n[1], 0, 200), w: clamp(n[2], 1, 12), h: clamp(n[3], 1, 30) });
    }
    pages[page] = out;
  }
  const seen = uniq((Array.isArray(v.seen) ? v.seen : []).filter(ident)).slice(0, 200);
  return { tabs: { order, hidden }, pages, seen };
}
