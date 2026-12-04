/** Match stats from a match record (a port of r6playbook/match_stats.py; so far match_line). */
import * as impact from "./impact";
import { mostCommon, pyRound } from "./py";

export const YOU = "You";
const ratio = (a: number, b: number) => (b ? pyRound(a / b, 2) : a ? a : null); // _ratio
const pct = (a: number, n: number) => (n ? pyRound(a / n, 3) : null);
const intelRounds = (rep: any): any[] => [...(rep?.intel?.rounds || [])];
export const meOf = (rep: any) => (rep.team || []).find((p: any) => p.me) || null;

function feedCounts(rounds: any[]) {
  const k = new Map<string, number>(), d = new Map<string, number>(), hs = new Map<string, number>();
  const inc = (m: Map<string, number>, key: string, n = 1) => m.set(key, (m.get(key) || 0) + n);
  for (const r of rounds)
    for (const e of r.events || []) {
      if (e.type === "kill" && e.by) {
        inc(k, e.by);
        inc(hs, e.by, e.headshot ? 1 : 0);
      }
      if ((e.type === "kill" || e.type === "death") && e.target) inc(d, e.target);
    }
  const get = (m: Map<string, number>, key: string) => m.get(key) || 0;
  return { k: (n: string) => get(k, n), d: (n: string) => get(d, n), hs: (n: string) => get(hs, n) };
}

/** One match of the history: result, your K/D/A, HS %, openings, plants, rounds won by side, operators. */
export function matchLine(rep: any): any {
  const rounds: any[] = rep.rounds || [];
  const sides: Record<string, [number, number]> = { attack: [0, 0], defense: [0, 0] };
  for (const r of rounds) {
    const s = r.side;
    if (s in sides && r.won !== null && r.won !== undefined) {
      sides[s][1] += 1;
      sides[s][0] += r.won ? 1 : 0;
    }
  }
  const me = meOf(rep) || {};
  let ops = mostCommon(Object.values<any>(me.operators || {}).filter(Boolean));
  if (!ops.length) ops = mostCommon(rounds.map((r) => r.my_operator).filter(Boolean));
  const line: any = {
    key: rep.key ?? null, id: rep.id ?? null, started: rep.started ?? null, map: rep.map ?? null, match_type: rep.match_type ?? null,
    season: rep.season ?? null, final: rep.final ?? null, won: rep.won ?? null, rounds: rounds.length, sides,
    operators: ops.map(([o, n]) => ({ name: o, rounds: n })), profile_id: me.profile_id ?? null, intel: false,
    kills: null, deaths: null, assists: null, headshots: null, kd: null, hs_pct: null, opening: null, plants: null, defuses: null, source: null,
  };
  const ir = intelRounds(rep);
  if (!ir.length) return line;
  const fc = feedCounts(ir);
  const ts = (rep.intel.team_stats || []).find((s: any) => s.me);
  let kills: number, deaths: number, heads: any, src: string, assists: any;
  if (ts && ts.kills != null && ts.deaths != null) {
    [kills, deaths, heads, src, assists] = [ts.kills, ts.deaths, ts.headshots ?? null, "scoreboard", ts.assists ?? null];
  } else {
    [kills, deaths, heads, src] = [fc.k(YOU), fc.d(YOU), fc.hs(YOU), "feed"];
    assists = ir.reduce((a, r) => a + ((r.me || {}).assists || 0), 0);
  }
  if (heads === null || heads === undefined) heads = fc.hs(YOU);
  Object.assign(line, {
    intel: true, kills, deaths, assists, headshots: heads, kd: ratio(kills, deaths), hs_pct: pct(heads, kills), source: src,
    opening: { won: ir.filter((r) => (r.first_blood || {}).by === YOU).length, lost: ir.filter((r) => (r.first_blood || {}).target === YOU).length },
    plants: ir.filter((r) => (r.plant || {}).by === YOU).length,
    defuses: ir.filter((r) => (r.defuse || {}).by === YOU).length,
    team_plants: ir.filter((r) => Boolean(r.plant) && r.plant.by_team === "us").length,
  });
  return line;
}

const sideOf = (rep: any, rnd: any, intel: any) => (intel && intel.role ? intel.role : ((rep.rounds || []).find((r: any) => r.round === rnd) || {}).side ?? null);

/** Each round of a match: side, site, result, your kills / deaths / headshots, the first blood,
 * plant / defuse, your operator, and the round's kill feed (match_stats.round_rows). */
