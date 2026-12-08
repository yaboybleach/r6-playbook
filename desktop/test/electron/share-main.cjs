// Share (docs/plan_share.md) end to end, without the app's own window: the API on a spare port,
// the match page's Share dialog driven in an offscreen window, pictures saved and copied.
// Reads this PC's matches (read only); pictures go to the folder given (default: the OS temp folder).
// Run: npm run build && npx ow-electron test/electron/share-main.cjs [match id] [out folder]
const { app, BrowserWindow, clipboard } = require("electron");
const fs = require("fs");
const os = require("os");
const path = require("path");
const dist = (m) => require(path.join(__dirname, "..", "..", "dist", m));
const { ApiServer, HttpError, send } = dist("api/server.js");
const { staticRoutes } = dist("api/routes/static.js");
const { matchRoutes, matchFile } = dist("api/routes/matches.js");
const { matchDetailRoutes } = dist("api/routes/matchDetail.js");
const { homeRoutes } = dist("api/routes/home.js");
const { shareRoutes } = dist("api/routes/share.js");
const { makeSnapper } = dist("sharePictures.js");
const { runJob } = dist("workers.js");
const { setDataDir } = dist("core/gameData.js");

const REPO = path.join(__dirname, "..", "..", "..");
const DATA = path.join(process.env.LOCALAPPDATA, "R6 Playbook");
const OUT = process.argv.slice(2).find((a) => !/^\d+$/.test(a) && !a.startsWith("-") && !a.endsWith(".cjs")) || path.join(os.tmpdir(), "r6playbook-share-test");
const PORT = 47800 + Math.floor(Math.random() * 100);
const BASE = `http://localhost:${PORT}/`;
const TOKEN = "test-token";
const ctx = {
  db: path.join(DATA, "history.db"), replayStore: path.join(DATA, "replays"), scrimStore: path.join(DATA, "scrims.json"),
  settings: path.join(DATA, "app_settings.json"), profile: path.join(DATA, "profile.json"), playbookDir: DATA,
};
const log = (l) => console.log(l);
let failed = 0;
const check = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failed++;
};
const pngSize = (f) => {
  const b = fs.readFileSync(f);
  return [b.readUInt32BE(16), b.readUInt32BE(20)];
};
const wait = (ms) => new Promise((r) => setTimeout(r, ms));

