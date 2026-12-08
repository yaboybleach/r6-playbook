/**
 * R6 Playbook on ow-electron (the Overwolf app). This process owns the window, the tray, single
 * instance and Overwolf's packages, and serves the page and its API (api/), which does everything
 * the Python helper used to: match records, the playbook and team, the scan queue (scans run in
 * hidden scanner windows: worker.ts), hotkeys and the play caller (docs/plan_in_app.md).
 */
import { app, BrowserWindow, dialog, Menu, Notification, screen, shell, Tray } from "electron";
import * as fs from "fs";
import * as path from "path";
import { AdRail } from "./ads";
import { data as dataPath, pageDir } from "./api/paths";
import { dataDir, setDataDir } from "./core/gameData";
import { importLogs } from "./core/gepMatch";
import { latestSeason } from "./core/replays";
import { randomBytes } from "crypto";
import { AppService, Hooks } from "./api/appService";
import { appRoutes, Shell } from "./api/routes/app";
import { writeJson } from "./core/files";
import { isoLocal } from "./core/py";
import { coachRoutes } from "./api/routes/coach";
import { homeRoutes } from "./api/routes/home";
import { teamRoutes } from "./api/routes/team";
import { writeSnapshot } from "./api/teamService";
import { matchDetailRoutes } from "./api/routes/matchDetail";
import { shareRoutes } from "./api/routes/share";
import { makeSnapper } from "./sharePictures";
import { matchFile, matchRoutes } from "./api/routes/matches";
import { staticRoutes } from "./api/routes/static";
import { ApiServer, HttpError, send } from "./api/server";
import { clean as cleanHotkeys } from "./core/hotkeys";
import { GameEventLog } from "./gep";
import { BAN_ROUNDS, MatchBans, banRounds, firstSideFrom, likelyBans, opposite, sideFor } from "./core/matchBans";
import { PlaybookOverlay } from "./overlay";
import { pickBan } from "./core/pickban";
import { sideOps, stratsView } from "./core/sitestrats";
import { stored } from "./core/replays";
import { displayFor, MatchRecorder, RecorderSettings } from "./recorder";
import { setVideos } from "./api/settings";
import { Shortcuts } from "./shortcuts";
import * as sounds from "./sounds";
import { scanInParts } from "./scanJob";
import { cleanScoreboardKey, SCOREBOARD_KEYS, Scoreboard } from "./scoreboard";
import { scoreboardView } from "./api/scoreboard";
import { personalTips } from "./api/coach";
import { readLog } from "./core/gepMatch";
import { liveStage, Personal } from "./core/liveStage";
import { siegeRunning, watchSiege } from "./siegeProcess";
import { runJob } from "./workers";

const TITLE = "R6 Playbook";
const BG = "#0b0d10"; // the page's --bg
const PORT = Number(process.env.R6PB_PORT) || 8766; // the app's API and page (desktop/src/api)
const PAGE_URL = `http://localhost:${PORT}/`;
const REPO = path.resolve(__dirname, "..", ".."); // dev: desktop/dist -> the repo
const ICON = path.join(__dirname, "..", "assets", "icon.ico");
const DATA = path.join(process.env.LOCALAPPDATA || app.getPath("userData"), TITLE); // the desktop edition's data folder too

// ---- log -------------------------------------------------------------------------------------

const LOG_FILE = path.join(DATA, "logs", "shell.log");
try {
  fs.mkdirSync(path.dirname(LOG_FILE), { recursive: true });
  if (fs.existsSync(LOG_FILE) && fs.statSync(LOG_FILE).size > 5_000_000) fs.renameSync(LOG_FILE, LOG_FILE + ".1");
} catch {
  /* logging is best effort */
}
function log(line: string): void {
  const s = `${new Date().toISOString()} ${line}`;
  console.log(s);
  try {
    fs.appendFileSync(LOG_FILE, s + "\n", "utf8");
  } catch {
    /* best effort */
  }
}

// ---- Overwolf ----------------------------------------------------------------------------------

// Overwolf's usage analytics down to the minimum. Not remembered between launches: every start.
// (undefined when run as plain Electron)
const ow: typeof app.overwolf | undefined = app.overwolf;
try {
  ow?.disableAnonymousAnalytics?.();
} catch (e) {
  log(`analytics opt-out failed: ${(e as Error).message}`);
}

const gameEvents = new GameEventLog(path.join(DATA, "gep"), (l) => log(l));

