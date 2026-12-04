/**
 * The Team side of the service (a port of r6playbook/app/service.py: team_view, team_week, the film
 * room, the practice focus, team_save, messages, snapshots, the team folder view, layouts export
 * and the in-game overlay's view).
 */
import * as fs from "fs";
import * as path from "path";
import { readCsv } from "../core/csv";
import { ForbiddenError, UserError } from "../core/errors";
import * as history from "../core/history";
import * as impact from "../core/impact";
import { mapTitle } from "../core/maps";
import * as messages from "../core/messages";
import { mp4Duration } from "../core/mp4";
import * as playbook from "../core/playbook";
import * as profile from "../core/profile";
import { isoLocal, pyFloat, pyRound, pyStr } from "../core/py";
import { stored } from "../core/replays";
import * as snapshot from "../core/snapshot";
import * as team from "../core/team";
import * as teamplay from "../core/teamplay";
import * as teamroom from "../core/teamroom";
import { mapName as gepMapName } from "../core/gepMatch";
import * as coach from "./coach";
import { impactCtx, playerNames } from "./routes/matchDetail";
import { links, matchList } from "./routes/matches";
import { cleanLayout, loadSettings } from "./settings";

type Ctx = coach.Ctx;
export const messagesRead = (c: Ctx) => path.join(c.playbookDir, "messages_read.json");
const myName = (c: Ctx) => profile.load(c.profile).name || null;

// ---- snapshots ----------------------------------------------------------------------------------

const PRIVATE = new Set(["video", "report", "prefix", "path", "file", "_video", "_match", "quotes"]);
/** No paths, video or transcripts (recursively). */
export function clean(x: any): any {
  if (Array.isArray(x)) return x.map(clean);
  if (x && typeof x === "object") return Object.fromEntries(Object.entries(x).filter(([k]) => !PRIVATE.has(k)).map(([k, v]) => [k, clean(v)]));
  return x;
}

/** The snapshot of everything the app knows about your play (see r6playbook/snapshot.py). */
export function buildSnapshot(c: Ctx): any {
  const reps = stored(c.replayStore);
  const me = team.meOf(reps) || ({} as any);
  const fights = fs.existsSync(c.db) ? history.fights(c.db) : [];
  const rows = history.matches(c.db);
  const [linked] = links(rows, reps, c.replayStore);
  const matchIds = new Map<string, any>();
  for (const m of rows) if (linked.has(m.id)) matchIds.set(m.prefix, linked.get(m.id).id ?? null);
  for (const f of fights) f.match_id = matchIds.get(f._match) ?? null;
  const pu = coach.playUses(c);
  const uses = pu.uses.map(({ text, ...u }: any) => u);
  const pv = coach.profileView(c);
  return clean({
    app: snapshot.APP, version: snapshot.VERSION, made: isoLocal(new Date()), player: myName(c) || snapshot.playerName(reps), profile_id: me.profile_id ?? null,
    profile: Object.fromEntries(["saved", "effective", "names", "detected"].map((k) => [k, pv[k]])), tips: coach.tips(c),
    matches: matchList(c), replays: reps, fights, playbook: { plays: pu.plays, uses, removed: playbook.removedNames(coach.playStore(c)) },
  });
}

const mtime = (p: string) => {
  try {
    return fs.statSync(p).mtimeMs;
  } catch {
    return 0;
  }
};
function fingerprint(c: Ctx): string {
  let reps: string[] = [];
  try {
    reps = fs.readdirSync(c.replayStore).filter((f) => /^Match-.*\.json$/.test(f)).sort();
  } catch {
    /* none */
  }
  return JSON.stringify([reps.length, reps[reps.length - 1] ?? null, mtime(c.db), mtime(coach.playStore(c)), mtime(coach.playCalls(c)), mtime(c.profile)]);
}

let snapFp: string | null = null;
export let snapshotInfo: { made: string | null; path: string | null; error: string | null } = { made: null, path: null, error: null };

/** Write the stats snapshot to the team folder when something changed since the last one (force:
 * anyway). A folder that isn't there is never made (a wrong path would make a stray Drive folder). */
