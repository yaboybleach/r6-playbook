/** Per-frame readings into a clean, time-ordered event list (a port of r6playbook/events.py). */
import { pyFixed, pyRound } from "../core/py";
import { segment } from "../core/rounds";
import { framesFromRows, kills } from "./killfeed";

export const STATUS_GAP = 1.5, ALERT_GAP = 3.0, ALERT_EVENTS = ["lion_pinged", "spotted_by_scan", "revealed_to_deimos"];
export const MAX_CLOCK = 180, SCAN_GAP = 3.0, POPUP_GAP = 2.0, KF_WITNESS_S = 2.0, BANNER_SURE = 4, HEALTH_CONFIRM_S = 2.0, MAX_FIRE_RATE = 15, RELOAD_S = 5.0, EST_GAP = 15;

/** Keep a value only once it repeats n samples in a row; otherwise carry the last good one. */
export function stable(seq: any[], n = 2): any[] {
  const out: any[] = [];
  let last: any = null;
  seq.forEach((v, i) => {
    if (i >= n - 1) {
      const win = seq.slice(i - n + 1, i + 1);
      if (win.length === n && win.every((x) => x === win[0]) && win[0] !== null && win[0] !== undefined && win[0] !== "") last = win[0];
    }
    out.push(last);
  });
  return out;
}

/** Attack or defense for one round's rows: the prep phase (attackers drone), else the HUD's rows. */
export function detectSide(rows: any[]): string | null {
  const prep = rows.filter((r) => r.phase === "prep");
  if (prep.length >= 10) return prep.filter((r) => r.drone_view).length / prep.length > 0.5 ? "attack" : "defense";
  const readable = rows.filter((r) => !r.drone_view && r.row_lower != null);
  if (readable.length < 10) return null;
  return readable.filter((r) => r.row_upper != null).length / readable.length > 0.5 ? "attack" : "defense";
}

export const clockOf = (r: any) => (r.clock_s != null ? r.clock_s : r.clock_est ?? null);
const count = (s: string, ch: string) => s.split(ch).length - 1;

/** The "N VS M" banner caps the roster counts (checked against the kill feed when there is one). */
export function applyVersus(rows: any[], kf: any[] | null): void {
  let rnd: any = undefined, cap: [number, number] | null = null, start = 0;
  rows.forEach((r, i) => {
    if (r.round !== rnd) [rnd, cap, start] = [r.round, null, r.video_s];
    const m = /^([0-5])v([0-5])$/.exec(r.versus || "");
    if (m && i + 1 < rows.length && rows[i + 1].versus === r.versus) {
      let n = +m[1], k = +m[2], run = 1;
      while (i + run < rows.length && rows[i + run].versus === r.versus) run++;
      if (kf !== null && run < BANNER_SURE) {
        const t = r.video_s;
        const seen: Record<string, number> = {};
        for (const s of "EA") seen[s] = kf.filter((x) => x.side === s && start <= x.video_s && x.video_s <= t + KF_WITNESS_S).length;
        seen.E += count(r.enemies_stable || "", "L");
        seen.A += count(r.team_roster || "", "L");
        const teamDead = r.team_alive != null ? 5 - r.team_alive : 0, enemyDead = r.enemies_alive != null ? 5 - r.enemies_alive : 0;
        if (5 - n > Math.max(teamDead, seen.A)) n = r.team_alive != null ? 5 - teamDead : 5;
        if (5 - k > Math.max(enemyDead, seen.E)) k = r.enemies_alive != null ? 5 - enemyDead : 5;
      }
      cap = cap ? [Math.min(n, cap[0]), Math.min(k, cap[1])] : [n, k];
    }
    if (cap) {
      if (r.team_alive != null || r.team_roster) r.team_alive = Math.min(cap[0], r.team_alive != null ? r.team_alive : 5);
      if (r.enemies_alive != null) r.enemies_alive = Math.min(cap[1], r.enemies_alive);
    }
  });
}