/** The player's recorder settings (Settings > General and Audio). */
async function recorderSettings(): Promise<RecorderSettings> {
  const s = svc.settings;
  return { folder: svc.folder, fps: Number(s.fps) || 60, mic: s.mic || null, monitor: s.monitor ? Number(s.monitor) : null };
}

// The in-game playbook (overlay): Pick / Ban and the plays, while the scoreboard's key is held outside
// rounds (Settings: "overlay")
const matchBans = new MatchBans(path.join(DATA, "match_bans.json")); // the bans the player enters, per match
const overlay = new PlaybookOverlay(gameEvents, () => PAGE_URL, async () => ({ on: svc?.settings.overlay !== false, auto: svc?.settings.overlay_auto !== false }),
  () => SCOREBOARD_KEYS[cleanScoreboardKey(svc?.settings.scoreboard_key)] || "` or ~",
  (id, round) => matchBans.done(id, round), (l) => log(l), path.join(DATA, "overlay.json"));

// The in-game scoreboard: shown while the player holds its key (Settings: "scoreboard_key")
const scoreboard = new Scoreboard(gameEvents, () => PAGE_URL, () => svc?.settings.scoreboard_key, (l) => log(l), path.join(DATA, "scoreboard.json"));
scoreboard.routeTo(overlay); // outside rounds, the key shows the in-game playbook

/** A recording Overwolf's recorder saved: the app takes it (remux, match record, scan). */
async function recordingSaved(video: string): Promise<boolean> {
  try {
    const r = await svc.recordingNew(video);
    log(`took ${path.basename(video)}${r.queued ? " (scan queued)" : ""}`);
    return true;
  } catch (e) {
    log(`couldn't take ${path.basename(video)}: ${(e as Error).message}`);
    return false;
  }
}

const recorder = new MatchRecorder(gameEvents, recorderSettings, (l) => log(l), recordingSaved, path.join(DATA, "recordings"));
let recState: { siege: boolean; in_match: boolean; started: string | null } | null = null;

function watchPackages(): void {
  // gep, recorder, utility (package.json). In dev they load only with OW_CLI_EMAIL and OW_CLI_API_KEY.
  const pk = ow?.packages;
  if (!pk) {
    log("not running as ow-electron: no Overwolf packages");
    return;
  }
  pk.on("ready", (_e, name, version) => {
    log(`Overwolf package ready: ${name} ${version}`);
    if (name === "gep") gameEvents.attach((pk as any).gep); // (OWPackages in the package types)
    if (name === "recorder") recorder.attach((pk as any).recorder);
    if (name === "overlay") {
      overlay.attach((pk as any).overlay);
      scoreboard.attach((pk as any).overlay);
    }
    if (name === "utility") recorder.attachUtility((pk as any).utility);
  });
  pk.on("failed-to-initialize", (_e, name) => log(`Overwolf package failed to load: ${name}`));
  pk.on("crashed", (_e, canRecover) => log(`an Overwolf package crashed (recovers: ${canRecover})`));
  if (!process.env.OW_CLI_API_KEY && !app.isPackaged) {
    log("no OW_CLI_API_KEY: Overwolf's packages won't load in dev (desktop/.env)");
  }
}

// ---- windows -------------------------------------------------------------------------------------

let svc: AppService;
let shortcuts: Shortcuts | null = null;
let api: ApiServer | null = null;
let main: BrowserWindow | null = null;
let caller: BrowserWindow | null = null;
let liveTips: BrowserWindow | null = null;
let tray: Tray | null = null;
let quitting = false;

type Bounds = { x?: number; y?: number; width: number; height: number; maximized?: boolean };
const BOUNDS_FILE = (kind: string) => path.join(DATA, `shell_${kind}.json`);

function loadBounds(kind: string, dflt: Bounds): Bounds {
  try {
    const b = JSON.parse(fs.readFileSync(BOUNDS_FILE(kind), "utf8"));
    if (b.width > 200 && b.height > 200) return b;
  } catch {
    /* first run */
  }
  return dflt;
}

function keepBounds(win: BrowserWindow, kind: string): void {
  let t: NodeJS.Timeout | null = null;
  const save = () => {
    if (t) clearTimeout(t);
    t = setTimeout(() => {
      if (win.isDestroyed() || win.isMinimized()) return;
      const b = { ...win.getNormalBounds(), maximized: win.isMaximized() };
      try {
        fs.writeFileSync(BOUNDS_FILE(kind), JSON.stringify(b));
      } catch {
        /* best effort */
      }
    }, 500);
  };
  win.on("resize", save);
  win.on("move", save);
  win.on("maximize", save);
  win.on("unmaximize", save);
}

