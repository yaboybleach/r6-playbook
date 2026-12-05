// A hidden window scans a segment of a recording with the in-app scanner (dist/scan/scanner.js),
// for comparing with the Python scanner's output. Run: npx ow-electron test/electron/scan-main.cjs
const { app, BrowserWindow, ipcMain } = require("electron");
const path = require("path");
app.whenReady().then(async () => {
  const w = new BrowserWindow({ show: false, webPreferences: { nodeIntegration: true, contextIsolation: false, backgroundThrottling: false } });
  ipcMain.on("log", (_e, msg) => console.log(msg));
  ipcMain.on("done", (_e, msg) => {
    console.log(msg);
    app.quit();
  });
  await w.loadFile(path.join(__dirname, "scan.html"));
});
