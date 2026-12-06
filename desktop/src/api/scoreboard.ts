/**
 * The in-game scoreboard's data (shown while the player holds its key: scoreboard.ts). From the
 * match being played, as Siege's game events tell it, plus the app's own records:
 *
 * - the score, round, map and mode, and every player in the lobby with the game's own K/D/A and score;
 * - your team's impact rating so far this match (the match page's rating, on the rounds played);
 * - season stats (matches, win %, K/D) for you and for teammates who share their stats in the team
 *   folder, from matches the app recorded this season.
 *
 * Overwolf's Siege rules: names exactly as the game shows them (custom names and their suffix too);
 * a player in private mode gets nothing beyond what the game itself shows, and nothing is looked up
 * by their account; other players' season data only as win %, K/D and matches. Enemies get no
 * season data and no operator: their K/D/A and score as the game shows them, and this match's
 * impact, opening kills / deaths, KPR, survival and clutches, worked out from the game's kill feed.
 */
import * as fs from "fs";
import { mapName, matches, readLog, toRecord } from "../core/gepMatch";
import { mapTitle } from "../core/maps";
import * as impact from "../core/impact";
import { matchLine } from "../core/matchStats";
import { latestSeason, seasonOf, stored } from "../core/replays";
import * as team from "../core/team";
import * as coach from "./coach";
import { impactCtx } from "./routes/matchDetail";

type Ctx = coach.Ctx;

/** Which of a player's records count as "this season": the season when it's known (from Siege's
 * replay files), else the last 90 days (game events don't say the season). */
export function seasonFilter(season: string | null, now = Date.now()): { label: string; keep: (r: any) => boolean } {
  if (season) return { label: season, keep: (r) => (r.season ?? seasonOf(r.version)) === season };
  const from = now - 90 * 86_400_000;
  return { label: "last 90 days", keep: (r) => Date.parse(String(r.started || "")) >= from };
}

/** Season numbers for one player from their own match records: matches, win %, K/D. */
export function seasonLine(reps: any[], keep: (r: any) => boolean): { matches: number; win_pct: number | null; kd: number | null } | null {
  const mine = reps.filter((r) => keep(r) && r.won !== null && r.won !== undefined);
  if (!mine.length) return null;
  let k = 0, d = 0, any = false;
  for (const r of mine) {
    const l = matchLine(r);
    if (l?.kills != null && l?.deaths != null) {
      k += l.kills;
      d += l.deaths;
      any = true;
    }
  }
  const won = mine.filter((r) => r.won).length;
  return { matches: mine.length, win_pct: Math.round((100 * won) / mine.length), kd: any ? Math.round((100 * k) / Math.max(1, d)) / 100 : null };
}

/** The latest value of every roster slot since the match began (null: the player left). */
function liveRoster(recs: any[], since: number): any[] {
  const slots = new Map<string, any>();
  for (const r of recs) {
    const at = typeof r.t === "string" ? Date.parse(r.t) / 1000 : NaN;
    if (!(at >= since - 1) || r.type !== "info" || !String(r.key).startsWith("roster_")) continue;
    let v = r.value;
    if (typeof v === "string") {
      try {
        v = JSON.parse(v);
      } catch {
        v = null;
      }
    }
    slots.set(r.key, v && typeof v === "object" && v.player ? v : null);
  }
  return [...slots.values()].filter(Boolean);
}

/** Body parts as the damage report groups them: head, body, limbs. */
export function partGroup(part: string): "head" | "body" | "limbs" {
  const p = part.toLowerCase();
  if (p.includes("head") || p.includes("neck")) return "head";
  if (/arm|hand|leg|foot|feet|thigh|calf|shin/.test(p)) return "limbs";
  return "body";
}

/** One side of an exchange (dealt or taken): total damage, and hits and damage by head / body / limbs. */
function exchange(x: any): any {
  const out: any = { total: int(x?.total_damage) ?? 0, head: { hits: 0, damage: 0 }, body: { hits: 0, damage: 0 }, limbs: { hits: 0, damage: 0 } };
  for (const [part, v] of Object.entries<any>(x?.hit_locations || {})) {
    const g = out[partGroup(part)];
    g.hits += int(v?.hits) ?? 0;
    g.damage += int(v?.damage) ?? 0;
  }
  return out;
}

