/**
 * The coaching side of the service (a port of r6playbook/app/service.py: _team_ctx, _voice_calls,
 * _play_uses, _team_records, playbook, play_call, caller_slots, profile, _fight_roles,
 * _scrim_prefixes, tips, call_tips, board_list and the team play actions).
 */
import * as fs from "fs";
import * as path from "path";
import { readCsv } from "../core/csv";
import * as boards from "../core/boards";
import { ForbiddenError, UserError } from "../core/errors";
import * as history from "../core/history";
import * as inbox from "../core/inbox";
import { MAP_NAMES, mapTitle, stratbook } from "../core/maps";
import * as playbook from "../core/playbook";
import * as profile from "../core/profile";
import { parseLocal, pyFixed, pyInt, pyRound, pyStr, pySum } from "../core/py";
import { stored } from "../core/replays";
import * as scrims from "../core/scrims";
import * as team from "../core/team";
import * as teamplay from "../core/teamplay";
import { contact, findTips } from "../core/tips";
import { DetailCtx } from "./routes/matchDetail";
import { links } from "./routes/matches";
import { loadSettings } from "./settings";

export type Ctx = DetailCtx;
export const playStore = (c: Ctx) => path.join(c.playbookDir, "playbook.json");
export const playCalls = (c: Ctx) => path.join(c.playbookDir, "play_calls.json");
export const boardDir = (c: Ctx) => path.join(c.playbookDir, "boards");
export const blueprintDir = (c: Ctx) => path.join(c.playbookDir, "blueprints");

/** The shared team folder (Settings: snapshot_folder). */
export const teamFolder = (c: Ctx): string | null => loadSettings(c.settings).snapshot_folder || null;

export function teamCtx(c: Ctx, reps = stored(c.replayStore)): any {
  return teamplay.context(teamFolder(c), reps, profile.load(c.profile).name || null);
}

/** {(match key, round): call} heard on the mic of recorded matches. */
export function voiceCalls(c: Ctx, plays: any[], rows = history.matches(c.db), reps = stored(c.replayStore)): Map<string, any> {
  const [linked] = links(rows, reps, c.replayStore);
  const out = new Map<string, any>();
  for (const m of rows) {
    const rep = linked.get(m.id);
    const said = rep ? readCsv(m.prefix + "_said.csv") : [];
    if (!said.length) continue;
    const sides = new Map<any, any>((rep.rounds || []).map((r: any) => [r.round, r.side ?? null]));
    for (const [rnd, call] of playbook.voiceCalls(said, plays, rep.map ?? null, sides)) out.set(playbook.useKey(rep.key, rnd), { ...call, match_id: m.id });
  }
  return out;
}

/** (plays, uses, reports, clicks, scrim uses). Plays: yours and the team's. Uses count ranked only. */
export function playUses(c: Ctx): { plays: any[]; uses: any[]; reps: any[]; clicks: any[]; scrimUses: any[]; ctx: any } {
  const reps = stored(c.replayStore);
  const ctx = teamCtx(c, reps);
  const teamPlays = ctx.on ? teamplay.plays(ctx.folder, ctx.team) : [];
  const plays = [...playbook.load(playStore(c)), ...teamPlays];
  const clicks = playbook.calls(playCalls(c));
  const gone = { ...playbook.removedNames(playStore(c)), ...(ctx.on ? teamplay.names(ctx.folder, ctx.team) : {}) };
  const all = playbook.uses(plays, clicks, reps, voiceCalls(c, plays, history.matches(c.db), reps), gone);
  const keys = scrims.keysOn(reps, scrims.load(c.scrimStore));
  return { plays, reps, clicks, ctx, scrimUses: all.filter((u) => keys.has(u.match)), uses: all.filter((u) => !keys.has(u.match)) };
}

/** {team play id: rounds it was called in}: your calls and the IGL's and backups' (their snapshots). */
function teamRecords(ctx: any, teamIds: Set<string>, ownUses: any[]): Map<string, any[]> {
  const rows = new Map<string, any[]>(), seen = new Set<string>();
  const ed = teamplay.editors(ctx.team);
  const sources = [ownUses];
  for (const s of team.loadSnapshots(ctx.folder)) {
    const owner = team.meOf(s.replays || []);
    if (owner && ed.has(owner.profile_id) && owner.profile_id !== (ctx.me || {}).profile_id) sources.push(s.playbook?.uses || []);
  }
  for (const us of sources)
    for (const u of us) {
      if (!teamIds.has(u.play_id)) continue;
      const k = JSON.stringify([u.map ?? null, (u.started || "").slice(0, 15), u.round ?? null]);
      if (seen.has(k)) continue;
      seen.add(k);
      if (!rows.has(u.play_id)) rows.set(u.play_id, []);
      rows.get(u.play_id)!.push(u);
    }
  return rows;
}

