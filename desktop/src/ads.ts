/**
 * The ad rail (phase 7, docs/plan_ow_electron.md "Ads"): one 400x600 Overwolf ad, docked on the
 * right of the main window, beside the app's page.
 *
 * Overwolf's rules it follows:
 * - one container for the whole window, never recycled between views (tabs): the page changes
 *   tabs inside itself, the rail stays put;
 * - the container is at least the largest ad (400x600) and holds only the ad (assets/ads.html);
 * - always next to app content: it shows only once the app's page has loaded (never on the
 *   start-up screen, an error or an empty window), and hides when the window is too small for it;
 * - nothing covers it: it's a view of its own, above the page, so the page's dialogs dim only
 *   the page;
 * - consent first: it's created only after the CMP first layer is done (main.ts);
 * - fullscreen is the page's alone: a video put fullscreen (or the window) hides the rail until it's
 *   back, so it never covers the player's controls.
 */
import { BrowserWindow, WebContentsView } from "electron";
import * as path from "path";

export const RAIL_W = 400;
const AD_H = 600;
const MIN_PAGE_W = 800; // the page keeps at least this much: below it the rail hides

type Log = (line: string) => void;

export class AdRail {
  private view: WebContentsView | null = null;
  private css: string | null = null; // the page's reserved space (insertCSS key)
  private pageReady = false;
  private shown = false;
  private paused = false; // the page's tour is running: the tour stays on top until it ends
  private fullscreen = false; // a video (or the window) is fullscreen: nothing over it

  constructor(private win: BrowserWindow, private log: Log) {
    win.on("resize", () => void this.layout());
    win.on("maximize", () => void this.layout());
    win.on("unmaximize", () => void this.layout());
    const full = (on: boolean) => () => {
      this.fullscreen = on || win.isFullScreen();
      void this.layout();
    };
    win.webContents.on("enter-html-full-screen", full(true)); // the video player's fullscreen button
    win.webContents.on("leave-html-full-screen", () => {
      this.fullscreen = false;
      void this.layout();
    });
    win.on("enter-full-screen", full(true));
    win.on("leave-full-screen", () => {
      this.fullscreen = false;
      void this.layout();
    });
    // a reload loses the inserted style: reserve the space again once the page is back
    win.webContents.on("did-start-navigation", (_e, _url, _inPage, isMainFrame) => {
      if (isMainFrame) {
        this.css = null;
        this.pageReady = false;
        void this.layout();
      }
    });
    win.webContents.on("did-finish-load", () => {
      this.paused = false; // a reloaded page starts any tour again itself
      this.pageReady = this.isAppPage(win.webContents.getURL());
      void this.layout();
    });
  }

  /** The ad view; created once, after consent (main.ts). */
  start(): void {
    if (this.view) return;
    this.view = new WebContentsView({ webPreferences: { contextIsolation: true } });
    this.view.setBackgroundColor("#0b0d10");
    this.win.contentView.addChildView(this.view);
    // links in an ad open in the browser, never inside the app
    this.view.webContents.setWindowOpenHandler(({ url }) => {
      if (/^https?:\/\//i.test(url)) void require("electron").shell.openExternal(url);
      return { action: "deny" };
    });
    void this.view.webContents.loadFile(path.join(__dirname, "..", "assets", "ads.html"));
    this.pageReady = this.isAppPage(this.win.webContents.getURL());
    void this.layout();
    this.log("ads: rail started");
  }

  /** The page's app tour: no ad over it while it runs. */
  pause(on: boolean): void {
    this.paused = on;
    void this.layout();
  }

  private isAppPage(url: string): boolean {
    return /^http:\/\/(localhost|127\.0\.0\.1):\d+\//.test(url) && !/[?&]view=caller/.test(url);
  }

  private async layout(): Promise<void> {
    if (!this.view || this.win.isDestroyed()) return;
    const [w, h] = this.win.getContentSize();
    const show = this.pageReady && !this.paused && !this.fullscreen && w - RAIL_W >= MIN_PAGE_W && h >= AD_H;
    if (show) this.view.setBounds({ x: w - RAIL_W, y: 0, width: RAIL_W, height: h });
    // display: none for the container is how Overwolf says to pause a slot; hiding the view does it
    this.view.setVisible(show);
    await this.reserve(show);
    if (show !== this.shown) {
      this.shown = show;
      this.log(`ads: rail ${show ? "shown" : "hidden"} (${w}x${h})`);
    }
  }

  /** Keep the page out from under the rail: a right margin on its body (the header is inside). */
  private async reserve(on: boolean): Promise<void> {
    const wc = this.win.webContents;
    try {
      if (on && !this.css) this.css = await wc.insertCSS(`body{margin-right:${RAIL_W}px!important}`);
      else if (!on && this.css) {
        await wc.removeInsertedCSS(this.css);
        this.css = null;
      }
    } catch {
      this.css = null; // the page went away meanwhile: did-finish-load lays it out again
    }
  }
}