export function writeSnapshot(c: Ctx, force = false, log: (l: string) => void = () => {}): any {
  const folder = coach.teamFolder(c);
  if (!folder) return snapshotInfo;
  try {
    const fp = fingerprint(c);
    if (!force && fp === snapFp) return snapshotInfo;
    if (!fs.existsSync(folder) || !fs.statSync(folder).isDirectory()) throw new Error(`${folder} isn't there (is Google Drive running?)`);
    const data = buildSnapshot(c);
    const d = path.join(folder, snapshot.playerDir(data.profile_id, data.player));
    fs.mkdirSync(d, { recursive: true });
    const f = path.join(d, snapshot.NAME);
    fs.writeFileSync(f + ".part", JSON.stringify(data), "utf8");
    fs.renameSync(f + ".part", f);
    snapFp = fp;
    snapshotInfo = { made: isoLocal(new Date()), path: f, error: null };
    log(`stats snapshot saved: ${f}`);
  } catch (e: any) {
    snapshotInfo = { ...snapshotInfo, error: `${e?.name || "Error"}: ${e?.message || e}` };
  }
  return snapshotInfo;
}

export function snapshotStatus(c: Ctx): any {
  const folder = coach.teamFolder(c);
  return { ...snapshotInfo, folder, team_folder: Boolean(folder) && snapshot.isTeamFolder(folder!), suggested: snapshot.suggestedFolder() || null };
}

// ---- the Team tab -------------------------------------------------------------------------------

export function teamView(c: Ctx, refresh = true): any {
  if (refresh) writeSnapshot(c);
  const v = team.view(coach.teamFolder(c), stored(c.replayStore), myName(c));
  const ctx = coach.teamCtx(c);
  if (ctx.on) {
    const pn = teamplay.names(ctx.folder, ctx.team), talk = teamplay.thread(ctx.folder, ctx.team);
    v.talk = {
      pending: talk.filter((x) => x.status === "pending").length, editor: ctx.editor, plays: teamplay.plays(ctx.folder, ctx.team).length,
      recent: talk.slice(-6).reverse().map((x) => ({ ...x, play: pn[x.play_id] ?? "?" })),
    };
  }
  return v;
}

const gather = (c: Ctx) => team.view(coach.teamFolder(c), stored(c.replayStore), myName(c), true);

/** The squad's impact ratings in one week and the week before, from your match reports. */
function weekImpact(c: Ctx, start: string, end: string, prev: string | null, members: any[]): any[] {
  const all = stored(c.replayStore), ctx = impactCtx(c.replayStore, all);
  const reps = new Map(all.map((r) => [r.key, r]));
  const names = playerNames(c, all);
  const out: any[] = [];
  for (const m of members) {
    const pid = m.profile_id, week: any[] = [], before: any[] = [];
    for (const [key, ls] of Object.entries<any[]>(ctx.lines)) {
      const day = ((reps.get(key) || {}).started || "").slice(0, 10);
      for (const l of ls) {
        if (l.profile_id !== pid) continue;
        if (start <= day && day <= end) week.push(l);
        else if (prev && prev <= day && day < start) before.push(l);
      }
    }
    if (!week.length) continue;
    out.push({
      profile_id: pid, name: names[pid] || m.name || week[week.length - 1].name, matches: week.length, impact: impact.rate(impact.combine(week), ctx.base).rating,
      before: before.length ? impact.rate(impact.combine(before), ctx.base).rating : null,
    });
  }
  return out.sort((a, b) => b.impact - a.impact);
}

/** The weekly squad report (a week from Monday `start`, default this week). */
export function teamWeek(c: Ctx, start?: string | null, log: (l: string) => void = () => {}): any {
  const ctx = coach.teamCtx(c), g = gather(c);
  const d = start ? teamroom.day(start) : null;
  const day = d && d !== teamroom.DAY_MIN ? d : null;
  const uses = coach.playUses(c).uses;
  const run = (s: string | null) =>
    teamroom.weekly(g, s, teamroom.today(), ctx.on ? teamroom.focus(ctx.folder, ctx.team) : [], ctx.on ? teamroom.film(ctx.folder, ctx.team) : null, uses);
  let w = run(day);
  if (day === null && !w.week.matches && w.weeks.length) w = run(w.weeks[0]);
  w.can_send = Boolean(ctx.on && ctx.editor);
  w.team_name = (ctx.team || {}).name ?? null;
  const members = ctx.on ? (ctx.team || {}).members || [] : [];
  try {
    w.impact = weekImpact(c, w.start, w.end, w.prev ?? null, members);
  } catch (e: any) {
    log(`impact rating for the week: ${e?.message || e}`);
    w.impact = [];
  }
  return w;
}