/** Deaths from the kill feed entries in the live round; null when the rows have no boxes. */
export function killfeedDeaths(rows: any[]): any[] | null {
  const frames = framesFromRows(rows);
  if (!frames.length) return null;
  const times = rows.map((r) => r.video_s);
  const rowAt = (t: number) => {
    let lo = 0, hi = times.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (t < times[mid]) hi = mid;
      else lo = mid + 1;
    }
    return rows[Math.max(0, lo - 1)];
  };
  return kills(frames, (t) => rowAt(t).phase === "action").map((k) => {
    const r = rowAt(k.video_s);
    return { ...k, round: r.round ?? null, clock_s: clockOf(r), phase: r.phase ?? null };
  });
}

/** A lower health reading counts once the next reading within HEALTH_CONFIRM_S is no higher. */
export function confirmHealthDrops(rr: any[]): void {
  let cur: number | null = null, stThen: number | null = null;
  rr.forEach((r, i) => {
    const st = r.health_stable ?? null, raw = r.health ?? null;
    if (cur !== null && st !== null && st !== stThen && st > cur) cur = null;
    const ref = cur !== null ? cur : st;
    if (raw !== null && ref !== null && raw < ref) {
      const nx = rr.slice(i + 1).find((x) => x.health != null && x.video_s - r.video_s <= HEALTH_CONFIRM_S);
      const nxt = nx ? nx.health : null;
      if (nxt !== null && nxt <= raw) {
        if (cur === null) stThen = st;
        cur = raw;
      }
    }
    if (cur !== null) r.health_stable = st !== null ? Math.min(cur, st) : cur;
  });
}

/** An early reload shows just the chambered round ("1"): held at the last count. */
export function chamberedReloads(rr: any[], key: string): number {
  let n = 0, last: number | null = null, lastT = 0;
  rr.forEach((r, i) => {
    const v = r[key];
    if (v == null) return;
    if (v === 1 && last !== null && last > 2) {
      const dt = Math.max(r.video_s - lastT, 0.01);
      const refill = rr.slice(i + 1).find((x) => x.video_s - r.video_s <= RELOAD_S && x[key] != null && x[key] > 1);
      if (last - 1 > MAX_FIRE_RATE * dt + 1 && refill) {
        r[key] = last;
        n++;
        return;
      }
    }
    [last, lastT] = [v, r.video_s];
  });
  return n;
}

const key2 = (r: any) => `${r.round ?? "None"}\u0000${r.phase ?? "None"}`;

/** 'clock_est': the round clock, also where it isn't on screen (worked out within a phase). */
export function estimateClock(rows: any[]): void {
  const prev = new Map<string, any>();
  for (const r of rows) {
    const k = key2(r);
    if (r.clock_s != null) {
      prev.set(k, r);
      r.clock_est = r.clock_s;
      continue;
    }
    const p = prev.get(k);
    r.clock_est = p && r.video_s - p.video_s <= EST_GAP ? Math.max(0, pyRound(p.clock_s - (r.video_s - p.video_s))) : null;
  }
  const nxt = new Map<string, any>();
  for (const r of [...rows].reverse()) {
    const k = key2(r);
    if (r.clock_s != null) nxt.set(k, r);
    else if (r.clock_est === null) {
      const n = nxt.get(k);
      if (n && n.video_s - r.video_s <= EST_GAP) r.clock_est = pyRound(n.clock_s + (n.video_s - r.video_s));
    }
  }
}

function byRound(rows: any[]): Map<any, any[]> {
  const m = new Map<any, any[]>();
  for (const r of rows) {
    const k = r.round ?? null;
    if (!m.has(k)) m.set(k, []);
    m.get(k)!.push(r);
  }
  return m;
}

/** Adds derived columns to rows (in place) and returns [rows, events by time]. side: one side for
 * every row (a clip); roundSides: sides of single rounds known otherwise. */
