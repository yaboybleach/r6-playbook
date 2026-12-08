/**
 * Share (docs/plan_share.md): a small report of the rounds and plays the player picks, as pictures
 * sized for a phone.
 *
 *   GET  /api/share/<id>         the rounds and their scored plays, for the picker
 *   GET  /share/<id>?r=&p=&pics=&part=   the report's page (one picture's worth with part)
 *   POST /api/share/<id>/save    {r, p, pics, gifs}: the pictures, and a GIF of each play (on unless
 *                                gifs is false), saved to Pictures\R6 Playbook
 *   POST /api/share/copy|show    {file}: one of them to the clipboard, or shown in its folder
 */
import * as path from "path";
import { readCsv } from "../../core/csv";
import * as history from "../../core/history";
import { parseSel, partCount, picked, shareData, shareHtml, ShareData } from "../../core/share";
import { ApiServer, HttpError, send } from "../server";
import { DetailCtx, matchDetail } from "./matchDetail";
import { matchFile } from "./matches";
import { clipSpan } from "../../scan/gif";

export interface Snapper {
  /** Saves each page as a PNG (one file per url); the files written. */
  pictures(urls: string[], files: string[]): Promise<string[]>;
  /** start..end s of the recording as a GIF; false when it couldn't be made. */
  gif(video: string, start: number, end: number, file: string): Promise<boolean>;
  copy(file: string): Promise<void>;
  show(file: string): void;
  folder: string; // where pictures go
}

function load(c: DetailCtx, id: number): ShareData {
  const m = history.matches(c.db).find((x) => x.id === id);
  const d = m ? matchDetail(c, id) : null;
  if (!m || !d) throw new HttpError(404, "no such match");
  return shareData(d, readCsv(m.prefix + "_events.csv"), readCsv(m.prefix + "_frames.csv"), readCsv(m.prefix + "_plays.csv"));
}
const idOf = (p: string, pre: string) => {
  const n = Number(p.slice(pre.length).split("/")[0]);
  if (!Number.isInteger(n)) throw new HttpError(404, "not found");
  return n;
};
const safe = (s: string) => s.replace(/[^\p{L}\p{N} _-]+/gu, "").trim().slice(0, 60) || "match";

export function shareRoutes(api: ApiServer, c: DetailCtx, snap: Snapper, base: string): void {
  api.on("GET", "/api/share/*", (req) => {
    const d = load(c, idOf(req.path, "/api/share/"));
    return { ...d, rounds: d.rounds.map((r) => ({ ...r, timeline: undefined })) };
  });
  api.on("GET", "/share/*", (req, res) => {
    const d = load(c, idOf(req.path, "/share/"));
    const part = req.query.get("part");
    send(res, 200, shareHtml(d, parseSel(req.query), part == null || part === "" ? null : Number(part)), "text/html; charset=utf-8");
  });
  const shared = (req: any) => {
    const f = path.resolve(String(req.body?.file || ""));
    if (!f.startsWith(path.resolve(snap.folder) + path.sep) || !f.toLowerCase().endsWith(".png")) throw new HttpError(400, "not a shared picture");
    return f;
  };
  api.on("POST", "/api/share/copy", async (req) => {
    await snap.copy(shared(req));
    return { ok: true };
  });
  api.on("POST", "/api/share/show", (req) => {
    snap.show(shared(req));
    return { ok: true };
  });
  api.on("POST", "/api/share/*", async (req) => {
    if (!req.path.endsWith("/save")) throw new HttpError(404, "not found");
    const id = idOf(req.path, "/api/share/"), d = load(c, id), b = req.body || {};
    const q = new URLSearchParams({ r: [].concat(b.r || []).join(","), p: [].concat(b.p || []).join(","), pics: b.pics ? "1" : "", gifs: b.gifs === false ? "0" : "1" });
    const sel = parseSel(q), n = partCount(d, sel);
    if (!n) throw new HttpError(400, "pick a round or a play to share");
    const all = picked(d, sel), many = n > 1;
    const now = new Date(), two = (x: number) => String(x).padStart(2, "0");
    const stamp = `shared ${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())} ${two(now.getHours())}-${two(now.getMinutes())}-${two(now.getSeconds())}`; // local time
    const folder = path.join(snap.folder, safe(`${d.map} ${(d.played || "").slice(0, 10)}`) + ` ${stamp}`);
    // in the order they're sent: the summary, then each round's picture followed by its plays' GIFs
    const names = [...(many ? ["0 summary"] : []), ...all.map((x, i) => `${many ? i + 1 : 1}a round ${x.r.round}`)];
    const urls = names.map((_, i) => `${base}share/${id}?${q}&part=${i}`);
    const files = await snap.pictures(urls, names.map((x) => path.join(folder, `${x}.png`)));
    const gifs: string[] = [], video = sel.gifs ? matchFile(c.db, id, "video") : null;
    if (video)
      for (const [i, x] of all.entries())
        for (const [k, p] of x.plays.entries()) {
          if (p.t == null) continue;
          const [s0, s1] = clipSpan(p.t, p.end);
          const f = path.join(folder, `${many ? i + 1 : 1}${String.fromCharCode(98 + k)} round ${x.r.round} play ${k + 1} at ${p.clock.replace(":", "-")}.gif`);
          if (await snap.gif(video, s0, s1, f)) gifs.push(f);
        }
    return { folder, files, gifs };
  });
}
