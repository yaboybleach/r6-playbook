/**
 * GET /api/match/<id> and /api/match/rMatch-...: a match's page (a port of r6playbook/app/service.py:
 * match_detail, replay_detail and their helpers _intel, _playlist, _scan_rows, _with_breaks,
 * round_plays, _player_names, _impact_ctx). Read only: nothing here writes.
 */
import * as fs from "fs";
import * as path from "path";
import { readCsv } from "../../core/csv";
import * as dissect from "../../core/dissect";
import * as history from "../../core/history";
import * as stats from "../../core/matchStats";
import * as playbook from "../../core/playbook";
import { pyFloat, pyRound, pySlice, pyStr, squash } from "../../core/py";
import { QUEUE_NAMES, stored } from "../../core/replays";
import { breakAt, breaks } from "../../core/rounds";
import * as scrims from "../../core/scrims";
import { loadSettings } from "../settings";
import { ApiServer, HttpError } from "../server";
import { exists, json, links, MAP_NAMES, mapTitle, replayRow, result, say } from "./matches";

export interface DetailCtx { db: string; replayStore: string; scrimStore: string; settings: string; profile: string; playbookDir: string }

// ---- small helpers (service._num, _clock_txt, maplinks.stratbook) ------------------------------

/** A CSV number: an int when whole, else a float; null when it isn't one. */
export const num = (v: any): number | null => pyFloat(v);