const scrimRecords = (scrimUses: any[]) => {
  const out: Record<string, { won: number; called: number }> = {};
  for (const u of scrimUses) {
    const r = (out[u.play_id] ||= { won: 0, called: 0 });
    r.called += 1;
    r.won += u.won ? 1 : 0;
  }
  return out;
};

// ---- boards (which plays have one) ------------------------------------------------------------

export function boardDirs(c: Ctx, playId: string, ctx?: any): { team: boolean; read: string[]; write: string | null; me?: string | null } | null {
  if (!String(playId).startsWith("t-")) return { team: false, read: [boardDir(c)], write: boardDir(c) };
  ctx ||= teamCtx(c);
  if (!ctx.on) return null; // (Python: BoardError, "a team play's board needs the team folder")
  const ed = teamplay.editors(ctx.team);
  const dirs: string[] = [];
  for (const f of team.playerFiles(ctx.folder, teamplay.PLAYS)) {
    try {
      if (ed.has(JSON.parse(fs.readFileSync(f, "utf8")).by_pid)) dirs.push(path.join(path.dirname(f), "boards"));
    } catch {
      /* unreadable */
    }
  }
  const can = Boolean(ctx.me && ed.has(ctx.me.profile_id));
  const mine = can ? path.join(teamplay.myDir(ctx.folder, ctx.me), "boards") : null;
  if (mine && !dirs.includes(mine)) dirs.push(mine);
  return { team: true, read: dirs, write: mine, me: (ctx.me || {}).name ?? null };
}

const boardKey = (playId: string, map: string | null) => `${playId}__${map || "any"}`.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 120);

export function boardList(c: Ctx, map: string | null, playIds: string[], ctx?: any): Record<string, boolean> {
  const out: Record<string, boolean> = {};
  for (const pid of playIds) {
    const w = boardDirs(c, pid, ctx);
    if (!w) continue;
    const dirs = w.read.length ? w.read : [w.write!];
    if (dirs.some((d) => fs.existsSync(path.join(d, boardKey(pid, map) + ".json")))) out[pid] = true;
  }
  return out;
}

// ---- the Playbook tab -------------------------------------------------------------------------

/** The plays that fit a map and side with their record, the calls to make, the map's sites,
 * and your recent calls. */