/** Siege's damage report for each round played (the local player's exchanges with each opponent):
 * {round: [{name, operator, dealt, taken, killed, killed_me}]}. The last report for a round counts. */
export function damageReports(recs: any[], since: number, feed: { epoch: number; attacker: string; victim: string }[], rounds: { n: number; start: number; end: number | null }[], me: string | null): Record<number, any[]> {
  const out: Record<number, any[]> = {};
  for (const r of recs) {
    if (r.feature !== "damage" || r.key !== "round_damage_report") continue;
    const at = typeof r.t === "string" ? Date.parse(r.t) / 1000 : NaN;
    if (!(at >= since - 1)) continue;
    let v = r.value;
    if (typeof v === "string") {
      try {
        v = JSON.parse(v);
      } catch {
        v = null;
      }
    }
    const n = int(v?.round_number);
    if (!v || n === null || !Array.isArray(v.opponents)) continue;
    const rd = rounds.find((x) => x.n === n);
    const inRound = (e: number) => Boolean(rd) && e >= rd!.start - 1 && (rd!.end === null || e <= rd!.end + 1);
    out[n] = v.opponents.map((o: any) => ({
      name: String(o.player_name || "?"), operator: o.operator && o.operator !== "NONE" ? String(o.operator) : null,
      dealt: exchange(o.outgoing), taken: exchange(o.incoming),
      killed: Boolean(me) && feed.some((f) => inRound(f.epoch) && f.attacker === me && f.victim === o.player_name),
      killed_me: Boolean(me) && feed.some((f) => inRound(f.epoch) && f.victim === me && f.attacker === o.player_name),
    }));
  }
  return out;
}

const int = (v: any) => (Number.isFinite(Number.parseInt(v, 10)) ? Number.parseInt(v, 10) : null);

/** The other team's lines, from the game's kill feed (what every player sees in the match), counted
 * as impact.matchLines counts your team's: rounds, kills, deaths, survival, KOST, multikills, opening
 * kills and deaths, clutches. Trades and plants aren't known from the feed for anyone (as for your
 * team from game events), so they count the same on both sides. {player name: line}. */
export function sideLines(m: { rounds: any[]; roster: Record<string, any>; feed: { epoch: number; attacker: string; victim: string }[]; end: number | null },
  side: string, wonBy: (n: number) => boolean | null): Map<string, any> {
  const out = new Map<string, any>();
  for (const r of m.rounds) {
    const snap = Object.values<any>(Object.keys(r.snap || {}).length ? r.snap : m.roster).filter((p) => p && p.player);
    const teamOf = new Map<string, string>(snap.map((p) => [p.player, p.team]));
    const here = snap.filter((p) => p.team === side).map((p) => String(p.player));
    if (!here.length) continue;
    const end = r.end ?? m.end ?? r.start;
    const seen = new Set<string>();
    const feed = m.feed.filter((f) => r.start <= f.epoch && f.epoch <= end + 1).sort((a, b) => a.epoch - b.epoch)
      .filter((f) => f.victim && !seen.has(f.victim) && Boolean(seen.add(f.victim)));
    const alive = new Set(here), kills = new Map<string, number>(), died = new Set<string>();
    let aliveOther = snap.filter((p) => p.team !== side).length || 5, clutcher: string | null = null;
    for (const f of feed) {
      const vt = teamOf.get(f.victim);
      if (vt === side) {
        died.add(f.victim);
        alive.delete(f.victim);
      } else if (vt !== undefined) {
        aliveOther -= 1;
        if (teamOf.get(f.attacker) === side) kills.set(f.attacker, (kills.get(f.attacker) || 0) + 1);
      }
      if (alive.size === 1 && aliveOther > 0 && clutcher === null) clutcher = [...alive][0];
    }
    const first = feed.find((f) => teamOf.has(f.victim)) ?? null;
    const won = wonBy(r.n);
    for (const name of here) {
      const l = out.get(name) ?? { name, me: false, rounds: 0, kills: 0, deaths: 0, survived: 0, kost: 0, multi: 0, obj: 0, trade_kills: 0, untraded_deaths: 0, opening_kills: 0, opening_deaths: 0, clutches: 0 };
      const n = kills.get(name) || 0, dead = died.has(name);
      l.rounds += 1;
      l.kills += n;
      l.deaths += Number(dead);
      l.survived += Number(!dead);
      l.kost += Number(Boolean(n) || !dead);
      l.multi += n * n - n;
      l.untraded_deaths += Number(dead);
      l.opening_kills += Number(Boolean(first) && first!.attacker === name && teamOf.get(first!.victim) !== side);
      l.opening_deaths += Number(Boolean(first) && first!.victim === name);
      l.clutches += Number(clutcher === name && won === true && !dead);
      out.set(name, l);
    }
  }
  return out;
}

