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