export function playbookView(c: Ctx, map?: string | null, side?: string | null, site?: string | null): any {
  const { plays, uses, reps, clicks, scrimUses, ctx } = playUses(c);
  const ranked = playbook.termSiteMaps().map(mapTitle);
  const last = reps.length ? reps.reduce((a, b) => ((b.started || "") > (a.started || "") ? b : a)) : null;
  const mapName: string | null = map && MAP_NAMES.includes(map) ? map : (last || {}).map || ranked[0] || null;
  side = side === "attack" || side === "defense" ? side : "attack";
  site = site || null;
  const b = playbook.board(plays, uses, reps, mapName, side, site);
  const names = new Map(plays.map((p) => [p.id, p.name]));
  if (ctx.on) {
    const talk = teamplay.counts(ctx.folder, ctx.team);
    const teamIds = new Set(plays.filter((p) => p.origin === "team").map((p) => p.id));
    const recs = teamRecords(ctx, teamIds, uses);
    for (const p of b.plays)
      if (p.origin === "team") {
        p.talk = talk[p.id] || { comments: 0, pending: 0 };
        p.team_rec = playbook.record((recs.get(p.id) || []).filter((u) => u.map === mapName && u.side === side), b.base.rate);
      }
  }
  const teamInfo = { on: ctx.on, editor: ctx.editor, pending: ctx.on ? teamplay.thread(ctx.folder, ctx.team).filter((x) => x.status === "pending").length : 0 };
  const recent: any[] = uses.map((u) => ({
    t: u.t ?? null, when: u.started ?? null, play: u.play, play_id: u.play_id, source: u.source, call_id: u.call_id ?? null, map: u.map, round: u.round,
    side: u.side, site: u.site, won: u.won, score: u.score, match: u.match,
  }));
  for (const k of playbook.pending(clicks, reps))
    recent.push({
      t: k.t, when: null, play: names.get(k.play_id) ?? "(deleted play)", play_id: k.play_id, source: k.source ?? "click", call_id: k.id, map: k.map ?? null,
      round: null, side: k.side ?? null, site: k.site ?? null, won: null, score: null, match: null, pending: true,
    });
  const at = (r: any) => (r.t ? r.t : r.when ? parseLocal(r.when)!.getTime() / 1000 : 0);
  recent.sort((x, y) => at(y) - at(x));
  const fav = new Set(playbook.favorites(playStore(c)));
  for (const p of b.plays) Object.assign(p, { folder: playbook.folder(p), fav: fav.has(p.id) });
  const keys = ["id", "name", "side", "map", "site", "kind", "summary", "steps", "aliases", "origin", "hidden", "by", "updated", "operators", "source"];
  return {
    ...b, team: teamInfo, maps: [...ranked, ...MAP_NAMES.filter((m) => !ranked.includes(m))], map_link: stratbook(b.map),
    sites: mapName ? playbook.sites(mapName, reps) : [], kinds: [...playbook.KINDS], recent: recent.slice(0, 20), uses: uses.length,
    scrim_records: scrimRecords(scrimUses), boards: boardList(c, mapName, b.plays.map((p: any) => p.id), ctx),
    all: plays.map((p) => Object.fromEntries(keys.map((k) => [k, p[k] ?? null]))),
  };
}

/** A call from the Playbook, a numpad key ("hotkey") or the tray. */
export function playCall(c: Ctx, body: any, source = "click"): any {
  const ctx = teamCtx(c);
  const extra = ctx.on ? teamplay.plays(ctx.folder, ctx.team) : [];
  return playbook.call(String(body.play_id || ""), { map: body.map || "", side: body.side || "", site: body.site || "", calls: playCalls(c), store: playStore(c), extra, source });
}

export const CALLER_SLOTS = 9;
/** Your starred plays that fit each side, up to 9: slot n is Numpad n. */
export function callerSlots(c: Ctx): any {
  const ctx = teamCtx(c);
  const plays = [...playbook.load(playStore(c)), ...(ctx.on ? teamplay.plays(ctx.folder, ctx.team) : [])];
  const byId = new Map(plays.filter((p) => !p.hidden).map((p) => [p.id, p]));
  const favs = playbook.favorites(playStore(c)).filter((i) => byId.has(i)).map((i) => byId.get(i));
  const out: any = {};
  for (const side of ["attack", "defense"]) {
    const fit = favs.filter((p) => ["any", null, undefined, side].includes(p.side)).slice(0, CALLER_SLOTS);
    out[side] = fit.map((p, i) => ({ n: i + 1, id: p.id, name: p.name, kind: p.kind ?? null, map: p.map ?? null, site: p.site ?? null }));
  }
  return out;
}

// ---- Profile and Tips ---------------------------------------------------------------------------

export const profileView = (c: Ctx) => profile.view(c.profile, stored(c.replayStore));

/** {(match prefix, round): [side, operator, its roles]} from the reports of scanned matches. */
export function fightRoles(c: Ctx, rows = history.matches(c.db), reps = stored(c.replayStore)): Map<string, [any, string, string[]]> {
  const [linked] = links(rows, reps, c.replayStore);
  const t = profile.table(), out = new Map<string, [any, string, string[]]>();
  for (const m of rows)
    for (const x of linked.get(m.id)?.rounds || [])
      if (x.my_operator) out.set(`${m.prefix}\u0000${pyStr(x.round)}`, [x.side ?? null, x.my_operator, profile.opRoles(x.my_operator, x.side, t)]);
  return out;
}

/** Scanned matches (their history prefixes) that are scrims: Tips leave them out. */
export function scrimPrefixes(c: Ctx, rows = history.matches(c.db), reps = stored(c.replayStore)): Set<string> {
  const [linked] = links(rows, reps, c.replayStore);
  const store = scrims.load(c.scrimStore);
  return new Set(rows.filter((m) => scrims.tag(linked.has(m.id) ? linked.get(m.id).key : "scan:" + path.basename(m.prefix), linked.get(m.id)?.match_type, store).on).map((m) => m.prefix));
}

