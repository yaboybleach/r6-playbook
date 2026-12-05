/**
 * A scored match written out (a port of cli.analyze_rows): the frames, events, fights, plays, items
 * and rounds CSVs, the meta file and the report page; then the history database takes it in. The
 * Overwolf app has no voice, so the plans and said files are written empty (with their headers).
 */
import * as fs from "fs";
import * as path from "path";
import { csvText, readCsv } from "../core/csv";
import * as history from "../core/history";
import { loadFrames } from "./frames";
import { Loadout } from "./loadout";
import { computeMatch } from "./pipeline";
import { REPORT_V, buildReport } from "./report";

export const PLAN_FIELDS = ["round", "phase", "clock_s", "video_s", "kind", "who", "site", "detail", "match", "text"];
export const SAID_FIELDS = ["round", "phase", "clock_s", "video_s", "text"];

/** A match record's key, plus the game events' record its missing rounds came from (replays.ref). */
export const replayRef = (m: any) => m.key + (m.filled_from ? `+${m.filled_from}` : "");

/** Each round's row gets what the match report says happened. */
export function roundOutcomes(totals: any[], intel: any, plans: any[] = []): void {
  const rep = new Map<string, any>((intel?.rounds || []).map((x: any) => [String(x.round), x]));
  for (const t of totals) {
    const x = rep.get(String(t.round));
    const kinds = [...new Set(plans.filter((p) => String(p.round) === String(t.round)).map((p) => p.kind))];
    const fb = x?.first_blood || {};
    Object.assign(t, {
      won: !x || x.won == null ? "" : x.won ? 1 : 0, win_condition: x?.win_condition || "", planted: !x ? "" : x.plant ? 1 : 0,
      plant_clock: x?.plant?.clock || "", first_blood: fb.by_team || "", my_kills: !x ? "" : x.me.kills, my_died: !x ? "" : x.me.died ? 1 : 0, plans: kinds.join("|"),
    });
  }
}

const write = (f: string, text: string) => {
  fs.writeFileSync(f + ".part", text, "utf8");
  fs.renameSync(f + ".part", f);
};

/** Everything after reading frames, written beside `out` (a scan's prefix). replay: the match's
 * record ({key, intel, match_type}). Returns the computed match. */
export function analyzeRows(rows: any[], out: string, opts: { map?: string | null; video?: string | null; replay?: any; loadouts?: Map<number, Loadout>; log?: (l: string) => void } = {}): any {
  const replay = opts.replay || null;
  const m = computeMatch(rows, opts.map ?? null, null, opts.loadouts ?? null, replay?.intel ?? null, opts.log);
  write(out + "_frames.csv", csvText(m.rows));
  write(out + "_events.csv", csvText(m.events));
  write(out + "_fights.csv", csvText(m.fights));
  write(out + "_plays.csv", csvText(m.plays));
  write(out + "_items.csv", csvText(m.items));
  const matchType = replay?.match_type ?? null;
  const plans: any[] = [];
  write(out + "_plans.csv", csvText(plans, PLAN_FIELDS));
  write(out + "_said.csv", csvText([], SAID_FIELDS));
  roundOutcomes(m.totals, replay?.intel ?? null, plans);
  write(out + "_rounds.csv", csvText(m.totals));
  let meta: any = {};
  try {
    meta = JSON.parse(fs.readFileSync(out + "_meta.json", "utf8"));
  } catch {
    /* a new scan */
  }
  if (opts.video) meta.video = path.resolve(opts.video);
  meta.map = m.map_name;
  meta.rounds = m.totals.length;
  meta.total = m.totals.filter((t: any) => t.total != null).reduce((a: number, t: any) => a + t.total, 0);
  if (replay) {
    meta.replay = replay.key ? replayRef(replay) : null;
    meta.replay_fixes = m.replay_fixes;
  } else {
    delete meta.replay;
    delete meta.replay_fixes;
  }
  meta.callouts_scored = false;
  meta.report_v = REPORT_V;
  // Python writes text files with the platform's line ends (CRLF on Windows)
  const LF = String.fromCharCode(10), CRLF = String.fromCharCode(13, 10);
  const native = (t: string) => (process.platform === "win32" ? t.split(LF).join(CRLF) : t);
  write(out + "_meta.json", native(JSON.stringify(meta, null, 1)));
  write(out + "_report.html", native(buildReport({
    fights: m.fights, items: m.items, totals: m.totals, rows: m.rows, events: m.events, map_name: m.map_name, video: meta.video ?? null, loadouts: m.loadouts,
    lineups: m.lineups, plays: m.plays, enemies: m.enemies, intel: replay?.intel ?? null, plans, match_type: matchType,
  })));
  return m;
}

/** Re-score one scan from its saved frames and store it in the history (service.reanalyse's step). */
export function rescore(prefix: string, db: string, opts: { map?: string | null; replay?: any; log?: (l: string) => void } = {}): any {
  const m = analyzeRows(loadFrames(prefix + "_frames.csv"), prefix, opts);
  history.ingest(db, prefix, readCsv);
  return m;
}
