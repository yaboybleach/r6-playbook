/**
 * The in-game playbook: a small Overwolf overlay with the Pick / Ban panel (your best maps, the
 * operators you lose to most, your best operators: core/pickban.ts) and, in a match, your plays for
 * its map beside it (the page's ?view=overlay, from the app's own server).
 *
 * It shows only while the player holds the scoreboard's key (` or ~ by default; scoreboard.ts sends
 * the key here when it isn't a round), and is gone when it's let go: nothing opens it but the player
 * (Overwolf's overlay rules).
 *   before a round   (game_info/phase: loading, teammates, announce, variation_setup,
 *                    operator_select, pending_round_setup) Pick / Ban and your plays for the map;
 *   no match         (the lobby and menus) Pick / Ban only, over every map;
 *   in a round       (preparation, action, round_results) the key shows the scoreboard instead.
 * It starts at the right edge of the game, and the player drags it by its header to wherever it
 * covers nothing they need (the position is kept, <data>/overlay.json). The window is only as big as
 * the panel, so the game gets every click outside it. Settings: "overlay" (on by default; off, the
 * key only shows the scoreboard).
 */
import * as fs from "fs";
import type { GameEventLog } from "./gep";

export const SIEGE = 10826;
const PRE_ROUND = new Set(["loading", "teammates", "announce", "variation_setup", "operator_select", "pending_round_setup"]);
const IN_ROUND = new Set(["preparation", "action", "round_results"]);
const W = 380, MAX_W = 1000, H = 520, MIN_H = 120, MARGIN = 24; // W: the narrowest; with both panels, wider

type Log = (line: string) => void;

export class PlaybookOverlay {
  private api: any = null;
  private win: any = null; // OverlayBrowserWindow
  private injected = false;
  private phase = "";
  private map = "";
  private side = "attack";
  private held = false; // the key is down
  private on = true; // Settings: "overlay"
  private url = "";
  private pos: { x: number; y: number } | null = null; // where the player dragged it

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string, // the app's page
    private enabled: () => Promise<boolean>, // Settings: "overlay"
    private keyLabel: () => string, // the scoreboard's key, as Settings shows it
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
      this.phase = p;
      if (p === "lobby" || p === "") this.map = ""; // out of the match: every map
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
      this.map = "";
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
    void this.refresh();
    this.log("overlay: listening for Siege");
  }

  /** The key goes here (not to the scoreboard) when it isn't a round and the setting is on. */
  wants(): boolean {
    return this.injected && this.on && !IN_ROUND.has(this.phase);
  }

  /** The key is down (true) or let go (false). */
  hold(down: boolean): void {
    this.held = down;
    void this.update();
  }

  /** A match is being set up or between rounds: the plays for its map show too. */
  private inMatch(): boolean {
    return PRE_ROUND.has(this.phase);
  }

  /** Settings: "overlay" (asked when the settings change, and at the start). */
  async refresh(): Promise<void> {
    this.on = await this.enabled();
  }

  private wanted(): boolean {
    return this.injected && this.held && this.on && !IN_ROUND.has(this.phase);
  }

  private async update(): Promise<void> {
    if (!this.api) return;
    if (!this.wanted()) {
      if (this.win?.window?.isVisible?.()) {
        this.keepPosition();
        this.win.window.hide();
      }
      return;
    }
    const plays = this.inMatch();
    const url =
      `${this.pageUrl()}?view=overlay&map=${encodeURIComponent(plays ? this.map : "")}&plays=${plays ? 1 : 0}` +
      `&side=${encodeURIComponent(this.side)}&key=${encodeURIComponent(this.keyLabel())}`;
    try {
      if (!this.win || this.win.window.isDestroyed()) {
        this.win = await this.api.createWindow({
          name: "r6pb-playbook",
          width: MAX_W, // room for the panel to lay itself out; fit() then makes it the panel's size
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
        this.win.window.setSize(MAX_W, H); // room to lay out again (the map or side changed)
        await this.win.window.loadURL(url);
        await this.fit();
      }
      if (!this.wanted()) return void this.win.window.hide(); // let go while it loaded
      this.place();
      this.win.window.showInactive();
    } catch (e) {
      this.log(`overlay: couldn't show: ${(e as Error).message}`);
    }
  }

  /** The window the panel's size, once its plays (and the Pick / Ban panel) are in: nothing
   * transparent over the game. */
  private async fit(): Promise<void> {
    try {
      const [w, h] = await this.win.window.webContents.executeJavaScript(
        `new Promise(r=>{let n=0;const t=setInterval(()=>{const l=document.getElementById("ov-list"),p=document.getElementById("pb");` +
          `if((l&&(l.children.length||document.body.classList.contains("ov-noplays"))&&p&&(p.children.length||n>10))||++n>40){clearInterval(t);const b=document.getElementById("ov").getBoundingClientRect();r([Math.ceil(b.width),Math.ceil(b.height)])}},100)})`,
      );
      if (Number.isFinite(w) && Number.isFinite(h)) this.win.window.setSize(Math.max(W, Math.min(MAX_W, w + 2)), Math.max(MIN_H, Math.min(H, h + 2)));
    } catch {
      /* keep the size it has */
    }
  }

  /** Where the player put it, kept inside the game; the first time, the right edge, centred. */
  private place(): void {
    const size = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (!size || !this.win) return;
    const [w, h] = this.win.window.getSize();
    const x = this.pos ? this.pos.x : size.width - w - MARGIN;
    const y = this.pos ? this.pos.y : Math.round((size.height - h) / 2);
    this.win.window.setPosition(Math.max(0, Math.min(size.width - w, x)), Math.max(0, Math.min(size.height - h, y)));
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

