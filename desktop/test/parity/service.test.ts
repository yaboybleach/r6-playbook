/** The app service (api/appService.ts and friends) against r6playbook/app/service.py (dump_service.py):
 * settings, hotkeys, key sounds, scan progress and ETAs, message notes, team folder names, and a
 * scans scenario run on two identical folders (the list, unscanned, renaming, history sync,
 * deleting). Real scans from the player's data folder are the fixtures. R6PB_PARITY=1 only. */
import { execFile } from "child_process";
import * as fs from "fs";
import * as path from "path";
import { promisify } from "util";
import { describe, expect, it } from "vitest";
import { AppService, messageNote, overall, remaining, safeName, scanRate } from "../../src/api/appService";
import { cleanSettings, DEFAULTS } from "../../src/api/settings";
import { setDataDir } from "../../src/core/gameData";
import * as history from "../../src/core/history";
import { clean, normal } from "../../src/core/hotkeys";
import { samples } from "../../src/sounds";
import { same } from "./same";

const eq = (a: any, b: any, at: string) => expect(same(a, b, at)).toBeNull();

const REPO = path.resolve(__dirname, "../../..");
const PY = path.join(REPO, ".venv", "Scripts", "python.exe");
const DATA = path.join(process.env.LOCALAPPDATA || "", "R6 Playbook", "recorded");
const REAL = ["R6Playbook_12-03-2026_21-28-43", "R6Playbook_12-03-2026_21-42-00", "2026-12-03_19-18 Outback"];

const cases = {
  settings: [
    { fps: 30 }, { fps: "60" }, { fps: 45.7 }, { fps: "abc" }, { quality: 99 }, { quality: "3" }, { monitor: "0" }, { monitor: 3 }, { monitor: -2 },
    { mic: "  Headset  " }, { mic: "" }, { replays: "  " }, { replays: "D:/Videos" }, { window_start: "tray" }, { window_start: "max" },
    { callouts: "full" }, { snapshot_folder: '"G:\\My Drive\\Team"' }, { snapshot_folder: "" }, { replay_folder: "  x  " },
    { hotkeys: { record: "alt+ctrl+r", scan: "Numpad5", window: "Ctrl+Alt+R" } }, { hotkeys: "nope" }, { numpad_calls: "always" }, { numpad_calls: "x" },
    { sound_volume: 150 }, { sound_volume: "-5" }, { caller_side: "defense" }, { caller_side: 1 }, { phone_port: 80 }, { phone_port: "abc" },
    { tour_done: 1 }, { overlay: 0 }, { scoreboard_key: "Tab" }, { scoreboard_key: "CapsLock" }, { scoreboard_key: "off" }, { call_sound: "" }, { mode: "session" }, { mode: "x" }, { watch: [] }, { unknown: 1 },
    { layout: { tabs: { order: ["home", "a b", "matches"], hidden: ["settings", "team"] }, pages: { home: [{ id: "x", x: 20, y: -1, w: 0, h: 99 }] }, seen: ["x", "x"] } },
  ],
  hotkeys: [null, {}, { record: "" }, { record: "Ctrl+Alt+P", caller: "Ctrl+Alt+P" }, { match: "F13", scan: "q" }, { window: "Shift+Win+f5" }, { record: "Numpad1" }],
  combos: ["", "ctrl+alt+r", "alt+CTRL+R", "Win+Shift+F5", "F13", "q", "Ctrl+Q+", "Hyper+X", "Ctrl+numpad7", "Pause", "Ctrl+pageup", "Ctrl+`", "Ctrl+."],
  remaining: [[1200, 10, 2, 0.3], [1200, 120, 30, 0.3], [1200, 600, 80, 0.4], [60, 100, 99, 0.3], [0, 30, 50, 0.3]],
  progress_files: ["recorded/p1_progress.json", "recorded/p2_progress.json", "recorded/none_progress.json"],
  notes: [
    [{ by: "Ana", kind: "plan", play: { name: "Rush B" } }], [{ kind: "text", text: "hi ".repeat(100) }], [{ by: "Bo", kind: "link", url: "https://x" }],
    [{ by: "A" }, { by: "B" }, { by: "A" }, { by: "C" }, { by: "D" }, { by: "E" }],
  ],
  names: ["", null, "  My Team. ", 'a<b>c:"d"', "x".repeat(80), "..."],
  rename: ["R6Playbook_12-03-2026_21-28-43.mp4", "2026-11-30_23-14 Nighthaven Labs.mp4", "R6Playbook_11-02-2026_20-00-00.mp4", "missing.mp4"],
  delete: ["R6Playbook_12-03-2026_21-42-00.mp4", "missing.mp4"],
};