export function roundRows(rep: any): any[] {
  const intel = new Map<any, any>();
  for (const r of intelRounds(rep)) intel.set(r.round ?? null, r);
  return (rep.rounds || []).map((r: any) => {
    const n = r.round ?? null, x = intel.get(n), xx = x || {}, me = xx.me || {}, fb = xx.first_blood;
    return {
      round: n, side: sideOf(rep, n, x), site: xx.site ?? null, won: r.won != null ? r.won : xx.won ?? null,
      score_after: r.score_after ?? null, operator: r.my_operator ?? null, win_condition: xx.win_condition ?? null,
      kills: x ? me.kills ?? null : null, died: x ? me.died ?? null : null, headshots: x ? me.headshots ?? null : null,
      first_blood: fb ? { by: fb.by ?? null, by_team: fb.by_team ?? null, target: fb.target ?? null, mine: fb.by === YOU, on_me: fb.target === YOU } : fb ?? null,
      plant: xx.plant ?? null, defuse: xx.defuse ?? null,
      events: (xx.events || []).filter((e: any) => ["kill", "down", "death", "plant", "defuse"].includes(e.type)),
    };
  });
}

/** Your team in a match, by profile_id: name, K / D / A, headshots, operators by round. */
export function teammates(rep: any, names: Record<string, string> = {}): any[] {
  const ir = intelRounds(rep), fc = feedCounts(ir);
  const board = new Map<any, any>();
  for (const s of rep?.intel?.team_stats || []) board.set(s.name ?? null, s);
  const out = (rep.team || []).map((p: any) => {
    const feedName = p.me ? YOU : p.name ?? null;
    const s = board.get(feedName);
    let kills: any, deaths: any, assists: any, heads: any, src: any;
    if (s && s.kills != null) [kills, deaths, assists, heads, src] = [s.kills, s.deaths ?? null, s.assists ?? null, s.headshots ?? null, "scoreboard"];
    else if (ir.length) [kills, deaths, assists, heads, src] = [fc.k(feedName), fc.d(feedName), null, fc.hs(feedName), "feed"];
    else kills = deaths = assists = heads = src = null;
    const ops = p.operators || {};
    const order = Object.keys(ops).sort((a, b) => (/^\d+$/.test(a) ? +a : 0) - (/^\d+$/.test(b) ? +b : 0));
    return {
      profile_id: p.profile_id ?? null, me: Boolean(p.me), name: names[p.profile_id] || p.name || "?", match_name: p.name ?? null,
      kills, deaths, assists, headshots: heads,
      kd: kills != null && deaths != null ? ratio(kills, deaths) : null, hs_pct: kills ? pct(heads || 0, kills) : null, source: src,
      operators: order.map((r) => ops[r]), top_operators: mostCommon(Object.values<any>(ops).filter(Boolean)).slice(0, 3).map(([o]) => o),
    };
  });
  return out.sort((a: any, b: any) => Number(!a.me) - Number(!b.me) || -(a.kills || 0) + (b.kills || 0));
}

/** Every match's impact lines and the baseline they're rated against. */
export function impactContext(reps: any[]): { lines: Record<string, any[]>; base: Record<string, number> } {
  const lines: Record<string, any[]> = {};
  for (const r of reps) {
    if (!intelRounds(r).length) continue;
    const ls = impact.matchLines(r);
    if (ls.length) lines[r.key] = ls;
  }
  return { lines, base: impact.baseline(Object.values(lines).flat()) };
}

function impactRow(line: any, base: Record<string, number>) {
  const x = impact.rate(line, base), r = Math.max(1, line.rounds);
  return {
    impact: x.rating, impact_parts: x.parts, impact_stats: x.stats, opening_kills: line.opening_kills, opening_deaths: line.opening_deaths,
    clutches: line.clutches, objectives: line.obj, kost: pyRound(line.kost / r, 2), srv: pyRound(line.survived / r, 2), kpr: pyRound(line.kills / r, 2), rounds: line.rounds,
  };
}

export function addImpact(team: any[], rep: any, ctx: { lines: Record<string, any[]>; base: Record<string, number> }): void {
  const byId = new Map<any, any>();
  for (const l of ctx.lines[rep.key] || []) byId.set(l.profile_id, l);
  for (const p of team) {
    const l = byId.get(p.profile_id);
    if (l) Object.assign(p, impactRow(l, ctx.base));
  }
}

/** What a match page shows from the match report: the line, the rounds and the team. */
export function detail(rep: any, names: Record<string, string> = {}, ctx?: { lines: Record<string, any[]>; base: Record<string, number> }): any {
  if (!rep) return null;
  const team = teammates(rep, names);
  if (ctx) addImpact(team, rep, ctx);
  return { line: matchLine(rep), rounds: roundRows(rep), team };
}
