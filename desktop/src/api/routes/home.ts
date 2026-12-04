/**
 * The Home tab, History & trends, Scrims and naming a new queue or map (ports of
 * r6playbook/app/service.py: home, _moments, _calls, match_history, scrims_view, name_queue,
 * name_map, scrim_set).
 */
import { readCsv } from "../../core/csv";
import * as history from "../../core/history";
import * as impact from "../../core/impact";
import * as stats from "../../core/matchStats";
import { isoLocal, parseLocal, pyInt, pyStr } from "../../core/py";
import { learnMap, learnQueue, stored } from "../../core/replays";
import * as scrims from "../../core/scrims";
import { ApiServer, HttpError } from "../server";
import { DetailCtx, impactCtx, matchDetail, num, playerNames } from "./matchDetail";
import { exists, json, links, MAP_NAMES, mapTitle, playedAt, replayRow, result, sidesOf } from "./matches";

export const SESSION_GAP_S = 3 * 3600;
const MULTI: Record<number, string> = { 1: "Kill", 2: "Double kill", 3: "Triple kill", 4: "Four kills", 5: "Ace" };
const W = "[\\p{L}\\p{N}_ ]";

/** [(points, short text)] of a play's scored checks, biggest first ('shot first', ...). */
export function checks(reasons: string | null): [number, string][] {
  const out: [number, string][] = [];
  for (const part of (reasons || "").split("; ")) {
    const x = new RegExp(`^\\s*${W}+? ([+-]\\d+): (.*)`, "u").exec(part);
    if (!x || !parseInt(x[1], 10)) continue;
    let txt = x[2].replaceAll("kill(s)", "kills");
    const bits = txt.replace(/\s*\(.*?\)/g, "").split(": ").map((b) => b.trim());
    txt = bits.length > 1 && bits[0].split(/\s+/).filter(Boolean).length === 1 && bits[1] ? bits[1] : bits[0];
    txt = txt.replace(/\b1 (clean )?kills\b/g, (_m, c) => `1 ${c || ""}kill`);
    out.push([parseInt(x[1], 10), txt]);
  }
  return out.sort((a, b) => Math.abs(b[0]) - Math.abs(a[0]));
}

const clock = (c: any) => {
  const n = num(c);
  if (n === null || !Number.isFinite(n)) return "";
  const i = Math.trunc(n), m = Math.floor(i / 60);
  return `${m}:${String(i - m * 60).padStart(2, "0")}`;
};

/** The callout words of a scored call's reasons ('location Game Room, action rotate'). */
export function callWords(reasons: string): string {
  const rest = (reasons || "").replace(/^"[^"]*"/, "");
  const x = /(?:at \d+:\d\d|in prep):\s*(.*?)(?: \((?:missing|all four).*\))?$/.exec(rest);
  const words = (x ? x[1] : "").split(",").map((p) => p.trim().replace(/^(operator|location|action|health) /, ""));
  return words.filter((w) => w && !w.includes("ping only")).join(" · ");
}

const capitalize = (s: string) => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : s);

/** The match's best and worst moments: fights, and the player's own scored calls. */
export function moments(plays: any[], items: any[], mode = "full", best = 3, worst = 2): any[] {
  const out: any[] = [];
  for (const p of plays) {
    if (p.score === null) continue;
    const ch = checks(p.reasons);
    const kills = /(\d+) (?:clean )?kill/.exec(p.reasons || "");
    const k = kills ? parseInt(kills[1], 10) : 0;
    const room = p.room || "an unknown room";
    const title = p.outcome === "died" ? `Died in ${room}` : k ? `${MULTI[k] ?? `${k} kills`} in ${room}` : `${capitalize(p.outcome || "fight")} in ${room}`;
    const why = ch.filter(([pts]) => pts > 0 === p.score > 0).map(([, t]) => t).slice(0, 2).join(", ");
    out.push({ kind: "fight", score: p.score, t: p.start_s, round: p.round, title, sub: [`R${pyStr(p.round)}`, clock(p.clock), why].filter(Boolean).join(" · ") });
  }
  for (const it of items) {
    const x = /^"(.+?)" (?:at (\d+:\d\d)|in prep)/.exec(it.reasons || "");
    if (!x || !it.score || mode === "off") continue;
    const said = ({ full: `“${x[1]}”`, minimal: callWords(it.reasons) } as Record<string, string>)[mode] ?? "";
    out.push({ kind: "call", score: it.score, t: it.video_s, round: it.round, title: it.score > 0 ? "Your call" : "Unclear call", sub: [`R${pyStr(it.round)}`, x[2] || "prep", said].filter(Boolean).join(" · ") });
  }
  const good = out.filter((m) => m.score > 0).sort((a, b) => b.score - a.score).slice(0, best);
  const bad = out.filter((m) => m.score < 0).sort((a, b) => a.score - b.score).slice(0, worst);
  return [...good, ...bad];
}