/** The top tips and watched patterns from the match history, for the page. */
export function tipsSummary(c: Ctx, ops: Map<string, [any, string, string[]]>, prof: any, skip: Set<string>, top = 3): any {
  if (!fs.existsSync(c.db)) return { matches: 0, fights: 0, tips: [], watching: [] };
  const rows = history.fights(c.db).filter((r) => !skip.has(r._match));
  for (const r of rows) {
    const [side, op, roles] = ops.get(`${r._match}\u0000${pyStr(r.round)}`) || [null, null, null];
    if (op && side === (r.side ?? null)) Object.assign(r, { _operator: op, _roles: roles });
  }
  const found = prof ? findTips(rows, prof) : findTips(rows);
  const ids = new Map(history.matches(c.db).map((m) => [m.prefix, m.id]));
  const linksOf = (texts: string[], refs: [any, any][]) => texts.map((text, i) => {
    const [prefix, t] = i < refs.length ? refs[i] : [null, null];
    return { text, id: ids.get(prefix) ?? null, t };
  });
  const d = (t: any) => ({
    id: t.id, title: t.title, evidence: t.evidence, advice: t.advice, n: t.n, sure: t.sure, saved: t.saved,
    bad: linksOf(t.bad_examples, t.bad_refs), good: linksOf(t.good_examples, t.good_refs), good_label: t.good_label, role: t.role,
  });
  return {
    matches: history.matchCount(c.db), fights: rows.filter(contact).length,
    tips: found.filter((t) => t.status === "tip").map(d).slice(0, top), watching: found.filter((t) => t.status === "watching").map(d),
  };
}

/** For an IGL: plays with enough rounds that do clearly better or worse than your usual score. */
export function callTips(c: Ctx, top = 3, pu = playUses(c)): any[] {
  const names = new Map(pu.plays.map((p) => [p.id, p.name]));
  const groups = new Map<string, [any, any, any, any[]]>();
  for (const u of pu.uses) {
    const k = JSON.stringify([u.map, u.side, u.play_id]);
    if (!groups.has(k)) groups.set(k, [u.map, u.side, u.play_id, []]);
    groups.get(k)![3].push(u);
  }
  const out: any[] = [];
  for (const [map, side, pid, rows] of groups.values()) {
    const base = playbook.baseline(pu.reps, map, side), rec = playbook.record(rows, base.rate);
    if (rec.verdict !== "recommended" && rec.verdict !== "avoid") continue;
    const good = rec.verdict === "recommended";
    const name = names.get(pid) || rows[0].play;
    out.push({
      verdict: rec.verdict, map, side, play_id: pid, title: `${good ? "Call" : "Rethink"} ${name} on ${map} ${side}`,
      evidence: `Called in ${rec.n} rounds: won ${rec.won}, ${pyFixed(rec.rate, 2)} a round against your usual ${pyFixed(base.rate, 2)} (${base.where}). ${pyRound(100 * (good ? rec.sure : 1 - rec.sure))}% sure.`,
      advice: good ? "It works for this team: make it a regular call here." : "It goes worse than your usual rounds here: change how you run it or call another play.",
      gap: Math.abs(rec.shrunk - base.rate) * rec.n,
    });
  }
  return out.sort((a, b) => b.gap - a.gap).slice(0, top);
}

/** The Tips tab and Home's tip, for your profile. */
export function tips(c: Ctx): any {
  const rows = history.matches(c.db), reps = stored(c.replayStore);
  const saved = profile.load(c.profile), eff = profile.effective(saved, profile.detect(reps));
  const skip = scrimPrefixes(c, rows, reps);
  const out = tipsSummary(c, fightRoles(c, rows, reps), eff, skip);
  out.scrims_left_out = skip.size;
  out.profile = {
    team: eff.team, team_name: profile.TEAM_ROLES[eff.team], ...Object.fromEntries(profile.SIDES.map((s) => [s, profile.roleName(s, eff[s])])),
    auto: Object.fromEntries(profile.SIDES.map((s) => [s, saved[s] === "auto"])),
  };
  out.calls = eff.team === "igl" ? callTips(c) : [];
  return out;
}

