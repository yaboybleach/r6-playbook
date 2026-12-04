/**
 * Impact rating (a port of r6playbook/impact.py; see there for where the weights come from):
 * 1.00 = an average player of your own lobbies, short matches pulled toward 1.00.
 */
import { pyRound, pySum } from "./py";

export const TRADE_S = 10.0;
export const SHRINK_ROUNDS = 6;
export const WEIGHTS: Record<string, number> = { kpr: 0.46, kost: 0.49, srv: 0.61, opening: 0.13, multi: 0.16, obj: 0.48, trade: 0.1, clutch: 0.1 };
export const STATS = Object.keys(WEIGHTS);

type Who = [string, string, boolean]; // profile id (or name), shown name, is me

function names(rep: any): Map<string, Who> {
  const out = new Map<string, Who>();
  for (const p of rep.team || []) {
    const key: Who = [p.profile_id || p.name, p.name, Boolean(p.me)];
    out.set(p.name, key);
    if (p.me) out.set("You", key);
  }
  return out;
}

/** Seconds between two kill-feed times (the clock counts down); unknown = never a trade. */
function elapsed(from: any, to: any): number {
  if (from == null || to == null) return Infinity;
  return to <= from ? from - to : from + (45 - to);
}

const ORDER = ["rounds", "name", "me", "kills", "deaths", "survived", "kost", "multi", "obj", "trade_kills", "untraded_deaths", "opening_kills", "opening_deaths", "clutches", "headshots"];

/** Each player on your team in one match: rounds, kills, deaths and the counts behind each stat. */
export function matchLines(rep: any): any[] {
  const nm = names(rep);
  const get = (n: any) => nm.get(n || "");
  const ops = new Map<string, any>();
  for (const p of rep.team || []) ops.set(p.name, p.operators || {});
  const rows = new Map<string, Record<string, any>>();
  const row = (pid: string) => {
    if (!rows.has(pid)) rows.set(pid, {});
    return rows.get(pid)!;
  };
  for (const x of rep?.intel?.rounds || []) {
    const rnd = String(x.round);
    let here = [...ops.keys()].filter((n) => rnd in ops.get(n));
    if (!here.length) here = [...ops.keys()];
    const players = new Map<string, Who>();
    for (const n of here) if (nm.has(n)) players.set(nm.get(n)![0], nm.get(n)!);
    const ev = (x.events || []).filter((e: any) => e.type === "kill" || e.type === "death");
    const kills = new Map<string, number>(), died = new Set<string>(), traded = new Set<string>(), tradeKills = new Map<string, number>();
    const inc = (m: Map<string, number>, k: string) => m.set(k, (m.get(k) || 0) + 1);
    const aliveUs = new Set(players.keys());
    let aliveThem = 5, clutcher: string | null = null;
    ev.forEach((e: any, i: number) => {
      const by = get(e.by), tgt = get(e.target);
      if (e.target_team === "us" && tgt) {
        died.add(tgt[0]);
        aliveUs.delete(tgt[0]);
        for (const f of ev.slice(i + 1)) {
          if (elapsed(e.t, f.t) > TRADE_S) break;
          if (f.type === "kill" && f.target === e.by && f.by_team === "us") {
            traded.add(tgt[0]);
            const k = get(f.by);
            if (k) inc(tradeKills, k[0]);
            break;
          }
        }
      } else if (e.target_team === "them") {
        aliveThem -= 1;
        if (e.type === "kill" && e.by_team === "us" && by) inc(kills, by[0]);
      }
      if (aliveUs.size === 1 && aliveThem > 0 && clutcher === null) clutcher = [...aliveUs][0];
    });
    const fb = x.first_blood || {};
    const obj = new Map<string, number>();
    for (const k of ["plant", "defuse"]) {
      const e = x[k] || {};
      const p = get(e.by);
      if (p && e.by_team === "us") inc(obj, p[0]);
    }
    for (const [pid, [, name, me]] of players) {
      const r = row(pid);
      const add = (k: string, v: number | boolean) => (r[k] = (r[k] || 0) + Number(v));
      add("rounds", 1);
      r.name = name;
      r.me = me;
      const n = kills.get(pid) || 0;
      add("kills", n);
      add("deaths", died.has(pid));
      add("survived", !died.has(pid));
      add("kost", Boolean(n || obj.get(pid) || !died.has(pid) || traded.has(pid)));
      add("multi", n * n - n);
      add("obj", obj.get(pid) || 0);
      add("trade_kills", tradeKills.get(pid) || 0);
      add("untraded_deaths", died.has(pid) && !traded.has(pid));
      const fbBy = get(fb.by), fbTgt = get(fb.target);
      add("opening_kills", Boolean(fbBy && fbBy[0] === pid && fb.by_team === "us"));
      add("opening_deaths", Boolean(fbTgt && fbTgt[0] === pid));
      add("clutches", clutcher === pid && Boolean(x.won) && !died.has(pid));
      add("headshots", ev.filter((e: any) => e.type === "kill" && e.headshot && (get(e.by) || [null])[0] === pid).length);
    }
  }
  return [...rows.entries()].map(([pid, r]) => {
    const out: any = { profile_id: pid };
    for (const k of ORDER) if (k in r) out[k] = typeof r[k] === "number" ? Math.trunc(r[k]) : r[k];
    return out;
  });
}

/** The rating's stats for one line (per round, or a share of rounds). */
export function stats(l: any): Record<string, number> {
  const r = Math.max(1, l.rounds);
  return {
    kpr: l.kills / r, kost: l.kost / r, srv: l.survived / r, opening: (l.opening_kills - l.opening_deaths) / r, multi: l.multi / r,
    obj: l.obj / r, trade: (l.trade_kills - l.untraded_deaths) / r, clutch: l.clutches / r,
  };
}

/** The average of every stat over these lines, weighted by rounds played. */
export function baseline(lines: any[]): Record<string, number> {
  const total = lines.reduce((a, l) => a + l.rounds, 0) || 1;
  const out: Record<string, number> = {};
  for (const k of STATS) out[k] = pySum(lines.map((l) => stats(l)[k] * l.rounds)) / total;
  return out;
}

/** The impact rating of one line against a baseline, and what each stat added. */
export function rate(line: any, base: Record<string, number>) {
  const s = stats(line), f = line.rounds / (line.rounds + SHRINK_ROUNDS);
  const parts: Record<string, number> = {};
  for (const k of STATS) parts[k] = WEIGHTS[k] * (s[k] - base[k]) * f;
  const r3 = (o: Record<string, number>) => Object.fromEntries(Object.entries(o).map(([k, v]) => [k, pyRound(v, 3)]));
  return { rating: pyRound(1.0 + pySum(Object.values(parts)), 2), parts: r3(parts), stats: r3(s) };
}

export const LABELS: Record<string, string> = {
  kpr: "Kills per round", kost: "KOST", srv: "Survival", opening: "Opening duels", multi: "Multikills", obj: "Plants and defuses", trade: "Trades", clutch: "Clutches",
};

/** Several matches of one player as one line (counts added up): a rating over a period. */
export function combine(lines: any[]): any {
  const out: any = { rounds: 0 };
  for (const l of lines) for (const [k, v] of Object.entries<any>(l)) if (typeof v === "number") out[k] = (out[k] || 0) + v;
  if (lines.length) {
    const last = lines[lines.length - 1];
    Object.assign(out, { profile_id: last.profile_id, name: last.name, me: last.me });
  }
  return out;
}
