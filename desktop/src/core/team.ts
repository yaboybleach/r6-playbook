/**
 * The team view (a port of r6playbook/team.py): the squad's matches from everyone's snapshots in
 * the team folder, weak points, round patterns, lineups and players. The roster (team.json) is
 * written only by the IGL's or a backup's app.
 */
import * as fs from "fs";
import * as path from "path";
import { ForbiddenError } from "./errors";
import { pyJson, readJson, writeText } from "./files";
import * as prof from "./profile";
import { isoLocal, mostCommon, parseLocal, pyRound, pySlice, pyStr, pyTitle } from "./py";
import { compare, findTips } from "./tips";

export const TEAM_FILE = "team.json";
export const SQUAD_MIN = 2, JOIN_S = 300, MIN_N = 5, MIN_GAP = 0.1, SURE = 0.8, WATCH_N = 3;
export const KEY_ROLES: Record<string, string[]> = {
  attack: ["hard_breach", "intel", "support", "fragger", "soft_breach"],
  defense: ["anchor", "roamer", "intel", "anti_gadget", "trapper"],
};
const byStarted = (a: any, b: any) => ((a.started || "") < (b.started || "") ? -1 : (a.started || "") > (b.started || "") ? 1 : 0);
const isDir = (p: string | null | undefined) => {
  try {
    return Boolean(p) && fs.statSync(p!).isDirectory();
  } catch {
    return false;
  }
};

