/**
 * The match history (<data>/history.db, r6playbook/history.py): one row per scanned match and its
 * fights. Read with Node's built-in SQLite (Electron 44: Node 24), no native module.
 */
import * as fs from "fs";
import { DatabaseSync } from "node:sqlite";

export interface HistoryMatch {
  id: number;
  prefix: string;
  video: string | null;
  map: string | null;
  played: string | null;
  added: string | null;
  fights: number;
}

export function open(db: string): DatabaseSync | null {
  if (!fs.existsSync(db)) return null;
  return new DatabaseSync(db, { readOnly: true });
}

/** Every stored match, newest first (history.matches). */
export function matches(db: string): HistoryMatch[] {
  const con = open(db);
  if (!con) return [];
  try {
    const rows = con
      .prepare(
        "select m.id, m.prefix, m.video, m.map, m.played, m.added, count(f.n) as n from matches m " +
          "left join fights f on f.match_id = m.id group by m.id " +
          "order by coalesce(m.played, '') desc, m.added desc, m.id desc",
      )
      .all() as any[];
    return rows.map((r) => ({ id: Number(r.id), prefix: r.prefix, video: r.video, map: r.map, played: r.played, added: r.added, fights: Number(r.n) }));
  } finally {
    con.close();
  }
}

/** Every stored fight, with its match's prefix, video, map and date added (keys starting "_"). */
export function fights(db: string): any[] {
  const con = open(db);
  if (!con) return [];
  try {
    const rows = con
      .prepare("select m.prefix, m.video, m.map, m.played, f.data from fights f join matches m on m.id = f.match_id order by m.played, m.prefix, f.n")
      .all() as any[];
    return rows.map((r) => ({ ...JSON.parse(r.data), _match: r.prefix, _video: r.video, _map: r.map || "unknown", _played: r.played }));
  } finally {
    con.close();
  }
}

export function matchCount(db: string): number {
  const con = open(db);
  if (!con) return 0;
  try {
    return Number((con.prepare("select count(*) as n from matches").get() as any).n);
  } finally {
    con.close();
  }
}

// ---- writing (history.connect, ingest, forget) ------------------------------------------------

export const SCHEMA = `create table if not exists matches (id integer primary key, prefix text unique, video text, map text, played text, added text default (datetime('now')));
create table if not exists fights (match_id integer references matches(id) on delete cascade, n integer, data text);
create table if not exists rounds (match_id integer references matches(id) on delete cascade, n integer, data text);
create table if not exists tip_log (run text, tip text, matches integer, n integer, rate real, base real);`;

/** The history database for writing (made with its tables when it isn't there). */
export function openWrite(db: string): DatabaseSync {
  fs.mkdirSync(require("path").dirname(db), { recursive: true });
  const con = new DatabaseSync(db);
  con.exec("pragma foreign_keys = on");
  con.exec(SCHEMA);
  return con;
}

/** The date in a recording's name (YYYY-MM-DD), or null. */
export function playedOn(video: string | null | undefined): string | null {
  const stem = require("path").basename(String(video || "")).replace(/\.[^.]*$/, "");
  let m = /(\d{4})-(\d{2})-(\d{2})_\d{2}-\d{2}/.exec(stem);
  if (m) return `${m[1]}-${m[2]}-${m[3]}`;
  m = /(\d{1,2})-(\d{1,2})-(\d{4})/.exec(stem);
  return m ? `${m[3]}-${m[1].padStart(2, "0")}-${m[2].padStart(2, "0")}` : null;
}

const baseLower = (p: string) => require("path").basename(p).toLowerCase();