export function build(rows: any[], side: string | null = null, roundSides: Map<any, string> | null = null): [any[], any[]] {
  for (const r of rows) if (r.clock_s != null && r.clock_s > MAX_CLOCK) r.clock_s = null;
  segment(rows);
  estimateClock(rows);
  const sides = new Map<any, string | null>();
  if (side === null) {
    for (const [k, v] of byRound(rows)) sides.set(k, detectSide(v));
    for (const [k, v] of roundSides || []) sides.set(k, v);
  }
  for (const r of rows) r.side = side || (sides.get(r.round ?? null) ?? null);
  const defRow = new Map<any, Record<string, number>>();
  for (const r of rows)
    if (r.side === "defense" && !r.drone_view) {
      if (!defRow.has(r.round)) defRow.set(r.round, { row_upper: 0, row_lower: 0 });
      const c = defRow.get(r.round)!;
      for (const k of Object.keys(c)) c[k] += r[k] != null ? 1 : 0;
    }
  for (const r of rows) {
    let rowK: string | null;
    if (r.side === "attack") {
      rowK = "row_upper";
      [r.secondary, r.drones] = [r.row_upper ?? null, r.row_lower ?? null];
    } else if (r.side === "defense") {
      const c = defRow.get(r.round);
      rowK = c ? (c.row_lower > c.row_upper ? "row_lower" : "row_upper") : "row_lower";
      [r.secondary, r.drones] = [r[rowK] ?? null, null];
    } else {
      rowK = null;
      [r.secondary, r.drones] = [null, null];
    }
    r.secondary_row = rowK;
    if (r.drone_view) for (const k of ["unique", "secondary", "drones", "health", "ammo_1", "ammo_2"]) r[k] = null;
  }
  for (const r of rows) r.room = r.drone_view ? null : r.callout ?? null;
  const rounds = byRound(rows);
  for (const rr of rounds.values()) stable(rr.map((r) => r.room), 2).forEach((v, i) => (rr[i].room_stable = v));
  for (const rr of rounds.values()) for (const k of ["ammo_1", "ammo_2"]) chamberedReloads(rr, k);
  for (const k of ["unique", "secondary", "drones", "callout", "health", "ammo_1", "ammo_2"])
    for (const rr of rounds.values()) stable(rr.map((r) => r[k] ?? null), 2).forEach((v, i) => (rr[i][k + "_stable"] = v));
  for (const rr of rounds.values()) confirmHealthDrops(rr);

  const events: any[] = [];
  const ev = (r: any, name: string, detail = "") =>
    events.push({ video_s: r.video_s, clock_s: clockOf(r), round: r.round ?? null, phase: r.phase ?? null, event: name, detail });

  // enemy roster: a state counts once it holds for 2 samples; deaths (and players who left) stay
  {
    let last: string | null = null, prev: string | null = null, rnd: any = undefined;
    let dead = new Set<number>(), gone = new Set<number>();
    rows.forEach((r, i) => {
      if (r.round !== rnd && r.round != null) {
        rnd = r.round;
        dead = new Set();
        gone = new Set();
      }
      if (i && r.enemies === rows[i - 1].enemies) {
        last = r.enemies;
        if (last === "UUUUU") {
          dead = new Set();
          gone = new Set();
        }
        [...last!].forEach((c, n) => c === "D" && dead.add(n));
        [...last!].forEach((c, n) => c === "L" && !dead.has(n) && gone.add(n));
      }
      if (last === null) {
        r.enemies_stable = r.enemies_known = r.enemies_alive = r.enemies_known_alive = null;
        return;
      }
      const e = [...last].map((c, n) => (dead.has(n) ? "D" : gone.has(n) ? "L" : c)).join("");
      r.enemies_stable = e;
      r.enemies_known = [...e].filter((c) => c === "K" || c === "D").length;
      r.enemies_alive = 5 - count(e, "D") - count(e, "L");
      r.enemies_known_alive = count(e, "K");
      if (prev !== null)
        for (let n = 0; n < Math.min(prev.length, e.length); n++) {
          const [pa, pb] = [prev[n], e[n]];
          if (pa === "U" && pb === "K") ev(r, "enemy_known", `slot ${n + 1}`);
          if (pa !== "D" && pb === "D") ev(r, "enemy_down", `slot ${n + 1}, ${r.enemies_alive} alive`);
          if (pa !== "D" && pa !== "L" && pb === "L") ev(r, "enemy_left", `slot ${n + 1}, ${r.enemies_alive} alive`);
        }
      prev = e;
    });
  }
  // your own team's roster: an X stays under a dead teammate for the rest of the round
  {
    let last: string | null = null, prevAlive: number | null = null, dead = new Set<number>(), rnd: any = undefined;
    rows.forEach((r, i) => {
      const t: string = r.team_roster || "";
      if (r.round !== rnd) [rnd, last, prevAlive, dead] = [r.round, null, null, new Set()];
      if (t.length === 5 && i && t === (rows[i - 1].team_roster || "")) {
        last = t;
        const fresh = [...t].map((c, n) => (c === "D" ? n : -1)).filter((n) => n >= 0 && !dead.has(n));
        const left = [...t].map((c, n) => (c === "L" ? n : -1)).filter((n) => n >= 0 && !dead.has(n));
        for (const n of [...fresh, ...left]) dead.add(n);
        if (prevAlive !== null) {
          for (const n of [...fresh].sort((a, b) => a - b)) ev(r, "ally_down", `slot ${n + 1}, ${5 - dead.size} alive`);
          for (const n of [...left].sort((a, b) => a - b)) ev(r, "ally_left", `slot ${n + 1}, ${5 - dead.size} alive`);
        }
      }
      r.team_alive = last === null ? null : 5 - dead.size;
      if (last !== null) prevAlive = r.team_alive;
    });
  }
  const kf = killfeedDeaths(rows);
  applyVersus(rows, kf);
  for (const k of kf || [])
    events.push({
      video_s: k.video_s, clock_s: k.clock_s, round: k.round, phase: k.phase, event: k.side === "E" ? "kf_enemy_down" : "kf_ally_down",
      detail: `kill feed (${k.seen} frames, ${pyFixed(k.conf, 2)})`,
    });

  let prevDrone = 0, prevDeath = "", killStack = 0, prevPlanted: any = null, rnd: any = undefined, droneRoom = "", lastScan = -1e9;
  let killerDue = false;
  events.push(...statusEvents(rows));
  const prev: Record<string, any> = { unique: null, secondary: null, drones: null, callout: null };
  const lastPop = new Map<string, number>(), plantedRounds = new Set<any>();
  for (const r of rows) {
    if (r.drone_view && r.callout) droneRoom = r.callout;
    else if (!r.drone_view) droneRoom = "";
    if (r.round !== rnd) {
      rnd = r.round;
      Object.assign(prev, { unique: null, secondary: null, drones: null });
    }
    if (r.drone_view !== prevDrone) {
      ev(r, r.drone_view ? "drone_on" : "drone_off", r.callout || "");
      prevDrone = r.drone_view;
    }
    // on defense a scan with the status column reads the enemy's Lion from the status slots
    // (statusEvents), so the old icon under the header is only kept for older scans
    if (r.lion_scan && !(r.side === "defense" && r.status != null)) {
      if (r.video_s - lastScan > SCAN_GAP) ev(r, "lion_scan", r.side === "attack" ? "teammate" : r.side === "defense" ? "enemy" : "");
      lastScan = r.video_s;
    }
    if (r.planted && prevPlanted && !plantedRounds.has(r.round ?? null)) {
      plantedRounds.add(r.round ?? null);
      ev(prevPlanted, "plant", "");
    }
    prevPlanted = r.planted ? r : null;
    if (r.drone_lost && r.side === "attack") ev(r, "drone_lost", droneRoom);
    if (r.death && !prevDeath) {
      ev(r, "death", "killed by " + r.death);
      killerDue = true;
    }
    if (r.death_op && r.death && killerDue) {
      ev(r, "killer", r.death_op); // the killer's operator, from the death card
      killerDue = false;
    }
    prevDeath = r.death || "";
    for (const k of ["unique", "secondary", "drones"]) {
      const v = r[k + "_stable"];
      if (v != null && prev[k] != null && v < prev[k]) ev(r, k === "drones" ? "drone_thrown" : `${k}_gadget_used`, `${prev[k]}->${v}`);
      if (v != null) prev[k] = v;
    }
    const v = r.callout_stable;
    if (v && v !== prev.callout) {
      ev(r, "location", v);
      prev.callout = v;
    }
    const labels: string[] = String(r.popups || "").split("|").filter(Boolean);
    for (const p of [...new Set(labels)].filter((p) => p !== "Kill").sort()) {
      if (r.video_s - (lastPop.get(p) ?? -1e9) > POPUP_GAP) ev(r, "popup", p);
      lastPop.set(p, r.video_s);
    }
    const n = labels.filter((x: string) => x === "Kill").length;
    if (n) {
      if (r.video_s - (lastPop.get("Kill") ?? -1e9) > POPUP_GAP) killStack = 0;
      for (let j = 0; j < n - killStack; j++) ev(r, "popup", "Kill");
      killStack = Math.max(killStack, n);
      lastPop.set("Kill", r.video_s);
    }
  }
  // health and ammo: a drop counts once it holds, dated to the first sample that showed it
  for (const [k, name] of [["health", "damage"], ["ammo_1", "shots"], ["ammo_2", "shots"]]) {
    let prevV: number | null = null, firstBelow: any = null, rnd2: any = undefined;
    for (const r of rows) {
      const raw = r[k] ?? null, v = r[k + "_stable"] ?? null;
      if (r.round !== rnd2) [prevV, firstBelow, rnd2] = [null, null, r.round];
      if (k !== "health" && r.health == null) continue;
      if (prevV !== null && raw !== null && raw < prevV && firstBelow === null) firstBelow = r;
      if (v !== null && prevV !== null && v !== prevV) {
        if (v < prevV) {
          const t = firstBelow || r;
          events.push({ video_s: t.video_s, clock_s: clockOf(t), round: t.round ?? null, phase: t.phase ?? null, event: name, detail: k === "health" ? `${prevV}->${v}` : `weapon ${k.slice(-1)}: ${prevV}->${v}` });
        } else if (k !== "health") ev(r, "reload", `weapon ${k.slice(-1)}: ${prevV}->${v}`);
        firstBelow = null;
      }
      if (v !== null) {
        prevV = v;
        if (raw !== null && raw >= prevV!) firstBelow = null;
      }
    }
  }
  events.sort((a, b) => a.video_s - b.video_s);
  return [rows, events];
}


