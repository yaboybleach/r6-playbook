/**
 * GET /api/matches: the match list (a port of r6playbook/app/service.py: Service.matches, _links,
 * played_at, map_title and the row helpers). Scanned matches from the history, each joined to its
 * match record (replay file or game events), then the matches known only from a record.
 */
import * as fs from "fs";
import * as path from "path";
import * as history from "../../core/history";
import { matchLine } from "../../core/matchStats";
import { mp4Duration } from "../../core/mp4";
import { isoLocal, mostCommon, parseLocal, pyTitle } from "../../core/py";
import { readCsv } from "../../core/csv";
import { stored } from "../../core/replays";
import * as scrims from "../../core/scrims";
import { ApiServer } from "../server";

export const MAP_NAMES = ["Bank", "Border", "Calypso Casino", "Chalet", "Close Quarter", "Clubhouse", "Coastline", "Consulate", "Emerald Plains",
  "Favela", "Fortress", "Hereford Base", "House", "Kafe Dostoyevsky", "Kanal", "Lair", "Nighthaven Labs", "Oregon", "Outback",
  "Presidential Plane", "Skyscraper", "Stadium Alpha", "Stadium Bravo", "Theme Park", "Tower", "Villa", "Yacht"];
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

export function mapTitle(s: any): string {
  if (!s) return "Unknown map";
  return MAP_NAMES.find((n) => slug(n) === slug(String(s))) || pyTitle(String(s));
}

const stem = (p: string) => path.basename(p).replace(/\.[^.]*$/, "");
const exists = (p: string | null | undefined) => Boolean(p) && fs.existsSync(p as string);
const json = (p: string) => {
  try {
    return JSON.parse(fs.readFileSync(p, "utf8"));
  } catch {
    return {};
  }
};

export function endsNamed(m: history.HistoryMatch): boolean {
  const v = String(m.video || "");
  return v.toLowerCase().includes("outplayed") || stem(v || m.prefix).startsWith("Rainbow 6 Siege_");
}

/** When a match was played: the recording's name, else the video's time, else the history's day. */
export function playedAt(m: history.HistoryMatch): Date {
  const name = stem(m.video || m.prefix);
  const valid = (d: Date, y: number, mo: number, da: number) => d.getFullYear() === y && d.getMonth() === mo - 1 && d.getDate() === da;
  const y = /(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})/.exec(name);
  if (y) {
    const [Y, Mo, D, H, Mi] = y.slice(1).map(Number);
    const d = new Date(Y, Mo - 1, D, H, Mi);
    if (valid(d, Y, Mo, D) && H < 24 && Mi < 60) return d;
  }
  const x = /(\d{1,2})-(\d{1,2})-(\d{4})_(\d{1,2})-(\d{1,2})-(\d{1,2})/.exec(name);
  if (x) {
    const [Mo, D, Y, H, Mi, S] = x.slice(1).map(Number);
    const d = new Date(Y, Mo - 1, D, H, Mi, S);
    if (valid(d, Y, Mo, D) && H < 24 && Mi < 60 && S < 60) return d;
  }
  if (m.video && fs.existsSync(m.video)) return fs.statSync(m.video).mtime;
  return parseLocal(String(m.played)) || new Date(1970, 0, 1);
}

const durations = new Map<string, number>();
function duration(video: string | null): number {
  if (!video) return 0;
  if (!durations.has(video)) durations.set(video, mp4Duration(video));
  return durations.get(video)!;
}

/** [{scanned match id: its record}, records with no recording] (Service._links, without its writes). */
export function links(rows: history.HistoryMatch[], reps: any[]): [Map<number, any>, any[]] {
  const taken = new Set<string>(), linked = new Map<number, any>();
  if (!reps.length) return [linked, []];
  for (const m of [...rows].sort((a, b) => playedAt(a).getTime() - playedAt(b).getTime())) {
    const dur = duration(m.video) || 3600;
    let start = playedAt(m).getTime() / 1000;
    if (endsNamed(m)) start -= dur;
    let best: [boolean, number, any] | null = null;
    for (const r of reps) {
      if (taken.has(r.key)) continue;
      const dt = parseLocal(r.started)!.getTime() / 1000 - start;
      const same = Boolean(r.map) && mapTitle(r.map) === mapTitle(m.map);
      if ((same ? -600 : -120) <= dt && dt <= dur) {
        const c: [boolean, number, any] = [!same, Math.abs(dt), r];
        if (!best || (c[0] === best[0] ? c[1] < best[1] : !c[0])) best = c;
      }
    }
    if (best) {
      taken.add(best[2].key);
      linked.set(m.id, best[2]);
      if (!best[2].map && m.map && best[2].map_id) best[2].map = mapTitle(m.map);
    }
  }
  return [linked, reps.filter((r) => !taken.has(r.key))];
}

export const result = (r: any) => (r ? { won: r.won ?? null, final: r.final ?? null, match_type: r.match_type ?? null, season: r.season ?? null, queue_known: r.queue_known ?? true } : null);

function statsLine(r: any) {
  if (!r) return null;
  const x = matchLine(r);
  const out: any = {};
  for (const k of ["kills", "deaths", "assists", "kd", "hs_pct", "opening", "plants", "sides", "intel"]) out[k] = x[k];
  out.operators = x.operators.slice(0, 3).map((o: any) => o.name);
  return out;
}

function sidesOf(prefix: string): string {
  return mostCommon(readCsv(prefix + "_rounds.csv").map((r) => r.side || "?")).map(([k, n]) => `${n} ${k}`).join(", ");
}

function replayRow(r: any) {
  return {
    id: "r" + r.key, name: r.key, map: r.map || "Unknown map", played: r.started.slice(0, 10), at: r.started.slice(0, 16),
    rounds: (r.rounds || []).length, score: null, fights: null,
    sides: mostCommon((r.rounds || []).map((x: any) => x.side || "?")).map(([k, n]) => `${n} ${k}`).join(", "),
    video: false, report: false, limited: true, result: result(r),
  };
}

export interface MatchesCtx { db: string; replayStore: string; scrimStore: string }

export function matchList(c: MatchesCtx): any[] {
  const rows = history.matches(c.db);
  const [linked, alone] = links(rows, stored(c.replayStore));
  const store = scrims.load(c.scrimStore);
  const out: any[] = [];
  for (const m of rows) {
    const meta = json(m.prefix + "_meta.json");
    const rep = linked.get(m.id);
    const sc = scrims.tag(rep ? rep.key : "scan:" + path.basename(m.prefix), rep?.match_type, store);
    out.push({
      id: m.id, name: path.basename(m.prefix), map: mapTitle(m.map), played: m.played,
      at: rep ? String(rep.started).slice(0, 16) : isoLocal(playedAt(m), "minutes"),
      rounds: meta.rounds ?? null, score: meta.total ?? null, fights: m.fights, sides: sidesOf(m.prefix),
      video: Boolean(m.video && exists(m.video)), report: exists(m.prefix + "_report.html"),
      result: result(rep), limited: false, stats: statsLine(rep), scrim: sc.on, opponent: sc.opponent, scrim_key: sc.key,
    });
  }
  for (const r of alone) {
    const sc = scrims.tag(r.key, r.match_type, store);
    out.push({ ...replayRow(r), stats: statsLine(r), scrim: sc.on, opponent: sc.opponent, scrim_key: r.key });
  }
  return out.sort((a, b) => ((b.at || "") < (a.at || "") ? -1 : (b.at || "") > (a.at || "") ? 1 : 0));
}

export function matchRoutes(api: ApiServer, c: MatchesCtx): void {
  api.on("GET", "/api/matches", () => matchList(c));
}