export function clockTxt(c: any, prep: boolean | "ban" = false): string {
  if (prep === "ban") return "ban phase";
  if (prep) return "prep";
  const f = pyFloat(c);
  if (f === null || !Number.isFinite(f)) return "";
  const n = Math.trunc(f), m = Math.floor(n / 60), s = n - m * 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

const STRATBOOK = "https://stratbook.gg/maps/";
const SLUGS: Record<string, string> = {
  bank: "bank", border: "border", calypsocasino: "casino", chalet: "chalet", clubhouse: "clubhouse", coastline: "coastline", consulate: "consulate",
  fortress: "fortress", kafedostoyevsky: "kafe-dostoyevsky", kafe: "kafe-dostoyevsky", kanal: "kanal", lair: "lair", nighthavenlabs: "nighthaven-labs",
  oregon: "oregon", outback: "outback", skyscraper: "skyscraper", themepark: "theme-park", villa: "villa",
};
export function stratbook(map: any): string | null {
  const slug = SLUGS[String(map || "").toLowerCase().replace(/[^a-z0-9]/g, "")];
  return slug ? STRATBOOK + slug : null;
}

const phaseClock = (p: any) => clockTxt(p.clock_s, p.phase === "ban" ? "ban" : p.phase === "prep");
const push = (m: Map<string, any[]>, k: string, v: any) => {
  if (!m.has(k)) m.set(k, []);
  m.get(k)!.push(v);
};

// ---- the play list ---------------------------------------------------------------------------

export function planText(p: any, mode: string): string {
  const who = ({ self: "you", teammate: "to a teammate", team: "to the team" } as Record<string, string>)[p.who] || "";
  if (mode === "full") return `You called “${(p.text || "").trim()}” · plan: ${pyStr(p.kind)}`;
  if (mode === "minimal") return `Plan: ${pyStr(p.kind)} · “${p.match || ""}”` + (who ? ` (${who})` : "");
  return `Plan call: ${pyStr(p.kind)}`;
}

/** What the scan read, per round: fights, scored moments, kill pop-ups and deaths, callouts. */
export function scanRows(prefix: string, mode: string): Map<string, any[]> {
  const rounds = new Map<string, any[]>();
  for (const p of readCsv(prefix + "_plays.csv")) {
    const k = p.kills || "0";
    push(rounds, pyStr(p.round), {
      src: "scan", kind: "play", t: num(p.fight_start_s || p.start_s), clock: clockTxt(p.clock), pts: num(p.score),
      what: `Fight · ${p.outcome || "?"} · ${p.room || "room ?"}` + (k !== "" && k !== "0" ? ` · ${k} kill${k !== "1" ? "s" : ""}` : ""),
      detail: p.reasons || "",
    });
  }
  for (const it of readCsv(prefix + "_items.csv")) {
    const call = it.item === "callout";
    if (call && mode === "off") continue;
    push(rounds, pyStr(it.round), {
      src: "scan", kind: call ? "call" : "item", t: num(it.video_s), clock: clockTxt(it.clock, (it.reasons || "").includes("in prep")),
      pts: num(it.score), what: say(it.reasons || "", mode), detail: "",
    });
  }
  const scored = new Set<number>();
  for (const v of rounds.values()) for (const r of v) if (r.kind === "call") scored.add(pyRound(r.t || 0, 1));
  for (const e of readCsv(prefix + "_events.csv")) {
    const rnd = String(e.round || ""), t = num(e.video_s);
    let row: any = null;
    if (e.event === "popup" && (e.detail === "Kill" || e.detail === "Down")) {
      const kill = e.detail === "Kill";
      row = { kind: kill ? "kill" : "down", what: kill ? "Your kill" : "Your knock-down", detail: e.source === "replay" ? "corrected by the match report" : "" };
    } else if (e.event === "death") {
      row = { kind: "death", what: (e.detail || "You died").replaceAll("killed by", "Killed by"), detail: e.source === "replay" ? "added from the match report" : "" };
    } else if (e.event === "callout" && e.source === "mic" && (mode === "full" || mode === "minimal") && !scored.has(pyRound(t || 0, 1))) {
      const d = e.detail || "", i = d.indexOf(":"), said = (i < 0 ? d : d.slice(i + 1)).trim();
      const words = (e.value || "").replaceAll("|", " · ");
      if (mode === "minimal" && !words) continue;
      row = { kind: "said", detail: "", what: mode === "full" ? `You said “${said}”` : `You called: ${words}` };
    }
    if (row) push(rounds, rnd, { src: "scan", t, pts: null, fixed: e.source === "replay", clock: clockTxt(e.clock_s, e.phase === "prep"), ...row });
  }
  if (mode !== "off") {
    const planT = new Set<number>();
    for (const p of readCsv(prefix + "_plans.csv")) {
      const t = num(p.video_s);
      planT.add(pyRound(t || 0, 1));
      push(rounds, String(p.round || ""), { src: "scan", kind: "plan", t, pts: null, detail: "", clock: phaseClock(p), what: planText(p, mode) });
    }
    for (const [k, v] of rounds) rounds.set(k, v.filter((r) => !(r.kind === "said" && planT.has(pyRound(r.t || 0, 1)))));
  }
  return rounds;
}

/** Round -> its strategy calls, for the play list's "Round plan" line. */
export function roundPlans(prefix: string | null, mode: string): Map<string, any[]> {
  const out = new Map<string, any[]>();
  if (!prefix || mode === "off") return out;
  for (const p of readCsv(prefix + "_plans.csv")) push(out, String(p.round || ""), { kind: p.kind ?? null, who: p.who ?? null, clock: phaseClock(p) });
  return out;
}

/** The scan rows a report event of yours can be the same moment as. */
function sameMoment(e: any): Set<string> {
  if ((e.type === "kill" || e.type === "death") && e.on_me) return new Set(["death"]);
  if ((e.type === "kill" || e.type === "down") && e.by_me) return new Set(["kill", "down"]);
  return new Set();
}

/** The match's play list, round by round: what the scan read and what the report recorded. */
export function playlist(prefix: string | null, intelRounds: any[], checks: any[], mode: string, matchType: string | null = null): any[] {
  const rounds = prefix ? scanRows(prefix, mode) : new Map<string, any[]>();
  const plans = roundPlans(prefix, mode);
  const intel = new Map<string, any>(intelRounds.map((x) => [pyStr(x.round), x]));
  const check = new Map<string, any>(checks.map((c) => [pyStr(c.round), c]));
  const totals = new Map<string, any>((prefix ? readCsv(prefix + "_rounds.csv") : []).map((r) => [pyStr(r.round), r]));
  const keys = [...new Set([...rounds.keys(), ...intel.keys()])].filter((k) => k !== "");
  keys.sort((a, b) => (/^\d+$/.test(a) ? +a : 99) - (/^\d+$/.test(b) ? +b : 99));
  const out: any[] = [];
  for (const rnd of keys) {
    const rows = rounds.get(rnd) || [];
    const x = intel.get(rnd) || {};
    for (const e of x.events || []) {
      const t = e.video_s ?? null, kinds = sameMoment(e);
      const near = rows.filter((r) => r.src === "scan" && kinds.has(r.kind) && !r.confirmed && t !== null && r.t !== null && Math.abs(r.t - t) <= 4);
      if (near.length) near.reduce((a, b) => (Math.abs(b.t - t) < Math.abs(a.t - t) ? b : a)).confirmed = e;
      else rows.push({ src: "replay", t, clock: e.clock || "", kind: e.type, ev: e });
    }
    rows.sort((a, b) => Number(a.t === null) - Number(b.t === null) || (a.t || 0) - (b.t || 0));
    const tot = totals.get(rnd) || {};
    out.push({
      round: rnd, side: (x.role || tot.side) ?? null, total: num(tot.total), won: x.won ?? null, win_condition: x.win_condition ?? null,
      site: x.site ?? null, me: x.me ?? null, check: check.get(rnd) ?? null, recorded: rounds.has(rnd), rows, plans: plans.get(rnd) || [],
    });
  }
  return prefix ? withBreaks(out, prefix, matchType) : out;
}

/** The ban phase / operator select before a round as its own entry, with what happened in it. */
function withBreaks(out: any[], prefix: string, matchType: string | null): any[] {
  const brs = breaks(readCsv(prefix + "_frames.csv"), matchType);
  if (!brs.length) return out;
  const held = new Map<number, any[]>();
  for (const r of out) {
    const keep: any[] = [];
    for (const x of r.rows) {
      const b = breakAt(brs, x.t);
      if (b) {
        if (!held.has(b.before)) held.set(b.before, []);
        held.get(b.before)!.push(x);
      } else keep.push(x);
    }
    r.rows = keep;
  }
  const res: any[] = [];
  for (const r of out) {
    const b = brs.find((b) => String(b.before) === String(r.round));
    if (b) {
      const rows = [...(held.get(b.before) || [])].sort((p, q) => p.t - q.t);
      for (const x of rows) {
        const d = Math.max(0, Math.trunc(x.t - b.start));
        x.clock = `+${Math.floor(d / 60)}:${String(d % 60).padStart(2, "0")}`;
      }
      res.push({ break: true, round: String(b.before), kind: b.kind, name: b.name, start: b.start, secs: pyRound(b.end - b.start), rows });
    }
    res.push(r);
  }
  return res;
}

/** The report's round intel for a match page; with a scan, each event's time in the recording
 * and the scan's kills and deaths checked against the report. */
export function intelOf(r: any, prefix: string | null): { intel: any[]; team_stats: any[]; checks: any[] } {
  const intel = r?.intel;
  if (!intel) return { intel: [], team_stats: [], checks: [] };
  const rounds = (intel.rounds || []).map((x: any) => ({ ...x, events: (x.events || []).map((e: any) => ({ ...e })) }));
  let checks: any[] = [];
  if (prefix) {
    const byRound = new Map<string, any[]>();
    for (const row of readCsv(prefix + "_frames.csv")) push(byRound, String(row.round || ""), row);
    for (const x of rounds) {
      const times = dissect.place(x.events, byRound.get(pyStr(x.round)) || []);
      x.events.forEach((e: any, i: number) => i < times.length && (e.video_s = times[i]));
    }
    checks = dissect.check(intel.rounds || [], readCsv(prefix + "_fights.csv"), readCsv(prefix + "_rounds.csv").map((r) => r.round));
  }
  return { intel: rounds, team_stats: intel.team_stats || [], checks };
}

/** A new queue or map in a match's report that you can name. */
export function unknown(r: any): any {
  if (!r) return null;
  const out: any = {};
  if (!("queue_known" in r ? r.queue_known : true) && r.queue_key)
    out.queue = { key: r.queue_key, name: r.match_type ?? null, type: r.match_type_id ?? null, playlist: r.playlist ?? null, season: r.season ?? null, choices: [...QUEUE_NAMES] };
  if (!r.map && r.map_id) out.map = { id: r.map_id, choices: [...MAP_NAMES] };
  return Object.keys(out).length ? out : null;
}

const replayRounds = (r: any) =>
  !r ? [] : (r.rounds || []).map((x: any) => ({ round: x.round ?? null, won: x.won ?? null, side: x.side ?? null, my_operator: x.my_operator ?? null, score_after: x.score_after ?? null, team_operators: x.team_operators ?? null, enemy_operators: x.enemy_operators ?? null }));

// ---- the service's context: names, impact, plays ----------------------------------------------

function readJson(file: string): any {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return null;
  }
}

