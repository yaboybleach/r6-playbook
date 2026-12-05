/**
 * A recorded match against its match report (a port of r6playbook/dissect.py: place and check):
 * each report event's moment in the recording, and the scan's kills and deaths checked per round.
 */
import { pyFloat, pyRound, pyStr } from "./py";

export const PLANT_S = 45;

/** Each event's time in the recording (s), from the scan's rows of the same round. */
export function place(events: any[], rows: any[]): (number | null)[] {
  const clocks = rows
    .filter((r) => r.phase === "action" && r.clock_s != null && r.clock_s !== "")
    .map((r) => [pyFloat(r.video_s)!, Math.trunc(Number(r.clock_s))] as [number, number])
    .sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const planted0 = rows.filter((r) => ["1", "True", "true"].includes(pyStr(r.planted))).map((r) => pyFloat(r.video_s)!);
  const plant = planted0.length ? Math.min(...planted0) : null;
  if (events.length && events.every((e) => e.video_s != null)) return events.map((e) => Number(e.video_s));
  const out: (number | null)[] = [];
  let i = 0, prevT: number | null = null, planted = false, last: number | null = null;
  for (const e of events) {
    const t = e.t ?? null;
    if (t !== null && prevT !== null && t > prevT + 1) {
      planted = true;
      if (plant !== null) {
        let k = i;
        while (k < clocks.length && clocks[k][0] < plant) k++;
        i = k;
      }
    }
    if (t !== null) prevT = t;
    if (t === null || (planted && plant === null)) {
      out.push(null);
      continue;
    }
    let j: number | null = null;
    for (let k = i; k < clocks.length; k++)
      if (clocks[k][1] <= t) {
        j = k;
        break;
      }
    let got: number;
    if (j !== null) {
      const [v, c] = clocks[j];
      got = v - (t - c);
      if (j > 0) got = Math.max(got, clocks[j - 1][0]);
      i = j;
    } else if (planted && plant !== null) {
      got = plant + Math.max(0, PLANT_S - t);
    } else {
      out.push(null);
      continue;
    }
    if (last !== null) got = Math.max(got, last);
    out.push(pyRound(got, 2));
    last = got;
  }
  return out;
}

/** The scan's kills and deaths per round against the report's. scanned: the rounds the scan has. */
export function check(intelRounds: any[], fights: any[], scanned?: any[]): any[] {
  const sk = new Map<string, number>(), sd = new Map<string, boolean>();
  for (const f of fights) {
    const r = String(f.round || "");
    const k = pyFloat(f.kills || 0);
    if (k !== null) sk.set(r, (sk.get(r) || 0) + Math.trunc(k));
    sd.set(r, (sd.get(r) || false) || ["died", "traded"].includes(f.outcome));
  }
  const have = scanned ? new Set(scanned.map(pyStr)) : null;
  const out: any[] = [];
  for (const x of intelRounds) {
    const r = pyStr(x.round);
    if (have && !have.has(r)) continue;
    const rk = x.me.kills, rd = x.me.died, s = sk.get(r) || 0, d = sd.get(r) || false;
    const downs = (x.events || []).filter((e: any) => e.type === "down" && e.by_me).length;
    let note: string | null = null;
    if (s !== rk)
      note = `your recording shows ${s} kill${s !== 1 ? "s" : ""}, the report ${pyStr(rk)}` + (s > rk && downs ? ` (you knocked down ${downs}: a teammate may have finished them)` : "");
    if (d !== rd) note = (note ? note + "; " : "") + (rd ? "the report has you dying" : "the report has you surviving");
    out.push({ round: x.round, scan_kills: s, replay_kills: rk, scan_died: d, replay_died: rd, downs, ok: note === null, note });
  }
  return out;
}

// ---- correcting a scan with its match report (dissect.correct_events) -----------------------------

