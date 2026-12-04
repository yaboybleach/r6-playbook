/**
 * The squad's review tools in the Team tab (a port of r6playbook/teamroom.py): the weekly report,
 * the film room and the practice focus. Dates are ISO day strings ("2026-12-04"), which compare
 * like Python's date objects; DAY_MIN and DAY_MAX stand for date.min and date.max.
 */
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { ForbiddenError, UserError } from "./errors";
import { readJson } from "./files";
import { isoLocal, pyFixed, pyFloat, pyInt, pyRound, pySlice } from "./py";
import { playerDir } from "./snapshot";

export const FILM = "filmroom.json", FOCUS = "focus.json", TEXT_MAX = 600, TITLE_MAX = 80, FILM_KEEP = 300, BASELINE_DAYS = 30;
export const MARKS = ["reviewed", "open", "removed"];
export const DAY_MIN = "0001-01-01", DAY_MAX = "9999-12-31";

const now = () => isoLocal(new Date());
const text = (v: any, n: number) => pySlice(String(v || "").split(/\s+/).filter(Boolean).join(" "), n);
const hex = (n: number) => crypto.randomBytes(n).toString("hex");

function read(f: string, fallback: any): any {
  const d = readJson<any>(f, fallback);
  return Array.isArray(fallback) ? (Array.isArray(d) ? d : fallback) : d && typeof d === "object" && !Array.isArray(d) ? d : fallback;
}
function write(f: string, data: any): void {
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f + ".part", JSON.stringify(data, null, 1), "utf8");
  fs.renameSync(f + ".part", f);
}

export const roster = (team: any): Record<string, string> => Object.fromEntries((team?.members || []).filter((m: any) => m.profile_id).map((m: any) => [m.profile_id, m.name || "?"]));
export const editors = (team: any): Set<string> => (!team || !team.igl ? new Set() : new Set([team.igl, ...(team.backups || [])]));

function checkMember(team: any, me: any): void {
  if (!me || !me.profile_id) throw new UserError("your player name isn't known yet: play a match first");
  if (!(me.profile_id in roster(team))) throw new ForbiddenError("you're not on the team's roster (Team tab > Roster)");
}

function* dirs(folder: string | null | undefined, team: any, only?: Set<string>): Generator<[string, string]> {
  if (!folder) return;
  for (const pid of Object.keys(roster(team)))
    if (!only || only.has(pid)) {
      const d = path.join(folder, playerDir(pid));
      try {
        if (fs.statSync(d).isDirectory()) yield [pid, d];
      } catch {
        /* not there */
      }
    }
}

// ---- days ------------------------------------------------------------------------------------

/** The day of an ISO time ("2026-12-03T19:18:39" -> "2026-12-03"), DAY_MIN when it isn't one. */
export function day(iso: any): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:$|[T ])/.exec(String(iso ?? ""));
  if (!m) return DAY_MIN;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  return d.getUTCMonth() === +m[2] - 1 && d.getUTCDate() === +m[3] ? `${m[1]}-${m[2]}-${m[3]}` : DAY_MIN;
}
const toUtc = (d: string) => new Date(d + "T00:00:00Z");
const fromUtc = (t: Date) => t.toISOString().slice(0, 10);
export const addDays = (d: string, n: number) => (d === DAY_MAX && n > 0 ? DAY_MAX : fromUtc(new Date(toUtc(d).getTime() + n * 86_400_000)));
export const weekStart = (d: string) => addDays(d, -((toUtc(d).getUTCDay() + 6) % 7));
export const today = () => isoLocal(new Date()).slice(0, 10);

// ---- weekly report ---------------------------------------------------------------------------

const pctOf = (won: number, n: number) => (n ? pyRound((100 * won) / n) : null);
function rate(rs: any[], key = (r: any) => Boolean(r.won)) {
  const d = rs.filter((r) => r.won != null);
  const won = d.filter(key).length;
  return { won, n: d.length, pct: pctOf(won, d.length) };
}