/** {profile_id: the name to show}: yours from the Profile, your squad's from the team roster. */
export function playerNames(c: DetailCtx, reps: any[]): Record<string, string> {
  const names: Record<string, string> = {};
  const folder = loadSettings(c.settings).snapshot_folder;
  const t = folder ? readJson(path.join(folder, "team.json")) : null;
  const seen = new Set<string>();
  for (const m of (t && typeof t === "object" && t.members) || []) {
    const pid = String(m.profile_id || "").trim();
    if (!pid || seen.has(pid)) continue;
    seen.add(pid);
    const name = pySlice(String(m.name || "?"), 40);
    if (name) names[pid] = name;
  }
  const prof = readJson(c.profile);
  const mine = prof && typeof prof === "object" ? pySlice(squash(String(prof.name || "")), 24) : "";
  const me = [...reps].sort((a, b) => ((b.started || "") < (a.started || "") ? -1 : (b.started || "") > (a.started || "") ? 1 : 0)).map((r) => (r.team || []).find((p: any) => p.me)).find((p) => p && p.profile_id);
  if (me && mine) names[me.profile_id] = mine;
  return names;
}

let impactCache: { stamp: string; ctx: any } | null = null;
/** Impact lines of every stored match and their baseline, worked out again only when a match
 * report was added or changed. */