function isAppUrl(url: string): boolean {
  try {
    const u = new URL(url);
    return (u.hostname === "localhost" || u.hostname === "127.0.0.1") && u.port === String(PORT);
  } catch {
    return false;
  }
}

function guard(win: BrowserWindow): void {
  // The page's own links stay in the app; anything else opens in the browser. No new windows.
  win.webContents.setWindowOpenHandler(({ url }) => {
    const view = isAppUrl(url) ? new URL(url).searchParams.get("view") : null;
    if (view === "caller") openCaller();
    else if (view === "livetips") openLiveTips();
    else if (/^https?:\/\//i.test(url) && !isAppUrl(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (e, url) => {
    if (!isAppUrl(url)) {
      e.preventDefault();
      if (/^https?:\/\//i.test(url)) void shell.openExternal(url);
    }
  });
}

function makeWindow(kind: "main" | "caller" | "livetips", dflt: Bounds, min: [number, number], title: string): BrowserWindow {
  const b = loadBounds(kind, dflt);
  const win = new BrowserWindow({
    // Overwolf's window name (its metrics; never shown): fixed, lowercase, at most 20 characters
    ...({ name: kind === "main" ? "main-window" : kind === "caller" ? "play-caller" : "live-tips" } as object),
    ...b,
    minWidth: min[0],
    minHeight: min[1],
    show: false,
    title,
    icon: ICON,
    backgroundColor: BG,
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
  });
  win.setMenuBarVisibility(false);
  // always 100%: Chromium keeps one zoom per site and saves it, and the share pictures used to set
  // 3x for this page's site (sharePictures.ts now draws them in their own session)
  win.webContents.on("did-finish-load", () => {
    if (win.webContents.getZoomFactor() !== 1) win.webContents.setZoomFactor(1);
  });
  if (b.maximized) win.maximize();
  keepBounds(win, kind);
  guard(win);
  return win;
}

const LOADING =
  "data:text/html;charset=utf-8," +
  encodeURIComponent(
    `<!doctype html><title>${TITLE}</title><body style="margin:0;height:100vh;display:grid;place-items:center;` +
      `background:${BG};color:#9aa4b2;font:15px system-ui,sans-serif">Starting ${TITLE}…</body>`,
  );

function createMain(): void {
  main = makeWindow("main", { width: 1440, height: 900 }, [1000, 640], TITLE);
  void main.loadURL(LOADING);
  main.once("ready-to-show", () => main?.show());
  main.on("close", (e) => {
    if (!quitting) {
      e.preventDefault(); // closing keeps the app in the tray, as before
      main?.hide();
    }
  });
  main.on("closed", () => (main = null));
}

function showMain(): void {
  if (!main) createMain();
  if (main!.isMinimized()) main!.restore();
  main!.show();
  main!.focus();
}

function openCaller(): void {
  if (caller && !caller.isDestroyed()) {
    caller.show();
    caller.focus();
    return;
  }
  caller = makeWindow("caller", { width: 420, height: 640 }, [340, 360], `${TITLE}: play caller`);
  void caller.loadURL(PAGE_URL + "?view=caller");
  caller.once("ready-to-show", () => caller?.show());
  caller.on("closed", () => (caller = null));
}

/** The live tips window (core/liveStage.ts): a normal desktop window for a second monitor, never on
 * the game. It opens when a match starts (Settings: "live_tips") and keeps where it was put. */
function openLiveTips(focus = true): void {
  if (liveTips && !liveTips.isDestroyed()) {
    if (focus) {
      liveTips.show();
      liveTips.focus();
    } else liveTips.showInactive();
    return;
  }
  liveTips = makeWindow("livetips", { width: 460, height: 520 }, [320, 260], `${TITLE}: live tips`);
  void liveTips.loadURL(PAGE_URL + "?view=livetips");
  // opened by a match start: don't take the keyboard from the game
  liveTips.once("ready-to-show", () => (focus ? liveTips?.show() : liveTips?.showInactive()));
  liveTips.on("closed", () => (liveTips = null));
}

function makeTray(): void {
  tray = new Tray(ICON);
  tray.setToolTip(TITLE);
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: `Open ${TITLE}`, click: showMain },
      { label: "Play caller", click: openCaller },
      { label: "Live tips", click: () => openLiveTips() },
      { type: "separator" },
      { label: "Quit", click: () => app.quit() },
    ]),
  );
  tray.on("click", showMain);
}