app.whenReady().then(async () => {
  try {
    setDataDir(path.join(REPO, "r6playbook", "data"));
    const api = new ApiServer(TOKEN, log);
    staticRoutes(api, path.join(REPO, "r6playbook", "app"), TOKEN);
    matchRoutes(api, ctx);
    matchDetailRoutes(api, ctx);
    homeRoutes(api, ctx);
    const gifJob = (video, start, end, out) =>
      runJob({ kind: "gif", video, start, end, out, dataDir: path.join(REPO, "r6playbook", "data"), model: "" }, () => {}, "gif").done.then((ok) => Boolean(ok) && fs.existsSync(out)).catch((e) => (log(`gif: ${e.message}`), false));
    shareRoutes(api, ctx, makeSnapper(path.join(OUT, "pictures"), log, gifJob), BASE);
    api.on("GET", "/thumb/*", async (req, res) => {
      const [id, t] = req.path.split("/").slice(2).map(Number);
      const video = matchFile(ctx.db, id, "video");
      if (!video) throw new HttpError(404, "no picture");
      const out = path.join(OUT, "thumbs", `${path.parse(video).name}_${t.toFixed(1)}.jpg`);
      if (!fs.existsSync(out)) await runJob({ kind: "thumb", video, start: t, out, dataDir: path.join(REPO, "r6playbook", "data"), model: "" }, () => {}, "thumb").done.catch((e) => log(`thumb: ${e.message}`));
      if (!fs.existsSync(out)) throw new HttpError(404, "no picture");
      send(res, 200, fs.readFileSync(out), "image/jpeg");
    });
    await api.listen(PORT);

    // the match: the one given, else the newest Calypso Casino one with a scan
    const list = await (await fetch(BASE + "api/matches")).json();
    const rows = Array.isArray(list) ? list : list.matches || [];
    const idArg = process.argv.slice(2).find((a) => /^\d+$/.test(a));
    const id = idArg ? Number(idArg) : (rows.find((m) => /calypso/i.test(m.map || "") && typeof m.id === "number") || rows.find((m) => typeof m.id === "number")).id;
    console.log(`match ${id}, pictures in ${OUT}`);

    // 1. the picker's data
    const d = await (await fetch(BASE + "api/share/" + id)).json();
    check(d.rounds && d.rounds.length > 0, `picker: ${d.rounds?.length} rounds on ${d.map}`);
    const withPlays = d.rounds.filter((r) => r.plays.length);
    const r1 = withPlays[0], r2 = withPlays[1], r3 = withPlays[2] || withPlays[0];
    check(!JSON.stringify(d).includes("Ã"), "picker: no names in the wrong encoding");

    // 2. the dialog on the match page
    const w = new BrowserWindow({ show: false, useContentSize: true, paintWhenInitiallyHidden: true, width: 1400, height: 1000, webPreferences: { backgroundThrottling: false } });
    w.webContents.on("console-message", (e) => { const m = e.message || ""; if (e.level === "error" || /error/i.test(m)) log(`page: ${m}`); });
    await w.loadURL(BASE);
    await wait(1500);
    await w.webContents.executeJavaScript(`openMatch(${id})`);
    await wait(1500);
    const btn = await w.webContents.executeJavaScript(`(()=>{const b=document.getElementById("d-share");return b&&!b.classList.contains("hidden")&&b.offsetParent!==null})()`);
    check(btn, "page: the Share button shows on the match page");
    await w.webContents.executeJavaScript(`document.getElementById("d-share").click()`);
    await wait(1200);
    const ui = await w.webContents.executeJavaScript(`({open:!document.getElementById("sh-modal").classList.contains("hidden"),rounds:document.querySelectorAll("#sh-rounds [data-sr]").length,plays:document.querySelectorAll("#sh-rounds [data-sp]").length,go:document.getElementById("sh-go").disabled})`);
    check(ui.open && ui.rounds === d.rounds.length, `dialog: open with ${ui.rounds} rounds and ${ui.plays} plays`);
    check(ui.go === true, "dialog: Save is off until something is picked");
    // pick a whole round, and one play from another
    await w.webContents.executeJavaScript(`(()=>{const r=document.querySelector('#sh-rounds [data-sr="${r1.round}"]');r.checked=true;r.onchange();
      const p=document.querySelector('#sh-rounds [data-sp="${r2.plays[0].id}"]');p.checked=true;p.onchange()})()`);
    await wait(2500); // the preview
    const ui2 = await w.webContents.executeJavaScript(`({go:document.getElementById("sh-go").disabled,src:document.getElementById("sh-frame").src,
      ticked:[...document.querySelectorAll('#sh-rounds [data-sr="${r1.round}"]')].map(x=>x.closest(".sh-r").querySelectorAll("[data-sp]:checked").length)[0]})`);
    check(!ui2.go, "dialog: Save is on once a round is picked");
    check(ui2.ticked === r1.plays.length, "dialog: ticking a round ticks its plays");
    check(ui2.src.includes(`r=${r1.round}`) && ui2.src.includes(encodeURIComponent(r2.plays[0].id)), "dialog: the preview follows the picks");
    fs.mkdirSync(OUT, { recursive: true });
    fs.writeFileSync(path.join(OUT, "dialog.png"), (await w.webContents.capturePage()).toPNG());
    // save from the dialog
    await w.webContents.executeJavaScript(`document.getElementById("sh-go").click()`);
    let msg = "";
    for (let i = 0; i < 600 && !/Saved|error|neg/.test(msg); i++) {
      await wait(500);
      msg = await w.webContents.executeJavaScript(`document.getElementById("sh-msg").innerHTML`);
    }
    check(/Saved 3 pictures/.test(msg), `dialog: saved (${msg.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim().slice(0, 120)})`);
    fs.writeFileSync(path.join(OUT, "dialog-saved.png"), (await w.webContents.capturePage()).toPNG());

    // 3. the pictures it saved: summary + 2 rounds, 1200 px wide
    const folders = fs.readdirSync(path.join(OUT, "pictures")).map((f) => path.join(OUT, "pictures", f)).sort((a, b) => fs.statSync(b).mtimeMs - fs.statSync(a).mtimeMs);
    const files = fs.readdirSync(folders[0]).filter((f) => f.endsWith(".png")).sort();
    check(files.length === 3, `pictures: ${files.join(", ")}`);
    const gifs = fs.readdirSync(folders[0]).filter((f) => f.endsWith(".gif")).sort();
    check(gifs.length === r1.plays.length + 1, `gifs: ${gifs.length} (${gifs.join(", ")})`);
    check(/GIFs? of the plays/.test(msg), "dialog: says where the GIFs are");
    const sharp = require(path.join(__dirname, "..", "..", "node_modules", "sharp"));
    for (const f of gifs) {
      const m = await sharp(path.join(folders[0], f), { animated: true }).metadata();
      const mb = fs.statSync(path.join(folders[0], f)).size / 1048576;
      check(m.width === 480 && m.pages >= 30 && m.pages <= 150 && mb < 8, `gifs: ${f} ${m.width}x${m.pageHeight}, ${m.pages} frames, ${mb.toFixed(1)} MB`);
    }
    const order = fs.readdirSync(folders[0]).sort();
    check(order[0].startsWith("0 summary") && order[1].startsWith("1a round") && order[2].startsWith("1b round"), `order: ${order.slice(0, 4).join(" | ")}`);
    for (const f of files) {
      const [wd, ht] = pngSize(path.join(folders[0], f));
      check(wd === 1200 && ht > 300, `pictures: ${f} is ${wd} x ${ht}`);
    }

    // 4. one round on its own, with stills: one picture, copied
    clipboard.clear && clipboard.clear();
    const res = await (await fetch(BASE + `api/share/${id}/save`, { method: "POST", headers: { "Content-Type": "application/json", "X-R6PLAYBOOK-Token": TOKEN }, body: JSON.stringify({ r: [r3.round], p: [], pics: true, gifs: false }) })).json();
    check(res.gifs && res.gifs.length === 0, "gifs: none when turned off");
    check(res.files && res.files.length === 1, `one round: ${res.files && path.basename(res.files[0])} (${res.files && pngSize(res.files[0]).join(" x ")})`);
    const items = await clipboard.read();
    check(items.some((x) => x.types.includes("image/png")), `clipboard: has the picture (${items.map((x) => x.types.join("/")).join(", ")})`);
    const html = await (await fetch(BASE + `share/${id}?r=${r3.round}&pics=1`)).text();
    const stills = (html.match(/\/thumb\/\d+\/[\d.]+/g) || []);
    check(!d.video || stills.length === r3.plays.length, `stills: ${stills.length} for ${r3.plays.length} plays`);
    if (stills.length) {
      const t = await fetch(BASE + stills[0].slice(1));
      check(t.status === 200, `stills: ${stills[0]} -> ${t.status}`);
    }
    // 5. the copy and show routes only take shared pictures
    const bad = await fetch(BASE + "api/share/copy", { method: "POST", headers: { "Content-Type": "application/json", "X-R6PLAYBOOK-Token": TOKEN }, body: JSON.stringify({ file: ctx.db }) });
    check(bad.status === 400, `copy: refuses a file outside the pictures folder (${bad.status})`);
    const noToken = await fetch(BASE + `api/share/${id}/save`, { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    check(noToken.status === 403, `save: needs the page's token (${noToken.status})`);
    api.close();
  } catch (e) {
    console.log("FAIL " + (e && e.stack ? e.stack : e));
    failed++;
  }
  console.log(failed ? `${failed} failed` : "all passed");
  app.exit(failed ? 1 : 0);
});