const PARTS = ["operators", "locations", "actions", "health"];

/** Counts of the match's callouts and the player's most complete calls. */
export function calls(file: string, mode = "full", quotes = 2): any {
  if (mode === "off") return { heard: false, mine: 0, team: 0, complete: 0, quotes: [] };
  const rows = readCsv(file).filter((r) => r.kind === "call");
  const mine = rows.filter((r) => r.source === "mic");
  const has = (r: any) => PARTS.filter((k) => r[k]);
  const full = mine.filter((r) => ["operators", "locations", "actions"].every((k) => has(r).includes(k)));
  const ranked = mine.filter((r) => r.text && has(r).length >= 2).sort((a, b) => has(b).length - has(a).length);
  return {
    heard: exists(file), mine: mine.length, team: rows.filter((r) => r.source === "team").length, complete: full.length,
    quotes: mode === "hidden" ? [] : ranked.slice(0, quotes).map((r) => ({ text: mode === "full" ? r.text!.trim() : (r.value || "").replaceAll("|", " · "), t: num(r.video_s), parts: has(r) })),
  };
}

/** The last match played and the session around it, for the Home tab. */
export function home(c: DetailCtx, mode?: string | null): any {
  const rows = history.matches(c.db);
  const [linked, alone] = links(rows, stored(c.replayStore), c.replayStore);
  type Item = ["scan" | "replay", Date, any];
  const items: Item[] = [
    ...rows.map((m): Item => ["scan", linked.has(m.id) ? parseLocal(linked.get(m.id).started)! : playedAt(m), m]),
    ...alone.map((r): Item => ["replay", parseLocal(r.started)!, r]),
  ];
  if (!items.length) return { match: null };
  items.sort((a, b) => a[1].getTime() - b[1].getTime());
  const [kind, at, last] = items[items.length - 1];
  const session: Item[] = [items[items.length - 1]];
  for (const x of items.slice(0, -1).reverse()) {
    if ((session[0][1].getTime() - x[1].getTime()) / 1000 > SESSION_GAP_S) break;
    session.unshift(x);
  }
  const outSession = session.map(([k, t, m]) => {
    if (k === "scan") return { id: m.id, map: mapTitle(m.map), at: isoLocal(t, "minutes"), score: json(m.prefix + "_meta.json").total ?? null, result: result(linked.get(m.id)) };
    const row = replayRow(m);
    return { id: row.id, map: row.map, at: row.at, score: null, result: row.result };
  });
  if (kind === "replay") {
    const row = replayRow(last);
    return {
      match: { ...row, best: null, fights: null },
      rounds: (last.rounds || []).map((x: any) => ({ round: String(x.round), side: x.side ?? null, total: null, fights: null, won: x.won ?? null, operator: x.my_operator ?? null, best: false })),
      moments: [], calls: { heard: false, mine: 0, team: 0, complete: 0, quotes: [] }, session: outSession,
    };
  }
  const d = matchDetail(c, last.id, mode);
  const ms = moments(d.plays, d.items, d.callouts);
  const best = ms.find((x) => x.score > 0 && x.kind === "fight") ?? null;
  const rounds: any[] = d.rounds;
  const top = Math.max(0, ...rounds.map((r) => r.total || 0));
  const rep = new Map<string, any>((d.replay || []).length === rounds.length ? d.replay.map((x: any) => [pyStr(x.round), x]) : []);
  return {
    match: { id: d.id, map: d.map, at: isoLocal(at, "minutes"), score: d.score, rounds: rounds.length, fights: last.fights, sides: sidesOf(last.prefix), video: d.video, report: d.report, best, limited: false, result: d.result },
    rounds: rounds.map((r) => {
      const x = rep.get(pyStr(r.round));
      return { ...r, best: top > 0 && r.total === top, won: x ? x.won : r.won, operator: x ? x.my_operator ?? null : null };
    }),
    moments: ms, calls: calls(last.prefix + "_callouts.csv", d.callouts), session: outSession,
  };
}