/** Every tip and watched pattern by id (the live tips window, core/liveStage.ts). */
export function personalTips(c: Ctx): Map<string, { status: string; title: string; evidence: string }> {
  const rows = history.matches(c.db), reps = stored(c.replayStore);
  const eff = profile.effective(profile.load(c.profile), profile.detect(reps));
  const out = tipsSummary(c, fightRoles(c, rows, reps), eff, scrimPrefixes(c, rows, reps), 99);
  return new Map([...out.watching.map((t: any) => [t.id, { status: "watching", title: t.title, evidence: t.evidence }]),
    ...out.tips.map((t: any) => [t.id, { status: "tip", title: t.title, evidence: t.evidence }])] as [string, any][]);
}

// ---- team play actions --------------------------------------------------------------------------

function teamOrFail(c: Ctx): any {
  const ctx = teamCtx(c);
  if (!ctx.on) throw new UserError("set up the team folder and roster first (Team tab)");
  return ctx;
}

export function teamPlayThread(c: Ctx, playId: string): any {
  const ctx = teamCtx(c);
  if (!ctx.on) return { comments: [], play: null };
  return {
    play: teamplay.plays(ctx.folder, ctx.team).find((p) => p.id === playId) ?? null, comments: teamplay.thread(ctx.folder, ctx.team, playId),
    editor: ctx.editor, me: (ctx.me || {}).name ?? null, me_pid: (ctx.me || {}).profile_id ?? null,
  };
}

export const teamPlayShare = (c: Ctx, play: any) => {
  const ctx = teamOrFail(c);
  return teamplay.publish(ctx.folder, ctx.team, ctx.me, play);
};
export const teamPlayRemove = (c: Ctx, id: string) => {
  const ctx = teamOrFail(c);
  return teamplay.unpublish(ctx.folder, ctx.team, ctx.me, id);
};
export const teamPlayComment = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return teamplay.comment(ctx.folder, ctx.team, ctx.me, String(b.play_id || ""), b.text || "", b.suggestion || null);
};
export const teamPlayDecide = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return teamplay.decide(ctx.folder, ctx.team, ctx.me, String(b.id || ""), String(b.status || ""));
};
export const teamPlayCommentEdit = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return teamplay.editComment(ctx.folder, ctx.team, ctx.me, String(b.id || ""), b.text || "");
};
export const teamPlayCommentDelete = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return teamplay.deleteComment(ctx.folder, ctx.team, ctx.me, String(b.id || ""));
};
export const teamPlayCommentMark = (c: Ctx, b: any) => {
  const ctx = teamOrFail(c);
  return teamplay.mark(ctx.folder, ctx.team, ctx.me, String(b.id || ""), String(b.state || ""));
};

// ---- strat boards and blueprints (service.board_* and blueprints_*) ------------------------------

const needDirs = (c: Ctx, playId: string) => {
  const w = boardDirs(c, playId);
  if (!w) throw new UserError("a team play's board needs the team folder (Settings, Team)");
  return w;
};

export function boardGet(c: Ctx, playId: string, map: string | null): any {
  const w = needDirs(c, playId);
  const b = w.team ? boards.teamBoard(w.read, playId, map)[0] : boards.load(w.write!, playId, map);
  const ctx = teamCtx(c);
  const plays = new Map([...playbook.load(playStore(c)), ...(ctx.on ? teamplay.plays(ctx.folder, ctx.team) : [])].map((p) => [p.id, p]));
  const p = plays.get(playId) || {};
  const bps = boards.blueprints(blueprintDir(c), map);
  const b0 = !b && w.write !== null ? boards.fromBlueprints(playId, map, bps) : boards.empty(playId, map);
  return {
    board: b || b0, new: !b, editable: w.write !== null, blueprints: bps, team: w.team,
    play: { id: playId, name: p.name || playId, side: p.side ?? null, operators: p.operators || [], site: p.site ?? null },
  };
}

export function boardSave(c: Ctx, body: any): any {
  const playId = String(body.play || ""), map = body.map || null;
  if (!playId) throw new UserError("no play");
  const w = needDirs(c, playId);
  const src = w.team ? boards.teamBoard(w.read, playId, map)[1] : w.write;
  if (w.write === null) throw new ForbiddenError("only the IGL or a backup IGL changes a team play's board");
  return boards.save(w.write, boards.clean(body.board || {}, playId, map), w.me ?? null, [src, blueprintDir(c)]);
}

