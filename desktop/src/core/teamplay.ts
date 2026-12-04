/**
 * The team playbook (a port of r6playbook/teamplay.py): plays the IGL and backups control, and
 * everyone's comments and suggested changes, shared through the team folder. Every app writes only
 * into its own player folder; the newest change of a play wins.
 */
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { ForbiddenError, UserError } from "./errors";
import { readJson } from "./files";
import * as playbook from "./playbook";
import { pySlice } from "./py";
import { playerDir } from "./snapshot";
import { loadTeam, meOf, playerFiles } from "./team";

export const PLAYS = "team_plays.json", TALK = "comments.json", TEXT_MAX = 600;
export const STATUSES = ["accepted", "declined"], MARKS = ["done", "open"];

let lastMicros = 0;
/** Python's datetime.now().isoformat(timespec="microseconds"), strictly increasing here. */
export function nowMicros(): string {
  const d = new Date();
  let us = d.getTime() * 1000 + Number(process.hrtime.bigint() % 1000n);
  if (us <= lastMicros) us = lastMicros + 1;
  lastMicros = us;
  const t = new Date(Math.floor(us / 1000));
  const p = (n: number, w = 2) => String(n).padStart(w, "0");
  return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())}T${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}.${p(us % 1_000_000, 6)}`;
}

/** json.dumps(data, indent=1) to a .part file, then moved into place. */
function write(f: string, data: any): void {
  fs.mkdirSync(path.dirname(f), { recursive: true });
  const tmp = f + ".part";
  fs.writeFileSync(tmp, JSON.stringify(data, null, 1), "utf8");
  fs.renameSync(tmp, f);
}

export const editors = (team: any): Set<string> => (!team || !team.igl ? new Set() : new Set([team.igl, ...(team.backups || [])]));
export const myDir = (folder: string, me: any) => path.join(folder, playerDir(me.profile_id, me.name));

function* files(folder: string | null | undefined, name: string): Generator<[string, any]> {
  for (const f of playerFiles(folder, name)) {
    const d = readJson<any>(f, null);
    if (d && typeof d === "object" && !Array.isArray(d)) yield [f, d];
  }
}

const sortKey = (k: string) => (a: any, b: any) => ((a[k] || "") < (b[k] || "") ? -1 : (a[k] || "") > (b[k] || "") ? 1 : 0);

/** The team plays: every IGL and backup file merged, the newest change of each play. */
export function plays(folder: string | null | undefined, team: any, withRemoved = false): any[] {
  const ok = editors(team), best = new Map<string, any>();
  for (const [, d] of files(folder, PLAYS)) {
    if (!ok.has(d.by_pid)) continue;
    for (const p of d.plays || []) if (p.id && (!best.has(p.id) || (p.updated || "") > (best.get(p.id).updated || ""))) best.set(p.id, p);
  }
  const out = [...best.values()].filter((p) => withRemoved || !p.removed).map((p) => ({ ...p, origin: "team", hidden: false }));
  const key = (p: any) => p.created || p.updated || "";
  return out.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
}

function checkEditor(team: any, me: any): void {
  if (!me || !editors(team).has(me.profile_id)) throw new ForbiddenError("only the IGL or a backup IGL can change team plays");
}

/** Add a play to the team (a new id) or change a team play ("t-..." id): IGL and backups. */
export function publish(folder: string, team: any, me: any, play: any): any {
  checkEditor(team, me);
  const p = playbook.cleanPlay(play);
  const known = new Map(plays(folder, team, true).map((x) => [x.id, x]));
  if (p.id.startsWith("t-")) {
    if (!known.has(p.id)) throw new UserError("no such team play");
    p.created = known.get(p.id).created ?? null;
    p.from = known.get(p.id).from ?? null;
  } else {
    p.from = p.id || null;
    p.id = "t-" + crypto.randomBytes(4).toString("hex");
    p.created = nowMicros();
  }
  Object.assign(p, { updated: nowMicros(), by: me.name ?? null, removed: false });
  const f = path.join(myDir(folder, me), PLAYS);
  const data = readJson<any>(f, { plays: [] });
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  data.plays = [...(data.plays || []).filter((x: any) => x.id !== p.id), p];
  write(f, data);
  return { ...p, origin: "team" };
}

/** Take a play out of the team playbook (its calls stay in the record under its name). */
export function unpublish(folder: string, team: any, me: any, playId: string): boolean {
  checkEditor(team, me);
  const cur = plays(folder, team).find((p) => p.id === playId);
  if (!cur) return false;
  const { origin, hidden, ...gone } = cur;
  Object.assign(gone, { removed: true, updated: nowMicros(), by: me.name ?? null });
  const f = path.join(myDir(folder, me), PLAYS);
  const data = readJson<any>(f, { plays: [] });
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  data.plays = [...(data.plays || []).filter((x: any) => x.id !== playId), gone];
  write(f, data);
  return true;
}

/** {play id: name} of every team play, removed ones too (for the call record). */
export const names = (folder: string | null | undefined, team: any): Record<string, string> => Object.fromEntries(plays(folder, team, true).map((p) => [p.id, p.name]));

const squash = (s: any) => pySlice(String(s || "").split(/\s+/).filter(Boolean).join(" "), TEXT_MAX);
const needMe = (me: any) => {
  if (!me || !me.profile_id) throw new UserError("your player name isn't known yet: play a match first");
};

/** A comment on a team play, or a suggested change (the play as you'd have it). */
export function comment(folder: string, team: any, me: any, playId: string, text: any, suggestion?: any): any {
  needMe(me);
  const cur = plays(folder, team).find((p) => p.id === playId);
  if (!cur) throw new UserError("no such team play");
  text = squash(text);
  const sug = suggestion ? playbook.cleanPlay({ ...suggestion, id: playId }) : null;
  if (!text && !sug) throw new UserError("write a comment");
  const before = sug ? Object.fromEntries(["name", "side", "map", "site", "kind", "summary", "steps", "aliases"].map((k) => [k, cur[k] ?? null])) : null;
  const c = { id: "k-" + crypto.randomBytes(5).toString("hex"), play_id: playId, text, suggestion: sug, before, t: nowMicros(), by: me.name ?? null, by_pid: me.profile_id };
  const f = path.join(myDir(folder, me), TALK);
  const data = readJson<any>(f, { comments: [], decisions: {} });
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  (data.comments ||= []).push(c);
  write(f, data);
  return c;
}

/** Every comment (of one play, or all), oldest first, with a suggestion's status and the IGL's mark. */
export function thread(folder: string | null | undefined, team: any, playId: string | null = null): any[] {
  const ok = editors(team);
  let out: any[] = [];
  const decided = new Map<string, any>(), marked = new Map<string, any>();
  for (const [, d] of files(folder, TALK)) {
    if (ok.has(d.by_pid)) {
      for (const [cid, dec] of Object.entries<any>(d.decisions || {}))
        if (!decided.has(cid) || (dec.t || "") > (decided.get(cid).t || "")) decided.set(cid, { ...dec, by: d.by ?? null });
      for (const [cid, m] of Object.entries<any>(d.marks || {}))
        if (!marked.has(cid) || (m.t || "") > (marked.get(cid).t || "")) marked.set(cid, { ...m, by: d.by ?? null });
    }
    for (const c of d.comments || []) {
      if ((c.by_pid ?? null) !== (d.by_pid ?? null)) continue;
      if (playId === null || c.play_id === playId) out.push(c);
    }
  }
  out = out.filter((c) => (marked.get(c.id) || {}).state !== "deleted");
  for (const c of out) {
    const dec = decided.get(c.id);
    c.status = c.suggestion ? (dec || {}).status ?? "pending" : null;
    c.decided_by = (dec || {}).by ?? null;
    const m = marked.get(c.id) || {};
    c.done = m.state === "done";
    c.done_by = c.done ? m.by ?? null : null;
  }
  return out.sort(sortKey("t"));
}

function own(folder: string, me: any): [string, any] {
  needMe(me);
  const f = path.join(myDir(folder, me), TALK);
  const data = readJson<any>(f, { comments: [], decisions: {} });
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  return [f, data];
}

/** Change the words of your own comment (a suggested change keeps its change). */
export function editComment(folder: string, team: any, me: any, commentId: string, text: any): any {
  const [f, data] = own(folder, me);
  const c = (data.comments || []).find((x: any) => x.id === commentId);
  if (!c) throw new ForbiddenError("you can only edit your own comments");
  text = squash(text);
  if (!text && !c.suggestion) throw new UserError("write a comment (or delete it)");
  Object.assign(c, { text, edited: nowMicros() });
  write(f, data);
  return c;
}

/** Your own comment: taken out of your file. Anyone else's: only the IGL or a backup, by a mark. */
export function deleteComment(folder: string, team: any, me: any, commentId: string): boolean {
  const [f, data] = own(folder, me);
  if ((data.comments || []).some((x: any) => x.id === commentId)) {
    data.comments = data.comments.filter((x: any) => x.id !== commentId);
    write(f, data);
    return true;
  }
  checkEditor(team, me);
  if (!thread(folder, team).some((c) => c.id === commentId)) return false;
  (data.marks ||= {})[commentId] = { state: "deleted", t: nowMicros() };
  write(f, data);
  return true;
}

/** The IGL or a backup marks a comment done (dealt with), or open again. */
export function mark(folder: string, team: any, me: any, commentId: string, state: string): any {
  checkEditor(team, me);
  if (!MARKS.includes(state)) throw new UserError("done or open");
  const c = thread(folder, team).find((x) => x.id === commentId);
  if (!c) throw new UserError("no such comment");
  const [f, data] = own(folder, me);
  (data.marks ||= {})[commentId] = { state, t: nowMicros() };
  write(f, data);
  return { ...c, done: state === "done", done_by: state === "done" ? me.name ?? null : null };
}

/** Accept (the change is made to the team play) or decline a suggestion: IGL and backups. */
export function decide(folder: string, team: any, me: any, commentId: string, status: string): any {
  checkEditor(team, me);
  if (!STATUSES.includes(status)) throw new UserError("accepted or declined");
  const c = thread(folder, team).find((x) => x.id === commentId);
  if (!c || !c.suggestion) throw new UserError("no such suggestion");
  if (status === "accepted") publish(folder, team, me, { ...c.suggestion, id: c.play_id });
  const f = path.join(myDir(folder, me), TALK);
  const data = readJson<any>(f, { comments: [], decisions: {} });
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  (data.decisions ||= {})[commentId] = { status, t: nowMicros() };
  write(f, data);
  return { ...c, status, decided_by: me.name ?? null };
}

/** {play id: {comments, pending}} for the play cards. */
export function counts(folder: string | null | undefined, team: any): Record<string, { comments: number; pending: number }> {
  const out: Record<string, { comments: number; pending: number }> = {};
  for (const c of thread(folder, team)) {
    const x = (out[c.play_id] ||= { comments: 0, pending: 0 });
    x.comments += 1;
    x.pending += c.status === "pending" ? 1 : 0;
  }
  return out;
}

/** What the Playbook needs to know about the team: folder, roster, you, whether you edit. */
export function context(folder: string | null | undefined, ownReps: any[], myName: string | null = null): any {
  const t = folder ? loadTeam(folder) : null;
  let me: any = meOf(ownReps);
  if (me && myName) me = { ...me, name: myName };
  return { folder: folder || null, team: t, me, on: Boolean(folder && t && t.igl), editor: Boolean(me && editors(t).has(me.profile_id)) };
}