export function impactCtx(store: string, reps: any[]): any {
  let files: string[] = [];
  try {
    files = fs.readdirSync(store).filter((f) => /^Match-.*\.json$/.test(f));
  } catch {
    /* no store */
  }
  const stamp = `${store}|${files.length}|${Math.max(0, ...files.map((f) => fs.statSync(path.join(store, f)).mtimeMs))}`;
  if (impactCache?.stamp === stamp) return impactCache.ctx;
  impactCache = { stamp, ctx: stats.impactContext(reps) };
  return impactCache.ctx;
}

/** {round: {play, source}}: the play called in each round of a match (a click, else the mic). */
export function roundPlays(c: DetailCtx, rep: any, m: history.HistoryMatch | null): Record<string, any> {
  if (!rep) return {};
  const store = playbook.storeIn(c.playbookDir);
  const plays = playbook.load(store.plays);
  const voice = new Map<string, any>();
  if (m) {
    const said = readCsv(m.prefix + "_said.csv");
    if (said.length) {
      const sides = new Map<any, any>((rep.rounds || []).map((r: any) => [r.round, r.side ?? null]));
      for (const [rnd, call] of playbook.voiceCalls(said, plays, rep.map ?? null, sides)) voice.set(playbook.useKey(rep.key, rnd), { ...call, match_id: m.id });
    }
  }
  const got = playbook.uses(plays, playbook.calls(store.calls), [rep], voice, playbook.removedNames(store.plays));
  return Object.fromEntries(got.map((u) => [pyStr(u.round), { play: u.play, source: u.source }]));
}

// ---- the pages ---------------------------------------------------------------------------------