function teamOrFail(c: Ctx): any {
  const ctx = coach.teamCtx(c);
  if (!ctx.on) throw new UserError("set up the team folder and roster first (Team tab)");
  return ctx;
}

export function teamWeekSend(c: Ctx, start?: string | null): any {
  const ctx = teamOrFail(c);
  if (!ctx.editor) throw new ForbiddenError("only the IGL or a backup IGL sends the weekly report");
  const w = teamWeek(c, start);
  return messages.send(ctx.folder, ctx.team, ctx.me, { kind: "text", text: teamroom.reportText(w, w.team_name) });
}

/** (start, end) in epoch seconds of a recording: it ended when the file was last written. */
function recordingSpan(video: string): [number, number] | null {
  let end: number;
  try {
    end = fs.statSync(video).mtimeMs / 1000;
  } catch {
    return null;
  }
  const d = mp4Duration(video);
  return d > 0 ? [end - d, end] : null;
}

/** When a moment of one of your recorded matches happened (clock time), the match id, map, round. */
export function filmMoment(c: Ctx, matchId: number, t: number): any {
  const m = history.matches(c.db).find((x) => x.id === matchId);
  if (!m || !m.video) throw new UserError("that match has no recording");
  const span = recordingSpan(m.video);
  if (!span) throw new UserError("the recording isn't there");
  const rows: [number, any][] = readCsv(m.prefix + "_items.csv").filter((r) => r.video_s).map((r) => [pyFloat(r.video_s)!, r.round ?? null]);
  for (const p of readCsv(m.prefix + "_plays.csv")) if (p.fight_start_s || p.start_s) rows.push([pyFloat(p.fight_start_s || p.start_s)!, p.round ?? null]);
  const before = rows.sort((a, b) => a[0] - b[0] || (pyStr(a[1]) < pyStr(b[1]) ? -1 : pyStr(a[1]) > pyStr(b[1]) ? 1 : 0)).filter(([s]) => s <= t + 1).map(([, rd]) => rd);
  const lastR = before[before.length - 1];
  const rnd = before.length && /^\d+$/.test(pyStr(lastR)) ? Number(lastR) : null;
  const side = readCsv(m.prefix + "_rounds.csv").find((r) => pyStr(r.round) === pyStr(rnd))?.side ?? null;
  const rep = links([m], stored(c.replayStore), c.replayStore)[0].get(m.id) || {};
  return { at: pyRound(span[0] + t, 1), match_id: rep.id || "", map: mapTitle(m.map), round: rnd, side: side === "attack" || side === "defense" ? side : null };
}

/** Your recorded match that has clock time `at` in it: {match, t} for the player. */
function findMoment(c: Ctx, at: number): any {
  for (const m of history.matches(c.db))
    if (m.video && fs.existsSync(m.video)) {
      const span = recordingSpan(m.video);
      if (span && span[0] - 5 <= at && at <= span[1] + 5) return { match: m.id, t: pyRound(Math.max(0, at - span[0]), 1) };
    }
  return null;
}

export function teamFilm(c: Ctx): any {
  const ctx = coach.teamCtx(c);
  if (!ctx.on) return { on: false, clips: [] };
  const clips = teamroom.film(ctx.folder, ctx.team);
  for (const x of clips) {
    x.watch = findMoment(c, Number(x.at || 0));
    x.mine = Boolean(ctx.me && x.by_pid === ctx.me.profile_id);
  }
  return { on: true, clips, editor: ctx.editor, me: (ctx.me || {}).profile_id ?? null };
}