/** <folder>/*\/<name> in Python's sorted(glob) order (Windows paths compare case-blind). */
export function playerFiles(folder: string | null | undefined, name: string): string[] {
  if (!isDir(folder)) return [];
  let dirs: string[] = [];
  try {
    dirs = fs.readdirSync(folder!, { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name);
  } catch {
    return [];
  }
  return dirs
    .map((d) => path.join(folder!, d, name))
    .filter((f) => fs.existsSync(f))
    .sort((a, b) => (a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0));
}

// ---- files ----------------------------------------------------------------------------------

/** Every player's snapshot in the team folder (unreadable or half-written ones skipped). */
export function loadSnapshots(folder: string | null | undefined): any[] {
  const out: any[] = [];
  for (const f of playerFiles(folder, "snapshot.json")) {
    const d = readJson<any>(f, null);
    if (d && typeof d === "object" && ["r6playbook", "r6hud"].includes(d.app)) {
      d._folder = path.basename(path.dirname(f));
      out.push(d);
    }
  }
  return out;
}

export function cleanTeam(t: any): any {
  const members: any[] = [], seen = new Set<string>();
  for (const m of t.members || []) {
    const pid = String(m.profile_id || "").trim();
    if (!pid || seen.has(pid)) continue;
    seen.add(pid);
    members.push({ profile_id: pid, name: pySlice(String(m.name || "?"), 40), main: Boolean(m.main ?? true) });
  }
  const ids = new Set(members.map((m) => m.profile_id));
  const igl = ids.has(t.igl) ? t.igl : null;
  const backups = (t.backups || []).filter((b: any) => ids.has(b) && b !== igl).slice(0, 2);
  return { name: pySlice(String(t.name || "Our squad"), 40), members, igl, backups, updated: t.updated ?? null, updated_by: t.updated_by ?? null };
}

export function loadTeam(folder: string | null | undefined): any | null {
  if (!folder) return null;
  const d = readJson<any>(path.join(folder, TEAM_FILE), null);
  return d && typeof d === "object" && !Array.isArray(d) ? cleanTeam(d) : null;
}

/** The roster and the team playbook: the IGL and the backups (anyone while there's no roster). */
export function canEdit(team: any, me: string | null | undefined): boolean {
  if (!team || !team.igl) return true;
  return Boolean(me) && (me === team.igl || (team.backups || []).includes(me));
}

export function saveTeam(folder: string, team: any, me: string | null): any {
  if (!canEdit(loadTeam(folder), me)) throw new ForbiddenError("only the IGL or a backup IGL can change the team");
  const t = cleanTeam(team);
  t.updated = isoLocal(new Date());
  t.updated_by = me;
  fs.mkdirSync(folder, { recursive: true });
  const tmp = path.join(folder, TEAM_FILE + ".part");
  fs.writeFileSync(tmp, pyJson(t), "utf8");
  fs.renameSync(tmp, path.join(folder, TEAM_FILE));
  return t;
}

// ---- matches --------------------------------------------------------------------------------

/** {profile_id, name} of whoever's reports these are. */
export function meOf(reps: any[]): { profile_id: string; name: string | null } | null {
  for (const r of [...reps].sort((a, b) => -byStarted(a, b))) {
    const m = (r.team || []).find((p: any) => p.me);
    if (m && m.profile_id) return { profile_id: m.profile_id, name: m.name ?? null };
  }
  return null;
}

const ids = (rep: any) => new Set<string>((rep.team || []).map((p: any) => p.profile_id).filter(Boolean));
const overlap = (a: Set<string>, b: Set<string>) => [...a].filter((x) => b.has(x)).length;
const ts = (r: any) => {
  const d = typeof r.started === "string" ? parseLocal(r.started) : null;
  return d ? d.getTime() / 1000 : 0;
};

/** [(owner, report)] from several players -> one entry per match (the fullest copy as "rep"). */
export function join(copies: [string, any][]): any[] {
  const out: any[] = [], byId = new Map<any, any>();
  for (const [owner, r] of [...copies].sort((a, b) => byStarted(a[1], b[1]))) {
    let m = r.id ? byId.get(r.id) : undefined;
    if (!m) {
      const t = ts(r);
      m = out.find((x) => x.map === (r.map ?? null) && Math.abs(ts(x.rep) - t) <= JOIN_S && overlap(ids(x.rep), ids(r)) >= 2);
    }
    if (!m) {
      m = { id: r.id || r.key || null, map: r.map ?? null, started: r.started ?? null, rep: r, copies: {} };
      out.push(m);
      if (r.id) byId.set(r.id, m);
    }
    m.copies[owner] = r;
    if ((r.intel?.rounds || []).length > (m.rep.intel?.rounds || []).length) m.rep = r;
  }
  return out;
}

/** The match's rounds from the fullest copy: side, won, site, plant, first blood, the squad
 * members there, everyone's operator and the lineup's roles. */
export function roundsOf(match: any, roster: Set<string>): any[] {
  const rep = match.rep, me = (rep.team || []).find((p: any) => p.me) || {};
  const intel = new Map<any, any>();
  for (const x of rep.intel?.rounds || []) intel.set(x.round ?? null, x);
  const t = prof.table();
  return (rep.rounds || []).map((r: any) => {
    const n = r.round ?? null, side = r.side ?? null;
    const ops = new Map<any, [any, any]>();
    for (const p of rep.team || []) ops.set(p.profile_id ?? null, [p.name ?? null, (p.operators || {})[String(n)] ?? null]);
    const x = intel.get(n) || {}, fb = x.first_blood || {};
    const roles: Record<string, number> = {};
    for (const op of r.team_operators || []) for (const role of new Set(prof.opRoles(op, side, t))) roles[role] = (roles[role] || 0) + 1;
    let fbName = fb.by_team === "them" ? fb.target : fb.by;
    if (fbName === "You") fbName = me.name ?? null;
    const fbPid = [...ops].find(([, [nm]]) => nm && nm === fbName)?.[0] ?? null;
    return {
      match: match.id, started: match.started ?? null, map: match.map, round: n, side, won: r.won ?? null, site: x.site ?? null,
      planted: Boolean(x.plant), defused: Boolean(x.defuse), first_blood: fb.by_team ?? null, first_pid: fbPid,
      squad: [...ops.keys()].filter((pid) => roster.has(pid)).sort(),
      ops: Object.fromEntries([...ops].filter(([, [, o]]) => o).map(([pid, [, o]]) => [pid, o])),
      names: Object.fromEntries([...ops].map(([pid, [nm]]) => [pid, nm])), roles,
    };
  });
}

// ---- weak points ----------------------------------------------------------------------------

const pctTxt = (x: number) => `${pyRound(100 * x)}%`;
const fill = (s: string, v: Record<string, any>) => s.replace(/\{(\w+)\}/g, (m, k) => (k in v ? String(v[k]) : m));

function judge(title: string, evidence: string, advice: string, kind: string, a0: any[], b0: any[], extra: any = {}): any {
  const a = a0.filter((r) => r.won != null), b = b0.filter((r) => r.won != null);
  if (a.length < WATCH_N || !b.length) return null;
  const aBad = a.filter((r) => !r.won).length, bBad = b.filter((r) => !r.won).length;
  const ra = aBad / a.length, rb = bBad / b.length;
  const [ma, mb, sure] = compare(aBad, a.length, bBad, b.length);
  if (ma - mb <= 0 || ra - rb < MIN_GAP / 2) return null;
  const status = a.length >= MIN_N && b.length >= MIN_N && ma - mb >= MIN_GAP && sure >= SURE ? "weak" : "watching";
  const wonA = a.length - aBad, wonB = b.length - bBad;
  return {
    kind, title, status, n: a.length, sure: pyRound(sure, 2), rate: pyRound(wonA / a.length, 3), base: pyRound(wonB / b.length, 3),
    evidence: fill(evidence, { won: wonA, n: a.length, rate: pctTxt(wonA / a.length), bwon: wonB, bn: b.length, brate: pctTxt(wonB / b.length) }),
    advice, weight: pyRound(a.length * (ma - mb) * sure, 2), ...extra,
  };
}

export const ROLE_ADVICE: Record<string, string> = {
  hard_breach: "Agree who brings a hard breacher before the operator pick, and protect them to the wall.",
  intel: "Bring an intel operator, or plan who drones and when so the push has fresh info.",
  support: "Bring someone to clear utility and trade the entry.",
  fragger: "Name an entry for the round so the first fight is taken by the player ready for it.",
  soft_breach: "Bring a soft breacher to open lines of sight and floors.",
  anchor: "Keep at least one player on site to the end of the round.",
  roamer: "Play one roamer to slow the attack and buy time.",
  anti_gadget: "Bring an anti-gadget operator (Mute, Kaid, Bandit, Wamai...) to stop the breach.",
  trapper: "Bring traps for the entries attackers use.",
};

/** Maps and sides, sites, and missing roles where the squad loses clearly more rounds. */
export function weakPoints(rounds: any[]): any[] {
  const out: any[] = [];
  for (const side of ["attack", "defense"]) {
    const sr = rounds.filter((r) => r.side === side);
    for (const m of [...new Set(sr.map((r) => r.map).filter(Boolean))].sort()) {
      const w = judge(`${m} on ${side}`, `Won {won} of {n} ${side} rounds on ${m} ({rate}). ${pyTitle(side)} on other maps: {bwon} of {bn} ({brate}).`,
        `Review the ${m} ${side} rounds together and pick plays for it in the Playbook.`, "map", sr.filter((r) => r.map === m), sr.filter((r) => r.map !== m), { map: m, side });
      if (w) out.push(w);
    }
    const sites = new Map<string, [any, any]>();
    for (const r of sr) if (r.site) sites.set(JSON.stringify([r.map, r.site]), [r.map, r.site]);
    for (const [m, site] of sites.values()) {
      const w = judge(`${pyStr(site)} on ${pyStr(m)} (${side})`, `Won {won} of {n} ${side} rounds on this site ({rate}). Other ${pyStr(m)} sites: {bwon} of {bn} ({brate}).`,
        "Set a plan for this site in the Playbook and check what keeps going wrong in the replays.", "site",
        sr.filter((r) => r.map === m && r.site === site), sr.filter((r) => r.map === m && r.site && r.site !== site), { map: m, side, site });
      if (w) out.push(w);
    }
    for (const role of KEY_ROLES[side]) {
      const name = prof.roleName(side, role) || role;
      const a = sr.filter((r) => !r.roles[role]), b = sr.filter((r) => r.roles[role]);
      const art = "aeiou".includes(name[0].toLowerCase()) ? "an" : "a";
      const w = judge(`No ${name.toLowerCase()} on ${side}`, `Without ${art} ${name.toLowerCase()} the team won {won} of {n} ${side} rounds ({rate}). With one: {bwon} of {bn} ({brate}).`,
        ROLE_ADVICE[role] ?? "", "role", a, b, { side, role, missing_share: pyRound(a.length / Math.max(1, sr.length), 3) });
      if (w) out.push(w);
    }
  }
  return out.sort((x, y) => Number(x.status !== "weak") - Number(y.status !== "weak") || y.weight - x.weight);
}

/** Numbers for the round patterns card. */
export function patterns(rounds: any[]): any {
  const rate = (rs: any[]) => {
    const d = rs.filter((r) => r.won != null);
    return { won: d.filter((r) => r.won).length, n: d.length };
  };
  const fb = rounds.filter((r) => r.first_blood === "us" || r.first_blood === "them");
  const atk = rounds.filter((r) => r.side === "attack"), dfn = rounds.filter((r) => r.side === "defense");
  return {
    first_blood_ours: { won: fb.filter((r) => r.first_blood === "us").length, n: fb.length },
    after_first_blood: rate(fb.filter((r) => r.first_blood === "us")), after_first_death: rate(fb.filter((r) => r.first_blood === "them")),
    plants: { won: atk.filter((r) => r.planted).length, n: atk.length }, after_plant: rate(atk.filter((r) => r.planted)),
    retakes: rate(dfn.filter((r) => r.planted)), attack: rate(atk), defense: rate(dfn),
  };
}

// ---- players, lineups, habits ---------------------------------------------------------------

export function lineups(matches: any[], rounds: any[], names: Record<string, string>): any[] {
  const by = new Map<string, [string[], any[]]>();
  for (const r of rounds) {
    const k = JSON.stringify(r.squad);
    if (!by.has(k)) by.set(k, [r.squad, []]);
    by.get(k)![1].push(r);
  }
  const res = new Map<any, any>(matches.map((m) => [m.id, m]));
  return [...by.values()]
    .map(([key, rs]) => {
      const won = [...new Set(rs.map((r) => r.match))].map((m) => res.get(m).rep.won);
      return {
        players: key.map((p) => names[p] ?? "?"), ids: [...key], matches: won.length, match_won: won.filter((w) => w === true).length,
        match_lost: won.filter((w) => w === false).length, rounds: rs.length, rounds_won: rs.filter((r) => r.won).length,
      };
    })
    .sort((a, b) => b.rounds - a.rounds);
}

export function playerStats(pid: string, rounds: any[], snap: any, name: string | null = null): any {
  const mine = rounds.filter((r) => r.squad.includes(pid));
  const ops: Record<string, [string, number][]> = {};
  for (const s of ["attack", "defense"]) ops[s] = mostCommon(mine.filter((r) => r.side === s && r.ops[pid]).map((r) => r.ops[pid]));
  const fake = (s: string) => ({ rounds: ops[s].flatMap(([o, k]) => Array.from({ length: k }, () => ({ side: s, my_operator: o }))) });
  const detected = prof.detect([fake("attack"), fake("defense")]);
  const roles = snap?.profile?.names || { attack: prof.roleName("attack", detected.attack.role), defense: prof.roleName("defense", detected.defense.role) };
  const opened = mine.filter((r) => r.first_pid === pid);
  return {
    profile_id: pid, name: snap?.player || name, rounds: mine.length, won: mine.filter((r) => r.won).length, roles,
    team_role: snap?.profile?.effective?.team ?? null,
    operators: Object.fromEntries(Object.entries(ops).map(([s, c]) => [s, c.slice(0, 5).map(([o, k]) => ({ name: o, rounds: k }))])),
    first_kills: opened.filter((r) => r.first_blood === "us").length, first_deaths: opened.filter((r) => r.first_blood === "them").length,
    snapshot: snap?.made ?? null,
    tips: (snap?.tips?.tips || []).map((t: any) => ({ title: t.title ?? null, evidence: t.evidence ?? null, role: t.role ?? null })),
  };
}

/** Tip kinds (r6playbook.tips) shown for two or more players. */
export function sharedHabits(snaps: Map<string, any>): any[] {
  const have = new Map<string, any[]>();
  for (const s of snaps.values()) {
    const fights = s.fights || [];
    if (!fights.length) continue;
    const eff = s.profile?.effective || undefined;
    for (const t of findTips(fights, eff))
      if (t.status === "tip" && !t.id.startsWith("room:") && !t.id.startsWith("off_role:")) {
        if (!have.has(t.id)) have.set(t.id, []);
        have.get(t.id)!.push({ player: s.player ?? null, rate: pyRound(t.rate, 3), base: pyRound(t.base, 3), n: t.n, title: t.title });
      }
  }
  return [...have].filter(([, v]) => v.length >= 2).map(([k, v]) => ({ id: k, title: v[0].title, players: v })).sort((a, b) => b.players.length - a.players.length);
}

/** Players the Roster window offers: known ones with their count of matches together; anyone else
 * only from your latest match, under the name they had there (Siege's no-backtracking rule). */
export function candidates(seen: Map<string, number>, names: Record<string, string>, known: Set<string>, latest: any, me: any): any[] {
  const myId = me?.profile_id ?? null;
  const out: any[] = [...known].filter(Boolean).sort((a, b) => (seen.get(b) || 0) - (seen.get(a) || 0))
    .map((p) => ({ profile_id: p, name: names[p] ?? "?", matches: seen.get(p) || 0, me: p === myId, known: true }));
  for (const p of latest?.rep?.team || []) {
    const pid = p.profile_id;
    if (pid && !known.has(pid)) out.push({ profile_id: pid, name: p.name || "?", matches: null, me: false, known: false });
  }
  return out.slice(0, 20);
}

/** Everything the Team tab shows (raw: the squad's matches and rounds for the weekly report and
 * the practice focus). */
export function view(folder: string | null | undefined, ownReps: any[], myName: string | null = null, raw = false): any {
  const snaps = loadSnapshots(folder), team = loadTeam(folder);
  let me: any = meOf(ownReps);
  if (me && myName) me = { ...me, name: myName };
  let copies: [string, any][] = ownReps.map((r) => ["me", r]);
  const snapByPid = new Map<string, any>();
  for (const s of snaps) {
    const owner = meOf(s.replays || []);
    if (owner) {
      snapByPid.set(owner.profile_id, s);
      if (me && owner.profile_id === me.profile_id) continue;
    }
    copies = [...copies, ...(s.replays || []).map((r: any): [string, any] => [s.player || s._folder, r])];
  }
  const matches = join(copies);
  const seen = new Map<string, number>(), names: Record<string, string> = {};
  for (const m of matches)
    for (const p of m.rep.team || [])
      if (p.profile_id) {
        seen.set(p.profile_id, (seen.get(p.profile_id) || 0) + 1);
        names[p.profile_id] = p.name || (names[p.profile_id] ?? "?");
      }
  const latest = matches.length ? matches.reduce((a, b) => ((b.rep.started || "") > (a.rep.started || "") ? b : a)) : null;
  let roster: Set<string>;
  if (team && team.members.length) {
    roster = new Set(team.members.map((m: any) => m.profile_id));
    // Siege's rules: a player shows by their in-game name (a custom name too); the roster's name
    // only for someone who isn't in any match yet
    for (const m of team.members) if (m.name && m.name !== "?" && !(m.profile_id in names)) names[m.profile_id] = m.name;
  } else roster = new Set([...snapByPid.keys(), ...(me ? [me.profile_id] : [])]);
  for (const [pid, s] of snapByPid) if (s.player && !(pid in names)) names[pid] = s.player;
  if (me && myName) names[me.profile_id] = myName;
  const need = Math.min(SQUAD_MIN, Math.max(1, roster.size));
  const squad = matches.filter((m) => overlap(ids(m.rep), roster) >= need);
  const rounds = squad.flatMap((m) => roundsOf(m, roster));
  if (raw) return { squad, rounds, names, team, me, roster };
  const results = squad.map((m) => m.rep.won);
  const members = team?.members?.length ? team.members : [...roster].map((p) => ({ profile_id: p, name: names[p] ?? "?", main: true }));
  const players = members.map((m: any) => {
    const st = playerStats(m.profile_id, rounds, snapByPid.get(m.profile_id), names[m.profile_id] ?? null);
    st.name = names[m.profile_id] || st.name;
    Object.assign(st, {
      main: m.main, igl: Boolean(team && team.igl === m.profile_id), backup: Boolean(team && (team.backups || []).includes(m.profile_id)),
      me: Boolean(me && me.profile_id === m.profile_id), has_app: snapByPid.has(m.profile_id),
    });
    st.name = st.name || m.name;
    return st;
  });
  players.sort((a: any, b: any) => Number(!a.igl) - Number(!b.igl) || Number(!a.backup) - Number(!b.backup) || Number(!a.main) - Number(!b.main) || b.rounds - a.rounds);
  const maps = new Map<any, any>();
  for (const r of rounds)
    if (r.won != null && (r.side === "attack" || r.side === "defense")) {
      if (!maps.has(r.map)) maps.set(r.map, { attack: [0, 0], defense: [0, 0] });
      maps.get(r.map)[r.side][0] += r.won ? 1 : 0;
      maps.get(r.map)[r.side][1] += 1;
    }
  const known = new Set([...roster, ...snapByPid.keys(), ...(me ? [me.profile_id] : [])]);
  return {
    folder: folder || null, folder_ok: isDir(folder), team, me, can_edit: canEdit(team, me?.profile_id),
    snapshots: snaps.map((s) => ({ player: s.player ?? null, made: s.made ?? null, folder: s._folder })),
    record: {
      matches: squad.length, won: results.filter((w) => w === true).length, lost: results.filter((w) => w === false).length,
      rounds: rounds.filter((r) => r.won != null).length, rounds_won: rounds.filter((r) => r.won).length,
    },
    weak: weakPoints(rounds), patterns: patterns(rounds),
    maps: [...maps].map(([k, v]) => ({ map: k || "Unknown", attack: v.attack, defense: v.defense })).sort((a, b) => b.attack[1] + b.defense[1] - (a.attack[1] + a.defense[1])),
    lineups: lineups(squad, rounds, names).slice(0, 8), players,
    habits: sharedHabits(new Map([...snapByPid].filter(([p]) => roster.has(p)))),
    candidates: candidates(seen, names, known, latest, me),
  };
}
