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

// ---- History & trends (match_stats.impact_trends, trends, history) ----------------------------

export const WINDOWS: [string, number | null][] = [["last 10", 10], ["last 20", 20], ["all", null]];
export const MIN_MATCHES = 2;
const tail = <T>(xs: T[], n: number | null) => (n ? xs.slice(-n) : xs);
const byStr = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

export function impactTrends(reps: any[], ctx: any, meId: string | null, names: Record<string, string> = {}, minMatches = 3): any {
  const known = new Set(Object.keys(names));
  const base = ctx.base, mine: [any, any][] = [], byMap = new Map<string, any[]>(), mates = new Map<string, [any, any][]>();
  for (const r of reps)
    for (const l of ctx.lines[r.key] || []) {
      if (l.me || l.profile_id === meId) {
        mine.push([r, l]);
        const m = r.map || "Unknown map";
        if (!byMap.has(m)) byMap.set(m, []);
        byMap.get(m)!.push(l);
      } else if (known.has(l.profile_id)) {
        if (!mates.has(l.profile_id)) mates.set(l.profile_id, []);
        mates.get(l.profile_id)!.push([r, l]);
      }
    }
  const series = mine.map(([r, l]) => ({ key: r.key, started: r.started ?? null, map: r.map ?? null, won: r.won ?? null, mode: r.match_type ?? null, impact: impact.rate(l, base).rating }));
  const period = (ls: any[]) => (ls.length ? impact.rate(impact.combine(ls), base).rating : null);
  const ls = mine.map(([, l]) => l);
  const windows = WINDOWS.filter(([, n]) => !(n && ls.length <= n)).map(([label, n]) => ({ label, matches: tail(ls, n).length, impact: period(tail(ls, n)) }));
  const ranked = mine.filter(([r]) => String(r.match_type || "").trim().toLowerCase().startsWith("ranked")).map(([, l]) => l);
  const squad: any[] = [];
  for (const [pid, xs] of mates) {
    if (xs.length < minMatches) continue;
    const lx = xs.map(([, l]) => l);
    squad.push({ profile_id: pid, name: names[pid] || xs[xs.length - 1][1].name, matches: xs.length, impact: period(lx), last10: period(lx.slice(-10)), series: lx.slice(-20).map((l) => impact.rate(l, base).rating) });
  }
  squad.sort((a, b) => b.matches - a.matches);
  return {
    series, windows, ranked_last10: period(ranked.slice(-10)), ranked_matches: ranked.length,
    by_map: [...byMap].filter(([, v]) => v.length >= MIN_MATCHES).map(([m, v]) => ({ name: m, matches: v.length, impact: period(v) })).sort((a, b) => b.matches - a.matches),
    squad, base: Object.fromEntries(Object.entries<number>(base).map(([k, v]) => [k, pyRound(v, 3)])), weights: { ...impact.WEIGHTS }, labels: { ...impact.LABELS },
  };
}

function agg(lines: any[]): any {
  const st = lines.filter((x) => x.intel);
  const s = (f: (x: any) => number, xs = st) => xs.reduce((a, x) => a + f(x), 0);
  const k = s((x) => x.kills || 0), d = s((x) => x.deaths || 0), h = s((x) => x.headshots || 0), a = s((x) => x.assists || 0);
  const ow = s((x) => x.opening.won), ol = s((x) => x.opening.lost);
  const decided = lines.filter((x) => x.won != null), wins = decided.filter((x) => x.won).length;
  const rw = s((x) => Object.values<any>(x.sides).reduce((t, v) => t + v[0], 0), lines), rn = s((x) => Object.values<any>(x.sides).reduce((t, v) => t + v[1], 0), lines);
  return {
    matches: lines.length, with_stats: st.length, wins, losses: decided.length - wins, win_rate: pct(wins, decided.length), kills: k, deaths: d, assists: a, headshots: h,
    kd: ratio(k, d), hs_pct: pct(h, k), opening_won: ow, opening_lost: ol, opening_rate: pct(ow, ow + ol), rounds_won: rw, rounds: rn, round_rate: pct(rw, rn), plants: s((x) => x.plants || 0),
  };
}

function group(lines: any[], key: (x: any) => any[]): any[] {
  const groups = new Map<any, any[]>();
  for (const x of lines)
    for (const g of key(x))
      if (g) {
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g)!.push(x);
      }
  return [...groups].filter(([, xs]) => xs.length >= MIN_MATCHES).map(([g, xs]) => ({ name: g, ...agg(xs) })).sort((a, b) => b.matches - a.matches || byStr(a.name, b.name));
}

function byOperator(reps: any[]): any[] {
  const aggs = new Map<string, any>();
  for (const rep of reps) {
    const ir = new Map<any, any>();
    for (const r of intelRounds(rep)) ir.set(r.round ?? null, r);
    for (const r of rep.rounds || []) {
      const op = r.my_operator;
      if (!op) continue;
      if (!aggs.has(op)) aggs.set(op, { name: op, side: r.side ?? null, rounds: 0, won: 0, stat_rounds: 0, kills: 0, deaths: 0, headshots: 0, opening_won: 0, opening_lost: 0 });
      const a = aggs.get(op);
      a.rounds += 1;
      a.won += r.won ? 1 : 0;
      const x = ir.get(r.round ?? null);
      if (x) {
        const me = x.me || {}, fb = x.first_blood || {};
        a.stat_rounds += 1;
        a.kills += me.kills || 0;
        a.deaths += me.died ? 1 : 0;
        a.headshots += me.headshots || 0;
        a.opening_won += fb.by === YOU ? 1 : 0;
        a.opening_lost += fb.target === YOU ? 1 : 0;
      }
    }
  }
  return [...aggs.values()]
    .filter((a) => a.rounds >= MIN_MATCHES)
    .map((a) => ({ ...a, round_rate: pct(a.won, a.rounds), kd: ratio(a.kills, a.deaths), hs_pct: pct(a.headshots, a.kills), kpr: a.stat_rounds ? pyRound(a.kills / a.stat_rounds, 2) : null, opening_rate: pct(a.opening_won, a.opening_won + a.opening_lost) }))
    .sort((a, b) => b.rounds - a.rounds || byStr(a.name, b.name));
}

export function trends(reps: any[]): any {
  const lines = reps.map(matchLine);
  const windows = WINDOWS.filter(([, n]) => !(n && lines.length <= n)).map(([label, n]) => ({ label, ...agg(tail(lines, n)) }));
  const series = lines.map((x) => ({ key: x.key, started: x.started, map: x.map, won: x.won, kd: x.kd, hs_pct: x.hs_pct, kills: x.kills, deaths: x.deaths, headshots: x.headshots, opening: x.opening }));
  return { windows, series, by_map: group(lines, (x) => [x.map || "Unknown map"]), by_mode: group(lines, (x) => [x.match_type]), by_operator: byOperator(reps) };
}

/** The History view: every match (newest first), the trends and your impact rating. */
export function history(reps: any[], myName: string | null, meId: string | null, names: Record<string, string>, ctx: any): any {
  const lines = reps.map(matchLine);
  const imp = impactTrends(reps, ctx, meId, names);
  const byKey = new Map<any, any>(imp.series.map((x: any) => [x.key, x.impact]));
  for (const x of lines) x.impact = byKey.get(x.key) ?? null;
  return { me: myName || YOU, matches: [...lines].reverse(), trends: trends(reps), impact: imp, missing_intel: lines.filter((x) => !x.intel).length };
}
