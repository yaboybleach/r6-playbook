/**
 * The in-game scoreboard: shown only while the player holds its key (` or ~ by default; Settings:
 * "scoreboard_key") in a round, like Siege's own scoreboard, and gone when it's let go. Outside rounds
 * the same key shows the in-game playbook instead (overlay.ts: Pick / Ban, and the plays). Nothing opens it but
 * the player, so it never stays over the game on its own (Overwolf's overlay rules).
 *
 * It's an Overwolf overlay window with the page's ?view=scoreboard (data: api/scoreboard.ts),
 * semi-transparent, a wide rectangle near the top of the game (or where and as big as the player made
 * it: <data>/scoreboard.json).
 *
 * One window, two states (no new window when it switches):
 *   watching     (while the key is held) the game keeps the mouse and keys; the window hears the
 *                mouse (passThroughAndNotify), so a middle click on it can switch;
 *   interactive  (a middle click on it) it stays up when the key is let go, and takes the mouse:
 *                Overwolf's exclusive mode where Siege hides the cursor (in a round), and the
 *                window asked to take mouse events. Drag it by its header, click it. A middle click
 *                again, its close button or the key again ends it.
 */
import * as fs from "fs";
import type { GameEventLog } from "./gep";

const W0 = 820, H0 = 560; // before the page has measured itself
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

/** Where the key goes when it isn't for the scoreboard: the in-game playbook (overlay.ts), outside
 * rounds. */
export interface KeyRoute {
  wants(): boolean;
  hold(down: boolean): void;
}

