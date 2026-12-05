/**
 * Matches from Siege's game events (a port of r6playbook/gep_match.py: see it for the reasons behind
 * each rule). Each finished match in a log becomes a record in the shape r6playbook/replays.py keeps
 * for Siege's replay files, stored as <data>/replays/Match-<start>-gep.json.
 *
 * - your kills and deaths come from the `kill` / `death` events; the kill feed only names and adds
 *   headshots, and gives others' kills;
 * - a round's values are taken at roundEnd; rounds are numbered by Siege's match/number;
 * - only what comes between match_start and match_end counts (the lobby repeats the last match);
 * - your teammates by name, enemies only as their operator.
 */
import * as fs from "fs";
import * as path from "path";
import { mapIds, operators } from "./gameData";

export const SOURCE = "gep";
const QUEUES: Record<string, string> = {
  RANKED_SOLO_DUO: "Ranked Solo/Duo", RANKED_FLEX: "Ranked Flex", RANKED: "Ranked", UNRANKED: "Unranked",
  "QUICK MATCH": "Quick Match", QUICK_MATCH: "Quick Match", STANDARD: "Standard", ARCADE: "Arcade",
};
const MODES: Record<string, string> = { BOMB: "Bomb", HOSTAGE: "Hostage", SECURE_AREA: "Secure Area", "SECURE AREA": "Secure Area" };
const NEAR_S = 2.0;

const asciiUpper = (s: string) => (s || "").normalize("NFKD").replace(/[^\x00-\x7f]/g, "").toUpperCase();
const key = (s: string) => asciiUpper(s).replace(/[^A-Z0-9]/g, "");
/** Python's str.title(): a capital after anything that isn't a letter. */
export const pyTitle = (s: string) => s.toLowerCase().replace(/(^|[^a-z])([a-z])/g, (_m, a, b) => a + b.toUpperCase());
const round = (x: number, d: number) => Math.round(x * 10 ** d) / 10 ** d;

let OPS: Record<string, string> | null = null;
export function operatorName(raw: string | null | undefined): string | null {
  if (!raw || ["NONE", "UNKNOWN"].includes(raw.toUpperCase())) return null;
  if (!OPS) {
    const d = operators();
    OPS = {};
    for (const side of ["attackers", "defenders"])
      for (const [k, v] of Object.entries<any>(d[side] || {})) {
        OPS[key(k)] = v.name;
        OPS[key(v.name)] = v.name;
      }
  }
  return OPS[key(raw)] || pyTitle(raw.replace(/_/g, " "));
}

export function mapName(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const names = [...new Set(Object.values(mapIds()))].sort((a, b) => a.length - b.length || (a < b ? -1 : 1));
  const k = key(raw);
  for (const n of names) if (key(n) === k) return n;
  for (const n of names) if (key(n).startsWith(k) || k.startsWith(key(n))) return n; // KAFE -> Kafe Dostoyevsky
  return pyTitle(raw.replace(/_/g, " "));
}

const parse = (v: any) => {
  if (typeof v === "string" && (v.startsWith("{") || v.startsWith("["))) {
    try {
      return JSON.parse(v);
    } catch {
      return v;
    }
  }
  return v;
};
const epochOf = (t: string) => Date.parse(t) / 1000;
/** Local time as Python's datetime.fromtimestamp(...).isoformat(timespec="seconds"). */
export function localIso(epoch: number): string {
  const d = new Date(Math.floor(epoch) * 1000), p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

export function readLog(file: string): any[] {
  const out: any[] = [];
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    if (!line.trim()) continue;
    try {
      out.push(JSON.parse(line));
    } catch {
      /* a half-written line */
    }
  }
  return out;
}

/** (start epoch s, video) of the recordings started during this log (the recorder's notes, in
 * <data>/recordings, have the exact start). */
export function recordingsOf(recs: any[], dataRoot: string): [number, string][] {
  const out: [number, string][] = [];
  for (const r of recs) {
    if (r.type !== "note" || r.key !== "recording-start" || !r.value || typeof r.value !== "object") continue;
    const base: string = r.value.file;
    if (!base) continue;
    let start = (r.value.epoch || 0) / 1000;
    let side = path.join(dataRoot, "recordings", path.basename(base) + ".json");
    if (!fs.existsSync(side)) side = base + ".json";
    if (fs.existsSync(side)) {
      try {
        start = (JSON.parse(fs.readFileSync(side, "utf8")).start_epoch || start * 1000) / 1000;
      } catch {
        /* the note's time */
      }
    }
    out.push([start, base + ".mp4"]);
  }
  return out;
}