export const MATCH_S = 4.0;
const KILL_POPUPS = new Set(["Kill", "Head Shot"]);
const f0 = (x: number) => pyRound(x, 0).toFixed(0);

/** The scan's kill and death events corrected by the report, before fights are found: a Kill
 * pop-up the report calls a knock-down becomes "Down", missed kills and deaths are added, a death
 * the report doesn't have is dropped. Returns [events, what changed]. */
export function correctEvents(events: any[], rows: any[], intelRounds: any[], log: (l: string) => void = () => {}): [any[], string[]] {
  const byRound = new Map<string, any[]>();
  for (const r of rows) {
    const k = String(r.round || "");
    if (!byRound.has(k)) byRound.set(k, []);
    byRound.get(k)!.push(r);
  }
  let out = [...events];
  const fixes: string[] = [];
  for (const x of intelRounds) {
    const rnd = pyStr(x.round);
    const rowsR = byRound.get(rnd);
    if (!rowsR || !rowsR.length || !out.some((e) => pyStr(e.round) === rnd)) continue;
    const times = place(x.events, rowsR);
    const mine: [number | null, any][] = (x.events || []).map((e: any, i: number) => [times[i], e] as [number | null, any]);
    const kills = mine.filter(([, e]) => e.type === "kill" && e.by_me).map(([t]) => t);
    const downs = mine.filter(([, e]) => e.type === "down" && e.by_me).map(([t]) => t);
    const death = mine.find(([, e]) => (e.type === "kill" || e.type === "death") && e.on_me) ?? null;
    if (kills.includes(null) || downs.includes(null)) continue;
    const pops = out.filter((e) => pyStr(e.round) === rnd && e.event === "popup" && e.detail === "Kill").sort((a, b) => a.video_s - b.video_s);
    const free = [...(kills as number[])];
    for (const p of pops) {
      const near = free.filter((k) => Math.abs(k - p.video_s) <= MATCH_S);
      if (near.length) {
        const best = near.reduce((a, b) => (Math.abs(b - p.video_s) < Math.abs(a - p.video_s) ? b : a));
        free.splice(free.indexOf(best), 1);
        continue;
      }
      if ((downs as number[]).some((d) => Math.abs(d - p.video_s) <= MATCH_S)) {
        for (const q of out)
          if (pyStr(q.round) === rnd && q.event === "popup" && KILL_POPUPS.has(q.detail) && -1.5 <= q.video_s - p.video_s && q.video_s - p.video_s <= MATCH_S) {
            q.detail = q.detail === "Kill" ? "Down" : "Head Shot (down)";
            q.source = "replay";
          }
        fixes.push(`R${rnd} ${f0(p.video_s)}s: a knock-down, not a kill (a teammate finished them)`);
      }
    }
    const template = out.find((e) => pyStr(e.round) === rnd);
    const blank = () => Object.fromEntries(Object.keys(template).map((k) => [k, null]));
    for (const k of free) {
      out.push({ ...blank(), video_s: k, round: template.round, phase: "action", event: "popup", detail: "Kill", source: "replay" });
      fixes.push(`R${rnd} ${f0(k)}s: a kill your recording missed`);
    }
    const scanDeaths = out.filter((e) => pyStr(e.round) === rnd && e.event === "death");
    if (x.me.died && !scanDeaths.length && death && death[0] !== null) {
      const [t, e] = death;
      out.push({ ...blank(), video_s: t, round: template.round, phase: "action", event: "death", detail: `killed by ${e.by || "someone"}`, source: "replay" });
      fixes.push(`R${rnd} ${f0(t)}s: your death (your recording missed it)`);
    } else if (!x.me.died && scanDeaths.length) {
      out = out.filter((e) => !scanDeaths.includes(e));
      fixes.push(`R${rnd}: you survived (your recording showed a death)`);
    }
  }
  out.sort((a, b) => a.video_s - b.video_s);
  for (const f of fixes) log("replay: " + f);
  return [out, fixes];
}