/** The scenario's folder: recordings (small stand-ins), real scans under their names, progress files. */
function makeWork(dir: string): void {
  const rep = path.join(dir, "replays"), rec = path.join(dir, "recorded");
  fs.mkdirSync(rep, { recursive: true });
  fs.mkdirSync(rec, { recursive: true });
  const videos: [string, string | null][] = [
    ["R6Playbook_12-03-2026_21-28-43", REAL[0]], ["R6Playbook_12-03-2026_21-42-00", REAL[1]], ["2026-11-30_23-14 Nighthaven Labs", REAL[2]],
    ["R6Playbook_11-01-2026_20-00-00", null], ["R6Playbook_11-02-2026_20-00-00", null], ["R6Playbook_11-03-2026_20-00-00", null],
  ];
  videos.forEach(([stem, from], i) => {
    const v = path.join(rep, stem + ".mp4");
    fs.writeFileSync(v, Buffer.alloc(1000 + i));
    const t = new Date(2026, 10, 1 + i, 20, 0, 0);
    fs.utimesSync(v, t, t);
    if (!from) return;
    for (const f of fs.readdirSync(DATA).filter((f) => f.startsWith(from + "_") && !f.includes("_m1_") && !f.includes("_m2_"))) {
      const to = path.join(rec, stem + f.slice(from.length));
      fs.copyFileSync(path.join(DATA, f), to);
      const st = fs.statSync(path.join(DATA, f));
      fs.utimesSync(to, st.atime, st.mtime);
      if (f.endsWith("_meta.json")) {
        const m = JSON.parse(fs.readFileSync(to, "utf8"));
        m.video = v;
        fs.writeFileSync(to, JSON.stringify(m, null, 1));
      }
    }
  });
  fs.writeFileSync(path.join(rec, "R6Playbook_11-01-2026_20-00-00_scan.failed"), "exit code 1\n");
  fs.writeFileSync(path.join(rec, "R6Playbook_11-01-2026_20-00-00_scan.log"), "layout: 16x9\nTraceback\nValueError: something broke\ndone\n");
  fs.writeFileSync(path.join(rec, "R6Playbook_11-03-2026_20-00-00_scan.skip"), "cancelled in the app\n");
  fs.writeFileSync(path.join(rec, "p1_progress.json"), JSON.stringify({ stage: "reading", done: 0, total: 0 }));
  fs.writeFileSync(path.join(rec, "p1_progress.json.p0"), JSON.stringify({ stage: "reading", done: 30, total: 100 }));
  fs.writeFileSync(path.join(rec, "p1_progress.json.p1"), JSON.stringify({ stage: "reading", done: 20, total: 100 }));
  fs.writeFileSync(path.join(rec, "p2_progress.json"), JSON.stringify({ stage: "fights", done: 3, total: 10 }));
  fs.writeFileSync(path.join(dir, "app_settings.json"), JSON.stringify({ replays: rep, auto_scan: true }));
}

const stub = { gameRunning: () => false, runScan: () => { throw new Error("no scans here"); }, recorder: () => null, record: () => {}, importMatches: () => {}, snapshot: () => null, hotkeyStatus: () => ({}), rebindHotkeys: () => {}, changed: () => {}, notify: () => {} };

