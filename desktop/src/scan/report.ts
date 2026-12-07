/**
 * The end-of-match report: one self-contained HTML page (a port of r6playbook/report.py, which it
 * matches byte for byte). Everything on it is something the scorer already decided.
 */
import { place } from "../core/dissect";
import { operators } from "../core/gameData";
import { pyFixed, pyRound, pyStr, pyTitle } from "../core/py";
import { Break, REGULATION, breakAt, breaks } from "../core/rounds";
import { Loadout } from "./loadout";
import { CHECK_OF, RULES, STAGES, STAGE_NAMES } from "./plays";

export const REPORT_V = 10; // 9: stricter play scoring; 10: enemy detection items
export const CHECK_NAMES: Record<string, string> = {
  info: "Info before entering", utility: "Utility before fights", engagement: "Engagement", initiative: "Shot first", outcome: "Fight result",
  intel_after: "Intel after fights", health: "Pushing while hurt", "site found": "Site found by your drone", callout: "Callouts", refrag: "After a kill",
  numbers: "Low-HP entry with the numbers", reload: "Reload discipline", "prep intel": "Prep intel (attack)", intel: "Attackers identified",
  setup: "Setup (prep)", unique: "Unique gadget", unused: "Unused gadgets", wasted: "Wasted utility", "stale hold": "Holding too long",
  operator: "Operator gadget", lion: "Lion scans", detected: "Enemy detection (response)",
};
const CHECK_RE = /^(\w+) ([+-]\d+): /;

