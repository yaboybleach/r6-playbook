/**
 * The in-game playbook (docs/plan_ban_phase_flow.md): an Overwolf overlay with three tabs (the page's
 * ?view=overlay, from the app's own server):
 *
 *   Strats  the map's bomb sites (keys 1-4 choose one), the strats for your side (core/sitestrats.ts),
 *           on defense the team's operators, and your starred plays;
 *   Bans    each round's bans (rounds 1-6: each team bans one of the other side's operators),
 *           pre-filled with the likeliest and confirmed with a click; the enemy's is the one that
 *           matters, yours is optional (core/matchBans.ts);
 *   Maps    Pick / Ban from your own matches (core/pickban.ts); the only tab outside a match.
 * `-` and `=` move between tabs while it's up.
 *
 * When it shows (Overwolf's overlay rules: natural pauses, or when the player opens it):
 *   the map arrives    it opens by itself (Settings: "overlay_auto"), on Bans when the mode has bans
 *                      and the round's isn't in yet, else on Strats; it closes when the round starts,
 *                      and the scoreboard's key closes it sooner;
 *   a ban phase        (rounds 1-6, before each round) it opens by itself on Bans until the enemy's
 *                      ban for the round is in;
 *   key held           before a round and in prep (the Strats tab: attackers pick the site the
 *                      drones found, defenders check their setup) and outside a match (Maps); in
 *                      the action phase the key shows the scoreboard instead (scoreboard.ts).
 * Your side comes from the game (the roster), so there's no switch. The map is taken only once a
 * match is under way: in the lobby Overwolf repeats the last match's map.
 * It starts at the right edge of the game, and the player drags it by its header (the position is
 * kept, <data>/overlay.json). The window is only as big as the panel. Settings: "overlay" (off, the
 * key only shows the scoreboard).
 */
import * as fs from "fs";
import type { GameEventLog } from "./gep";
import { BAN_ROUNDS, firstSideFrom, sideFor } from "./core/matchBans";

export const SIEGE = 10826;
const PRE_ROUND = new Set(["loading", "teammates", "announce", "variation_setup", "operator_select", "pending_round_setup"]);
const ACTION = new Set(["action", "round_results"]); // the key shows the scoreboard
const OUT = new Set(["", "lobby", "match_end"]); // not in a match
const BAN_MODES = /RANKED|UNRANKED/i; // the playlists with operator bans
const W = 380, MAX_W = 1100, MIN_H = 120, MARGIN = 24;
export type Tab = "strats" | "bans" | "maps";
const KEYS = [
  { name: "r6pb-tab-prev", keyCode: "Minus", act: -1 },
  { name: "r6pb-tab-next", keyCode: "Equal", act: 1 },
  ...[1, 2, 3, 4].map((n) => ({ name: `r6pb-site-${n}`, keyCode: `Digit${n}`, act: 10 + n })),
];

type Log = (line: string) => void;

export class PlaybookOverlay {
  private api: any = null;
  private win: any = null; // OverlayBrowserWindow
  private injected = false;
  private phase = "";
  private map = "";
  private side: "attack" | "defense" | "" = "";
  private matchId: string | null = null;
  private mode = "";
  private round = 0; // the round being played or about to be (game events' match number)
  private first: "attack" | "defense" | null = null; // your side in round 1: every round's side follows (core/matchBans.sideFor)
  private held = false; // the key is down
  private pinned = false; // opened by itself when the map arrived (until the round starts)
  private swallow = false; // the key press that closed it: its release does nothing
  private on = true; // Settings: "overlay"
  private auto = true; // Settings: "overlay_auto"
  private tab: Tab = "maps";
  private site: { attack: number | null; defense: number | null } = { attack: null, defense: null };
  private keysOn = false;
  private url = "";
  private pos: { x: number; y: number } | null = null; // where the player dragged it