describe.runIf(process.env.R6PB_PARITY === "1" && REAL.every((r) => fs.existsSync(path.join(DATA, r + "_fights.csv"))))("app service: TypeScript = Python", () => {
  it("settings, hotkeys, sounds, progress, notes and the scans scenario", async () => {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const root = fs.mkdtempSync(path.join(process.env.TEMP || "", "r6pb-svc-"));
    try {
      const pyDir = path.join(root, "py"), tsDir = path.join(root, "ts");
      makeWork(pyDir);
      makeWork(tsDir);
      const caseFile = path.join(root, "cases.json");
      fs.writeFileSync(caseFile, JSON.stringify(cases));
      const { stdout } = await promisify(execFile)(PY, [path.join(__dirname, "dump_service.py"), REPO, caseFile, pyDir], { cwd: REPO, encoding: "utf8", maxBuffer: 1 << 28 });
      const py = JSON.parse(stdout);

      const old = { ...DEFAULTS, replays: "REPLAYS" };
      const got = cases.settings.map((c) => {
        try {
          return { ok: cleanSettings(c, old) };
        } catch {
          return { error: "x" };
        }
      });
      got.forEach((g, i) => {
        if ("error" in py.settings[i]) expect("error" in g, JSON.stringify(cases.settings[i])).toBe(true);
        else eq(g, py.settings[i], `settings ${JSON.stringify(cases.settings[i])}`);
      });
      eq(cases.hotkeys.map(clean), py.hotkeys_clean, "hotkeys");
      const norm = cases.combos.map((c) => {
        try {
          return { ok: normal(c) };
        } catch {
          return { error: "x" };
        }
      });
      norm.forEach((g, i) => ("error" in py.hotkeys_normal[i] ? expect("error" in g, cases.combos[i]).toBe(true) : eq(g, py.hotkeys_normal[i], cases.combos[i])));
      // the chimes: the same samples (a rare one may round to the next step)
      for (const [k, want] of Object.entries<number[]>(py.sounds)) {
        const [kind, vol] = k.split("_");
        const s = Array.from(samples(kind, Number(vol))).map((x) => Math.trunc(Math.max(-1, Math.min(1, x)) * 32767));
        expect(s.length, k).toBe(want.length);
        expect(s.filter((v, i) => Math.abs(v - want[i]) > 1).length, k).toBe(0);
      }
      cases.remaining.forEach((c, i) => expect(remaining(c[0], c[1], c[2], c[3])).toBeCloseTo(py.remaining[i], 9));
      eq(cases.progress_files.map((f) => overall(path.join(tsDir, f))), py.overall, "overall");
      eq([null, 1, 2].map((j) => scanRate(path.join(tsDir, "recorded"), 5, j)), py.scan_rate, "scan rate");
      eq(cases.notes.map(messageNote), py.notes, "notes");
      eq(cases.names.map(safeName), py.safe_names, "team folder names");

      // the scans scenario
      const ctx = {
        db: path.join(tsDir, "history.db"), replayStore: path.join(tsDir, "replays_store"), scrimStore: path.join(tsDir, "scrims.json"), settings: path.join(tsDir, "app_settings.json"),
        profile: path.join(tsDir, "profile.json"), playbookDir: tsDir, scansDir: path.join(tsDir, "recorded"), logDir: path.join(tsDir, "logs"),
      };
      const svc = new AppService(ctx, stub as any);
      const rel = (p: string | null) => (p ? path.relative(tsDir, p).split(path.sep).join("/") : p);
      const sc: any = { list: svc.scanList(), unscanned: svc.unscanned().map(rel) };
      sc.renamed = cases.rename.map((n) => rel(svc.renameScanned(path.join(tsDir, "replays", n))));
      sc.synced = svc.syncHistory();
      sc.synced_again = svc.syncHistory();
      sc.history = history.matches(ctx.db).map((m) => [rel(m.prefix), rel(m.video), m.map, m.played]).sort((a: any, b: any) => (String(a) < String(b) ? -1 : 1));
      sc.deleted = svc.deleteScans(cases.delete);
      sc.list_after = svc.scanList();
      const walk = (d: string): string[] => fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? walk(path.join(d, e.name)) : [path.join(d, e.name)]));
      sc.files = walk(tsDir).filter((f) => !f.endsWith(".db") && !f.includes("-journal") && !/recorder(\.1)?\.log$/.test(f)).map(rel).sort();
      for (const k of Object.keys(py.scans)) eq(sc[k], py.scans[k], `scans: ${k}`);
      // the renamed scan's meta points at the renamed video on both sides
      const metaOf = (dir: string) => {
        const f = fs.readdirSync(path.join(dir, "recorded")).find((f) => /^2026-12-03_21-28 .*_meta\.json$/.test(f))!;
        const m = JSON.parse(fs.readFileSync(path.join(dir, "recorded", f), "utf8"));
        return path.relative(dir, m.video).split(path.sep).join("/");
      };
      expect(metaOf(tsDir)).toBe(metaOf(pyDir));
    } finally {
      fs.rmSync(root, { recursive: true, force: true });
    }
  }, 300_000);
});
