/**
 * Share (api/routes/share.ts, docs/plan_share.md): each report page drawn in a hidden window, 400 px
 * wide at 3x, and saved as a PNG; a picture to the clipboard to paste into a chat. Not an offscreen
 * window: its capturePage fails (UnknownVizError) in this Electron.
 */
import { BrowserWindow, clipboard, ClipboardItem, shell } from "electron";
import * as fs from "fs";
import * as path from "path";
import { Snapper } from "./api/routes/share";

const ZOOM = 3, WIDTH = 400, MAX_H = 16000;

export async function sharePicture(url: string, file: string): Promise<void> {
  const w = new BrowserWindow({
    show: false, useContentSize: true, enableLargerThanScreen: true, paintWhenInitiallyHidden: true, skipTaskbar: true, width: WIDTH * ZOOM, height: 900,
    // its own session: Chromium keeps one zoom level per site in a session, so 3x here would zoom the
    // app's own windows (the same 127.0.0.1 page) to 3x as well
    webPreferences: { zoomFactor: ZOOM, backgroundThrottling: false, partition: "share-pictures" },
  });
  try {
    await w.loadURL(url); // waits for the stills from the recording too
    const h: number = await w.webContents.executeJavaScript("Math.ceil(document.querySelector('main').getBoundingClientRect().height)");
    w.setContentSize(WIDTH * ZOOM, Math.min(MAX_H, Math.max(200, Math.ceil(h * ZOOM))));
    await new Promise((r) => setTimeout(r, 400)); // the new size painted
    let img = await w.webContents.capturePage();
    if (img.isEmpty()) throw new Error("the picture came out empty");
    if (img.getSize().width !== WIDTH * ZOOM) img = img.resize({ width: WIDTH * ZOOM, quality: "best" }); // a scaled display
    fs.mkdirSync(path.dirname(file), { recursive: true });
    fs.writeFileSync(file, img.toPNG());
  } finally {
    w.destroy();
  }
}

/** A PNG to the clipboard. */
export async function copyPicture(file: string, log: (l: string) => void = () => {}): Promise<void> {
  try {
    await clipboard.write([new ClipboardItem({ "image/png": new Blob([fs.readFileSync(file)], { type: "image/png" }) })]);
  } catch (e) {
    log(`share: couldn't copy the picture: ${(e as Error).message}`);
  }
}

export function makeSnapper(folder: string, log: (l: string) => void, gif: Snapper["gif"]): Snapper {
  return {
    folder,
    gif,
    pictures: async (urls, files) => {
      for (let i = 0; i < urls.length; i++) await sharePicture(urls[i], files[i]);
      if (files.length === 1) await copyPicture(files[0], log);
      log(`share: ${files.length} picture(s) in ${path.dirname(files[0])}`);
      return files;
    },
    copy: (file) => copyPicture(file, log),
    show: (file) => shell.showItemInFolder(file),
  };
}
