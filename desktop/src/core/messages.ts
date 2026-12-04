/**
 * Team messages (a port of r6playbook/messages.py): text, plays, guides and links through the team
 * folder. Every app writes only its own <player>/messages.json; what you've read stays on this PC.
 */
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { ForbiddenError, UserError } from "./errors";
import { readJson } from "./files";
import * as playbook from "./playbook";
import { pySlice } from "./py";
import { playerDir } from "./snapshot";
import { playerFiles } from "./team";
import { nowMicros } from "./teamplay";

export const FILE = "messages.json", ARCHIVE = "messages-archive.json", KEEP = 500, TEXT_MAX = 2000, TITLE_MAX = 200, PLAYS_MAX = 12;
export const KINDS = ["text", "plan", "guide", "link"];
const URL_RE = /^https?:\/\/[^\s<>"']{1,2000}$/;

function write(f: string, data: any): void {
  fs.mkdirSync(path.dirname(f), { recursive: true });
  fs.writeFileSync(f + ".part", JSON.stringify(data, null, 1), "utf8");
  fs.renameSync(f + ".part", f);
}

/** {profile id: name} of the team's members. */
export const roster = (team: any): Record<string, string> => Object.fromEntries((team?.members || []).filter((m: any) => m.profile_id).map((m: any) => [m.profile_id, m.name || "?"]));
export const editors = (team: any): Set<string> => (!team || !team.igl ? new Set() : new Set([team.igl, ...(team.backups || [])]));

function checkMember(team: any, me: any): void {
  if (!me || !me.profile_id) throw new UserError("your player name isn't known yet: play a match first");
  if (!(me.profile_id in roster(team))) throw new ForbiddenError("you're not on the team's roster (Team tab)");
}

function own(folder: string, me: any): [string, any] {
  const f = path.join(folder, playerDir(me.profile_id, me.name), FILE);
  let data = readJson<any>(f, { messages: [], hidden: {} });
  if (!data || typeof data !== "object" || Array.isArray(data)) data = { messages: [], hidden: {} };
  Object.assign(data, { by_pid: me.profile_id, by: me.name ?? null });
  return [f, data];
}

export function cleanUrl(url: any): string | null {
  url = String(url || "").trim();
  if (!url) return null;
  if (!URL_RE.test(url)) throw new UserError("only web links (http:// or https://)");
  return url;
}

function cleanPlay(p: any): any {
  const q = playbook.cleanPlay(p && typeof p === "object" ? p : {});
  if (!q.name) throw new UserError("the play has no name");
  return q;
}

const cut = (s: any, n: number) => pySlice(String(s || "").trim(), n);

/** What a sent message holds, checked: kind, text, recipients and what it carries. */
export function cleanMessage(body: any, team: any): any {
  const kind = body.kind || "text";
  if (!KINDS.includes(kind)) throw new UserError("text, plan, guide or link");
  const text = cut(body.text, TEXT_MAX);
  const names = roster(team);
  let to: string[] | null = null;
  if (body.to && body.to.length) {
    to = body.to.map(String).filter((x: string) => x in names);
    if (!to!.length) throw new UserError("choose who it's for from the roster");
    to = [...new Set(to)].sort();
  }
  const m: any = { kind, text, to, reply_to: String(body.reply_to || "") || null };
  if (kind === "plan") {
    m.play = cleanPlay(body.play);
    const tid = String(body.team_play_id || "");
    m.team_play_id = tid.startsWith("t-") ? tid : null;
  } else if (kind === "guide") {
    const plays = (body.plays || []).slice(0, PLAYS_MAX).map(cleanPlay);
    m.source = { title: pySlice(String(body.source?.title || "Guide"), TITLE_MAX), url: cleanUrl(body.source?.url) };
    if (!plays.length && !m.source.url) throw new UserError("the guide has no plays and no link");
    m.plays = plays;
  } else if (kind === "link") {
    m.url = cleanUrl(body.url);
    if (!m.url) throw new UserError("paste a link");
    m.title = cut(body.title, TITLE_MAX) || null;
  } else if (!text) throw new UserError("write a message");
  return m;
}

function archive(f: string, data: any): void {
  const msgs = data.messages || [];
  if (msgs.length <= KEEP) return;
  const old = msgs.slice(0, -KEEP);
  data.messages = msgs.slice(-KEEP);
  const a = path.join(path.dirname(f), ARCHIVE);
  const arch = readJson<any>(a, { messages: [] });
  (arch.messages ||= []).push(...old);
  Object.assign(arch, { by_pid: data.by_pid ?? null, by: data.by ?? null });
  write(a, arch);
}

/** A new message from you (anyone on the roster). */
export function send(folder: string, team: any, me: any, body: any): any {
  checkMember(team, me);
  const m = cleanMessage(body, team);
  Object.assign(m, { id: "m-" + crypto.randomBytes(6).toString("hex"), t: nowMicros(), by: me.name ?? null, by_pid: me.profile_id });
  const [f, data] = own(folder, me);
  (data.messages ||= []).push(m);
  archive(f, data);
  write(f, data);
  return m;
}

/** Change the words of your own message. */
export function edit(folder: string, team: any, me: any, id: string, text: any): any {
  checkMember(team, me);
  const [f, data] = own(folder, me);
  const m = (data.messages || []).find((x: any) => x.id === id);
  if (!m) throw new ForbiddenError("you can only edit your own messages");
  text = cut(text, TEXT_MAX);
  if (!text && m.kind === "text") throw new UserError("write a message (or delete it)");
  Object.assign(m, { text, edited: nowMicros() });
  write(f, data);
  return m;
}

/** Your own message: taken out of your file. Anyone else's: the IGL or a backup, by a hide mark. */
export function remove(folder: string, team: any, me: any, id: string): boolean {
  checkMember(team, me);
  const [f, data] = own(folder, me);
  if ((data.messages || []).some((x: any) => x.id === id)) {
    data.messages = data.messages.filter((x: any) => x.id !== id);
    write(f, data);
    return true;
  }
  if (!editors(team).has(me.profile_id)) throw new ForbiddenError("only the IGL or a backup IGL can delete someone else's message");
  if (!everything(folder, team).some((m) => m.id === id)) return false;
  (data.hidden ||= {})[id] = nowMicros();
  write(f, data);
  return true;
}

/** Every message on the team (not the archives), oldest first, without the hidden ones. */
export function everything(folder: string | null | undefined, team: any): any[] {
  const names = roster(team), ok = editors(team);
  const out: any[] = [], hidden = new Set<string>();
  for (const f of playerFiles(folder, FILE)) {
    const d = readJson<any>(f, null);
    if (!d || typeof d !== "object" || Array.isArray(d) || !(d.by_pid in names)) continue;
    if (ok.has(d.by_pid)) for (const k of Object.keys(d.hidden || {})) hidden.add(k);
    for (const m of d.messages || []) if (m && typeof m === "object" && m.by_pid === d.by_pid && m.id) out.push({ ...m, by: names[m.by_pid] || m.by || null });
  }
  return out.filter((m) => !hidden.has(m.id)).sort((a, b) => ((a.t || "") < (b.t || "") ? -1 : (a.t || "") > (b.t || "") ? 1 : 0));
}

/** The messages you can see: the team's, the ones sent to you, and your own. */
export function visible(folder: string | null | undefined, team: any, me: any): any[] {
  const pid = me?.profile_id ?? null;
  return everything(folder, team).filter((m) => !m.to || !m.to.length || m.to.includes(pid) || m.by_pid === pid);
}

export const readIds = (file: string) => new Set<string>(readJson<any>(file, {}).read || []);

export function markRead(file: string, ids: string[]): void {
  const have: string[] = [...(readJson<any>(file, {}).read || [])];
  const seen = new Set(have);
  for (const i of ids) if (!seen.has(i)) have.push(i);
  write(file, { read: have.slice(-5000) });
}

export const unread = (msgs: any[], read: Set<string>, me: any) => msgs.filter((m) => m.by_pid !== (me?.profile_id ?? null) && !read.has(m.id));

/** The Messages tab: your messages with their read state, the roster, who can delete what. */
export function teamview(folder: string | null | undefined, team: any, me: any, readPath: string): any {
  const msgs = visible(folder, team, me), read = readIds(readPath), pid = me?.profile_id ?? null, names = roster(team);
  return {
    messages: msgs.map((m) => ({ ...m, unread: m.by_pid !== pid && !read.has(m.id), to_names: (m.to || []).map((x: string) => names[x] ?? "?") })),
    unread: unread(msgs, read, me).length,
    members: Object.entries(names).filter(([k]) => k !== pid).map(([k, v]) => ({ profile_id: k, name: v })),
    me_pid: pid, editor: Boolean(pid && editors(team).has(pid)), member: Boolean(pid && pid in names),
  };
}
