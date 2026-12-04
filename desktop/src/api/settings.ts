/**
 * The player's settings (a port of r6playbook/app/service.py: DEFAULTS, load_settings,
 * clean_settings' layout rules). The file is <data>/app_settings.json, shared with the Python helper
 * while it still owns writing it; this side reads it.
 */
import * as fs from "fs";
import { data } from "./paths";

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
};

/** The settings file over the defaults (unknown keys ignored); callouts "off" without voice. */
export function loadSettings(file = SETTINGS_FILE(), voice = false): Record<string, any> {
  const s: Record<string, any> = { ...DEFAULTS };
  try {
    const got = JSON.parse(fs.readFileSync(file, "utf8"));
    for (const k of Object.keys(got)) if (k in DEFAULTS) s[k] = got[k];
  } catch {
    /* no file yet, or half-written: the defaults */
  }
  if (!voice) s.callouts = "off"; // the Overwolf app has no voice recognition
  return s;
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
