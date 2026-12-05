/**
 * The in-game scoreboard: shown only while the player holds its key (` or ~ by default; Settings:
 * "scoreboard_key"), like Siege's own scoreboard, and gone when it's let go. Nothing opens it but
 * the player, so it never stays over the game on its own (Overwolf's overlay rules).
 *
 * It's an Overwolf overlay window with the page's ?view=scoreboard (data: api/scoreboard.ts),
 * semi-transparent, near the top of the game (or where the player dragged it: <data>/scoreboard.json).
 *
 * Two modes:
 *   watching     (while the key is held) the game keeps the mouse and keys; the window only hears
 *                the mouse (passThroughAndNotify), so a middle click on it can switch modes;
 *   interactive  (a middle click while it shows) the window takes the mouse: drag it by its header,
 *                click it. It stays up when the key is let go. Where Siege hides the cursor (in a
 *                round) Overwolf's exclusive mode shows it and holds the game's input. A middle click
 *                again, its close button or the key again ends it.
 */
import * as fs from "fs";
import type { GameEventLog } from "./gep";

const W = 760, H = 480;
const NAMES = ["r6pb-scoreboard", "r6pb-scoreboard-shift"];

/** The keys the setting offers: KeyboardEvent.code, and how Settings shows it. */
export const SCOREBOARD_KEYS: Record<string, string> = {
  Backquote: "` or ~",
  Tab: "Tab (with Siege's scoreboard)",
  Backslash: "\\",
  ...Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`F${i + 1}`, `F${i + 1}`])),
  off: "Off",
};
export const cleanScoreboardKey = (v: any) => (typeof v === "string" && v in SCOREBOARD_KEYS ? v : "Backquote");

type Log = (line: string) => void;

