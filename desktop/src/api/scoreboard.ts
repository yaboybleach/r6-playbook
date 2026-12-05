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
 * by their account; other players' season data only as win %, K/D and matches. Enemies show only
 * the game's own K/D/A and score.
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

const int = (v: any) => (Number.isFinite(Number.parseInt(v, 10)) ? Number.parseInt(v, 10) : null);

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
  const impactByName = new Map<string, number | null>();
  try {
    const base = impactCtx(store, reps).base;
    for (const l of impact.matchLines(rep)) impactByName.set(l.me ? "@me" : l.name, impact.rate(l, base).rating);
  } catch {
    /* no rating this early */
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

  const row = (p: any) => {
    const mine = Boolean(p.is_local), us = p.team === ours, anon = Boolean(p.is_anonymous);
    return {
      name: `${p.player}${p.suffix || ""}`, // exactly as the game shows it
      me: mine, team: us ? "us" : "them",
      operator: us && p.operator && p.operator !== "NONE" ? p.operator : null,
      kills: int(p.kills), deaths: int(p.deaths), assists: int(p.assists), score: int(p.score),
      impact: us ? impactByName.get(mine ? "@me" : p.player) ?? null : null,
      season: us && !anon && p.player_id ? seasonByPid.get(mine && meRep ? meRep.profile_id : p.player_id) ?? null : null,
    };
  };
  const rows = players.map(row).sort((a, b) => Number(b.me) - Number(a.me) || (b.score ?? 0) - (a.score ?? 0));
  const score = m.score && typeof m.score === "object" ? m.score : null;
  const blue = String(ours || "Blue").toLowerCase() === "blue";
  const pair = score ? (blue ? [int(score.blue), int(score.orange)] : [int(score.orange), int(score.blue)]) : [null, null];
  return {
    active: true, live: m.end === null, map: mapTitle(mapName(m.map) || m.map), mode: m.mode?.mode_name ?? null, queue: m.mode?.playlist ?? null,
    round: m.rounds.length ? m.rounds[m.rounds.length - 1].n : null, score: { us: pair[0], them: pair[1] },
    side: ({ attacker: "attack", defender: "defense" } as any)[String(me.role || "").toLowerCase()] ?? null,
    rounds: (rep.rounds || []).map((r: any) => ({ round: r.round, side: r.side, won: r.won })),
    us: rows.filter((r) => r.team === "us"), them: rows.filter((r) => r.team === "them"), season: sf.label,
  };
}