  constructor(
    private events: GameEventLog,
    private pageUrl: () => string, // the app's page
    private settings: () => Promise<{ on: boolean; auto: boolean }>, // Settings: "overlay", "overlay_auto"
    private keyLabel: () => string, // the scoreboard's key, as Settings shows it
    private bansIn: (id: string | null, round: number) => boolean, // the round's ban (the enemy's) is entered
    private log: Log,
    private posFile = "", // <data>/overlay.json
  ) {
    try {
      const p = JSON.parse(fs.readFileSync(posFile, "utf8"));
      if (Number.isFinite(p.x) && Number.isFinite(p.y)) this.pos = { x: p.x, y: p.y };
    } catch {
      /* first time: the right edge */
    }
    events.on("phase", (p: string) => this.onPhase(p));
    events.on("map", (m: string) => {
      if (OUT.has(this.phase)) return; // the last match's map, repeated in the lobby
      const fresh = m !== this.map;
      this.map = m;
      if (fresh && PRE_ROUND.has(this.phase) && this.auto) {
        this.pinned = true; // a natural pause: it opens by itself
        this.tab = this.banPhase() && !this.bansIn(this.matchId, this.round) ? "bans" : "strats";
      }
      void this.update();
    });
    events.on("role", (s: "attack" | "defense") => {
      // the roster is sure of your side in prep and the action phase; before a round (the next
      // round's ban phase) it can still say last round's, so then the swap rules decide
      const sure = this.phase === "preparation" || ACTION.has(this.phase);
      if (this.round && (sure || !this.first)) this.first = firstSideFrom(this.round, s);
      const side = this.round && this.first ? sideFor(this.round, this.first) : s;
      if (side === this.side) return;
      this.side = side;
      void this.update();
    });
    events.on("round", (n: number) => {
      this.round = n;
      if (this.first) this.side = sideFor(n, this.first);
      void this.update();
    });
    events.on("match-id", (id: string) => (this.matchId = id));
    events.on("mode", (m: string) => (this.mode = m));
    events.on("match-end", () => this.onPhase("match_end"));
    events.on("exit", () => {
      this.onPhase("");
      this.injected = false;
      this.close();
    });
  }

  private onPhase(p: string): void {
    const was = this.phase;
    this.phase = p;
    if (p === "loading" && (OUT.has(was) || was === "loading")) this.newMatch();
    if (OUT.has(p)) {
      this.map = "";
      this.pinned = false;
      this.tab = "maps";
    }
    if (p === "preparation" && was !== "preparation") {
      this.site.attack = null; // a new round: the attackers find the site again
      this.pinned = false;
      this.tab = "strats";
    }
    if (ACTION.has(p)) this.pinned = false;
    // each round's ban phase (rounds 1-6): it opens by itself on Bans until the enemy's ban is in
    if (p === "pending_round_setup" && was !== p && this.auto && this.map && this.banPhase() && !this.bansIn(this.matchId, this.round)) {
      this.pinned = true;
      this.tab = "bans";
    }
    void this.update();
  }

  private newMatch(): void {
    this.map = "";
    this.matchId = null;
    this.mode = "";
    this.round = 0;
    this.first = null;
    this.site = { attack: null, defense: null };
    this.pinned = false;
    this.tab = "strats";
  }

  /** A round with a ban phase, in a mode with bans. */
  private banPhase(): boolean {
    return BAN_MODES.test(this.mode) && this.round >= 1 && this.round <= BAN_ROUNDS;
  }

  /** What the routes need: the match being played. */
  live(): { id: string | null; map: string; mode: string; side: string; phase: string; inMatch: boolean; round: number } {
    return { id: this.matchId, map: this.map, mode: this.mode, side: this.side, phase: this.phase, inMatch: !OUT.has(this.phase) && Boolean(this.map), round: this.round };
  }