interface Round { n: number; start: number; end: number | null; outcome: any; score: any; snap: Record<string, any> }
export class GepMatch {
  end: number | null = null;
  mode: any = {};
  map: string | null = null;
  matchId: string | null = null;
  roster: Record<string, any> = {};
  rounds: Round[] = [];
  feed: { epoch: number; attacker: string; victim: string; headshot: boolean }[] = [];
  mine: { epoch: number; type: string }[] = [];
  objective: { epoch: number; type: string }[] = [];
  score: any = null;
  outcome: any = null;
  constructor(public start: number) {}
  local(): any {
    return Object.values(this.roster).find((p: any) => p.is_local) || null;
  }
}

function newRound(at: number, number: number | null, rounds: Round[]): Round {
  const last = rounds.length ? rounds[rounds.length - 1].n : 0;
  const n = number && number > last ? number : last + 1;
  return { n, start: at, end: null, outcome: null, score: null, snap: {} };
}

/** The finished matches in a log (match_start ... match_end); open: also the one still being played
 * (no match_end yet), last (the live scoreboard). */
export function matches(recs: any[], open = false): GepMatch[] {
  const out: GepMatch[] = [];
  let m: GepMatch | null = null;
  let number: number | null = null;
  let preRound: [number, number | null] | null = null;
  let pending: Record<string, any> = {};
  for (const r of recs) {
    const t = r.type, k = r.key, v = parse(r.value);
    const at = typeof r.t === "string" ? epochOf(r.t) : NaN;
    if (!Number.isFinite(at)) continue;
    if (t === "info" && k === "number" && /^\d+$/.test(String(v))) number = Number(v);
    if (t === "event" && k === "match_start") {
      m = new GepMatch(at);
      m.mode = pending.game_mode || {};
      m.map = pending.map_id || null;
      m.matchId = pending.match_id || null;
      pending = {};
      if (preRound && at - preRound[0] <= 5) m.rounds.push(newRound(preRound[0], preRound[1], m.rounds));
      preRound = null;
      continue;
    }
    if (!m && t === "event" && k === "roundStart") {
      preRound = [at, number];
      continue;
    }
    if (!m) {
      if (t === "info" && k === "phase") {
        if (v === "loading") pending = {};
        pending._loading = v === "loading" || Boolean(pending._loading);
      } else if (t === "info" && pending._loading && ["game_mode", "map_id", "match_id"].includes(k) && v) pending[k] = v;
      continue;
    }
    if (t === "event") {
      const last = m.rounds[m.rounds.length - 1];
      if (k === "match_end") {
        m.end = at;
        out.push(m);
        m = null;
      } else if (k === "roundStart") m.rounds.push(newRound(at, number, m.rounds));
      else if (k === "roundOutcome" && last) last.outcome = v;
      else if (k === "roundEnd" && last) {
        last.end = at;
        last.snap = Object.fromEntries(Object.entries(m.roster).map(([pk, p]) => [pk, { ...p }]));
      } else if (k === "matchOutcome") m.outcome = v;
      else if (k === "kill_feed" && v && typeof v === "object")
        m.feed.push({ epoch: at, attacker: v.attacker, victim: v.victim, headshot: Boolean(v.headshot) });
      else if (k === "kill" || k === "death") m.mine.push({ epoch: at, type: k });
      else if (r.feature === "defuser") {
        const kind = /plant/i.test(String(k)) ? "plant" : /disa|defus/i.test(String(k)) ? "defuse" : null;
        if (kind) m.objective.push({ epoch: at, type: kind });
      }
    } else if (t === "info") {
      if (k === "game_mode" && v && typeof v === "object" && v.mode_name) m.mode = v;
      else if (k === "map_id" && v) m.map = v;
      else if (k === "match_id" && v) m.matchId = v;
      else if (k === "score" && v && typeof v === "object") {
        m.score = v;
        const last = m.rounds[m.rounds.length - 1];
        if (last && (last.end === null || at - last.end <= 3)) last.score = v; // it comes with the round's end
      } else if (String(k).startsWith("roster_") && v && typeof v === "object" && v.player) m.roster[k] = v;
    }
  }
  if (open && m) out.push(m);
  return out;
}

const side = (role: any) => ({ attacker: "attack", defender: "defense" } as any)[String(role || "").toLowerCase()] ?? null;