export class Scoreboard {
  private api: any = null;
  private win: any = null;
  private injected = false;
  private held = false;
  private interactive = false;
  private exclusive = false;
  private bound = "";
  private route: KeyRoute | null = null;
  private routed = false; // the key that's down went to the route
  private pos: { x: number; y: number } | null = null;
  private size: [number, number] = [W0, H0]; // the window's size
  private chosen: [number, number] | null = null; // the size the player dragged it to (kept)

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
      if (Number.isFinite(p.w) && Number.isFinite(p.h)) this.chosen = this.size = [p.w, p.h];
    } catch {
      /* first time: centred near the top */
    }
    events.on("exit", () => {
      this.injected = false;
      this.close();
    });
  }

  /** The key outside rounds goes to the in-game playbook. */
  routeTo(r: KeyRoute): void {
    this.route = r;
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
        if (state !== "pressed") {
          if (!this.routed) return void this.release();
          this.routed = false;
          return void this.route!.hold(false);
        }
        if (this.interactive) return void this.setInteractive(false); // the key again ends it
        if (this.route?.wants()) {
          // not a round: the in-game playbook (Pick / Ban, and the plays in a match)
          this.routed = true;
          return void this.route.hold(true);
        }
        void this.show();
      };
      this.api.hotkeys.register({ name: NAMES[0], keyCode: key, passthrough: true }, on);
      this.api.hotkeys.register({ name: NAMES[1], keyCode: key, modifiers: { shift: true }, passthrough: true }, on);
      this.log(`scoreboard: hold ${SCOREBOARD_KEYS[key]} to see it`);
    } catch (e) {
      this.log(`scoreboard: key ${key} not registered: ${(e as Error).message}`);
    }
  }

  /** The scoreboard's one window (made the first time it's shown). */
  private async ensure(): Promise<void> {
    if (this.win && !this.win.window.isDestroyed()) return;
    this.win = await this.api.createWindow({
      name: "r6pb-scoreboard",
      width: this.size[0],
      height: this.size[1],
      show: false,
      transparent: true, // the panel is semi-transparent (the page's #sb), the corners clear
      frame: false,
      resizable: false,
      skipTaskbar: true,
      passthrough: "passThroughAndNotify", // the game keeps the mouse; the window hears it (a middle click)
      zOrder: "topMost",
      ignoreKeyboardInput: true,
      dpiAware: true,
      webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false }, // quick to draw while hidden
    });
    this.win.window.on("moved", () => this.keepPosition());
    await this.win.window.loadURL(`${this.pageUrl()}?view=scoreboard`);
  }

  /** Tells the page which state it's in (its border, header and hints). */
  private mark(on: boolean): void {
    void this.win?.window?.webContents?.executeJavaScript(`window.sbMode&&sbMode(${on})`).catch(() => {});
  }

  private async show(): Promise<void> {
    if (!this.api || !this.injected || this.held) return;
    this.held = true;
    try {
      const fresh = !this.win || this.win.window.isDestroyed();
      await this.ensure();
      if (!this.held) return; // let go while it loaded
      this.place();
      this.win.window.showInactive();
      // shown at once with what it had; the numbers update while it's up
      if (!fresh) void this.win.window.webContents.executeJavaScript("window.sbRefresh&&sbRefresh()").catch(() => {});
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
    if (!this.api || !this.injected || !this.win || this.win.window.isDestroyed()) return false;
    if (on === this.interactive) return on;
    this.interactive = on;
    const w = this.win.window;
    try {
      if (on) {
        const before = this.api.getActiveGameInfo?.()?.gameInputInfo || {};
        // exclusive mode: the cursor shows and the overlay gets the input (in drone and player view
        // Siege hides the cursor). canInterceptInput says it's available (true in game, in menus too)
        if (before.canInterceptInput !== false) {
          this.api.enterExclusiveMode({ backgroundColor: "rgba(0,0,0,0.15)", centerCursor: false });
          this.exclusive = true;
        }
        try {
          w.setIgnoreMouseEvents(false); // ask the window itself to take the mouse too
        } catch {
          /* not on this window */
        }
        w.focus();
        this.mark(true);
        setTimeout(() => {
          const after = this.api.getActiveGameInfo?.()?.gameInputInfo || {};
          this.log(`scoreboard: interactive (input before ${JSON.stringify(before)}, after ${JSON.stringify(after)})`);
        }, 300);
      } else {
        this.leaveExclusive();
        this.keepPosition();
        this.mark(false);
        if (!this.held) w.hide();
        this.log("scoreboard: back to watching");
      }
    } catch (e) {
      this.log(`scoreboard: couldn't switch: ${(e as Error).message}`);
    }
    return this.interactive;
  }

  /** The header held down while interactive: Overwolf moves the window with the mouse. */
  startDragging(): boolean {
    if (!this.interactive || !this.win || this.win.window.isDestroyed()) return false;
    try {
      this.win.startDragging();
      return true;
    } catch (e) {
      this.log(`scoreboard: couldn't drag: ${(e as Error).message}`);
      return false;
    }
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

  /** The page measured itself (POST /api/scoreboard/fit): nat is its natural size at 10 pt; size,
   * the size the player dragged it to. The window: the player's size, else a wide rectangle that holds
   * everything (at least 1.6 times as wide as tall, like a game's scoreboard); never smaller than half
   * the natural size, never bigger than the game. Returns the window's size. */
  fit(nat: [number, number] | null, size: [number, number] | null): [number, number] {
    if (!nat || !(nat[0] > 0) || !(nat[1] > 0)) return this.size;
    if (size && size[0] > 0 && size[1] > 0) this.chosen = [Math.round(size[0]), Math.round(size[1])];
    let [w, h] = this.chosen ?? [Math.ceil(Math.max(nat[0], nat[1] * 1.6)), Math.ceil(nat[1])];
    [w, h] = [Math.max(w, Math.ceil(nat[0] / 2)), Math.max(h, Math.ceil(nat[1] / 2))];
    const game = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (game) [w, h] = [Math.min(w, game.width - 4), Math.min(h, game.height - 4)];
    if ((w !== this.size[0] || h !== this.size[1]) && this.win && !this.win.window.isDestroyed()) {
      this.size = [w, h];
      try {
        this.win.window.setSize(w, h);
        this.place();
      } catch {
        /* gone with the game */
      }
    }
    if (size) this.save();
    return this.size;
  }

  /** Where the player dragged it, kept inside the game; the first time, centred near the top. */
  private place(): void {
    const size = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (!size || !this.win) return;
    const [W, H] = this.size;
    const x = this.pos ? this.pos.x : Math.round((size.width - W) / 2), y = this.pos ? this.pos.y : Math.round(size.height * 0.08);
    this.win.window.setPosition(Math.max(0, Math.min(size.width - W, x)), Math.max(0, Math.min(size.height - H, y)));
  }

  private save(): void {
    try {
      if (this.posFile) fs.writeFileSync(this.posFile, JSON.stringify({ ...(this.pos || {}), ...(this.chosen ? { w: this.chosen[0], h: this.chosen[1] } : {}) }));
    } catch {
      /* a nicety */
    }
  }

  private keepPosition(): void {
    try {
      if (!this.win || this.win.window.isDestroyed()) return;
      const [x, y] = this.win.window.getPosition();
      if (this.pos && this.pos.x === x && this.pos.y === y) return;
      this.pos = { x, y };
      this.save();
    } catch {
      /* the window went with the game */
    }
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
  }
}
