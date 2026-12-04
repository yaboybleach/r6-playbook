/**
 * R6 Playbook on ow-electron: the desktop shell (docs/plan_ow_electron.md, phase 1).
 *
 * This process owns the window, the tray, single instance and Overwolf's packages. The Python
 * helper (helper.ts) serves the page and does the analysis, as the app always has.
 */
import { app, BrowserWindow, dialog, Menu, Notification, shell, Tray } from "electron";
import * as fs from "fs";
import * as path from "path";
import { AdRail } from "./ads";
import { data as dataPath, pageDir } from "./api/paths";
import { dataDir, setDataDir } from "./core/gameData";
import { importLogs } from "./core/gepMatch";
import { latestSeason } from "./core/replays";
import { coachRoutes } from "./api/routes/coach";
import { homeRoutes } from "./api/routes/home";
import { teamRoutes } from "./api/routes/team";
import { writeSnapshot } from "./api/teamService";
import { matchDetailRoutes } from "./api/routes/matchDetail";
import { matchRoutes } from "./api/routes/matches";
import { staticRoutes } from "./api/routes/static";
import { ApiServer } from "./api/server";
import { GameEventLog } from "./gep";
import { ALREADY_RUNNING, Helper, ShellEvent } from "./helper";
import { PlaybookOverlay } from "./overlay";
import { MatchRecorder, RecorderSettings } from "./recorder";

const TITLE = "R6 Playbook";
const BG = "#0b0d10"; // the page's --bg
const PORT = Number(process.env.R6PB_PORT) || 8766; // the app's API and page (desktop/src/api)
const HELPER_PORT = PORT + 2; // the Python helper, behind it, while parts move over (docs/plan_in_app.md)
const PAGE_URL = `http://localhost:${PORT}/`;
const REPO = path.resolve(__dirname, "..", ".."); // dev: desktop/dist -> the repo
const ICON = path.join(__dirname, "..", "assets", "icon.ico");
const DATA = path.join(process.env.LOCALAPPDATA || app.getPath("userData"), TITLE); // the helper's data folder too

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

// Overwolf's recorder records the matches, and the helper's own recorder stays off. In dev,
// R6PB_OW_RECORDER=0 (desktop/.env) leaves recording to the helper instead.
const OW_RECORDER = process.env.R6PB_OW_RECORDER !== "0";

/** The player's settings, from the helper (it knows where its settings file is). */
async function recorderSettings(): Promise<RecorderSettings> {
  const s = await helper?.recorderSettings();
  return {
    folder: s?.folder || path.join(app.getPath("videos"), TITLE),
    fps: Number(s?.fps) || 60,
    mic: s?.mic || null,
    monitor: s?.monitor ? Number(s.monitor) : null,
  };
}

// The in-game playbook (overlay): match found, bans and picks only (Settings: "overlay")
const overlay = new PlaybookOverlay(
  gameEvents,
  () => PAGE_URL,
  async () => (await helper?.recorderSettings())?.overlay !== false,
  (l) => log(l),
  path.join(DATA, "overlay.json"),
);

const recorder = OW_RECORDER
  ? new MatchRecorder(gameEvents, recorderSettings, (l) => log(l), (video) => helper?.recordingSaved(video) ?? Promise.resolve(false),
      path.join(DATA, "recordings"))
  : null;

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
    if (name === "recorder") recorder?.attach((pk as any).recorder);
    if (name === "overlay") overlay.attach((pk as any).overlay);
    if (name === "utility") recorder?.attachUtility((pk as any).utility);
  });
  pk.on("failed-to-initialize", (_e, name) => log(`Overwolf package failed to load: ${name}`));
  pk.on("crashed", (_e, canRecover) => log(`an Overwolf package crashed (recovers: ${canRecover})`));
  if (!process.env.OW_CLI_API_KEY && !app.isPackaged) {
    log("no OW_CLI_API_KEY: Overwolf's packages won't load in dev (desktop/.env)");
  }
}

// ---- windows -------------------------------------------------------------------------------------

let helper: Helper;
let api: ApiServer | null = null;
let main: BrowserWindow | null = null;
let caller: BrowserWindow | null = null;
let tray: Tray | null = null;
let quitting = false;
let helperQuitMeant = false; // the helper said "quit" first (an update's hand-over, Quit from the page)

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
    if (isAppUrl(url) && new URL(url).searchParams.get("view") === "caller") openCaller();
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

function makeWindow(kind: "main" | "caller", dflt: Bounds, min: [number, number], title: string): BrowserWindow {
  const b = loadBounds(kind, dflt);
  const win = new BrowserWindow({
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

function makeTray(): void {
  tray = new Tray(ICON);
  tray.setToolTip(TITLE);
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: `Open ${TITLE}`, click: showMain },
      { label: "Play caller", click: openCaller },
      { type: "separator" },
      { label: "Quit", click: () => app.quit() },
    ]),
  );
  tray.on("click", showMain);
}

function onShellEvent(e: ShellEvent): void {
  if (e.kind === "show") showMain();
  else if (e.kind === "caller") openCaller();
  else if (e.kind === "quit") helperQuitMeant = true;
  else if (e.kind === "record") void recorder?.manual(e.what || "toggle");
  else if (e.kind === "privacy") void openPrivacy();
  else if (e.kind === "pickfolder") void pickFolder(String((e as any).id || ""), String((e as any).start || ""));
  else if (e.kind === "tour") {
    tourOn = Boolean((e as any).on); // remembered: the tour can start before the rail does
    rail?.pause(tourOn);
  }
  else if (e.kind === "notify" && Notification.isSupported()) {
    new Notification({ title: e.title || TITLE, body: e.text || "", icon: ICON }).show();
  }
}