function weekNumbers(rounds: any[], squad: any[], names: Record<string, string>): any {
  const ms = new Map(squad.map((m) => [m.id, m]));
  const results = [...new Set(rounds.map((r) => r.match))].filter((i) => ms.has(i)).map((i) => ms.get(i).rep.won);
  const atk = rounds.filter((r) => r.side === "attack"), dfn = rounds.filter((r) => r.side === "defense");
  const fb = rounds.filter((r) => r.first_blood === "us" || r.first_blood === "them");
  const byMap = new Map<string, any[]>();
  for (const r of rounds) {
    const k = r.map || "Unknown";
    if (!byMap.has(k)) byMap.set(k, []);
    byMap.get(k)!.push(r);
  }
  const maps = [...byMap].filter(([, v]) => v.length >= 3).map(([k, v]) => ({ map: k, ...rate(v) })).sort((a, b) => -(a.pct || 0) + (b.pct || 0) || b.n - a.n);
  const opens = new Map<string, [number, number]>(), played = new Map<string, number>();
  for (const r of rounds) {
    for (const pid of r.squad || []) played.set(pid, (played.get(pid) || 0) + 1);
    if (r.first_pid && (r.first_blood === "us" || r.first_blood === "them")) {
      if (!opens.has(r.first_pid)) opens.set(r.first_pid, [0, 0]);
      opens.get(r.first_pid)![r.first_blood === "us" ? 0 : 1] += 1;
    }
  }
  const players = [...played].map(([p, n]) => ({ profile_id: p, name: names[p] ?? "?", rounds: n, first_kills: (opens.get(p) || [0, 0])[0], first_deaths: (opens.get(p) || [0, 0])[1] }))
    .sort((a, b) => b.first_kills - a.first_kills || a.first_deaths - b.first_deaths);
  const fbUs = fb.filter((r) => r.first_blood === "us").length, planted = atk.filter((r) => r.planted).length;
  return {
    matches: results.length, won: results.filter((w) => w === true).length, lost: results.filter((w) => w === false).length,
    rounds: rate(rounds), attack: rate(atk), defense: rate(dfn), opening: { won: fbUs, n: fb.length, pct: pctOf(fbUs, fb.length) },
    plants: { won: planted, n: atk.length, pct: pctOf(planted, atk.length) }, retakes: rate(dfn.filter((r) => r.planted)),
    best_map: maps[0] ?? null, worst_map: maps.length > 1 ? maps[maps.length - 1] : null, maps, players,
  };
}

