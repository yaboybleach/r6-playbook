/**
 * The in-game scoreboard: shown only while the player holds its key (` or ~ by default; Settings:
 * "scoreboard_key"), like Siege's own scoreboard, and gone when it's let go. Nothing opens it but
 * the player, so it never stays over the game during play (Overwolf's overlay rules).
 *
 * It's an Overwolf overlay window with the page's ?view=scoreboard (data: api/scoreboard.ts). Clicks
 * and keys go to the game (the key too: the scoreboard only watches it), it's semi-transparent, centred near
 * the top of the game, and it reads the match again each time it's shown.
 */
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
  private injected = false;
  private held = false;
  private bound = "";

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string,
    private key: () => string, // Settings: "scoreboard_key"
    private log: Log,
  ) {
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
      const on = (_k: any, state: string) => void (state === "pressed" ? this.show() : this.hide());
      this.api.hotkeys.register({ name: NAMES[0], keyCode: key, passthrough: true }, on);
      this.api.hotkeys.register({ name: NAMES[1], keyCode: key, modifiers: { shift: true }, passthrough: true }, on);
      this.log(`scoreboard: hold ${SCOREBOARD_KEYS[key]} to see it`);
    } catch (e) {
      this.log(`scoreboard: key ${key} not registered: ${(e as Error).message}`);
    }
  }

  private async show(): Promise<void> {
    if (!this.api || !this.injected || this.held) return;
    this.held = true;
    try {
      if (!this.win || this.win.window.isDestroyed()) {
        this.win = await this.api.createWindow({
          name: "r6pb-scoreboard",
          width: W,
          height: H,
          show: false,
          transparent: true, // the panel is semi-transparent (the page's #sb), the corners clear
          frame: false,
          resizable: false,
          skipTaskbar: true,
          passthrough: "passThrough", // display only: the mouse stays with the game
          zOrder: "topMost",
          ignoreKeyboardInput: true,
          dpiAware: true,
          webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
        });
        await this.win.window.loadURL(`${this.pageUrl()}?view=scoreboard`);
      } else {
        await this.win.window.webContents.executeJavaScript("window.sbRefresh&&sbRefresh()").catch(() => {});
      }
      if (!this.held) return; // let go while it loaded
      const size = this.api.getActiveGameInfo?.()?.gameWindowInfo?.size;
      if (size) this.win.window.setPosition(Math.max(0, Math.round((size.width - W) / 2)), Math.round(size.height * 0.12));
      this.win.window.showInactive();
    } catch (e) {
      this.log(`scoreboard: couldn't show: ${(e as Error).message}`);
    }
  }

  private hide(): void {
    this.held = false;
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.hide();
    } catch {
      /* gone with the game */
    }
  }

  private close(): void {
    this.held = false;
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.close();
    } catch {
      /* gone with the game */
    }
    this.win = null;
  }
}