/** A hotkey (Settings > Hotkeys); a short tone says it worked (r6playbook/app/main.py on_key). */
function onKey(name: string): void {
  const vol = Number(svc.settings.sound_volume ?? 35);
  const sound = (k: string) => svc.settings.call_sound !== false && sounds.play(k, vol);
  if (name === "record") sound(svc.recordToggle());
  else if (name === "match") sound(({ start: "on", end: "off" } as any)[svc.markMatch("toggle")] || "error");
  else if (name === "window") showMain();
  else if (name === "caller") openCaller();
  else if (name === "scan") sound(({ stopped: "off", started: "on" } as any)[svc.scanToggle()] || "error");
  else if (name === "side") sound(svc.callerSide());
  else if (name === "undo") sound(svc.callerUndo() ? "back" : "error");
  else if (name.startsWith("slot")) {
    try {
      svc.callerCall(Number(name.slice(4)), null, "hotkey");
      sound("ok");
    } catch (e) {
      svc.say(`call: ${(e as Error).message}`);
      sound("error");
    }
  }
}

// ---- start and quit --------------------------------------------------------------------------------

/** Where the app's shipped files are: resources/<name> when installed, the repo in dev. */
const resource = (name: string) => (app.isPackaged ? path.join(process.resourcesPath, name) : path.join(REPO, "r6playbook", name));
function tessdata(): string {
  if (app.isPackaged) return path.join(process.resourcesPath, "tessdata");
  for (const d of [path.join(REPO, "r6playbook", "bin", "tesseract", "tessdata"), "C:/Program Files/Tesseract-OCR/tessdata"]) if (fs.existsSync(path.join(d, "eng.traineddata"))) return d;
  return "";
}

