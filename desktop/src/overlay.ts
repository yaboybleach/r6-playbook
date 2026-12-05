/**
 * The in-game playbook: a small Overwolf overlay with your plays for the map of the match being
 * loaded (the page's ?view=overlay, from the app's own server).
 *
 * When it shows (Overwolf's overlay rules: only at natural pauses, never over the game's own UI,
 * never during active play, easy to dismiss):
 *   shown   a match is found and loading, and during the bans and each operator pick
 *           (game_info/phase: loading, teammates, announce, variation_setup, operator_select,
 *           pending_round_setup);
 *   hidden  when a round starts (preparation, action), at round results, in the lobby, at
 *           match_end and when Siege closes.
 * It starts at the right edge of the game, and the player drags it by its header to wherever it
 * covers nothing they need (the position is kept, <data>/overlay.json). The window is only as tall as
 * the panel, so the game gets every click outside it. A hotkey (Ctrl+Shift+O) hides it for the rest
 * of the match, or brings it back. Settings: "overlay" (on by default).
 */
import * as fs from "fs";
import type { GameEventLog } from "./gep";

export const SIEGE = 10826;
const SHOW = new Set(["loading", "teammates", "announce", "variation_setup", "operator_select", "pending_round_setup"]);
const W = 380, H = 520, MIN_H = 120, MARGIN = 24;
const KEY = { name: "r6pb-playbook", keyCode: "KeyO", modifiers: { ctrl: true, shift: true } };
export const KEY_LABEL = "Ctrl+Shift+O";

type Log = (line: string) => void;

export class PlaybookOverlay {
  private api: any = null;
  private win: any = null; // OverlayBrowserWindow
  private injected = false;
  private phase = "";
  private map = "";
  private side = "attack";
  private dismissed = false; // the player hid it with the hotkey: until the next match
  private url = "";
  private pos: { x: number; y: number } | null = null; // where the player dragged it

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string, // the app's page
    private enabled: () => Promise<boolean>, // Settings: "overlay"
    private log: Log,
    private posFile = "", // <data>/overlay.json
  ) {
    try {
      const p = JSON.parse(fs.readFileSync(posFile, "utf8"));
      if (Number.isFinite(p.x) && Number.isFinite(p.y)) this.pos = { x: p.x, y: p.y };
    } catch {
      /* first time: the right edge */
    }
    events.on("phase", (p: string) => {
      if (p === "loading" && !SHOW.has(this.phase)) this.dismissed = false; // a new match: shown again
      this.phase = p;
      void this.update();
    });
    events.on("map", (m: string) => {
      this.map = m;
      void this.update();
    });
    events.on("role", (s: string) => {
      this.side = s;
      void this.update();
    });
    events.on("match-end", () => {
      this.phase = "match_end";
      void this.update();
    });
    events.on("exit", () => {
      this.phase = "";
      this.map = "";
      this.injected = false;
      this.close();
    });
  }

  attach(api: any): void {
    if (this.api) return;
    this.api = api;
    api.registerGames({ gamesIds: [SIEGE] });
    api.on("game-launched", (e: any, game: any) => {
      if (game?.classId !== SIEGE && game?.id !== SIEGE) return;
      if (game?.processInfo?.isElevated) {
        // never an admin prompt for this: Siege normally runs without
        this.log("overlay: Siege runs as administrator, so the in-game playbook can't show. Start Siege normally.");
        return;
      }
      e.inject();
    });
    api.on("game-injected", () => {
      this.injected = true;
      this.log("overlay: ready in Siege");
      void this.update();
    });
    api.on("game-injection-error", (_g: any, err: any) => this.log(`overlay: couldn't attach to Siege: ${err?.error ?? err}`));
    api.on("game-exit", () => {
      this.injected = false;
      this.close();
    });
    try {
      api.hotkeys.register(KEY, (_k: any, state: string) => {
        if (state !== "pressed") return;
        this.dismissed = !this.dismissed;
        this.log(`overlay: ${this.dismissed ? "hidden" : "shown"} by the hotkey`);
        void this.update();
      });
    } catch (e) {
      this.log(`overlay: hotkey ${KEY_LABEL} not registered: ${(e as Error).message}`);
    }
    this.log("overlay: listening for Siege");
  }

  private wanted(): boolean {
    return this.injected && SHOW.has(this.phase) && !this.dismissed;
  }

  private async update(): Promise<void> {
    if (!this.api) return;
    if (!this.wanted() || !(await this.enabled())) {
      if (this.win?.window?.isVisible?.()) {
        this.keepPosition();
        this.win.window.hide();
      }
      return;
    }
    const url =
      `${this.pageUrl()}?view=overlay&map=${encodeURIComponent(this.map)}` +
      `&side=${encodeURIComponent(this.side)}&key=${encodeURIComponent(KEY_LABEL)}`;
    try {
      if (!this.win || this.win.window.isDestroyed()) {
        this.win = await this.api.createWindow({
          name: "r6pb-playbook",
          width: W,
          height: H,
          show: false,
          transparent: true,
          frame: false,
          resizable: false,
          skipTaskbar: true,
          passthrough: "noPassThrough", // the panel takes the mouse (to drag it); the window is only the panel
          zOrder: "topMost",
          ignoreKeyboardInput: true,
          dpiAware: true,
          webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
        });
        this.url = "";
        this.win.window.on("moved", () => this.keepPosition());
      }
      if (url !== this.url) {
        this.url = url;
        await this.win.window.loadURL(url);
        await this.fit();
      }
      this.place();
      this.win.window.showInactive();
    } catch (e) {
      this.log(`overlay: couldn't show: ${(e as Error).message}`);
    }
  }

  /** The window as tall as the panel, once its plays are in (nothing transparent over the game). */
  private async fit(): Promise<void> {
    try {
      const h = await this.win.window.webContents.executeJavaScript(
        `new Promise(r=>{let n=0;const t=setInterval(()=>{const l=document.getElementById("ov-list");` +
          `if((l&&l.children.length)||++n>40){clearInterval(t);r(Math.ceil(document.getElementById("ov").getBoundingClientRect().height))}},100)})`,
      );
      if (Number.isFinite(h)) this.win.window.setSize(W, Math.max(MIN_H, Math.min(H, h + 2)));
    } catch {
      /* keep the size it has */
    }
  }

  /** Where the player put it, kept inside the game; the first time, the right edge, centred. */
  private place(): void {
    const size = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (!size || !this.win) return;
    const [, h] = this.win.window.getSize();
    const x = this.pos ? this.pos.x : size.width - W - MARGIN;
    const y = this.pos ? this.pos.y : Math.round((size.height - h) / 2);
    this.win.window.setPosition(Math.max(0, Math.min(size.width - W, x)), Math.max(0, Math.min(size.height - h, y)));
  }

  private keepPosition(): void {
    try {
      const [x, y] = this.win.window.getPosition();
      if (this.pos && this.pos.x === x && this.pos.y === y) return;
      this.pos = { x, y };
      if (this.posFile) fs.writeFileSync(this.posFile, JSON.stringify(this.pos));
    } catch {
      /* the window went with the game */
    }
  }

  private close(): void {
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.close();
    } catch {
      /* gone with the game */
    }
    this.win = null;
    this.url = "";
  }
}