  attach(api: any): void {
    if (this.api) return;
    this.api = api;
    api.on("game-launched", (e: any, game: any) => {
      if (game?.classId !== SIEGE && game?.id !== SIEGE) return;
      if (this.injected) return;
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
    // Siege already running when the app starts (a restart mid-session): 'game-launched' only comes
    // for a launch, so ask for it (late injection). Throws when Siege isn't running: nothing to do.
    void Promise.resolve(api.registerGames({ gamesIds: [SIEGE] }))
      .then(() => api.requestGameInjection?.(SIEGE))
      .then(() => this.log("overlay: Siege was already running; attaching"))
      .catch(() => {});
    this.log("overlay: listening for Siege");
  }

  /** The key goes here (not to the scoreboard) except in the action phase, when the setting is on. */
  wants(): boolean {
    return this.injected && this.on && !ACTION.has(this.phase);
  }

  /** The key is down (true) or let go (false). Pressed while it's open by itself: closes it. */
  hold(down: boolean): void {
    if (down && this.pinned) {
      this.pinned = false;
      this.swallow = true;
    } else if (down) {
      this.held = true;
      if (this.phase === "preparation") this.tab = "strats";
    } else {
      this.held = false;
      this.swallow = false;
    }
    void this.update();
  }

  /** Settings: "overlay" and "overlay_auto" (asked when the settings change, and at the start). */
  async refresh(): Promise<void> {
    const s = await this.settings();
    [this.on, this.auto] = [s.on, s.auto];
  }

  private inMatch(): boolean {
    return (PRE_ROUND.has(this.phase) || this.phase === "preparation") && Boolean(this.map);
  }

  private tabs(): Tab[] {
    return this.inMatch() ? ["strats", "bans", "maps"] : ["maps"];
  }

  private wanted(): boolean {
    if (!this.injected || !this.on) return false;
    return (this.pinned && PRE_ROUND.has(this.phase)) || (this.held && !this.swallow && !ACTION.has(this.phase));
  }

  /** The page's state: the tab and the chosen site (for your side). */
  private state(): { tab: Tab; site: number | null } {
    const tabs = this.tabs();
    if (!tabs.includes(this.tab)) this.tab = tabs[0];
    return { tab: this.tab, site: this.side ? this.site[this.side] : null };
  }

  /** A tab or site clicked on the page (POST /api/overlay/state). */
  async setState(s: { tab?: string; site?: number | null }): Promise<any> {
    if (s.tab && (this.tabs() as string[]).includes(s.tab)) this.tab = s.tab as Tab;
    if (s.site !== undefined && this.side) this.site[this.side] = s.site && s.site >= 1 && s.site <= 4 ? s.site : null;
    await this.fit();
    return this.state();
  }

  /** `-` / `=` (tabs) and 1-4 (sites), while it's up. */
  private async key(act: number): Promise<void> {
    if (!this.win || this.win.window.isDestroyed() || !this.win.window.isVisible()) return;
    if (act > 10) {
      if (!this.side || this.state().tab !== "strats") return;
      const n = act - 10;
      this.site[this.side] = this.site[this.side] === n ? null : n; // the same key again: back to every site
    } else {
      const tabs = this.tabs();
      this.tab = tabs[(tabs.indexOf(this.state().tab) + act + tabs.length) % tabs.length];
    }
    try {
      await this.win.window.webContents.executeJavaScript(`window.ovSet&&ovSet(${JSON.stringify(this.state())})`);
    } catch {
      /* the page is loading */
    }
    await this.fit();
  }

  private bindKeys(on: boolean): void {
    if (on === this.keysOn || !this.api) return;
    this.keysOn = on;
    for (const k of KEYS) {
      try {
        if (on) this.api.hotkeys.register({ name: k.name, keyCode: k.keyCode, passthrough: true }, (_k: any, st: string) => st === "pressed" && void this.key(k.act));
        else this.api.hotkeys.unregister(k.name);
      } catch (e) {
        if (on) this.log(`overlay: key ${k.keyCode} not registered: ${(e as Error).message}`);
      }
    }
  }

  private async update(): Promise<void> {
    if (!this.api) return;
    if (!this.wanted()) {
      this.bindKeys(false);
      if (this.win?.window?.isVisible?.()) {
        this.keepPosition();
        this.win.window.hide();
      }
      return;
    }
    const inMatch = this.inMatch();
    const base =
      `${this.pageUrl()}?view=overlay&map=${encodeURIComponent(inMatch ? this.map : "")}&plays=${inMatch ? 1 : 0}` +
      `&side=${encodeURIComponent(this.side || "attack")}&known=${this.side ? 1 : 0}&key=${encodeURIComponent(this.keyLabel())}`;
    try {
      if (!this.win || this.win.window.isDestroyed()) {
        this.win = await this.api.createWindow({
          name: "r6pb-playbook",
          width: MAX_W, // room for the panel to lay itself out; fit() then makes it the panel's size
          height: this.maxH(),
          show: false,
          transparent: true,
          frame: false,
          resizable: false,
          skipTaskbar: true,
          passthrough: "noPassThrough", // the panel takes the mouse (drag it, click the tabs and bans); the window is only the panel
          zOrder: "topMost",
          ignoreKeyboardInput: true,
          dpiAware: true,
          webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false, backgroundThrottling: false }, // quick to draw while hidden
        });
        this.url = "";
        this.win.window.on("moved", () => this.keepPosition());
      }
      const st = this.state();
      if (base !== this.url) {
        this.url = base;
        this.win.window.setSize(MAX_W, this.maxH()); // room to lay out again (the map or side changed)
        await this.win.window.loadURL(`${base}&tab=${st.tab}&site=${st.site ?? ""}`);
        await this.fit();
        if (!this.wanted()) return void this.win.window.hide(); // let go while it loaded
        this.place();
        this.win.window.showInactive();
      } else {
        // the page is loaded: show what it has at once, then bring it up to date while it's up (a
        // hidden window's timers and frames are slowed to about one a second, so drawing it hidden
        // first made every press wait up to a second)
        if (!this.win.window.isVisible()) {
          this.place();
          this.win.window.showInactive();
        }
        await this.win.window.webContents.executeJavaScript(`window.ovSet&&ovSet(${JSON.stringify(st)})`).catch(() => {});
        await this.fit();
        if (!this.wanted()) return void this.win.window.hide(); // let go meanwhile
      }
      this.bindKeys(true);
    } catch (e) {
      this.log(`overlay: couldn't show: ${(e as Error).message}`);
    }
  }

  private maxH(): number {
    const g = this.api?.getActiveGameInfo?.()?.gameWindowInfo?.size;
    return g ? Math.max(MIN_H, g.height - 2 * MARGIN) : 860;
  }

  /** The window the panel's size, once the page has drawn it (nothing transparent over the game). */
  private async fit(): Promise<void> {
    if (!this.win || this.win.window.isDestroyed()) return;
    try {
      this.win.window.setSize(MAX_W, this.maxH()); // lay out with room, then shrink to it
      // measured after the page has drawn; a hidden window never paints, so requestAnimationFrame
      // alone never fires before the first show (the panel then never appeared): a timer too, and
      // the whole wait is capped so the panel always shows
      const measure = this.win.window.webContents.executeJavaScript(
        `Promise.race([window.ovRendered||Promise.resolve(),new Promise(r=>setTimeout(r,1500))]).catch(()=>{}).then(()=>new Promise(r=>{let d=0;const f=()=>{if(d)return;d=1;const b=document.getElementById("ov").getBoundingClientRect();r([Math.ceil(b.width),Math.ceil(b.height)])};requestAnimationFrame(f);setTimeout(f,30)}))`,
      );
      const [w, h] = await Promise.race([measure, new Promise<any>((_, no) => setTimeout(() => no(new Error("measure timed out")), 2500))]);
      if (Number.isFinite(w) && Number.isFinite(h)) this.win.window.setSize(Math.max(W, Math.min(MAX_W, w + 2)), Math.max(MIN_H, Math.min(this.maxH(), h + 2)));
      if (this.win.window.isVisible()) this.place();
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
    this.bindKeys(false);
    try {
      if (this.win && !this.win.window.isDestroyed()) this.win.window.close();
    } catch {
      /* gone with the game */
    }
    this.win = null;
    this.url = "";
  }
}