function start(): void {
  app.on("window-all-closed", () => {
    /* the tray keeps the app running */
  });

  app.on("before-quit", (e) => {
    if (quitting) return;
    e.preventDefault(); // a recording is finished into its file first; then we exit
    quitting = true;
    log("quitting: finishing any recording");
    main?.hide();
    caller?.close();
    liveTips?.close();
    void (async () => {
      if (recorder.busy) await recorder.finish();
      svc?.stopScans(); // stopped scans run again next time
      shortcuts?.stop();
      sounds.closeSounds();
      api?.close();
      tray?.destroy();
      app.exit(0);
    })();
  });

  app.whenReady().then(async () => {
    log(`${TITLE} ${app.getVersion()} (ow-electron: ${Boolean(ow)}; app id: ${process.env.OVERWOLF_APP_UID ?? "-"})`);
    setVideos(path.join(app.getPath("videos"), TITLE));
    setDataDir(dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }));
    svc = new AppService({ ...apiCtx, scansDir: dataPath("recorded"), logDir: path.join(DATA, "logs") }, hooks, app.getVersion());
    watchPackages();
    makeTray();
    createMain();
    try {
      api = new ApiServer(token, (l) => log(l));
      staticRoutes(api, pageDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), token);
      matchRoutes(api, apiCtx);
      matchDetailRoutes(api, apiCtx);
      shareRoutes(api, apiCtx, snapper, PAGE_URL);
      homeRoutes(api, apiCtx);
      coachRoutes(api, apiCtx, (l) => log(l));
      teamRoutes(api, apiCtx, (l) => log(l));
      appRoutes(api, svc, appShell);
      // the Home card's still from the recording (/thumb/<match id>/<seconds>), cached in recorded/thumbs
      api.on("GET", "/thumb/*", async (req, res) => {
        const [id, t] = req.path.split("/").slice(2).map(Number);
        if (!Number.isInteger(id) || !Number.isFinite(t)) throw new HttpError(400, "bad time");
        const video = matchFile(apiCtx.db, id, "video");
        if (!video) throw new HttpError(404, "no picture");
        const at = Math.max(0, Math.round(t * 10) / 10);
        const out = path.join(dataPath("recorded"), "thumbs", `${path.parse(video).name}_${at.toFixed(1)}.jpg`);
        if (!fs.existsSync(out)) {
          let p = thumbs.get(out);
          if (!p) {
            p = runJob({ kind: "thumb", video, start: at, out, dataDir: dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), model: "" }, () => {}, `thumb-${thumbs.size}`)
              .done.catch((e) => (log(`thumbnail: ${String(e?.message || e).split(/\r?\n/)[0]}`), false))
              .finally(() => thumbs.delete(out));
            thumbs.set(out, p);
          }
          if (!(await p) || !fs.existsSync(out)) throw new HttpError(404, "no picture");
        }
        send(res, 200, fs.readFileSync(out), "image/jpeg");
      });
      // the in-game playbook's Bans tab (core/matchBans.ts): each round's two bans, pre-filled with the
      // likeliest. ?round= shows another round of this match (to fill one in later).
      const COMMON = { attack: ["Thatcher", "Ace", "Thermite", "Twitch", "Deimos", "Ash", "Nomad", "Sledge"], defense: ["Mira", "Kaid", "Bandit", "Azami", "Valkyrie", "Aruni", "Echo", "Thorn"] };
      type BanSide = "attack" | "defense";
      /** Your team's side in a round of the match being played: as saved with its bans, else from the
       * side now and the swap rules. */
      const banSide = (lv: ReturnType<typeof overlay.live>, round: number): BanSide | null => {
        const saved = matchBans.get(lv.id).rounds?.[String(round)]?.side;
        if (saved) return saved;
        if (lv.side !== "attack" && lv.side !== "defense") return null;
        return lv.round ? sideFor(round, firstSideFrom(lv.round, lv.side)) : lv.side;
      };
      api.on("GET", "/api/live/bans", (req) => {
        const lv = overlay.live();
        const now = Math.min(Math.max(lv.round || 1, 1), BAN_ROUNDS);
        const round = Math.min(Math.max(Number(req.query.get("round")) || now, 1), BAN_ROUNDS);
        const side = banSide(lv, round);
        const base = { live: lv.inMatch && Boolean(lv.id), id: lv.id, round, now, overtime: (lv.round || 0) > BAN_ROUNDS, side };
        if (!side) return { ...base, known: false };
        const b = matchBans.get(lv.id);
        const r = b.rounds?.[String(round)] ?? { side, ours: null, theirs: null };
        // already banned earlier this half (a ban isn't made twice), then the likeliest
        const earlier = { against: [] as string[], ours: [] as string[] };
        for (const n of banRounds(round, side, b.rounds).filter((n) => n < round)) {
          const e = b.rounds?.[String(n)];
          if (e?.theirs) earlier.against.push(e.theirs);
          if (e?.ours) earlier.ours.push(e.ours);
        }
        const hist = matchBans.history(), map = lv.map || null;
        let worth: string[] = [];
        try {
          const v = pickBan(stored(apiCtx.replayStore), map, "attack");
          worth = (opposite(side) === "attack" ? v.ban_attack : v.ban_defense).rows.map((x: any) => x.name);
        } catch {
          /* no history */
        }
        const mine = (s: BanSide) => (op: string) => sideOps(s).includes(op);
        const likely = {
          theirs: likelyBans(hist, "theirs", side, map, earlier.against, COMMON[side], [], mine(side)).slice(0, 6),
          ours: likelyBans(hist, "ours", opposite(side), map, earlier.ours, COMMON[opposite(side)], worth, mine(opposite(side))).slice(0, 6),
        };
        const list = (s: BanSide, no: string[]) => sideOps(s).filter((o) => !no.includes(o));
        return {
          ...base, known: true, bans: { ours: r.ours, theirs: r.theirs }, earlier, likely,
          ops: { theirs: list(side, earlier.against), ours: list(opposite(side), earlier.ours) },
          filled: Object.fromEntries(Array.from({ length: now }, (_, i) => [i + 1, Boolean(b.rounds?.[String(i + 1)]?.theirs)])),
        };
      });
      api.on("POST", "/api/live/bans", (req) => {
        const lv = overlay.live(), b = req.body || {};
        if (!lv.id) throw new HttpError(409, "no match being played");
        const round = Math.min(Math.max(Number(b.round) || lv.round || 1, 1), BAN_ROUNDS);
        const side = banSide(lv, round);
        if (!side) throw new HttpError(409, "your side isn't known yet");
        let out = matchBans.get(lv.id);
        // {team, op}, or both at once: {ops: {theirs, ours}}; theirs bans one of your side, yours one of theirs
        const ops: Record<string, any> = b.ops && typeof b.ops === "object" ? b.ops : { [b.team === "ours" ? "ours" : "theirs"]: b.op };
        for (const team of ["theirs", "ours"] as const) {
          if (!(team in ops)) continue;
          const of = team === "theirs" ? side : opposite(side);
          const op = ops[team] && sideOps(of).includes(String(ops[team])) ? String(ops[team]) : null;
          out = matchBans.set(lv.id, round, side, team, op, { map: lv.map, mode: lv.mode });
        }
        return { bans: out.rounds?.[String(round)] ?? null };
      });
      // the Strats tab: the map's sites and the strats for your side, with the match's bans
      api.on("GET", "/api/sitestrats", (req) => {
        const lv = overlay.live(), q = req.query;
        const side = q.get("side") === "defense" ? "defense" : "attack";
        const map = q.get("map") || lv.map || null;
        let prefer: string[] = [];
        try {
          prefer = pickBan(stored(apiCtx.replayStore), map, side).pick.rows.map((r: any) => r.name);
        } catch {
          /* no history */
        }
        const site = Number(q.get("site")) || null;
        // only the enemy's bans stop your team: yours only stop theirs
        return stratsView(map, side, site, matchBans.inEffect(lv.id, lv.round || 1, side).against, prefer);
      });
      // a tab or site clicked on the in-game playbook
      api.on("POST", "/api/overlay/state", async (req) => overlay.setState(req.body || {}));
      api.on("GET", "/api/scoreboard", () => scoreboardView(apiCtx, gameEvents.current));
      // the live tips window: the Stage, the numbers and a reminder, from the game events
      let personal: { at: number; tips: Personal } = { at: 0, tips: new Map() };
      api.on("GET", "/api/live/stage", () => {
        const file = gameEvents.current;
        if (!file || !fs.existsSync(file)) return { active: false };
        if (Date.now() - personal.at > 10 * 60_000) {
          try {
            personal = { at: Date.now(), tips: personalTips(apiCtx) };
          } catch {
            personal = { at: Date.now(), tips: new Map() };
          }
        }
        return liveStage(readLog(file), Date.now() / 1000, personal.tips);
      });
      // a middle click on the scoreboard (or its close button): take the mouse, or give it back
      api.on("POST", "/api/scoreboard/interact", async (req) => ({ interactive: await scoreboard.setInteractive(Boolean(req.body?.on)) }));
      api.on("POST", "/api/scoreboard/drag", () => ({ dragging: scoreboard.startDragging() }));
      api.on("POST", "/api/scoreboard/fit", (req) => {
        const b = req.body || {};
        const pair = (v: any): [number, number] | null => (Array.isArray(v) && v.length === 2 && v.every((x) => Number.isFinite(Number(x))) ? [Number(v[0]), Number(v[1])] : null);
        return { size: scoreboard.fit(pair(b.nat), pair(b.size)) };
      });
      await api.listen(PORT);
    } catch (e: any) {
      quitting = true;
      const why = e?.code === "EADDRINUSE" ? `${TITLE} is already running (port ${PORT} is taken). Quit the other copy from its tray icon first.` : e?.message || String(e);
      log(`couldn't start: ${why}`);
      await dialog.showMessageBox({ type: "error", title: TITLE, message: `${TITLE} couldn't start.`, detail: `${why}\n\nIts log is in ${path.join(DATA, "logs")}.` });
      app.exit(1);
      return;
    }
    shortcuts = new Shortcuts(onKey, () => svc.numpadWanted(), (l) => svc.say(l));
    shortcuts.start(cleanHotkeys(svc.settings.hotkeys));
    importMatches("start");
    gameEvents.on("match-start", () => {
      if (svc.settings.live_tips !== false) openLiveTips(false);
    });
    gameEvents.on("match-end", () => setTimeout(() => importMatches("match end"), 8000)); // the end screen's roster first
    gameEvents.on("exit", () => setTimeout(() => importMatches("Siege closed"), 2000));
    recorder.onState = (s) => {
      recState = { siege: s.siege, in_match: s.in_match, started: s.started };
      shortcuts?.checkNumpad();
    };
    recorder.report("started");
    void (async () => {
      await watchSiege(); // before any scan: a scan waits while Siege runs
      const n = await svc.fixRecordings();
      if (n) log(`${n} recording(s) made seekable`);
      await recorder.handOverLeftovers();
      const k = svc.resumeScans();
      if (k) svc.say(`${k} recording(s) not scanned yet: queued`);
    })();
    svc.checkMessages(false); // what's there at start: counted, not notified
    setInterval(() => {
      try {
        svc.checkMessages(true);
      } catch (e) {
        svc.say(`messages: ${(e as Error).message}`);
      }
    }, 30_000);
    setInterval(() => writeSnapshot(apiCtx, false, (l) => log(l)), 60_000); // new match, scan, call or edit
    log("loading the page");
    await main?.loadURL(PAGE_URL).catch(() => {});
    void consentThenAds();
  });
}