/** Each team's per-match columns from an impact line (the rounds played so far). */
function lineStats(l: any): any {
  if (!l || !l.rounds) return { ok: null, od: null, kpr: null, srv_pct: null, clutches: null };
  return {
    ok: l.opening_kills ?? 0, od: l.opening_deaths ?? 0, kpr: Math.round((100 * (l.kills ?? 0)) / l.rounds) / 100,
    srv_pct: Math.round((100 * (l.survived ?? 0)) / l.rounds), clutches: l.clutches ?? 0,
  };
}

export function scoreboardView(c: Ctx, logFile: string | null): any {
  if (!logFile || !fs.existsSync(logFile)) return { active: false };
  const recs = readLog(logFile);
  const all = matches(recs, true);
  const m = all[all.length - 1];
  if (!m || (m.end !== null && Date.now() / 1000 - m.end > 120)) return { active: false }; // no match now (2 min after one ends)
  const store = c.replayStore, reps = stored(store), season = latestSeason(store);
  const rep = toRecord(m, null, [], season);
  const me = m.local() || {};
  const ours = me.team;
  const lobby = liveRoster(recs, m.start);
  const players = lobby.length ? lobby : Object.values<any>(m.roster);

  // impact so far, for your team: the match page's rating, on the rounds played, against your lobbies
  const impactByName = new Map<string, number | null>(), lineByName = new Map<string, any>();
  try {
    const base = impactCtx(store, reps).base;
    for (const l of impact.matchLines(rep)) {
      impactByName.set(l.me ? "@me" : l.name, impact.rate(l, base).rating);
      lineByName.set(l.me ? "@me" : l.name, l);
    }
  } catch {
    /* no rating this early */
  }
  // the other team: the same numbers, from the kill feed (a round they won is one you lost)
  const ourWin = new Map<number, boolean | null>((rep.rounds || []).map((r: any) => [r.round, r.won ?? null]));
  const theirLines = ours ? sideLines(m, String(lobby.find((p) => p.team !== ours)?.team ?? (String(ours).toLowerCase() === "blue" ? "Orange" : "Blue")), (n) => {
    const w = ourWin.get(n);
    return w == null ? null : !w;
  }) : new Map<string, any>();
  let base: any = null;
  try {
    base = impactCtx(store, reps).base;
  } catch {
    /* no baseline */
  }

  // season stats: yours, and teammates who share theirs in the team folder (by account, never for
  // a player in private mode)
  const seasonByPid = new Map<string, any>();
  const meRep = team.meOf(reps);
  const sf = seasonFilter(season);
  if (meRep) seasonByPid.set(meRep.profile_id, seasonLine(reps, sf.keep));
  const folder = coach.teamFolder(c);
  if (folder) {
    for (const s of team.loadSnapshots(folder)) {
      const owner = team.meOf(s.replays || []);
      if (owner && !seasonByPid.has(owner.profile_id)) seasonByPid.set(owner.profile_id, seasonLine(s.replays || [], sf.keep));
    }
  }

  const theirImpact = (name: string) => {
    const l = theirLines.get(name);
    if (!l || !base) return null;
    try {
      return impact.rate(l, base).rating;
    } catch {
      return null;
    }
  };
  const row = (p: any) => {
    const mine = Boolean(p.is_local), us = p.team === ours, anon = Boolean(p.is_anonymous);
    return {
      name: `${p.player}${p.suffix || ""}`, // exactly as the game shows it
      me: mine, team: us ? "us" : "them",
      operator: us && p.operator && p.operator !== "NONE" ? p.operator : null,
      kills: int(p.kills), deaths: int(p.deaths), assists: int(p.assists), score: int(p.score),
      impact: us ? impactByName.get(mine ? "@me" : p.player) ?? null : theirImpact(p.player),
      // what the rounds played say (opening kills / deaths, per round, survival, clutches)
      ...lineStats(us ? lineByName.get(mine ? "@me" : p.player) : theirLines.get(p.player)),
      season: us && !anon && p.player_id ? seasonByPid.get(mine && meRep ? meRep.profile_id : p.player_id) ?? null : null,
    };
  };
  const rows = players.map(row).sort((a, b) => Number(b.me) - Number(a.me) || (b.score ?? 0) - (a.score ?? 0));
  const score = m.score && typeof m.score === "object" ? m.score : null;
  const blue = String(ours || "Blue").toLowerCase() === "blue";
  const pair = score ? (blue ? [int(score.blue), int(score.orange)] : [int(score.orange), int(score.blue)]) : [null, null];
  const us = rows.filter((r) => r.team === "us");
  // kills per round over every round played (the score), with the game's own kill count
  const played = (int(score?.blue) ?? 0) + (int(score?.orange) ?? 0);
  if (played) for (const r of rows) if (r.kills != null) r.kpr = Math.round((100 * r.kills) / played) / 100;
  const withSeason = us.filter((r) => r.season);
  const teamSeason = withSeason.length
    ? {
        players: withSeason.length,
        win_pct: Math.round(withSeason.reduce((a, r) => a + (r.season.win_pct ?? 0), 0) / withSeason.length),
        kd: withSeason.some((r) => r.season.kd != null) ? Math.round((100 * withSeason.filter((r) => r.season.kd != null).reduce((a, r) => a + r.season.kd, 0)) / withSeason.filter((r) => r.season.kd != null).length) / 100 : null,
      }
    : null;

  // the timeline: each round, your operator, kills (headshots), death; and the match's HS %, damage
  // balance per round and KOST
  const damage = damageReports(recs, m.start, m.feed, m.rounds, me.player ?? null);
  const intel = new Map<number, any>((rep.intel?.rounds || []).map((x: any) => [x.round, x]));
  const timeline = (rep.rounds || []).map((r: any) => {
    const ev = intel.get(r.round)?.events || [];
    const dmg = damage[r.round] || [];
    return {
      round: r.round, side: r.side, won: r.won, operator: r.my_operator ?? null,
      kills: ev.filter((e: any) => e.type === "kill" && e.by_me).map((e: any) => ({ headshot: Boolean(e.headshot) })),
      died: ev.some((e: any) => e.on_me), dealt: dmg.reduce((a: number, o: any) => a + o.dealt.total, 0), taken: dmg.reduce((a: number, o: any) => a + o.taken.total, 0),
      damage_known: r.round in damage,
    };
  });
  const myLine = lineByName.get("@me");
  const kills = timeline.reduce((a: number, r: any) => a + r.kills.length, 0), heads = timeline.reduce((a: number, r: any) => a + r.kills.filter((k: any) => k.headshot).length, 0);
  const dmgRounds = timeline.filter((r: any) => r.damage_known);
  const summary = {
    hs_pct: kills ? Math.round((100 * heads) / kills) : null,
    damage_delta: dmgRounds.length ? Math.round(dmgRounds.reduce((a: number, r: any) => a + r.dealt - r.taken, 0) / dmgRounds.length) : null,
    kost_pct: myLine?.rounds ? Math.round((100 * myLine.kost) / myLine.rounds) : null,
  };

  return {
    active: true, live: m.end === null, team_season: teamSeason, timeline, summary,
    damage: Object.entries(damage).map(([n, opponents]) => ({ round: Number(n), opponents })).sort((a, b) => a.round - b.round), map: mapTitle(mapName(m.map) || m.map), mode: m.mode?.mode_name ?? null, queue: m.mode?.playlist ?? null,
    round: m.rounds.length ? m.rounds[m.rounds.length - 1].n : null, score: { us: pair[0], them: pair[1] },
    side: ({ attacker: "attack", defender: "defense" } as any)[String(me.role || "").toLowerCase()] ?? null,
    rounds: (rep.rounds || []).map((r: any) => ({ round: r.round, side: r.side, won: r.won })),
    us, them: rows.filter((r) => r.team === "them"), season: sf.label,
  };
}