export function matchDetail(c: DetailCtx, id: number, mode?: string | null): any {
  const m = history.matches(c.db).find((x) => x.id === id);
  if (!m) return null;
  const prefix = m.prefix, reps = stored(c.replayStore);
  const rep = links([m], reps)[0].get(m.id) || null;
  mode = mode || loadSettings(c.settings).callouts || "full";
  const intel = intelOf(rep, prefix);
  const called = roundPlays(c, rep, m);
  const meta = json(prefix + "_meta.json");
  const name = path.basename(prefix);
  return {
    id: m.id, name, map: mapTitle(m.map), played: m.played, map_link: stratbook(m.map), unknown: unknown(rep),
    scrim: scrims.tag(rep ? rep.key : "scan:" + name, rep?.match_type, scrims.load(c.scrimStore)),
    callouts: mode, playlist: playlist(prefix, intel.intel, intel.checks, mode!, rep?.match_type ?? null), score: meta.total ?? null,
    rounds: readCsv(prefix + "_rounds.csv").map((r) => ({
      round: r.round ?? null, side: r.side ?? null, total: num(r.total), fights: num(r.fights),
      plans: mode === "off" ? [] : (r.plans || "").split("|").filter(Boolean), called: called[pyStr(r.round)] ?? null,
      won: r.won == null || r.won === "" ? null : r.won === "1",
    })),
    plays: readCsv(prefix + "_plays.csv").map((p) => ({
      play: p.play ?? null, round: p.round ?? null, side: p.side ?? null, start_s: num(p.fight_start_s || p.start_s), clock: p.clock ?? null,
      room: p.room ?? null, outcome: p.outcome ?? null, score: num(p.score), reasons: p.reasons ?? null,
    })),
    items: readCsv(prefix + "_items.csv").map((r) => ({ round: r.round ?? null, video_s: num(r.video_s), score: num(r.score), reasons: r.reasons ?? null })),
    video: Boolean(m.video && exists(m.video)), report: exists(prefix + "_report.html"), limited: false, result: result(rep), replay: replayRounds(rep),
    fixes: meta.replay_fixes || [], stats: stats.detail(rep, playerNames(c, reps), impactCtx(c.replayStore, reps)), ...intel,
  };
}

/** A match known only from its report: no recording, so limited data. */
export function replayDetail(c: DetailCtx, key: string, mode?: string | null): any {
  if (!/^Match-[\p{L}\p{N}_-]+$/u.test(key || "") || !fs.existsSync(path.join(c.replayStore, key + ".json"))) return null;
  const reps = stored(c.replayStore);
  const r = reps.find((x) => x.key === key);
  if (!r) return null;
  const row = replayRow(r), intel = intelOf(r, null), called = roundPlays(c, r, null);
  return {
    ...row, unknown: unknown(r), map_link: stratbook(row.map), plays: [], items: [], replay: replayRounds(r), ...intel,
    scrim: scrims.tag(r.key, r.match_type, scrims.load(c.scrimStore)),
    playlist: playlist(null, intel.intel, [], mode || loadSettings(c.settings).callouts || "full"),
    team: (r.team || []).map((p: any) => ({ name: p.name, me: p.me, operators: p.operators })),
    stats: stats.detail(r, playerNames(c, reps), impactCtx(c.replayStore, reps)),
    rounds: (r.rounds || []).map((x: any) => ({ round: String(x.round), side: x.side ?? null, total: null, fights: null, called: called[String(x.round)] ?? null })),
  };
}

export function matchDetailRoutes(api: ApiServer, c: DetailCtx): void {
  api.on("GET", "/api/match/*", (req) => {
    const rest = req.path.slice("/api/match/".length);
    let d: any;
    if (rest.startsWith("rMatch-")) d = replayDetail(c, rest.slice(1));
    else if (/^\d+$/.test(rest)) d = matchDetail(c, Number(rest));
    else throw new HttpError(404, "not found");
    if (!d) throw new HttpError(404, "no such match");
    return d;
  });
}