// ---- matches from game events (core/gepMatch, ported from r6playbook/gep_match.py) ---------------

/** The data the app's own API reads and writes (all in %LOCALAPPDATA%\R6 Playbook). */
const thumbs = new Map<string, Promise<any>>(); // stills being made (one job per picture)
const apiCtx = {
  db: dataPath("history.db"), replayStore: dataPath("replays"), scrimStore: dataPath("scrims.json"), settings: dataPath("app_settings.json"),
  profile: dataPath("profile.json"), playbookDir: dataPath(),
};

/** The page's token for changes (it's put into the page; other local programs don't have it). */
const token = randomBytes(24).toString("base64url");

/** What the service needs from this side (api/appService.ts). */
const hooks: Hooks = {
  gameRunning: () => recorder.siegeOpen || siegeRunning(),
  runScan: (video, out, progress, line, jobs) => {
    const paths = { dataDir: dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), model: resource(path.join("models", "hud.onnx")), tessdata: tessdata() };
    const job = scanInParts(video, out, progress, jobs, paths, line);
    return { done: job.done.then(() => undefined), cancel: job.cancel };
  },
  recorder: () => recState,
  record: (what) => void recorder.manual(what),
  importMatches: (why) => importMatches(why),
  snapshot: (force) => writeSnapshot(apiCtx, force, (l) => log(l)),
  hotkeyStatus: () => shortcuts?.status() ?? {},
  rebindHotkeys: () => {
    shortcuts?.bind(cleanHotkeys(svc.settings.hotkeys));
    scoreboard.bind();
    void overlay.refresh();
  },
  changed: () => {},
  notify: (title, text) => {
    if (Notification.isSupported()) new Notification({ title: title || TITLE, body: text || "", icon: ICON }).show();
  },
};