export async function boardImage(c: Ctx, body: any): Promise<any> {
  const playId = String(body.play || ""), map = body.map || null;
  const w = needDirs(c, playId);
  if (w.write === null) throw new ForbiddenError("only the IGL or a backup IGL changes a team play's board");
  return boards.saveImage(w.write, playId, map, String(body.floor || ""), String(body.data || ""));
}

export function boardImageFile(c: Ctx, playId: string, map: string | null, name: string): string | null {
  const w = boardDirs(c, playId);
  if (!w) return null;
  for (const d of [...(w.write ? [w.write] : []), ...w.read, ...(w.write ? [blueprintDir(c)] : [])]) {
    const f = boards.imageFile(d, name);
    if (f) return f;
  }
  return null;
}

export function blueprintsView(c: Ctx): any {
  const lib = boards.bpLoad(blueprintDir(c));
  return { maps: boards.mapNames(), library: Object.keys(lib).sort().map((m) => ({ map: m, floors: boards.blueprints(blueprintDir(c), m) })) };
}

export function blueprintsMatch(c: Ctx, names: any[]): any[] {
  const lib = boards.bpLoad(blueprintDir(c));
  return boards.matchNames((names || []).slice(0, 500).map(String)).map((m) => ({ ...m, exists: Boolean(m.map && m.floor && m.floor in (lib[m.map] || {})) }));
}

// ---- the play inbox (service.inbox_*) -------------------------------------------------------------

export const inboxStore = (c: Ctx) => path.join(c.playbookDir, "play_inbox.json");

export function inboxView(c: Ctx): any {
  const ctx = teamCtx(c), its = inbox.items(inboxStore(c));
  return {
    items: its, key: Boolean(inbox.apiKey()), model: inbox.MODEL, new: its.flatMap((it) => it.drafts || []).filter((d: any) => d.state === "new").length,
    team: { on: ctx.on, editor: ctx.editor }, spent: pyRound(pySum(its.map((it) => (it.usage || {}).cost || 0)), 4),
  };
}

/** Start reading a guide (a link or pasted text) in the background. */
export function inboxImport(c: Ctx, body: any, log: (l: string) => void = () => {}): any {
  const url = String(body.url || "").trim() || null, text = String(body.text || "");
  if (!url && !text.trim()) throw new UserError("give a link or paste the guide's text");
  if (!inbox.apiKey()) throw new UserError("set ANTHROPIC_API_KEY first (platform.claude.com, API keys)");
  if (inbox.youtubeId(url) && !text.trim()) throw new UserError(inbox.YT_HOW);
  const hint = MAP_NAMES.includes(body.map) ? body.map : null;
  const item = inbox.start(inboxStore(c), String(body.title || ""), url);
  void inbox.run(inboxStore(c), item.id, text || null, url, hint).catch((e) => log(`play inbox: ${e?.message || e}`));
  return item;
}

const index = (v: any) => {
  const n = v === undefined || v === null ? -1 : pyInt(typeof v === "number" ? Math.trunc(v) : v);
  if (n === null) throw new UserError(`invalid index: ${v}`);
  return n;
};

/** A draft into your plays ("mine") or the team playbook ("team"), as edited. */
export function inboxAdd(c: Ctx, body: any): any {
  const id = String(body.item_id || ""), i = index(body.index), to = body.to;
  const it = inbox.items(inboxStore(c)).find((x) => x.id === id);
  if (!it || !(i >= 0 && i < it.drafts.length)) throw new UserError("no such draft");
  const play = { ...it.drafts[i], ...(body.play || {}), id: "", source: it.drafts[i].source ?? null };
  let saved: any;
  if (to === "team") {
    const ctx = teamCtx(c);
    if (!ctx.on) throw new UserError("set up the team folder and roster first (Team tab)");
    saved = teamplay.publish(ctx.folder, ctx.team, ctx.me, play);
  } else if (to === "mine") saved = playbook.save(play, playStore(c));
  else throw new UserError("add to mine or team");
  inbox.decide(inboxStore(c), id, i, to);
  return saved;
}

export const inboxDiscard = (c: Ctx, body: any) => inbox.decide(inboxStore(c), String(body.item_id || ""), index(body.index), body.undo ? "new" : "discarded");
