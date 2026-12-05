// A hidden window decodes saved test frames with WebCodecs (dist/scan/video.js) and compares them
// with the Python scanner's frames (dump_frames.py PNGs). Run: npx ow-electron test/electron/decode-main.cjs
const { app, BrowserWindow, ipcMain } = require("electron");
const path = require("path");
app.whenReady().then(async () => {
  const w = new BrowserWindow({ show: false, webPreferences: { nodeIntegration: true, contextIsolation: false, backgroundThrottling: false } });
  ipcMain.on("log", (_e, msg) => console.log(msg));
  ipcMain.on("done", (_e, msg) => {
    console.log(msg);
    app.quit();
  });
  await w.loadFile(path.join(__dirname, "decode.html"));
});