// ---- the graphics card check (r6playbook/gpu.py): can the HUD model run on it? -------------------

const GPU_FILE = () => dataPath("gpu.json");
let gpuChecking = false;

function gpuSummary(c: any): any[] {
  if (!c) return [];
  const hud = c.hud || {};
  const rows: any[] = [];
  if (hud.gpu) rows.push({ part: "HUD reading", ok: true, text: "on the graphics card (DirectML)" });
  else if (hud.error) rows.push({ part: "HUD reading", ok: false, text: `the HUD model couldn't start, so scans read the HUD with text recognition only (slower, less accurate). ${hud.error}` });
  else rows.push({ part: "HUD reading", ok: false, text: "no graphics card the model can use (DirectML): scans read the HUD with text recognition only, which is slower and less accurate. Updating the graphics driver may help." });
  rows.push({ part: "Video", ok: true, text: "decoded on the CPU, ahead of the HUD reading (faster than the card's decoder here, which has to copy every frame back)" });
  return rows;
}

function gpuStatus(): any {
  let c: any = null;
  try {
    c = JSON.parse(fs.readFileSync(GPU_FILE(), "utf8"));
  } catch {
    /* not checked yet */
  }
  return { check: c, rows: gpuSummary(c), checking: gpuChecking, stale: !c || c.version !== app.getVersion() };
}