/** Add (or replace) one analysed match: its fights and rounds. Returns how many fights. */
export function ingest(db: string, prefix: string, readCsv: (f: string) => any[]): number {
  prefix = require("path").resolve(prefix);
  let meta: any = {};
  try {
    meta = JSON.parse(fs.readFileSync(prefix + "_meta.json", "utf8"));
  } catch {
    /* no meta */
  }
  const rows = readCsv(prefix + "_fights.csv");
  const rounds = fs.existsSync(prefix + "_rounds.csv") && fs.statSync(prefix + "_rounds.csv").size ? readCsv(prefix + "_rounds.csv") : [];
  const con = openWrite(db);
  try {
    con.exec("begin");
    con.prepare("delete from matches where prefix = ?").run(prefix);
    for (const r of con.prepare("select id, prefix from matches").all() as any[]) if (baseLower(r.prefix) === baseLower(prefix)) con.prepare("delete from matches where id = ?").run(r.id);
    const mid = Number(con.prepare("insert into matches (prefix, video, map, played) values (?, ?, ?, ?)").run(prefix, meta.video ?? null, meta.map ?? null, playedOn(meta.video)).lastInsertRowid);
    const fi = con.prepare("insert into fights (match_id, n, data) values (?, ?, ?)");
    rows.forEach((r, i) => fi.run(mid, i, JSON.stringify(r)));
    const ri = con.prepare("insert into rounds (match_id, n, data) values (?, ?, ?)");
    rounds.forEach((r, i) => ri.run(mid, /^\d+$/.test(String(r.round ?? "")) ? Number(r.round) : i, JSON.stringify(r)));
    con.exec("commit");
  } catch (e) {
    try {
      con.exec("rollback");
    } catch {
      /* not in a transaction */
    }
    throw e;
  } finally {
    con.close();
  }
  return rows.length;
}

/** Remove a match (and the _m1, _m2 parts of a split recording) from the history. */
export function forget(db: string, prefix: string): number {
  const k = require("path").resolve(prefix);
  const con = openWrite(db);
  try {
    return Number(con.prepare("delete from matches where prefix = ? or prefix like ?").run(k, k + "_m%").changes);
  } finally {
    con.close();
  }
}

/** Match prefixes in scan folders: <prefix>_fights.csv, the parts of a split recording instead of
 * the whole, no live sessions (history.analysed). */
export function analysed(folders: string[]): string[] {
  const path = require("path");
  const out: string[] = [];
  for (const folder of folders) {
    let names: string[] = [];
    try {
      names = fs.readdirSync(folder).filter((f) => f.endsWith("_fights.csv")).sort();
    } catch {
      continue;
    }
    for (const f of names) {
      const prefix = path.join(folder, f.slice(0, -"_fights.csv".length));
      if (fs.existsSync(prefix + "_m1_fights.csv") || path.basename(prefix).startsWith("live")) continue;
      out.push(prefix);
    }
  }
  return out;
}

/** True when this match isn't stored, or its fights file changed after it was stored. A scan stored
 * from another folder (same file name) counts as stored; a row whose scan files are gone (the folder
 * moved) is moved to this prefix (history.stale, _stored). */
export function stale(db: string, prefix: string): boolean {
  const path = require("path");
  const k = path.resolve(prefix);
  const con = openWrite(db);
  try {
    let row = con.prepare("select id, prefix, added from matches where prefix = ?").get(k) as any;
    if (!row) {
      const same = (con.prepare("select id, prefix from matches").all() as any[]).find((r) => baseLower(r.prefix) === baseLower(k));
      if (!same) return true;
      if (!fs.existsSync(same.prefix + "_fights.csv")) con.prepare("update matches set prefix = ? where id = ?").run(k, same.id);
      row = con.prepare("select id, prefix, added from matches where id = ?").get(same.id);
    }
    const f = k + "_fights.csv";
    if (!fs.existsSync(f)) return false;
    // "added" is SQLite's datetime('now'): UTC, whole seconds
    const added = Date.parse(String(row.added).replace(" ", "T") + "Z");
    return (fs.statSync(f).mtimeMs - added) / 1000 > 1;
  } finally {
    con.close();
  }
}
