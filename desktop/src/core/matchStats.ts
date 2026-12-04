/** Match stats from a match record (a port of r6playbook/match_stats.py; so far match_line). */
import { mostCommon, pyRound } from "./py";

export const YOU = "You";
const ratio = (a: number, b: number) => (b ? pyRound(a / b, 2) : a ? a : null);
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