export function toRecord(m: GepMatch, logPath: string | null = null, recordings: [number, string][] = [], season: string | null = null): any {
  const me = m.local() || {};
  const myName: string | undefined = me.player;
  const oursBlue = String(me.team || "Blue").toLowerCase() === "blue";
  let video: [number, string] | null = null;
  for (const rec of [...recordings].sort((a, b) => a[0] - b[0])) if (rec[0] <= m.start + 30) video = rec;
  const vs = (e: number) => (video === null ? null : round(e - video[0], 2));
  const scorePair = (s: any): [number, number] | null => {
    if (!s || typeof s !== "object") return null;
    const b = Number.parseInt(s.blue, 10), o = Number.parseInt(s.orange, 10);
    if (!Number.isFinite(b) || !Number.isFinite(o)) return null;
    return oursBlue ? [b, o] : [o, b];
  };
  const who = (snap: Record<string, any>) => {
    const ours = me.team;
    const out: Record<string, { team: string; op: string; me: boolean; label: string }> = {};
    for (const p of Object.values<any>(snap)) {
      if (!p.player) continue;
      const us = p.team === ours, mine = Boolean(p.is_local), op = operatorName(p.operator);
      out[p.player] = { team: us ? "us" : "them", op: op || "?", me: mine, label: mine ? "You" : us ? p.player : op ? `Enemy ${op}` : "Enemy" };
    }
    return out;
  };
  const person = (w: Record<string, any>, name: string | null | undefined): [string, string | null] => {
    const x = w[name || ""];
    return x ? [x.label, x.team] : ["Someone", null];
  };

  const rounds: any[] = [], intelRounds: any[] = [], team: Record<string, any> = {};
  let before = [0, 0];
  for (const r of m.rounds) {
    const n = r.n;
    const snap = Object.keys(r.snap).length ? r.snap : m.roster;
    const w = who(snap);
    const loc: any = Object.values<any>(snap).find((p) => p.is_local) || {};
    const after = scorePair(r.score);
    const won = ({ victory: true, defeat: false } as any)[String(r.outcome).toLowerCase()] ?? null;
    rounds.push({
      round: n, score_before: [...before], score_after: after, won, side: side(loc.role), my_operator: operatorName(loc.operator),
      team_operators: Object.values(w).filter((x) => x.team === "us" && x.op !== "?").map((x) => x.op),
      enemy_operators: Object.values(w).filter((x) => x.team === "them" && x.op !== "?").map((x) => x.op),
    });
    if (after) before = after;
    for (const p of Object.values<any>(snap)) {
      if (p.team !== me.team || !p.player) continue;
      const e = (team[p.player] ??= { name: p.player, profile_id: p.player_id ?? null, me: Boolean(p.is_local), operators: {} });
      const op = operatorName(p.operator);
      if (op) e.operators[String(n)] = op;
    }

    const end = r.end ?? m.end ?? r.start;
    const inRound = (x: { epoch: number }) => r.start <= x.epoch && x.epoch <= end + 1;
    const feed = m.feed.filter(inRound);
    const used = new Set<number>();
    const events: any[] = [];
    const near = (ok: (f: any) => boolean, epoch: number) => {
      let best: number | null = null;
      feed.forEach((f, i) => {
        if (used.has(i) || !ok(f) || Math.abs(f.epoch - epoch) > NEAR_S) return;
        if (best === null || Math.abs(f.epoch - epoch) < Math.abs(feed[best].epoch - epoch)) best = i;
      });
      return best as number | null;
    };
    for (const x of m.mine.filter(inRound)) {
      if (x.type === "kill") {
        const i = near((f) => f.victim !== myName, x.epoch);
        const f = i !== null ? feed[i] : null;
        if (i !== null) used.add(i);
        const [target, tteam] = f ? person(w, f.victim) : ["Someone", "them"];
        events.push({ _victim: f ? f.victim || null : null, epoch: x.epoch, type: "kill", by: "You", by_team: "us",
          target, target_team: tteam || "them", headshot: Boolean(f && f.headshot) });
      } else {
        const i = near((f) => f.victim === myName, x.epoch);
        const f = i !== null ? feed[i] : null;
        if (i !== null) used.add(i);
        const [by, bteam] = f ? person(w, f.attacker) : [null, null];
        events.push({ _victim: myName ?? null, epoch: x.epoch, type: f ? "kill" : "death", by, by_team: bteam,
          target: "You", target_team: "us", headshot: f ? Boolean(f.headshot) : null });
      }
    }
    feed.forEach((f, i) => {
      if (used.has(i) || f.attacker === myName || f.victim === myName) return;
      const [by, bteam] = person(w, f.attacker), [target, tteam] = person(w, f.victim);
      events.push({ _victim: f.victim || null, epoch: f.epoch, type: "kill", by, by_team: bteam, target, target_team: tteam, headshot: f.headshot });
    });
    for (const o of m.objective.filter(inRound))
      events.push({ _victim: null, epoch: o.epoch, type: o.type, by: null, by_team: null, target: null, target_team: null, headshot: null });
    events.sort((a, b) => a.epoch - b.epoch); // (stable, like Python's sort)
    const dead = new Set<string>(), kept: any[] = [];
    for (const e of events) {
      const v = e._victim;
      delete e._victim;
      if ((e.type === "kill" || e.type === "death") && v) {
        if (dead.has(v)) continue;
        dead.add(v);
      }
      Object.assign(e, { t: null, clock: null, video_s: vs(e.epoch), epoch: round(e.epoch, 3), by_me: e.by === "You", on_me: e.target === "You" });
      kept.push(e);
    }
    const kills = kept.filter((e) => e.type === "kill");
    const first = kills[0] ?? null;
    intelRounds.push({
      round: n, site: null, role: String(loc.role || "").toLowerCase() || null, won, win_condition: null,
      first_blood: first ? { by: first.by, by_team: first.by_team, target: first.target, t: null, video_s: first.video_s } : null,
      me: {
        kills: kills.filter((e) => e.by_me).length,
        died: kept.some((e) => e.on_me && (e.type === "kill" || e.type === "death")),
        headshots: kills.filter((e) => e.by_me && e.headshot).length,
        score: null, assists: null,
      },
      plant: kept.find((e) => e.type === "plant") ?? null,
      defuse: kept.find((e) => e.type === "defuse") ?? null,
      events: kept, start_epoch: round(r.start, 3), end_epoch: round(end, 3),
    });
  }

  const final = scorePair(m.score) || (rounds.length ? rounds[rounds.length - 1].score_after : null) || [0, 0];
  let won = ({ victory: true, defeat: false } as any)[String(m.outcome).toLowerCase()] ?? null;
  if (won === null && final[0] !== final[1]) won = final[0] > final[1];
  const teamStats = Object.values<any>(m.roster)
    .filter((p) => p.team === me.team && p.player)
    .map((p) => ({ name: p.is_local ? "You" : p.player, me: Boolean(p.is_local), kills: p.kills ?? null, deaths: p.deaths ?? null,
      assists: p.assists ?? null, headshots: null, headshotPercentage: null, dbnos: null }));
  const playlist = String(m.mode.playlist || "").trim();
  const queue = QUEUES[playlist.toUpperCase()];
  const started = localIso(m.start);
  const modeName = String(m.mode.mode_name || "");
  return {
    key: `Match-${started.replace("T", "_").replace(/:/g, "-")}-${SOURCE}`, id: m.matchId, source: SOURCE, started,
    ended: localIso(m.end ?? m.start), version: null, map_id: null, map: mapName(m.map),
    match_type: queue || (playlist ? pyTitle(playlist) : "New queue"), queue_known: queue !== undefined,
    match_type_id: null, playlist: playlist || null, queue_key: `${SOURCE}:${playlist}`, rounds_per_match: null, season,
    mode: MODES[modeName.toUpperCase()] ?? pyTitle(modeName || "?"),
    rounds, final, won,
    team: Object.values(team).sort((a: any, b: any) => (a.me === b.me ? (a.name.toLowerCase() < b.name.toLowerCase() ? -1 : 1) : a.me ? -1 : 1)),
    intel: { rounds: intelRounds, team_stats: teamStats, version: null },
    game_events: logPath, video: video ? video[1] : null,
  };
}