/** html.escape(str(s)): & < > " ' escaped. */
export const esc = (s: any) => pyStr(s ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#x27;");
const e_ = (s: any) => esc(s === null || s === undefined ? "" : s);
const num = (v: any): number | null => (typeof v === "number" ? v : typeof v === "boolean" ? Number(v) : typeof v === "string" && /^\s*[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?\s*$/i.test(v) ? Number(v) : null);
/** data-t: the event's time in the recording, for jumping to it from the app. */
const dataT = (t: any) => {
  const f = num(t);
  return f === null ? "" : ` data-t="${pyFixed(f, 2)}"`;
};
const f1 = (x: number) => pyFixed(x, 1);
const signedInt = (n: number) => `${n >= 0 ? "+" : ""}${n}`;
const mmss = (c: number) => `${Math.floor(c / 60)}:${String(c - 60 * Math.floor(c / 60)).padStart(2, "0")}`;

export const JUMP_JS = `if(window.parent!==window){document.body.classList.add("in-app");
document.addEventListener("click",ev=>{if(ev.target.closest("a"))return;const el=ev.target.closest("[data-t]");
if(el)window.parent.postMessage({r6playbookSeek:parseFloat(el.dataset.t)},location.origin)})}`;
export const MARK_REPLAY =
  '<svg class="mk" viewBox="0 0 14 14" aria-label="from your recording"><g transform="rotate(-14 7 5)"><rect x="1.6" y="3" width="8.8" height="4" rx="1" fill="#ff3b30"/><rect x=".5" y="3.5" width="1.9" height="3" rx=".5" fill="#ff3b30"/><circle cx="2.4" cy="5" r="1" fill="#fff"/></g><path d="M7.6 8v2.6h3.8" fill="none" stroke="#ff3b30" stroke-width="1.3" stroke-linecap="round"/><rect x="11.4" y="8.2" width="1.8" height="4.6" rx=".5" fill="#ff3b30"/></svg>';
export const MARK_REPORT =
  '<svg class="mk" viewBox="0 0 12 12" aria-label="from the match report"><path d="M8.4 1.5l2.1 2.1-6.3 6.3-2.8.7.7-2.8z" fill="none" stroke="#ffb547" stroke-width="1.3" stroke-linejoin="round"/><path d="M7.2 2.7l2.1 2.1" stroke="#ffb547" stroke-width="1.3"/></svg>';

const who = (name: any, team: any) => `<span class="${e_(team || "")}">${e_(name || "someone")}</span>`;

/** One event of the match report as a line: who did what to whom. */
function evText(e: any): string {
  if (e.type === "plant") return `${who(e.by, e.by_team)} planted the defuser`;
  if (e.type === "defuse") return `${who(e.by, e.by_team)} defused`;
  if (e.type === "death") return `${who(e.target, e.target_team)} died`;
  const hs = e.headshot ? ' <span class="dim">headshot</span>' : "";
  return `${who(e.by, e.by_team)} ${e.type === "down" ? "downed" : "killed"} ${who(e.target, e.target_team)}${hs}`;
}

/** Round -> the match report's events with their time in the recording. */
function reportRows(intel: any, rows: any[]): Map<string, any> {
  const out = new Map<string, any>();
  if (!intel) return out;
  const byRound = new Map<string, any[]>();
  for (const r of rows) {
    const k = pyStr(r.round ?? null);
    if (!byRound.has(k)) byRound.set(k, []);
    byRound.get(k)!.push(r);
  }
  for (const x of intel.rounds || []) {
    const evs = x.events.map((e: any) => ({ ...e }));
    place(evs, byRound.get(pyStr(x.round)) || []).forEach((t, i) => i < evs.length && (evs[i].video_s = t));
    out.set(pyStr(x.round), { events: evs, won: x.won ?? null, win_condition: x.win_condition ?? null });
  }
  return out;
}

/** Round clock as m:ss ('prep 0:12' in prep); '–' when the clock wasn't on screen. */
function clock(c: any, prep = false): string {
  if (typeof c === "string" && c.startsWith("plant")) return c;
  let n: number | null = null;
  if (typeof c === "number") n = Math.trunc(c);
  else if (typeof c === "boolean") n = Number(c);
  else if (typeof c === "string" && /^\s*[+-]?\d+\s*$/.test(c)) n = Number(c);
  if (n === null || !Number.isFinite(n)) return "–";
  return (prep ? "prep " : "") + mmss(n);
}

function pts(n: number | null | undefined): string {
  if (n == null) return '<span class="pts na">n/a</span>';
  return `<span class="pts ${n > 0 ? "pos" : n < 0 ? "neg" : "zero"}">${signedInt(n)}</span>`;
}

/** 'info -2: ...; engagement +3: ...' -> [[check, points, text], ...] */
function fightChecks(reasons: any): [string, number, string][] {
  const out: [string, number, string][] = [];
  for (const part of String(reasons || "").split("; ")) {
    const m = CHECK_RE.exec(part);
    if (m) out.push([m[1], parseInt(m[2], 10), part.slice(m[0].length)]);
  }
  return out;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function videoDate(video: string | null | undefined): string {
  const m = /(\d{1,2})-(\d{1,2})-(\d{4})_(\d{1,2})-(\d{1,2})-(\d{1,2})/.exec(String(video || "").split(/[\\/]/).pop() || "");
  if (!m) return "";
  const [mo, d, y, hh, mm] = m.slice(1).map(Number);
  const p = (n: number) => String(n).padStart(2, "0");
  return `${MONTHS[mo - 1]} ${p(d)}, ${y} · ${p(hh)}:${p(mm)}`;
}

const stageOf = (check: string) => RULES.find((r) => (CHECK_OF[r.name] ?? r.name) === check)?.stage ?? null;
function stagesOf(checks: [string, number, string][]): [string, number, [string, number, string][]][] {
  const groups = new Map<string, [string, number, string][]>();
  for (const c of checks) {
    const s = stageOf(c[0]) || "fight";
    if (!groups.has(s)) groups.set(s, []);
    groups.get(s)!.push(c);
  }
  return STAGES.filter((s) => groups.has(s)).map((s) => [s, groups.get(s)!.reduce((a, c) => a + c[1], 0), groups.get(s)!]);
}

function entries(fights: any[], items: any[], actionStart: Map<any, number>, plays: any[]): any[] {
  const playNo = new Map(plays.map((p) => [p.fight, p.play]));
  const out: any[] = [];
  for (const f of fights) {
    const n = playNo.get(f.fight);
    const what = (n !== undefined ? `Play ${n} · ` : "") + `Fight #${f.fight} · ${f.room || "room unknown"}`;
    let detail = `${pyStr(f.outcome)}` + (f.kills ? ` · ${f.kills} kill(s)` : "");
    if (![null, undefined, ""].includes(f.team_alive) && ![null, undefined, ""].includes(f.enemies_alive)) detail += ` · ${f.team_alive}v${f.enemies_alive}`;
    let c = f.clock;
    if ((c === null || c === undefined || c === "") && ![null, undefined, ""].includes(f.after_plant_s)) c = `plant +${Math.trunc(Number(f.after_plant_s))}s`;
    out.push({ round: f.round, t: f.start_s, end: f.end_s ?? null, clock: c, what, detail, score: f.score ?? null, checks: fightChecks(f.reasons || ""), play: n !== undefined, note: f.score == null ? f.reasons || "" : "" });
  }
  for (const u of items) {
    const c = u.item === "utility" ? "wasted" : u.item ?? "other";
    let name = CHECK_NAMES[c] ?? c;
    if (c === "wasted" && u.score >= 0) name = `${u.gadget || "Grenade"} used`;
    out.push({ round: u.round, t: u.video_s, clock: u.clock ?? null, what: name, detail: "", score: u.score, checks: [[c, u.score, u.reasons]], note: "", play: false });
  }
  for (const x of out) {
    const a = actionStart.get(x.round);
    x.prep = a !== undefined && x.t < a;
  }
  return out.sort((a, b) => a.t - b.t);
}

function byCheck(ents: any[]): [string, number, number, number][] {
  const acc = new Map<string, [number, number, number]>();
  for (const e of ents) {
    if (e.score == null) continue;
    for (const [c, p] of e.checks) {
      if (!acc.has(c)) acc.set(c, [0, 0, 0]);
      const a = acc.get(c)!;
      a[0] += p;
      a[1] += p > 0 ? 1 : 0;
      a[2] += p < 0 ? 1 : 0;
    }
  }
  const order = Object.keys(CHECK_NAMES);
  const idx = (c: string) => (order.includes(c) ? order.indexOf(c) : 99);
  return [...acc].filter(([, v]) => v[1] || v[2]).map(([c, v]) => [c, ...v] as [string, number, number, number]).sort((a, b) => idx(a[0]) - idx(b[0]));
}

/** SVG: the round from prep to the end, three lanes (fights, drone/cams, utility & intel). */
function timeline(rnd: any, rows: any[], events: any[], fights: any[], brs: Break[]): string {
  const rr = rows.filter((r) => r.round === rnd && breakAt(brs, r.video_s) === null);
  if (!rr.length) return "";
  const t0 = rr[0].video_s, t1 = rr[rr.length - 1].video_s;
  if (t1 - t0 < 5) return "";
  const W = 920, left = 92, right = 12, H = 122;
  const lanes: [string, number][] = [["Fights", 30], ["Drone / cams", 62], ["Utility & intel", 92]];
  const x = (t: number) => left + ((t - t0) / (t1 - t0)) * (W - left - right);
  const s = [`<svg viewBox="0 0 ${W} ${H}" class="tl" role="img" aria-label="Round ${pyStr(rnd)} timeline">`];
  for (const [name, y] of lanes) s.push(`<text x="8" y="${y + 4}" class="lane">${name}</text><line x1="${left}" x2="${W - right}" y1="${y}" y2="${y}" class="rail"/>`);
  const act = rr.find((r) => r.phase === "action")?.video_s ?? null;
  if (act !== null && act > t0)
    s.push(`<rect x="${left}" y="12" width="${f1(x(act) - left)}" height="${H - 30}" class="prep"/><text x="${f1((left + x(act)) / 2)}" y="${H - 6}" class="tick" text-anchor="middle">prep</text>`);
  const seen = new Set<number>();
  for (const r of rr) {
    const c = r.clock_s;
    if (r.phase === "action" && Number.isInteger(c) && c % 30 === 0 && c < 180 && !seen.has(c)) {
      seen.add(c);
      s.push(`<line x1="${f1(x(r.video_s))}" x2="${f1(x(r.video_s))}" y1="14" y2="${H - 22}" class="grid"/><text x="${f1(x(r.video_s))}" y="${H - 6}" class="tick" text-anchor="middle">${clock(c)}</text>`);
    }
  }
  let on: number | null = null;
  for (const r of [...rr, { video_s: t1, drone_view: 0 }]) {
    if (r.drone_view && on === null) on = r.video_s;
    else if (!r.drone_view && on !== null) {
      s.push(`<rect x="${f1(x(on))}" y="${lanes[1][1] - 6}" width="${f1(Math.max(2, x(r.video_s) - x(on)))}" height="12" rx="3" class="drone"><title>on a drone/camera ${pyFixed(r.video_s - on, 0)} s</title></rect>`);
      on = null;
    }
  }
  const y3 = lanes[2][1];
  for (const e of events.filter((e) => e.round === rnd)) {
    const X = x(e.video_s);
    const tip = `${clock(e.clock_s)} ${e.event.replaceAll("_", " ")} ${pyStr(e.detail ?? "")}`;
    const dt = dataT(e.video_s);
    if (e.event === "secondary_gadget_used") s.push(`<rect x="${f1(X - 5)}" y="${y3 - 5}" width="10" height="10" transform="rotate(45 ${f1(X)} ${y3})" class="gadget"${dt}><title>${e_(tip)}</title></rect>`);
    else if (e.event === "unique_gadget_used") s.push(`<path d="M${f1(X)},${y3 - 6} L${f1(X + 6)},${y3 + 5} L${f1(X - 6)},${y3 + 5} Z" class="unique"${dt}><title>${e_(tip)}</title></path>`);
    else if (e.event === "lion_scan") s.push(`<circle cx="${f1(X)}" cy="${y3}" r="6" class="scan"${dt}><title>${e_("Lion scan (" + pyStr(e.detail ?? "") + ")")}</title></circle>`);
    else if (e.event === "drone_lost") s.push(`<text x="${f1(X)}" y="${lanes[1][1] + 4}" class="lost" text-anchor="middle"${dt}>✕<title>drone destroyed</title></text>`);
    else if (e.event === "death") s.push(`<text x="${f1(X)}" y="${lanes[0][1] + 5}" class="dead" text-anchor="middle"${dt}>✕<title>${e_("you died: " + pyStr(e.detail ?? ""))}</title></text>`);
  }
  for (const f of fights.filter((f) => f.round === rnd)) {
    const X = x(f.start_s), sc = f.score ?? null;
    const cls = sc === null ? "na" : sc > 0 ? "pos" : sc < 0 ? "neg" : "zero";
    const r = sc === null ? 7 : Math.min(13, 7 + Math.abs(sc));
    const tip = `Fight #${f.fight} · ${f.room || "?"} · ${pyStr(f.outcome)} · ` + (sc === null ? "not scored" : signedInt(sc));
    s.push(`<circle cx="${f1(X)}" cy="${lanes[0][1]}" r="${r}" class="f ${cls}"${dataT(f.start_s)}><title>${e_(tip)}</title></circle>`);
  }
  s.push("</svg>");
  return s.join("");
}

export const CSS = `.plan{font-size:13px;margin:-4px 0 8px}.plan b{color:#d98e1a}.planrow td{color:#d98e1a}
.mk{width:12px;height:12px;vertical-align:-1px;margin-right:6px;flex:none}
.marks{display:flex;gap:18px;flex-wrap:wrap;font-size:13px;color:var(--mut);margin:-4px 0 12px}.marks .ok{color:#3ddc97}
tr.rep td{color:var(--mut)}tr.rep.me td{font-weight:600;color:inherit}.us{color:#3ddc97}.them{color:#ff6b5b}
.conf{font-size:12.5px;color:#3ddc97;margin-top:4px}
.in-app [data-t]{cursor:pointer}.in-app tr[data-t]:hover,.in-app .play[data-t]:hover{background:rgba(127,127,127,.12)}

:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--mut:#5b6470;--line:#e3e6ea;--pos:#1f8a70;--neg:#c8553d;
--zero:#8a929c;--accent:#3d5a80;--drone:#9bb7d4;--gadget:#e0a100;--scan:#7b5ea7;--prep:rgba(61,90,128,.06)}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e23;--ink:#e8eaed;--mut:#9aa3ad;--line:#2b3038;
--pos:#3fbf9a;--neg:#e8775f;--zero:#7d8590;--accent:#8fb0d9;--drone:#4f6f93;--gadget:#e8b43a;--scan:#a88bd6;--prep:rgba(143,176,217,.07)}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
main{max-width:980px;margin:0 auto;padding:28px 20px 60px}
h1{font-size:28px;margin:0}h2{font-size:18px;margin:34px 0 12px}h3{font-size:16px;margin:0}
.sub{color:var(--mut);margin-top:4px}.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:12px;margin-top:20px}
.tile .v{font-size:26px;font-weight:650;font-variant-numeric:tabular-nums}.tile .k{color:var(--mut);font-size:13px}
.rounds{display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px}
.rnd{text-align:center}.rnd .n{font-weight:600}.rnd .s{color:var(--mut);font-size:13px}.rnd .pts{font-size:22px}
.pts{font-weight:650;font-variant-numeric:tabular-nums}.pos{color:var(--pos)}.neg{color:var(--neg)}.zero,.na{color:var(--zero)}
.plays{display:grid;grid-template-columns:1fr 1fr;gap:12px}@media(max-width:700px){.plays{grid-template-columns:1fr}}
.play{display:flex;gap:12px;padding:10px 0;border-top:1px solid var(--line)}.play:first-of-type{border-top:0}
.play .pts{min-width:38px;font-size:18px}.meta{color:var(--mut);font-size:13px}
table{width:100%;border-collapse:collapse}td,th{padding:7px 8px;border-top:1px solid var(--line);text-align:left;vertical-align:top}
th{font-size:12px;color:var(--mut);font-weight:600;border-top:0}td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.bar{height:8px;border-radius:4px;display:inline-block;vertical-align:middle}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}.chip{font-size:12.5px;border:1px solid var(--line);border-radius:999px;padding:1px 9px}
.chip.pos{border-color:color-mix(in srgb,var(--pos) 45%,transparent)}.chip.neg{border-color:color-mix(in srgb,var(--neg) 45%,transparent)}
.chip.zero{color:var(--mut)}.dim{color:var(--mut)}
.card.ban{background:var(--prep);margin-bottom:14px}.card.ban h3{color:var(--mut)}
.rhead{display:flex;align-items:baseline;gap:12px;margin-bottom:8px}.rhead .pts{font-size:20px;margin-left:auto}
.tl{width:100%;height:auto;margin:6px 0 10px}.tl .lane{font-size:11px;fill:var(--mut)}.tl .rail{stroke:var(--line)}
.tl .grid{stroke:var(--line);stroke-dasharray:2 3}.tl .tick{font-size:10px;fill:var(--mut)}.tl .prep{fill:var(--prep)}
.tl .drone{fill:var(--drone)}.tl .gadget{fill:var(--gadget)}.tl .unique{fill:none;stroke:var(--gadget);stroke-width:2}
.tl .scan{fill:none;stroke:var(--scan);stroke-width:2}.tl .f{stroke:var(--card);stroke-width:2}.tl .f.pos{fill:var(--pos)}
.tl .f.neg{fill:var(--neg)}.tl .f.zero{fill:var(--zero)}.tl .f.na{fill:none;stroke:var(--zero);stroke-dasharray:2 2}
.tl .dead{fill:var(--neg);font-size:15px;font-weight:700}.tl .lost{fill:var(--neg);font-size:12px}
.stage{display:flex;gap:8px;align-items:baseline;margin-top:4px}.stage .sname{min-width:118px;font-size:12.5px;color:var(--mut);white-space:nowrap}
.stage .sname .pts{font-size:12.5px}.stage .chips{margin-top:0}
.legend{display:flex;flex-wrap:wrap;gap:14px;color:var(--mut);font-size:12.5px;margin-top:6px}
.foot{color:var(--mut);font-size:13px;margin-top:30px}
`;

const opName = (s: string) => {
  const d = operators();
  return (d.attackers[s] || d.defenders[s] || {}).name ?? s;
};
const loTxt = (lo: Loadout) => (lo.gadget ? `${lo.name} (${lo.gadget})` : lo.name);
const namesTxt = (slugs: (string | null)[]) => slugs.map((s) => (s ? opName(s) : "?")).join(", ");
function teamTxt(team: (string | null)[]): string {
  const names = team.map((s) => (s ? opName(s) : "?"));
  names[names.length - 1] += " (you)";
  return names.join(", ");
}

function breakCard(b: Break): string {
  const secs = Math.trunc(pyRound(b.end - b.start));
  let when = b.before === 1 ? "before the match" : `before round ${b.before}`;
  if (b.kind === "overtime" && b.before === REGULATION + 1) when += " · overtime starts";
  return `<div class="card ban" id="b${e_(b.before)}"${dataT(b.start)}><div class="rhead"><h3>${e_(b.name)}</h3><span class="dim">${e_(when)} · ${mmss(secs)}</span></div>`;
}

export interface ReportArgs {
  fights: any[]; items: any[]; totals: any[]; rows: any[]; events: any[]; map_name?: string | null; video?: string | null; loadouts?: Map<number, Loadout>;
  lineups?: Map<number, (string | null)[]>; plays?: any[]; enemies?: Map<number, (string | null)[]>; intel?: any; plans?: any[]; match_type?: string | null;
}

export function buildReport(a: ReportArgs): string {
  const { fights, items, totals, rows, events } = a, plans = a.plans || [];
  const brs = breaks(rows, a.match_type ?? null);
  const actionStart = new Map<any, number>();
  for (const r of rows) if (r.phase === "action" && !actionStart.has(r.round ?? null)) actionStart.set(r.round ?? null, r.video_s);
  const ents = entries(fights, items, actionStart, a.plays || []);
  const scored = ents.filter((e) => e.score != null);
  const matchTotal = totals.filter((t) => t.total != null).reduce((s, t) => s + t.total, 0);
  const kills = fights.reduce((s, f) => s + Math.trunc(Number(f.kills || 0)), 0);
  const clean = fights.reduce((s, f) => s + Math.trunc(Number(f.clean_kills || 0)), 0);
  const deaths = fights.filter((f) => f.outcome === "died" || f.outcome === "traded").length;
  const unanswered = fights.filter((f) => f.died_unanswered === true).length;
  const pushes = fights.filter((f) => f.side === "attack" && f.moved_in && f.score != null);
  const informed = pushes.filter((f) => fightChecks(f.reasons).some(([c, p]) => c === "info" && p > 0)).length;
  const wasted = items.filter((u) => u.item === "utility" && u.score < 0).length;
  const utilFirst = fights.filter((f) => fightChecks(f.reasons || "").some(([c, p]) => c === "utility" && p > 0)).length;
  const title = pyTitle((a.map_name || "Match").replaceAll("nighthavenlabs", "Nighthaven Labs"));
  const when = videoDate(a.video);
  const h: string[] = [`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${e_(title)} · match report</title><style>${CSS}</style></head><body><main>`];
  h.push(`<h1>${e_(title)}</h1><div class="sub">${e_(when)}${when ? " · " : ""}${totals.length} rounds</div>`);
  const tiles: [string, string][] = [
    [pts(matchTotal), "match score"], [`${kills}`, `kills · ${clean} clean`], [`${deaths}`, `deaths · ${unanswered} without returning fire`],
    [pushes.length ? `${informed}/${pushes.length}` : "–", "attack pushes with info first"], [`${utilFirst}`, "fights with utility first"], [`${wasted}`, "grenades wasted"],
  ];
  h.push('<div class="tiles">' + tiles.map(([v, k]) => `<div class="card tile"><div class="v">${v}</div><div class="k">${e_(k)}</div></div>`).join("") + "</div>");
  h.push('<h2>Rounds</h2><div class="rounds">');
  for (const t of totals)
    h.push(`<a class="card rnd" href="#r${pyStr(t.round)}" style="text-decoration:none;color:inherit"><div class="n">Round ${pyStr(t.round)}</div><div class="s">${e_(t.side || "?")}</div>${pts(t.total)}</a>`);
  h.push("</div>");
  const best = scored.filter((e) => e.score > 0).sort((x, y) => y.score - x.score).slice(0, 3);
  const worst = scored.filter((e) => e.score < 0).sort((x, y) => x.score - y.score).slice(0, 3);
  const play = (e: any) => {
    const chips = e.checks.filter(([, p]: any) => p).map(([c, p]: any) => `<span class="chip ${p > 0 ? "pos" : "neg"}">${e_(CHECK_NAMES[c] ?? c)} ${signedInt(p)}</span>`).join("");
    const reason = e.checks.filter(([, p]: any) => p).map(([, , t]: any) => t).join("; ") || (e.checks.length ? e.checks[0][2] : "");
    return `<div class="play"${dataT(e.t)}>${pts(e.score)}<div><div>${e_(e.what)}</div><div class="meta">Round ${pyStr(e.round)} · ${clock(e.clock, e.prep)} · ${e_(reason)}</div><div class="chips">${chips}</div></div></div>`;
  };
  h.push(`<h2>Best and worst plays</h2><div class="plays"><div class="card"><h3>Best</h3>${best.map(play).join("") || "<div class=dim>nothing scored above 0</div>"}</div><div class="card"><h3>Worst</h3>${worst.map(play).join("") || "<div class=dim>nothing scored below 0</div>"}</div></div>`);
  const checks = byCheck(ents);
  if (checks.length) {
    const mx = Math.max(...checks.map((c) => Math.abs(c[1]))) || 1;
    h.push('<h2>Where the points came from</h2><div class="card"><table><tr><th>Check</th><th class="num">Points</th><th></th><th class="num">Good</th><th class="num">Bad</th></tr>');
    for (const [c, total, good, bad] of checks) {
      const w = Math.trunc((Math.abs(total) / mx) * 220);
      const col = total > 0 ? "var(--pos)" : total < 0 ? "var(--neg)" : "var(--zero)";
      h.push(`<tr><td>${e_(CHECK_NAMES[c] ?? c)}</td><td class="num">${pts(total)}</td><td><span class="bar" style="width:${Math.max(w, 2)}px;background:${col}"></span></td><td class="num">${good}</td><td class="num">${bad}</td></tr>`);
    }
    h.push("</table></div>");
  }
  const reported = reportRows(a.intel, rows);
  const mark = reported.size ? MARK_REPLAY : "";
  const planClock = (p: any) => (p.phase === "ban" ? "ban phase" : clock(p.clock_s, p.phase === "prep"));
  const roundLines = (rnd: any): [string, number, any][] => {
    const minePlans = plans.filter((p) => pyStr(p.round) === pyStr(rnd));
    const rep = reported.get(pyStr(rnd)) || { events: [] };
    const mine = ents.filter((x) => x.round === rnd);
    const lines: [string, number, any][] = [...mine.map((x): [string, number, any] => ["scan", x.t, x]), ...minePlans.map((p): [string, number, any] => ["plan", Number(p.video_s), p])];
    for (const ev of rep.events) {
      const t = ev.video_s ?? null;
      const own = ((ev.type === "kill" || ev.type === "down") && ev.by_me) || ((ev.type === "kill" || ev.type === "death") && ev.on_me);
      const host = own ? mine.find((x) => t !== null && x.play && x.end != null && x.t - 2 <= t && t <= Number(x.end) + 4) : undefined;
      if (host) (host.confirmed ||= []).push(ev);
      else lines.push(["report", t !== null ? t : 1e9, ev]);
    }
    return lines.sort((x, y) => x[1] - y[1]);
  };
  const chip = (c: string, p: number, txt: string) => `<span class="chip ${p > 0 ? "pos" : p < 0 ? "neg" : "zero"}" title="${e_(c)}">${signedInt(p)} ${e_(txt)}</span>`;
  const render = (lines: [string, number, any][], since: number | null = null) => {
    const into = (t: number) => {
      const d = Math.max(0, Math.trunc(t - since!));
      return `+${mmss(d)}`;
    };
    for (const [kind, t, e] of lines) {
      if (since !== null && kind !== "report") {
        h.push(`<tr class="${kind === "plan" ? "planrow" : ""}"${dataT(t)}><td>${mark}${into(t)}</td><td>` +
          (kind === "plan" ? `⚑ &quot;${e_(e.text || "")}&quot; plan: ${e_(e.kind)}` : `${e_(e.what)}${e.detail ? " · " + e_(e.detail) : ""}`) +
          `</td><td class="num">${kind === "plan" ? "" : pts(e.score)}</td></tr>`);
        continue;
      }
      if (kind === "plan") {
        h.push(`<tr class="planrow"${dataT(e.video_s)}><td>${mark}${planClock(e)}</td><td>⚑ &quot;${e_(e.text || "")}&quot; plan: ${e_(e.kind)}</td><td class="num"></td></tr>`);
        continue;
      }
      if (kind === "report") {
        const me = e.by_me || e.on_me ? " me" : "";
        h.push(`<tr class="rep${me}"${dataT(e.video_s)}><td>${MARK_REPORT}${e_(e.clock || "")}</td><td>${evText(e)}</td><td class="num"></td></tr>`);
        continue;
      }
      const conf = (e.confirmed || []).map((c: any) => `<div class="conf">✓ report: ${evText(c)} <span class="dim">(${e_(c.clock || "")})</span></div>`).join("");
      if (e.score == null) {
        h.push(`<tr class="dim"${dataT(e.t)}><td>${mark}${clock(e.clock, e.prep)}</td><td>${e_(e.what)} · ${e_(e.detail)}${conf}</td><td class="num">–</td></tr>`);
        continue;
      }
      const chips = e.play
        ? stagesOf(e.checks).map(([s, p, cc]) => `<div class="stage"><span class="sname">${e_(STAGE_NAMES[s])} ${pts(p)}</span><div class="chips">${cc.map((c) => chip(...c)).join("")}</div></div>`).join("")
        : `<div class="chips">${e.checks.map((c: any) => chip(c[0], c[1], c[2])).join("")}</div>`;
      h.push(`<tr${dataT(e.t)}><td>${mark}${clock(e.clock, e.prep)}</td><td>${e_(e.what)}${e.detail ? " · " + e_(e.detail) : ""}${chips}${conf}</td><td class="num">${pts(e.score)}</td></tr>`);
    }
  };
  const perRound = new Map<any, [string, number, any][]>(), inBreak = new Map<number, [string, number, any][]>();
  for (const t of totals) {
    perRound.set(t.round, []);
    for (const z of roundLines(t.round)) {
      const b = breakAt(brs, z[1]);
      if (b) {
        if (!inBreak.has(b.before)) inBreak.set(b.before, []);
        inBreak.get(b.before)!.push(z);
      } else perRound.get(t.round)!.push(z);
    }
  }
  h.push("<h2>Round by round</h2>");
  if (reported.size)
    h.push(`<div class="marks"><span>${MARK_REPLAY} Replay: what your recording showed</span><span>${MARK_REPORT} Report: the game's record of the match</span><span class="ok">✓ the report confirms it</span></div>`);
  for (const t of totals) {
    const rnd = t.round;
    const b = brs.find((x) => x.before === rnd);
    if (b) {
      h.push(breakCard(b));
      const got = [...(inBreak.get(rnd) || [])].sort((x, y) => x[1] - y[1]);
      if (got.length) {
        h.push('<table><tr><th>When</th><th>What</th><th class="num">Points</th></tr>');
        render(got, b.start);
        h.push("</table>");
      } else h.push('<div class="dim" style="font-size:13px">Nothing said or read.</div>');
      h.push("</div>");
    }
    const lo = a.loadouts?.get(rnd);
    h.push(`<div class="card" id="r${pyStr(rnd)}" style="margin-bottom:14px"><div class="rhead"><h3>Round ${pyStr(rnd)}</h3><span class="dim">${e_(t.side || "?")}${lo ? " · " + e_(loTxt(lo)) : ""}</span>${pts(t.total)}</div>`);
    const team = a.lineups?.get(rnd);
    if (team && team.length) h.push(`<div class="dim" style="font-size:13px;margin:-4px 0 8px">Team: ${e_(teamTxt(team))}</div>`);
    const foes = a.enemies?.get(rnd);
    if (foes && foes.some(Boolean)) h.push(`<div class="dim" style="font-size:13px;margin:-4px 0 8px">Enemies seen: ${e_(namesTxt(foes))}</div>`);
    h.push(timeline(rnd, rows, events, fights, brs));
    const minePlans = plans.filter((p) => pyStr(p.round) === pyStr(rnd));
    if (minePlans.length) h.push('<div class="plan">⚑ Round plan: ' + minePlans.map((p) => `<b>${e_(p.kind)}</b> <span class="dim">(${e_(planClock(p))})</span>`).join(" · ") + "</div>");
    h.push('<table><tr><th>Clock</th><th>What</th><th class="num">Points</th></tr>');
    render(perRound.get(rnd)!);
    h.push("</table></div>");
  }
  h.push('<div class="legend"><span>● fight (colour = score, size = how much; dashed = not scored)</span><span>✕ your death / drone destroyed</span><span>▬ drone or camera</span><span>◆ secondary gadget</span><span>△ unique gadget</span><span>○ Lion scan</span></div>');
  const na = fights.filter((f) => f.score == null).length;
  h.push(`<div class="foot">Read from the HUD of one player's recording. ${na} of ${fights.length} fights weren't scored (no contact, or a drone/camera shot). Utility checks need the loadout; gadget categories are a draft; player motion (holds) is a prototype. Generated by R6 Playbook.</div>`);
  h.push(`</main><script>${JUMP_JS}</script></body></html>`);
  return h.join("");
}