async function adapterName(): Promise<string | null> {
  try {
    const info: any = await app.getGPUInfo("complete");
    const r = String(info?.auxAttributes?.glRenderer || "");
    const m = /ANGLE \(([^,]+),\s*([^(]+?)\s*(\(|Direct3D|$)/.exec(r);
    return m ? m[2].trim() : r || null;
  } catch {
    return null;
  }
}

/** Runs the check in a scanner window (it loads the model on the graphics card); false when one runs. */
function gpuCheck(): boolean {
  if (gpuChecking) return false;
  gpuChecking = true;
  void (async () => {
    const out: any = { version: app.getVersion(), checked: isoLocal(new Date()), adapter: await adapterName(), hud: { provider: null, gpu: false, error: null }, decode: "cpu" };
    try {
      const r = await runJob({ kind: "gpu", dataDir: dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), model: resource(path.join("models", "hud.onnx")) }, () => {}, "gpu-check").done;
      out.hud = { provider: r.provider, gpu: r.gpu, error: r.error };
    } catch (e) {
      out.hud.error = String((e as Error).message || e).split(String.fromCharCode(10))[0].slice(0, 300);
    }
    try {
      writeJson(GPU_FILE(), out);
    } catch (e) {
      log(`gpu check: ${(e as Error).message}`);
    }
    gpuChecking = false;
  })();
  return true;
}

/** Microphones and monitors for the settings (monitors numbered as the recorder takes them). */
async function devices(): Promise<any> {
  const out: any = { mics: [], monitors: [] };
  out.mics = (await recorder.microphones()).map((m) => ({ name: m.name, default: false }));
  if (!out.mics.length) out.mics_error = "Overwolf's recorder hasn't started yet: Windows' default microphone is used";
  const primary = screen.getPrimaryDisplay();
  const ordered = [...screen.getAllDisplays()].sort((a, b) => Number(b.id === primary.id) - Number(a.id === primary.id) || a.bounds.x - b.bounds.x || a.bounds.y - b.bounds.y);
  out.monitors = ordered.map((d, i) => ({ number: i + 1, name: d.label || `Display ${i + 1}`, size: `${Math.round(d.size.width * d.scaleFactor)}x${Math.round(d.size.height * d.scaleFactor)}`, main: d.id === primary.id }));
  return out;
}

/** What the page asks of the window side (api/routes/app.ts). */
const appShell: Shell = {
  version: app.getVersion(),
  openCaller: () => openCaller(),
  tour: (on) => {
    tourOn = on; // remembered: the tour can start before the rail does
    rail?.pause(on);
  },
  privacy: () => {
    if (!ow) return false;
    void openPrivacy();
    return true;
  },
  pickFolder: (start) => pickFolder(start),
  openExternal: (url) => void shell.openExternal(url),
  showInFolder: (f) => shell.showItemInFolder(f),
  playSound: (kind, volume) => sounds.play(kind, volume),
  gpuStatus,
  gpuCheck,
  devices,
  diagnostics: async () => svc.diagnostics(app.getPath("downloads"), { gpu: gpuStatus().check }),
};

function importMatches(why: string): void {
  try {
    const store = dataPath("replays");
    const got = importLogs(dataPath("gep"), store, dataPath(), latestSeason(store), (l) => log(l));
    if (got.length) {
      log(`matches: ${got.length} from game events (${why})`);
      svc?.reanalyse(); // a scan of that match is corrected by its record
      writeSnapshot(apiCtx, false, (l) => log(l)); // the team folder gets the new match (when there's one)
    }
  } catch (e) {
    log(`matches: couldn't read the game events (${why}): ${(e as Error).message}`);
  }
}

// ---- consent and ads (phase 7) --------------------------------------------------------------------

let rail: AdRail | null = null;
let tourOn = false;

/** Overwolf's consent (CMP) first layer on every launch where it's needed (the installer may have
 * shown it already: then the check says no), and only then the ad rail, so no ad is requested
 * before the player has answered. Never stops the app: a failure just goes on to the rail. */
async function consentThenAds(): Promise<void> {
  if (!ow || !main) return; // plain Electron: no consent window and no ads
  try {
    if (await ow.shouldShowCMPFirstLayer()) {
      log("consent: showing the first layer");
      await ow.openCMPFirstLayerWindow({ parent: main });
    }
  } catch (e) {
    log(`consent: couldn't show the first layer: ${(e as Error)?.message ?? e}`);
  }
  if (!main || main.isDestroyed()) return;
  rail = new AdRail(main, log);
  rail.start();
  if (tourOn) rail.pause(true);
}

const snapper = makeSnapper(path.join(app.getPath("pictures"), TITLE), (l) => log(l), (video, start, end, out) =>
  runJob({ kind: "gif", video, start, end, out, dataDir: dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), model: "" }, () => {}, "share-gif")
    .done.then((ok) => Boolean(ok) && fs.existsSync(out))
    .catch((e) => (log(`share gif: ${String(e?.message || e).split(String.fromCharCode(10))[0].trim()}`), false)),
);

/** A folder for the page (Edit + > Export to another folder): Windows' own folder dialog. */
async function pickFolder(start: string): Promise<string | null> {
  let folder: string | null = null;
  try {
    const opts: Electron.OpenDialogOptions = { title: "Choose a folder", properties: ["openDirectory", "createDirectory"] };
    if (start) opts.defaultPath = start;
    const r = main ? await dialog.showOpenDialog(main, opts) : await dialog.showOpenDialog(opts);
    folder = r.canceled ? null : r.filePaths[0] || null;
  } catch (e) {
    log(`folder dialog: ${(e as Error).message}`);
  }
  return folder;
}

/** Settings > Privacy > Manage: the CMP's detailed settings (its second layer). */
async function openPrivacy(): Promise<void> {
  if (!ow) return;
  try {
    if (main) showMain();
    await ow.openAdPrivacySettingsWindow(main ? { parent: main } : undefined);
  } catch (e) {
    log(`consent: couldn't open the privacy settings: ${(e as Error)?.message ?? e}`);
  }
}

// ---- single instance (last, so everything above is initialized) ----------------------------------

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", () => showMain());
  start();
}