export function filmAction(c: Ctx, action: string, body: any): any {
  const ctx = teamOrFail(c);
  const [f, t, me] = [ctx.folder, ctx.team, ctx.me];
  const id = String(body.id || "");
  if (action === "add") {
    if (body.match != null && body.t != null) body = { ...filmMoment(c, Number(body.match), Number(body.t)), title: body.title ?? null, note: body.note ?? null };
    return teamroom.addClip(f, t, me, body);
  }
  if (action === "edit") return teamroom.editClip(f, t, me, id, body);
  if (action === "delete") return { removed: teamroom.deleteClip(f, t, me, id) };
  if (action === "mark") return teamroom.markClip(f, t, me, id, String(body.state || ""));
  if (action === "comment") return teamroom.commentClip(f, t, me, id, body.text);
  if (action === "uncomment") return { removed: teamroom.deleteComment(f, t, me, id) };
  throw new UserError("unknown action");
}

export function teamFocus(c: Ctx): any {
  const ctx = coach.teamCtx(c);
  if (!ctx.on) return { on: false, focus: [], metrics: {} };
  const g = gather(c);
  return {
    on: true, focus: teamroom.focus(ctx.folder, ctx.team).map((f) => ({ ...f, ...teamroom.progress(f, g.rounds, g.names) })), editor: ctx.editor,
    metrics: Object.fromEntries(Object.entries(teamroom.FOCUS_METRICS).map(([k, v]) => [k, { what: v[0], counts: v[1] }])),
  };
}

export function focusAction(c: Ctx, action: string, body: any): any {
  const ctx = teamOrFail(c);
  if (action === "set") return teamroom.setFocus(ctx.folder, ctx.team, ctx.me, body);
  if (action === "remove") return { removed: teamroom.removeFocus(ctx.folder, ctx.team, ctx.me, String(body.id || "")) };
  throw new UserError("unknown action");
}

/** The roster (IGL and backups only, or anyone while there's none). */
export function teamSave(c: Ctx, body: any): any {
  const folder = coach.teamFolder(c);
  if (!folder) throw new UserError("choose the team folder first");
  const me = team.meOf(stored(c.replayStore));
  return team.saveTeam(folder, body, me?.profile_id ?? null);
}

// ---- messages -----------------------------------------------------------------------------------

export function messagesView(c: Ctx): any {
  const ctx = coach.teamCtx(c);
  if (!ctx.on) return { on: false, messages: [], unread: 0, members: [] };
  return { on: true, ...messages.teamview(ctx.folder, ctx.team, ctx.me, messagesRead(c)) };
}
export const messageSend = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return messages.send(ctx.folder, ctx.team, ctx.me, b);
};
export const messageEdit = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return messages.edit(ctx.folder, ctx.team, ctx.me, String(b.id || ""), b.text || "");
};
export const messageDelete = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return messages.remove(ctx.folder, ctx.team, ctx.me, String(b.id || ""));
};
/** Unread messages now (the count the status shows). */
export function unreadCount(c: Ctx): number {
  const ctx = coach.teamCtx(c);
  if (!ctx.on) return 0;
  return messages.unread(messages.visible(ctx.folder, ctx.team, ctx.me), messages.readIds(messagesRead(c)), ctx.me).length;
}
export function messagesMarkRead(c: Ctx, ids: any[]): number {
  messages.markRead(messagesRead(c), (ids || []).map(String));
  return unreadCount(c);
}

// ---- the team folder, layouts, the overlay --------------------------------------------------------

export function teamfolderView(c: Ctx): any {
  const folder = coach.teamFolder(c);
  const ok = Boolean(folder) && snapshot.isTeamFolder(folder!);
  return {
    clouds: snapshot.clouds(), teams: snapshot.teamFolders(), current: folder, current_ok: ok, current_name: ok ? team.loadTeam(folder)?.name ?? null : null,
    share: snapshot.SHARE_HELP, install: snapshot.INSTALL,
  };
}

const LAYOUT_APP = "r6playbook-layout", LAYOUTS = "Layouts", LAYOUT_MAX = 200_000;
export function layoutsFolder(c: Ctx): string {
  const tf = coach.teamFolder(c);
  try {
    if (tf && fs.statSync(tf).isDirectory()) return path.join(tf, LAYOUTS);
  } catch {
    /* not there */
  }
  return path.join(c.playbookDir, "layouts");
}
export const layoutName = (name: any) => Array.from(String(name || "").trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, "").replace(/^[. ]+|[. ]+$/g, "")).slice(0, 50).join("") || "My layout";