/** Status-slot icons and alert-line messages (read/status.ts) as events: "debuff" / "buff" when an
 * icon appears (detail: its name), "debuff_end" / "buff_end" once it's gone for STATUS_GAP s, and one
 * event per alert message. Unrecognised icons ("?") are left out. (events.status_events) */
export function statusEvents(rows: any[]): any[] {
  const out: any[] = [];
  const live = new Map<string, [any, any]>(); // "kind/name" -> [first row, last row seen]
  const lastAlert = new Map<string, number>();
  const ev = (r: any, name: string, detail = "") => out.push({ video_s: r.video_s, clock_s: clockOf(r), round: r.round ?? null, phase: r.phase ?? null, event: name, detail });
  const close = (key: string) => {
    const [, last] = live.get(key)!;
    live.delete(key);
    const [kind, name] = key.split("/");
    ev(last, kind + "_end", name);
  };
  const sorted = (keys: Iterable<string>) => [...keys].sort();
  let rnd: any = undefined;
  for (const r of rows) {
    if ((r.round ?? null) !== rnd) {
      for (const k of sorted(live.keys())) close(k);
      rnd = r.round ?? null;
    }
    const t = r.video_s, seen = new Set<string>();
    // only while the player's own HUD is up: after a death the spectator screen's tiles sit there
    for (const part of String(r.health != null ? r.status || "" : "").split("|")) {
      const i = part.indexOf(":"), name = i < 0 ? part : part.slice(0, i), colour = i < 0 ? "" : part.slice(i + 1);
      if (name && name !== "?" && colour) seen.add(`${colour[0] === "r" ? "debuff" : "buff"}/${name}`);
    }
    for (const k of sorted(seen)) {
      if (live.has(k)) live.get(k)![1] = r;
      else {
        live.set(k, [r, r]);
        const [kind, name] = k.split("/");
        ev(r, kind, name);
      }
    }
    for (const k of sorted([...live.keys()].filter((k) => !seen.has(k) && t - live.get(k)![1].video_s > STATUS_GAP))) close(k);
    const a = r.alert || "";
    if (ALERT_EVENTS.includes(a)) {
      if (t - (lastAlert.get(a) ?? -1e9) > ALERT_GAP) ev(r, a);
      lastAlert.set(a, t);
    }
  }
  for (const k of sorted(live.keys())) close(k);
  return out;
}