// ---- start and quit --------------------------------------------------------------------------------

function start(): void {
  helper = new Helper({
    packaged: app.isPackaged,
    resourcesPath: process.resourcesPath,
    repoRoot: REPO,
    port: HELPER_PORT,
    // the helper keeps only what isn't ported yet (docs/plan_in_app.md)
    extraArgs: [...(OW_RECORDER ? ["--no-recorder"] : []), "--no-gep-import"],
    log,
  });

  app.on("window-all-closed", () => {
    /* the tray keeps the app running */
  });

  app.on("before-quit", (e) => {
    if (helper.running) {
      e.preventDefault(); // the helper finishes a recording first; then we exit
      if (!quitting) {
        quitting = true;
        log("quitting: asking the helper to finish");
        main?.hide();
        caller?.close();
        void (async () => {
          if (recorder?.busy) await recorder.finish(); // the match file is finished first
          await helper.quit();
        })();
      }
    }
  });

  helper.on("event", onShellEvent);
  helper.on("exit", async (code: number) => {
    if (quitting || helperQuitMeant) {
      quitting = true;
      tray?.destroy();
      app.exit(0);
      return;
    }
    quitting = true;
    if (code === ALREADY_RUNNING) {
      await dialog.showMessageBox({
        type: "info",
        title: TITLE,
        message: `${TITLE} is already running.`,
        detail: "Another copy (an older install, perhaps) has it open. Quit that one from its tray icon, then start this one again.",
      });
    } else {
      await dialog.showMessageBox({
        type: "error",
        title: TITLE,
        message: `${TITLE} stopped unexpectedly.`,
        detail: `Its log is in ${path.join(DATA, "logs")}. Start the app again to carry on.`,
      });
    }
    tray?.destroy();
    app.exit(1);
  });

  app.whenReady().then(async () => {
    log(`${TITLE} ${app.getVersion()} (ow-electron: ${Boolean(ow)}; app id: ${process.env.OVERWOLF_APP_UID ?? "-"}; recorder: ${OW_RECORDER ? "Overwolf" : "the helper's"})`);
    watchPackages();
    makeTray();
    createMain();
    setDataDir(dataDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }));
    try {
      // the app's own API first: the page talks to it, and it passes what isn't ported yet to the helper
      api = new ApiServer(helper.token, () => (helper.running ? helper.base : null), (l) => log(l));
      staticRoutes(api, pageDir({ packaged: app.isPackaged, repoRoot: REPO, resourcesPath: process.resourcesPath }), helper.token);
      matchRoutes(api, { db: dataPath("history.db"), replayStore: dataPath("replays"), scrimStore: dataPath("scrims.json"), settings: dataPath("app_settings.json") });
      const ctx = apiCtx;
      matchDetailRoutes(api, ctx);
      homeRoutes(api, ctx);
      coachRoutes(api, ctx, (l) => log(l));
      teamRoutes(api, ctx, (l) => log(l));
      await api.listen(PORT).catch((e: any) => {
        throw new Error(e?.code === "EADDRINUSE" ? `${TITLE} is already running (port ${PORT} is taken). Quit the other copy first.` : e?.message || String(e));
      });
      helper.start();
      await helper.ready();
    } catch (e) {
      if (quitting) return; // the exit handler has said why
      log(`the helper didn't start: ${(e as Error).message}`);
      quitting = true;
      helper.kill();
      await dialog.showMessageBox({
        type: "error",
        title: TITLE,
        message: `${TITLE} couldn't start.`,
        detail: `${(e as Error).message}\n\nIts log is in ${path.join(DATA, "logs")}.`,
      });
      app.exit(1);
      return;
    }
    helper.pollEvents();
    importMatches("start");
    gameEvents.on("match-end", () => setTimeout(() => importMatches("match end"), 8000)); // the end screen's roster first
    gameEvents.on("exit", () => setTimeout(() => importMatches("Siege closed"), 2000));
    if (recorder) {
      recorder.onState = (s) => void helper.recorderState(s);
      recorder.report("started");
      void recorder.handOverLeftovers();
    }
    log("the helper is up: loading the page");
    await main?.loadURL(PAGE_URL).catch(() => {});
    void consentThenAds();
  });
}

// ---- matches from game events (core/gepMatch, ported from r6playbook/gep_match.py) ---------------

/** The data the app's own API reads and writes (all in %LOCALAPPDATA%\R6 Playbook). */
const apiCtx = {
  db: dataPath("history.db"), replayStore: dataPath("replays"), scrimStore: dataPath("scrims.json"), settings: dataPath("app_settings.json"),
  profile: dataPath("profile.json"), playbookDir: dataPath(),
};

function importMatches(why: string): void {
  try {
    const store = dataPath("replays");
    const got = importLogs(dataPath("gep"), store, dataPath(), latestSeason(store), (l) => log(l));
    if (got.length) {
      log(`matches: ${got.length} from game events (${why})`);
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

/** A folder for the page (Edit + > Export to another folder): Windows' own folder dialog. */
async function pickFolder(id: string, start: string): Promise<void> {
  let folder: string | null = null;
  try {
    const opts: Electron.OpenDialogOptions = { title: "Choose a folder", properties: ["openDirectory", "createDirectory"] };
    if (start) opts.defaultPath = start;
    const r = main ? await dialog.showOpenDialog(main, opts) : await dialog.showOpenDialog(opts);
    folder = r.canceled ? null : r.filePaths[0] || null;
  } catch (e) {
    log(`folder dialog: ${(e as Error).message}`);
  }
  await helper.pickedFolder(id, folder);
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
