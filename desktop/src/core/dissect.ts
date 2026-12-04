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