/** An exported layout file -> its document, or a UserError for anything else. */
export function readLayout(file: string): any {
  const bad = () => new UserError(`${path.basename(file)} isn't an R6 Playbook layout`);
  let doc: any;
  try {
    if (path.extname(file).toLowerCase() !== ".json" || fs.statSync(file).size > LAYOUT_MAX) throw bad();
    doc = JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    throw bad();
  }
  if (!doc || typeof doc !== "object" || doc.app !== LAYOUT_APP || !doc.layout || typeof doc.layout !== "object" || Array.isArray(doc.layout)) throw bad();
  return doc;
}

function layoutListing(folder: string): any[] {
  let files: string[] = [];
  try {
    files = fs.readdirSync(folder).filter((f) => /\.json$/i.test(f)).sort().map((f) => path.join(folder, f));
  } catch {
    return [];
  }
  const out: any[] = [];
  for (const f of files) {
    try {
      const d = readLayout(f);
      out.push({ name: d.name || path.basename(f, ".json"), path: f, by: d.by ?? null, exported: d.exported ?? null });
    } catch {
      /* not a layout */
    }
  }
  return out.sort((a, b) => ((b.exported || "") < (a.exported || "") ? -1 : (b.exported || "") > (a.exported || "") ? 1 : 0));
}

export function layoutsView(c: Ctx, folder?: string | null): any {
  const dflt = layoutsFolder(c), f = folder || dflt;
  return { default: dflt, folder: f, team: dflt !== path.join(c.playbookDir, "layouts"), files: layoutListing(f) };
}

/** The layout on screen (Edit +, not saved yet), else the saved one, to a file. */
export function layoutsExport(c: Ctx, name: any, folder: string | null, layout: any, log: (l: string) => void = () => {}): any {
  layout = layout ? cleanLayout(layout) : loadSettings(c.settings).layout;
  if (!layout) throw new UserError("arrange your layout with Edit + and press Done first");
  const me = team.meOf(stored(c.replayStore)) || ({} as any);
  const dir = folder || layoutsFolder(c);
  const exists = (p: string) => fs.existsSync(p) && fs.statSync(p).isDirectory();
  if (!exists(path.dirname(dir)) && !exists(dir)) throw new UserError(`${dir} isn't there`);
  fs.mkdirSync(dir, { recursive: true });
  const n = layoutName(name), f = path.join(dir, `${n}.json`);
  const doc = { app: LAYOUT_APP, version: 1, name: n, by: me.name ?? null, exported: isoLocal(new Date()), layout };
  fs.writeFileSync(f + ".part", JSON.stringify(doc, null, 1), "utf8");
  fs.renameSync(f + ".part", f);
  log(`layout exported: ${f}`);
  return { path: f, ...layoutsView(c, path.dirname(f)) };
}

/** The in-game playbook for the match being loaded: your starred plays that fit the map, in numpad
 * order, each with how it does here. */
export function overlayView(c: Ctx, rawMap: string | null, side: string | null): any {
  side = side === "attack" || side === "defense" ? side : "attack";
  const m = rawMap ? gepMapName(rawMap) : null;
  const pb = coach.playbookView(c, m, side, null);
  const slots = new Map<string, number>((coach.callerSlots(c)[side] || []).map((s: any) => [s.id, s.n]));
  const order: Record<string, number> = { recommended: 0, trying: 1, even: 2, new: 3, avoid: 4 };
  const plays: any[] = [];
  for (const p of pb.plays || []) {
    if (p.hidden || !(p.fav || slots.has(p.id))) continue;
    if (![side, "both", null, undefined, ""].includes(p.side) || (p.map && m && p.map !== m)) continue;
    const here = p.here || {};
    plays.push({ id: p.id, name: p.name, kind: p.kind ?? null, site: p.site || "", summary: p.summary || "", slot: slots.get(p.id) ?? null, verdict: here.verdict ?? null, rate: here.rate ?? null, n: here.n ?? 0 });
  }
  const k = (p: any): [number, number, string] => [p.slot || 99, order[p.verdict] ?? 3, p.name.toLowerCase()];
  plays.sort((a, b) => {
    const [x, y] = [k(a), k(b)];
    return x[0] - y[0] || x[1] - y[1] || (x[2] < y[2] ? -1 : x[2] > y[2] ? 1 : 0);
  });
  return { map: m, side, plays: plays.slice(0, 9) };
}