/** The report for the week starting `start` (default this week), with the week before. */
export function weekly(g: any, start?: string | null, todayDay = today(), focusItems?: any[], film?: any[] | null, calls?: any[] | null): any {
  start = weekStart(start || todayDay);
  const end = addDays(start, 7);
  const within = (rs: any[], a: string, b: string) => rs.filter((r) => a <= day(r.started) && day(r.started) < b);
  const rounds = g.rounds;
  const weeks = [...new Set(rounds.filter((r: any) => r.started).map((r: any) => weekStart(day(r.started))))].sort().reverse() as string[];
  const out: any = {
    start, end: addDays(end, -1), this_week: start === weekStart(todayDay), weeks: weeks.slice(0, 26),
    week: weekNumbers(within(rounds, start, end), g.squad, g.names), before: weekNumbers(within(rounds, addDays(start, -7), start), g.squad, g.names),
    prev: addDays(start, -7), next: end <= todayDay ? end : null,
  };
  if (focusItems && focusItems.length) out.focus = focusItems.map((f) => ({ id: f.id, title: f.title, ...progress(f, rounds, g.names, [start!, end]) }));
  if (film != null) out.film = film.filter((c) => start! <= day(c.made) && day(c.made) < end);
  if (calls != null) {
    const wk = calls.filter((u) => start! <= day(u.started || u.when) && day(u.started || u.when) < end);
    const c = new Map<string, any[]>();
    for (const u of wk) {
      if (!c.has(u.play)) c.set(u.play, []);
      c.get(u.play)!.push(u);
    }
    out.plays = [...c].map(([k, v]) => ({ play: k, called: v.length, won: v.filter((u) => u.won === true).length, decided: v.filter((u) => u.won != null).length }))
      .sort((a, b) => b.called - a.called).slice(0, 8);
  }
  return out;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dMon = (d: string) => `${d.slice(8, 10)} ${MONTHS[+d.slice(5, 7) - 1]}`;

/** The weekly report as a message (the IGL's "Send to team"). */
export function reportText(w: any, teamName?: string | null): string {
  const x = w.week, b = w.before;
  const pct = (r: any) => (r.pct == null ? "–" : `${r.pct}%`);
  const delta = (a: any, c: any) => {
    if (a.pct == null || c.pct == null) return "";
    const d = a.pct - c.pct;
    return d ? ` (${d >= 0 ? "+" : ""}${d} on the week before)` : "";
  };
  const lines = [`${teamName || "Squad"} week ${dMon(w.start)} – ${dMon(w.end)}: ${x.matches} matches, ${x.won} won, ${x.lost} lost.`];
  if (x.rounds.n) {
    lines.push(`Rounds won ${pct(x.rounds)}${delta(x.rounds, b.rounds)}: attack ${pct(x.attack)}, defense ${pct(x.defense)}.`);
    lines.push(`Opening duels won ${pct(x.opening)}${delta(x.opening, b.opening)}. Plants on attack ${pct(x.plants)}. Retakes ${pct(x.retakes)}.`);
  }
  if (x.best_map) lines.push(`Best map: ${x.best_map.map} (${x.best_map.pct}% of rounds).` + (x.worst_map ? ` Worst: ${x.worst_map.map} (${x.worst_map.pct}%).` : ""));
  for (const f of w.focus || []) if (f.value != null) lines.push(`Focus, ${f.title}: ${f.value}% this week (target ${f.target}%).`);
  const top = x.players.filter((p: any) => p.first_kills).slice(0, 2);
  if (top.length) lines.push("Opened rounds: " + top.map((p: any) => `${p.name} ${p.first_kills}`).join(", ") + ".");
  if (w.impact && w.impact.length) lines.push("Impact rating: " + w.impact.map((p: any) => `${p.name} ${pyFixed(p.impact, 2)}`).join(", ") + ".");
  return lines.join("\n");
}

// ---- film room -------------------------------------------------------------------------------

function filmOwn(folder: string, me: any): [string, any] {
  const f = path.join(folder, playerDir(me.profile_id, me.name), FILM);
  const data = read(f, {});
  data.clips ||= [];
  data.comments ||= [];
  data.marks ||= {};
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  return [f, data];
}

/** A moment for the film room: {at (epoch s), match_id, map, round, side, title, note}. */
export function addClip(folder: string, team: any, me: any, body: any): any {
  checkMember(team, me);
  const at = pyFloat(body.at);
  if (at === null) throw new UserError("when did it happen?");
  const title = text(body.title, TITLE_MAX);
  if (!title) throw new UserError("give the moment a title");
  const c = {
    id: "f-" + hex(5), at: pyRound(at, 1), match_id: text(body.match_id, 80), map: text(body.map, 40), round: Number.isInteger(body.round) ? body.round : null,
    side: ["attack", "defense"].includes(body.side) ? body.side : null, title, note: text(body.note, TEXT_MAX), made: now(), by_pid: me.profile_id, by: me.name ?? null,
  };
  const [f, data] = filmOwn(folder, me);
  data.clips = [...data.clips, c].slice(-FILM_KEEP);
  write(f, data);
  return c;
}

export function editClip(folder: string, team: any, me: any, clipId: string, body: any): any {
  checkMember(team, me);
  const [f, data] = filmOwn(folder, me);
  const c = data.clips.find((x: any) => x.id === clipId);
  if (!c) throw new ForbiddenError("only who added a moment can change it");
  if ("title" in body) c.title = text(body.title, TITLE_MAX) || c.title;
  if ("note" in body) c.note = text(body.note, TEXT_MAX);
  c.edited = now();
  write(f, data);
  return c;
}

/** Your own moment is deleted; the IGL or a backup removes anyone's (a mark). */
export function deleteClip(folder: string, team: any, me: any, clipId: string): boolean {
  checkMember(team, me);
  const [f, data] = filmOwn(folder, me);
  const n = data.clips.length;
  data.clips = data.clips.filter((x: any) => x.id !== clipId);
  if (data.clips.length < n) {
    write(f, data);
    return true;
  }
  if (editors(team).has(me.profile_id)) {
    markClip(folder, team, me, clipId, "removed");
    return true;
  }
  throw new ForbiddenError("only who added a moment, or the IGL, can remove it");
}

export function markClip(folder: string, team: any, me: any, clipId: string, state: string): any {
  checkMember(team, me);
  if (!editors(team).has(me.profile_id)) throw new ForbiddenError("only the IGL or a backup IGL marks moments");
  if (!MARKS.includes(state)) throw new UserError("reviewed, open or removed");
  const [f, data] = filmOwn(folder, me);
  const m = { state, by: me.name ?? null, at: now() };
  data.marks[clipId] = m;
  write(f, data);
  return m;
}

export function commentClip(folder: string, team: any, me: any, clipId: string, t: any): any {
  checkMember(team, me);
  t = text(t, TEXT_MAX);
  if (!t) throw new UserError("write something first");
  const c = { id: "fc-" + hex(5), clip: String(clipId), text: t, made: now(), by_pid: me.profile_id, by: me.name ?? null };
  const [f, data] = filmOwn(folder, me);
  data.comments = [...data.comments, c].slice(-FILM_KEEP * 4);
  write(f, data);
  return c;
}

export function deleteComment(folder: string, team: any, me: any, commentId: string): boolean {
  checkMember(team, me);
  const [f, data] = filmOwn(folder, me);
  const n = data.comments.length;
  data.comments = data.comments.filter((x: any) => x.id !== commentId);
  if (data.comments.length === n) return false;
  write(f, data);
  return true;
}

const pyS = (v: any) => (v == null ? "None" : String(v));

/** Every moment on the roster, newest first, with its comments and the editors' latest mark. */
export function film(folder: string | null | undefined, team: any): any[] {
  let clips: any[] = [], comments: any[] = [];
  const marks: Record<string, any> = {}, ed = editors(team);
  for (const [pid, d] of dirs(folder, team)) {
    const data = read(path.join(d, FILM), {});
    clips = clips.concat((data.clips || []).filter((c: any) => c && typeof c === "object" && c.by_pid === pid));
    comments = comments.concat((data.comments || []).filter((c: any) => c && typeof c === "object" && c.by_pid === pid));
    if (ed.has(pid))
      for (const [k, m] of Object.entries<any>(data.marks || {}))
        if (m && typeof m === "object" && (!(k in marks) || pyS(m.at) > pyS(marks[k].at))) marks[k] = m;
  }
  const byClip = new Map<any, any[]>();
  for (const c of [...comments].sort((a, b) => ((a.made || "") < (b.made || "") ? -1 : (a.made || "") > (b.made || "") ? 1 : 0))) {
    if (!byClip.has(c.clip ?? null)) byClip.set(c.clip ?? null, []);
    byClip.get(c.clip ?? null)!.push(c);
  }
  const out = clips
    .filter((c) => (marks[c.id] || {}).state !== "removed")
    .map((c) => {
      const m = marks[c.id] || {};
      return { ...c, state: m.state || "open", marked_by: m.by ?? null, comments: byClip.get(c.id) || [] };
    });
  return out.sort((a, b) => ((b.made || "") < (a.made || "") ? -1 : (b.made || "") > (a.made || "") ? 1 : 0));
}

// ---- practice focus --------------------------------------------------------------------------

export const FOCUS_METRICS: Record<string, [string, string, boolean]> = {
  opening: ["Win the opening duel", "rounds with a first kill", true],
  plant: ["Plant on attack", "attack rounds", false],
  retake: ["Win retakes after their plant", "defense rounds where they planted", false],
  attack: ["Win attack rounds", "attack rounds", true],
  defense: ["Win defense rounds", "defense rounds", true],
};

function metricRounds(metric: string, rounds: any[]): [any[], (r: any) => boolean] {
  if (metric === "opening") return [rounds.filter((r) => r.first_blood === "us" || r.first_blood === "them"), (r) => r.first_blood === "us"];
  if (metric === "plant") return [rounds.filter((r) => r.side === "attack"), (r) => Boolean(r.planted)];
  if (metric === "retake") return [rounds.filter((r) => r.side === "defense" && r.planted && r.won != null), (r) => Boolean(r.won)];
  const side = metric === "attack" ? "attack" : "defense";
  return [rounds.filter((r) => r.side === side && r.won != null), (r) => Boolean(r.won)];
}

/** How a focus is going: value %, n, baseline %, target, players. window: only those days. */
export function progress(f: any, rounds: any[], names: Record<string, string> = {}, window?: [string, string]): any {
  const since = day(f.since), until = f.until ? day(f.until) : DAY_MAX;
  let [lo, hi] = window || [since, until !== DAY_MAX ? addDays(until, 1) : DAY_MAX];
  if (since > lo) lo = since;
  const [rs, ok] = metricRounds(f.metric, rounds);
  const nowR = rs.filter((r) => lo <= day(r.started) && day(r.started) < hi);
  const base = rs.filter((r) => addDays(since, -BASELINE_DAYS) <= day(r.started) && day(r.started) < since);
  const pct = (x: any[]) => (x.length ? pyRound((100 * x.filter(ok).length) / x.length) : null);
  const out: any = {
    metric: f.metric, what: FOCUS_METRICS[f.metric][0], counts: FOCUS_METRICS[f.metric][1], target: f.target ?? null,
    value: pct(nowR), n: nowR.length, baseline: pct(base), base_n: base.length, players: [],
  };
  const per = new Map<string, any[]>();
  const add = (p: string, r: any) => {
    if (!per.has(p)) per.set(p, []);
    per.get(p)!.push(r);
  };
  if (f.metric === "opening") for (const r of nowR) r.first_pid && add(r.first_pid, r);
  else if (FOCUS_METRICS[f.metric][2]) for (const r of nowR) for (const p of r.squad || []) add(p, r);
  if (per.size) out.players = [...per].map(([p, v]) => ({ profile_id: p, name: names[p] ?? "?", value: pct(v), n: v.length })).sort((a, b) => b.n - a.n);
  return out;
}

const focusFile = (folder: string, me: any) => path.join(folder, playerDir(me.profile_id, me.name), FOCUS);

/** Add or change a focus (IGL or backup). */
export function setFocus(folder: string, team: any, me: any, body: any): any {
  checkMember(team, me);
  if (!editors(team).has(me.profile_id)) throw new ForbiddenError("only the IGL or a backup IGL sets the team's focus");
  const metric = body.metric;
  if (!(metric in FOCUS_METRICS)) throw new UserError("pick what to work on");
  const t = pyInt(typeof body.target === "number" ? Math.trunc(body.target) : body.target);
  if (t === null) throw new UserError("set a target (a percentage)");
  const target = Math.max(1, Math.min(100, t));
  const since = body.since ? day(body.since) : today();
  if (since === DAY_MIN) throw new UserError("from when?");
  let until: string | null = body.until ? day(body.until) : null;
  if (until === DAY_MIN || (until && until < since)) until = null;
  const f = focusFile(folder, me);
  const data = read(f, {});
  const items = (data.focus || []).filter((x: any) => x && typeof x === "object");
  const fid = String(body.id || "") || "pf-" + hex(4);
  const x = {
    id: fid, metric, target, title: text(body.title, TITLE_MAX) || FOCUS_METRICS[metric][0], note: text(body.note, TEXT_MAX), since, until,
    set_by: me.name ?? null, updated: now(), removed: false,
  };
  data.focus = [...items.filter((y: any) => y.id !== fid), x];
  write(f, data);
  return x;
}

export function removeFocus(folder: string, team: any, me: any, focusId: string): boolean {
  checkMember(team, me);
  if (!editors(team).has(me.profile_id)) throw new ForbiddenError("only the IGL or a backup IGL changes the team's focus");
  const cur = focus(folder, team, true).find((x) => x.id === focusId);
  if (!cur) return false;
  const f = focusFile(folder, me);
  const data = read(f, {});
  data.focus = [...(data.focus || []).filter((x: any) => x && typeof x === "object" && x.id !== focusId), { ...cur, removed: true, updated: now() }];
  write(f, data);
  return true;
}

/** The squad's focus: the IGL's and backups' entries, the newest change of each winning. */
export function focus(folder: string | null | undefined, team: any, withRemoved = false): any[] {
  const best = new Map<string, any>();
  for (const [, d] of dirs(folder, team, editors(team)))
    for (const x of read(path.join(d, FOCUS), {}).focus || [])
      if (x && typeof x === "object" && x.id && x.metric in FOCUS_METRICS && (!best.has(x.id) || pyS(x.updated) > pyS(best.get(x.id).updated))) best.set(x.id, x);
  return [...best.values()].filter((x) => withRemoved || !x.removed).sort((a, b) => ((b.since || "") < (a.since || "") ? -1 : (b.since || "") > (a.since || "") ? 1 : 0));
}