/** Every finished match in the logs -> the replay store (new or changed records only). */
export function importLogs(logDir: string, store: string, dataRoot: string, season: string | null, log: (l: string) => void = () => {}): any[] {
  if (!fs.existsSync(logDir)) return [];
  const out: any[] = [];
  for (const f of fs.readdirSync(logDir).filter((n) => n.endsWith(".jsonl")).sort()) {
    let recs: any[];
    const file = path.join(logDir, f);
    try {
      recs = readLog(file);
    } catch {
      continue;
    }
    const recordings = recordingsOf(recs, dataRoot);
    for (const m of matches(recs)) {
      if (!m.rounds.length) continue;
      const rec = toRecord(m, file, recordings, season);
      const p = path.join(store, `${rec.key}.json`);
      const text = JSON.stringify(rec, null, 1);
      try {
        if (fs.existsSync(p)) {
          // the same record as stored (by content: the Python app writes numbers a little differently)
          const old = JSON.parse(fs.readFileSync(p, "utf8"));
          if (JSON.stringify(old) === JSON.stringify(rec)) continue;
        }
        fs.mkdirSync(store, { recursive: true });
        fs.writeFileSync(p, text, "utf8");
      } catch (e) {
        log(`game events: couldn't save ${path.basename(p)}: ${(e as Error).message}`);
        continue;
      }
      out.push(rec);
    }
  }
  if (out.length) log(`game events: ${out.length} match${out.length !== 1 ? "es" : ""} from Siege's events`);
  return out;
}
