/** Scrim tags (a port of r6playbook/scrims.py, reading): <data>/scrims.json, {match key: {scrim, opponent, note}}. */
import * as fs from "fs";
import { writeJson } from "./files";
import { isoLocal, pyRound, pySlice, pySum, squash } from "./py";
import { isRanked, NEW_QUEUE } from "./replays";

export function load(file: string): Record<string, any> {
  try {
    const d = JSON.parse(fs.readFileSync(file, "utf8"));
    return d && typeof d === "object" && !Array.isArray(d) ? d : {};
  } catch {
    return {};
  }
}

/** A scrim unless the report says a Ranked queue (or doesn't say). */
export function isDefaultScrim(matchType: string | null | undefined): boolean {
  if (String(matchType || "").startsWith(NEW_QUEUE)) return false;
  return Boolean(matchType) && !isRanked(matchType);
}

export function tag(key: string | null, matchType: string | null | undefined, store: Record<string, any>) {
  const o = store[key || ""] || {};
  return { key, on: "scrim" in o ? o.scrim : isDefaultScrim(matchType), auto: !("scrim" in o), opponent: o.opponent || "", note: o.note || "" };
}

export const MAX_NAME = 60, MAX_NOTE = 500, NO_OPPONENT = "No opponent set";

/** The replay keys of every match that counts as a scrim. */
export const keysOn = (reps: any[], store: Record<string, any>) => new Set(reps.filter((r) => tag(r.key ?? null, r.match_type, store).on).map((r) => r.key));

/** Scrims per opponent (reps oldest first), with your Impact (myImpact: {replay key: rating}). */
export function opponents(reps: any[], store: Record<string, any>, myImpact: Record<string, number> = {}): any[] {
  const groups = new Map<string, any>();
  for (const r of reps) {
    const t = tag(r.key ?? null, r.match_type, store);
    if (!t.on) continue;
    const name = t.opponent || NO_OPPONENT;
    if (!groups.has(name)) groups.set(name, { opponent: name, named: Boolean(t.opponent), matches: [] });
    const rounds = r.rounds || [];
    groups.get(name).matches.push({
      key: r.key, started: r.started ?? null, map: r.map ?? null, mode: r.match_type ?? null, won: r.won ?? null, final: r.final ?? null,
      rounds_won: rounds.filter((x: any) => x.won).length, rounds: rounds.length, impact: myImpact[r.key] ?? null, note: t.note,
    });
  }
  const out = [...groups.values()].map((g) => {
    const ms = g.matches, decided = ms.filter((m: any) => m.won != null);
    const rw = ms.reduce((a: number, m: any) => a + m.rounds_won, 0), rn = ms.reduce((a: number, m: any) => a + m.rounds, 0);
    const imp = ms.map((m: any) => m.impact).filter((x: any) => x != null);
    const maps = new Map<string, [number, number]>();
    for (const m of ms) {
      const k = m.map || "Unknown map";
      if (!maps.has(k)) maps.set(k, [0, 0]);
      maps.get(k)![0] += m.won ? 1 : 0;
      maps.get(k)![1] += 1;
    }
    return {
      ...g, matches: [...ms].reverse(), played: ms.length, won: decided.filter((m: any) => m.won).length, lost: decided.filter((m: any) => !m.won).length,
      rounds_won: rw, rounds: rn, round_rate: rn ? pyRound((100 * rw) / rn) : null, impact: imp.length ? pyRound(pySum(imp) / imp.length, 2) : null,
      maps: [...maps].sort((a, b) => b[1][1] - a[1][1]).map(([k, v]) => ({ map: k, won: v[0], played: v[1] })), last: ms[ms.length - 1].started,
    };
  });
  out.sort((a, b) => ((b.last || "") < (a.last || "") ? -1 : (b.last || "") > (a.last || "") ? 1 : 0));
  out.sort((a, b) => Number(!a.named) - Number(!b.named));
  return out;
}

/** Change one match: scrim true/false (null: back to the default), opponent, note. */
export function setTag(key: any, body: Record<string, any>, file: string): any {
  key = String(key || "").trim();
  if (!key || key.length > 200) throw new Error("no match");
  const d = load(file);
  const o: Record<string, any> = { ...(d[key] || {}) };
  if ("scrim" in body) {
    if (body.scrim === null) delete o.scrim;
    else o.scrim = Boolean(body.scrim);
  }
  if ("opponent" in body) o.opponent = pySlice(squash(String(body.opponent || "")), MAX_NAME);
  if ("note" in body) o.note = pySlice(String(body.note || "").trim(), MAX_NOTE);
  const kept: Record<string, any> = {};
  for (const [k, v] of Object.entries(o)) if (v !== "" && v != null && k !== "updated") kept[k] = v;
  if (Object.keys(kept).length) {
    kept.updated = isoLocal(new Date());
    d[key] = kept;
  } else delete d[key];
  writeJson(file, d);
  return kept;
}
