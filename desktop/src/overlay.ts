/**
 * The in-game playbook: a small Overwolf overlay with your plays for the map of the match being
 * loaded (the page's ?view=overlay, from the helper).
 *
 * When it shows (Overwolf's overlay rules: only at natural pauses, never over the game's own UI,
 * never during active play, easy to dismiss):
 *   shown   a match is found and loading, and during the bans and each operator pick
 *           (game_info/phase: loading, teammates, announce, variation_setup, operator_select,
 *           pending_round_setup);
 *   hidden  when a round starts (preparation, action), at round results, in the lobby, at
 *           match_end and when Siege closes.
 * It sits at the right edge of the game, away from the ban and pick grids. Clicks go through it to
 * the game (passthrough), and a hotkey (Ctrl+Shift+O) hides it for the rest of the match, or brings
 * it back. Settings: "overlay" (on by default).
 */
import type { GameEventLog } from "./gep";

export const SIEGE = 10826;
const SHOW = new Set(["loading", "teammates", "announce", "variation_setup", "operator_select", "pending_round_setup"]);
const W = 380, H = 520, MARGIN = 24;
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

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string, // the helper's page
    private enabled: () => Promise<boolean>, // Settings: "overlay"
    private log: Log,
  ) {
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
      this.win?.window?.hide();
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
          focusable: false,
          passthrough: "passThrough", // clicks go to the game
          zOrder: "topMost",
          ignoreKeyboardInput: true,
          dpiAware: true,
          webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
        });
        this.url = "";
      }
      if (url !== this.url) {
        this.url = url;
        await this.win.window.loadURL(url);
      }
      this.place();
      this.win.window.showInactive();
    } catch (e) {
      this.log(`overlay: couldn't show: ${(e as Error).message}`);
    }
  }

  /** The right edge of the game, centred top to bottom. */
  private place(): void {
    const size = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    if (!size || !this.win) return;
    const x = Math.max(0, size.width - W - MARGIN), y = Math.max(0, Math.round((size.height - H) / 2));
    this.win.window.setPosition(x, y);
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