/** The History view, from the match reports only. scope: "ranked" leaves scrims out, "scrims"
 * only them, "all" everything. */
export function matchHistory(c: DetailCtx, scope = "ranked", queue?: string | null, season?: string | null): any {
  const every = stored(c.replayStore);
  const ctx = impactCtx(c.replayStore, every);
  const keys = scrims.keysOn(every, scrims.load(c.scrimStore));
  if (!["ranked", "scrims", "all"].includes(scope)) scope = "ranked";
  let reps = every.filter((r) => scope === "all" || keys.has(r.key) === (scope === "scrims"));
  const queues = [...new Set(reps.map((r) => r.match_type).filter(Boolean))].sort();
  const seasons = [...new Set(every.map((r) => r.season).filter(Boolean))].sort().reverse();
  if (queue) reps = reps.filter((r) => r.match_type === queue);
  if (season) reps = reps.filter((r) => r.season === season);
  const names = playerNames(c, every);
  const me = [...reps].sort((a, b) => ((b.started || "") < (a.started || "") ? -1 : (b.started || "") > (a.started || "") ? 1 : 0)).map((r) => (r.team || []).find((p: any) => p.me)).find((p) => p && p.profile_id);
  const pid = me ? me.profile_id : null;
  const h = stats.history(reps, (pid && names[pid]) || null, pid, names, ctx);
  return { ...h, scope, scrims: keys.size, total: every.length, queue: queue ?? null, season: season ?? null, queues, seasons };
}

/** The Scrims view: per opponent, with your Impact in each match. */
export function scrimsView(c: DetailCtx): any {
  const reps = stored(c.replayStore);
  const ctx = impactCtx(c.replayStore, reps);
  const mine: Record<string, number> = {};
  for (const [k, ls] of Object.entries<any[]>(ctx.lines)) for (const l of ls) if (l.me) mine[k] = impact.rate(l, ctx.base).rating;
  return { opponents: scrims.opponents(reps, scrims.load(c.scrimStore), mine), ranked_default: "Matches that aren't Ranked start as scrims." };
}

const bad = (e: any) => new HttpError(400, e instanceof Error ? e.message : String(e));

export function homeRoutes(api: ApiServer, c: DetailCtx): void {
  api.on("GET", "/api/home", () => home(c));
  api.on("GET", "/api/history", (req) => matchHistory(c, req.query.get("scope") || "ranked", req.query.get("queue") || null, req.query.get("season") || null));
  api.on("GET", "/api/scrims", () => scrimsView(c));
  api.on("POST", "/api/scrim", (req) => {
    const b = req.body || {};
    const body: Record<string, any> = {};
    for (const k of ["scrim", "opponent", "note"]) if (k in b) body[k] = b[k];
    try {
      return scrims.setTag(b.key, body, c.scrimStore);
    } catch (e) {
      throw bad(e);
    }
  });
  api.on("POST", "/api/queue/name", (req) => {
    try {
      learnQueue(String(req.body?.key || ""), String(req.body?.name || ""), c.replayStore);
    } catch (e) {
      throw bad(e);
    }
    return { ok: true };
  });
  api.on("POST", "/api/map/name", (req) => {
    const name = String(req.body?.name || ""), id = req.body?.id;
    if (!MAP_NAMES.includes(name) || !/^\d+$/.test(String(id ?? ""))) throw new HttpError(400, "pick a map from the list");
    learnMap(pyInt(String(id))!, name, c.replayStore);
    return { ok: true };
  });
}