export class Scoreboard {
  private api: any = null;
  private win: any = null;
  private mode: "watching" | "interactive" | "" = ""; // the open window's input mode
  private injected = false;
  private held = false;
  private interactive = false;
  private exclusive = false;
  private bound = "";
  private pos: { x: number; y: number } | null = null;

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string,
    private key: () => string, // Settings: "scoreboard_key"
    private log: Log,
    private posFile = "", // <data>/scoreboard.json
  ) {
    try {
      const p = JSON.parse(fs.readFileSync(posFile, "utf8"));
      if (Number.isFinite(p.x) && Number.isFinite(p.y)) this.pos = { x: p.x, y: p.y };
    } catch {
      /* first time: centred near the top */
    }
    events.on("exit", () => {
      this.injected = false;
      this.close();
    });
  }

  attach(api: any): void {
    if (this.api) return;
    this.api = api;
    api.on("game-injected", () => {
      this.injected = true;
      this.bind();
    });
    api.on("game-exit", () => {
      this.injected = false;
      this.close();
    });
    this.bind();
  }

  /** (Re)binds the key, with and without Shift (` and ~ are one key); the setting may have changed. */
  bind(): void {
    if (!this.api) return;
    const key = cleanScoreboardKey(this.key());
    if (key === this.bound) return;
    for (const n of NAMES) {
      try {
        this.api.hotkeys.unregister(n);
      } catch {
        /* wasn't there */
      }
    }
    this.bound = key;
    if (key === "off") {
      this.log("scoreboard: off");
      return;
    }
    try {
      const on = (_k: any, state: string) => {
        if (state !== "pressed") return void this.release();
        if (this.interactive) return void this.setInteractive(false); // the key again ends it
        void this.show();
      };
      this.api.hotkeys.register({ name: NAMES[0], keyCode: key, passthrough: true }, on);
      this.api.hotkeys.register({ name: NAMES[1], keyCode: key, modifiers: { shift: true }, passthrough: true }, on);
      this.log(`scoreboard: hold ${SCOREBOARD_KEYS[key]} to see it`);
    } catch (e) {
      this.log(`scoreboard: key ${key} not registered: ${(e as Error).message}`);
    }
  }

  /** The window in the input mode wanted (made again when the mode changes: Overwolf sets it at creation). */
  private async ensure(mode: "watching" | "interactive"): Promise<void> {
    if (this.win && !this.win.window.isDestroyed() && this.mode === mode) return;
    await this.closeAndWait();
    this.win = await this.api.createWindow({
      // a name per mode: Overwolf wants each open window's name unique, and the other one may still be closing
      name: mode === "watching" ? "r6pb-scoreboard" : "r6pb-scoreboard-drag",
      width: W,
      height: H,
      show: false,
      transparent: true, // the panel is semi-transparent (the page's #sb), the corners clear
      frame: false,
      resizable: false,
      skipTaskbar: true,
      // watching: the game keeps the mouse, the window hears it (a middle click); interactive: the window takes it
      passthrough: mode === "watching" ? "passThroughAndNotify" : "noPassThrough",
      zOrder: "topMost",
      ignoreKeyboardInput: true,
      dpiAware: true,
      webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
    });
    this.mode = mode;
    this.win.window.on("moved", () => this.keepPosition());
    await this.win.window.loadURL(`${this.pageUrl()}?view=scoreboard${mode === "interactive" ? "&interactive=1" : ""}`);
  }

  private async show(): Promise<void> {
    if (!this.api || !this.injected || this.held) return;
    this.held = true;
    try {
      const fresh = !this.win || this.win.window.isDestroyed() || this.mode !== "watching";
      await this.ensure("watching");
      if (!fresh) await this.win.window.webContents.executeJavaScript("window.sbRefresh&&sbRefresh()").catch(() => {});
      if (!this.held) return; // let go while it loaded
      this.place();
      this.win.window.showInactive();
    } catch (e) {
      this.log(`scoreboard: couldn't show: ${(e as Error).message}`);
    }
  }

  /** The key was let go: gone, unless the player made it interactive. */
  private release(): void {
    this.held = false;
    if (this.interactive) return;
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.hide();
    } catch {
      /* gone with the game */
    }
  }

  /** A middle click on it (the page asks: POST /api/scoreboard/interact), or its close button. */
  async setInteractive(on: boolean): Promise<boolean> {
    if (!this.api || !this.injected) return false;
    if (on === this.interactive) return on;
    this.interactive = on;
    try {
      if (on) {
        await this.ensure("interactive");
        this.place();
        this.win.window.show();
        this.win.window.focus();
        // in a round Siege hides the cursor: exclusive mode shows it and holds the game's input
        if (!this.api.getActiveGameInfo?.()?.gameInputInfo?.canInterceptInput) {
          this.api.enterExclusiveMode({ backgroundColor: "rgba(0,0,0,0.15)", centerCursor: false });
          this.exclusive = true;
        }
        this.log("scoreboard: interactive");
      } else {
        this.leaveExclusive();
        this.keepPosition();
        if (this.held) {
          await this.ensure("watching");
          this.place();
          this.win.window.showInactive();
        } else await this.closeAndWait();
        this.log("scoreboard: back to watching");
      }
    } catch (e) {
      this.log(`scoreboard: couldn't switch: ${(e as Error).message}`);
    }
    return this.interactive;
  }

  private leaveExclusive(): void {
    if (!this.exclusive) return;
    this.exclusive = false;
    try {
      this.api.exitExclusiveMode();
    } catch {
      /* the game went */
    }
  }

  /** Where the player dragged it, kept inside the game; the first time, centred near the top. */
  private place(): void {
    const size = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (!size || !this.win) return;
    const x = this.pos ? this.pos.x : Math.round((size.width - W) / 2), y = this.pos ? this.pos.y : Math.round(size.height * 0.12);
    this.win.window.setPosition(Math.max(0, Math.min(size.width - W, x)), Math.max(0, Math.min(size.height - H, y)));
  }

  private keepPosition(): void {
    try {
      if (!this.win || this.win.window.isDestroyed()) return;
      const [x, y] = this.win.window.getPosition();
      if (this.pos && this.pos.x === x && this.pos.y === y) return;
      this.pos = { x, y };
      if (this.posFile) fs.writeFileSync(this.posFile, JSON.stringify(this.pos));
    } catch {
      /* the window went with the game */
    }
  }

  /** Closes the window and waits until it's gone (Overwolf frees its name then). */
  private async closeAndWait(): Promise<void> {
    const w = this.win?.window;
    if (!w || w.isDestroyed()) return void this.close(false);
    const gone = new Promise<void>((res) => {
      w.once("closed", () => res());
      setTimeout(res, 1500); // never wait forever
    });
    this.close(false);
    await gone;
  }

  private close(all = true): void {
    if (all) {
      this.held = false;
      this.interactive = false;
      this.leaveExclusive();
    }
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.close();
    } catch {
      /* gone with the game */
    }
    this.win = null;
    this.mode = "";
  }
}
