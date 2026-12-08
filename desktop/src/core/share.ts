/**
 * Share a match: a small report of the rounds and plays the player picks, laid out for a phone
 * (docs/plan_share.md). One picture per round, plus a summary when there's more than one round,
 * so each one stays readable when it's sent in a text.
 *
 * Built from what the match page already has (api/routes/matchDetail.ts) and the scan's events
 * (kills, deaths, players alive, the plant) and frames (enemy operators revealed on the HUD).
 * Nobody else's name is in it: players are "you", "a teammate" or their operator.
 */

export interface ShareSel {
  rounds: string[]; // whole rounds
  plays: string[]; // "round:play" for plays picked on their own
  pics: boolean; // a still from the recording for each play
  gifs: boolean; // a GIF of each play, saved next to the pictures (on unless gifs=0)
}

export interface Reason { label: string; pts: number | null; text: string }
export interface SharePlay { id: string; play: string; clock: string; t: number | null; end: number | null; room: string; outcome: string; kills: number; score: number | null; reasons: Reason[] }
export interface ShareRound {
  round: string; side: string | null; won: boolean | null; score: number[] | null; operator: string | null; team: string[]; enemies: string[];
  plant: string | null; plantNumbers: string | null; kills: number | null; died: boolean | null; total: number | null;
  timeline: { clock: string; kind: string; text: string; note: string }[]; plays: SharePlay[];
}
export interface ShareData { id: number; map: string; played: string | null; won: boolean | null; final: any; queue: string | null; video: boolean; rounds: ShareRound[] }

/** Text saved as UTF-8 but read as Latin-1 ("CapitÃ£o"): back to what it was ("Capitão"). */
export function unmangle(s: string): string {
  if (!/[ÃÂ][\u0080-ÿ]/.test(s)) return s;
  try {
    const out = Buffer.from(s, "latin1").toString("utf8");
    return out.includes("�") ? s : out;
  } catch {
    return s;
  }
}

export const clock = (c: any): string => {
  const n = Number.parseFloat(String(c ?? ""));
  if (!Number.isFinite(n)) return "";
  const s = Math.trunc(n);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};
const num = (v: any): number | null => (v == null || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
const title = (s: string) => s.replace(/\b\p{L}/gu, (c) => c.toUpperCase());

/** "info -3: entered … ; utility +2: …" -> its parts. */
export function reasons(text: string | null | undefined): Reason[] {
  return String(text || "")
    .split(";")
    .map((x) => x.trim())
    .filter(Boolean)
    .map((x) => {
      const m = /^([a-z_ ]+?)\s*([+-]\d+(?:\.\d+)?)?\s*:\s*(.*)$/i.exec(x);
      if (!m) return { label: "", pts: null, text: x };
      return { label: m[1].replace(/_/g, " "), pts: m[2] == null ? null : Number(m[2]), text: m[3] };
    });
}

/** The enemy operators revealed on the HUD in each round: per slot, the name read most often. */
export function enemyOps(frames: any[]): Map<string, string[]> {
  const by = new Map<string, Map<string, number>[]>();
  for (const f of frames) {
    if (!f.enemy_ops || !f.round) continue;
    if (!by.has(f.round)) by.set(f.round, [0, 1, 2, 3, 4].map(() => new Map()));
    const slots = by.get(f.round)!;
    String(f.enemy_ops).split(",").slice(0, 5).forEach((o, i) => {
      if (o) slots[i].set(o, (slots[i].get(o) || 0) + 1);
    });
  }
  const out = new Map<string, string[]>();
  for (const [r, slots] of by) {
    const names: string[] = [];
    for (const s of slots) {
      const best = [...s.entries()].sort((a, b) => b[1] - a[1])[0];
      if (best && best[1] >= 10 && !names.includes(title(best[0]))) names.push(title(best[0]));
    }
    out.set(r, names);
  }
  return out;
}

/** What happened in a round, from the scan's events: players going down, your kills and death, the plant. */
export function timeline(events: any[], round: string): { rows: ShareRound["timeline"]; plant: string | null; plantNumbers: string | null } {
  const rows: ShareRound["timeline"] = [];
  let us = 5, them = 5, plant: string | null = null, plantNumbers: string | null = null;
  const killer = events.find((e) => e.round === round && e.event === "killer")?.detail;
  for (const e of events) {
    if (e.round !== round || e.phase !== "action") continue;
    const c = clock(e.clock_s) || (plant ? "after plant" : ""), left = /(\d) alive/.exec(e.detail || "");
    if (e.event === "enemy_down" && left) {
      them = +left[1];
      rows.push({ clock: c, kind: "enemy", text: "Enemy down", note: `${them} ${them === 1 ? "enemy" : "enemies"} left` });
    } else if (e.event === "ally_down" && left) {
      us = +left[1];
      rows.push({ clock: c, kind: "ally", text: "Teammate down", note: `${us} of you left` });
    } else if (e.event === "popup" && e.detail === "Kill") {
      const last = rows[rows.length - 1];
      if (last && last.kind === "enemy" && !last.text.includes("your")) {
        last.text = "Enemy down: your kill";
        last.kind = "mine";
      } else rows.push({ clock: c, kind: "mine", text: "Your kill", note: "" });
    } else if (e.event === "death") {
      rows.push({ clock: c, kind: "ally", text: "You died", note: killer ? `to ${title(killer)}` : "" });
    } else if (e.event === "plant" && !plant) {
      plant = clock(e.clock_s) || "?";
      plantNumbers = `${us}v${them}`;
      rows.push({ clock: plant, kind: "plant", text: "Defuser planted", note: "" });
    } else if (e.event === "defuse") {
      rows.push({ clock: c, kind: "plant", text: "Defuser disabled", note: "" });
    }
  }
  return { rows, plant, plantNumbers };
}

/** The share report's data for a match page (matchDetail's output) and its scan files. */
export function shareData(d: any, events: any[], frames: any[], playsCsv: any[]): ShareData {
  const ops = enemyOps(frames);
  const replay = new Map<string, any>((d.replay || []).map((r: any) => [String(r.round), r]));
  const list = new Map<string, any>((d.playlist || []).filter((r: any) => !r.break).map((r: any) => [String(r.round), r]));
  const rounds: ShareRound[] = (d.rounds || []).map((r: any) => {
    const n = String(r.round), rep = replay.get(n) || {}, pl = list.get(n) || {}, tl = timeline(events, n);
    const plays = playsCsv
      .filter((p) => String(p.round) === n && p.score !== "" && p.score != null)
      .map((p) => ({
        id: `${n}:${p.play}`, play: String(p.play), clock: clock(p.clock) || "after plant", t: num(p.fight_start_s) ?? num(p.start_s), end: num(p.fight_end_s) ?? num(p.end_s),
        room: String(p.room || ""), outcome: String(p.outcome || ""), kills: Number(p.kills) || 0, score: p.score === "" ? null : Number(p.score), reasons: reasons(p.reasons),
      }));
    return {
      round: n, side: r.side ?? rep.side ?? null, won: rep.won ?? r.won ?? null, score: rep.score_after ?? null,
      operator: rep.my_operator ? unmangle(rep.my_operator) : null, team: (rep.team_operators || []).map(unmangle),
      enemies: (rep.enemy_operators || []).length ? rep.enemy_operators.map(unmangle) : ops.get(n) || [],
      plant: tl.plant, plantNumbers: tl.plantNumbers, kills: pl.me?.kills ?? null, died: pl.me?.died ?? null, total: r.total ?? null,
      timeline: tl.rows, plays,
    };
  });
  return { id: d.id, map: d.map, played: d.played ?? null, won: d.result?.won ?? null, final: d.result?.final ?? null, queue: d.result?.match_type ?? null, video: Boolean(d.video), rounds };
}

/** ?r=4,8&p=4:2&pics=1 -> the selection. */
export function parseSel(q: { get(k: string): string | null }): ShareSel {
  const list = (k: string) => (q.get(k) || "").split(",").map((x) => x.trim()).filter((x) => /^[\w-]+(:[\w-]+)?$/.test(x));
  return { rounds: list("r"), plays: list("p"), pics: q.get("pics") === "1", gifs: q.get("gifs") !== "0" };
}

/** The rounds in the report, each with the plays it shows and whether it's the whole round. */
export function picked(data: ShareData, sel: ShareSel): { r: ShareRound; whole: boolean; plays: SharePlay[] }[] {
  return data.rounds
    .map((r) => {
      const whole = sel.rounds.includes(r.round);
      const plays = r.plays.filter((p) => sel.plays.includes(p.id));
      return { r, whole, plays: whole && !plays.length ? r.plays : plays };
    })
    .filter((x) => x.whole || x.plays.length);
}

/** How many pictures the report makes: one per round, and a summary first when there's more than one. */
export function partCount(data: ShareData, sel: ShareSel): number {
  const n = picked(data, sel).length;
  return n > 1 ? n + 1 : n;
}

const E = (s: any) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" } as any)[c]);
const P = (n: number | null) => (n == null ? "–" : `${n > 0 ? "+" : ""}${n}`);
const WL = (w: boolean | null) => (w == null ? "" : `<span class="res ${w ? "w" : "l"}">${w ? "WON" : "LOST"}</span>`);
const SIDE = (s: string | null) => (s === "defense" ? "Defence" : s === "attack" ? "Attack" : "");
function day(played: string | null): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(played || ""); // the local date it was played: no time zone shift
  if (!m) return "";
  const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][+m[2] - 1];
  return mon ? `${+m[3]} ${mon} ${m[1]}` : "";
}
const matchLine = (d: ShareData) =>
  [d.map, day(d.played), d.queue, d.won == null ? "" : d.won ? "won" : "lost"].filter(Boolean).join(" · ") + (d.final && d.final.length === 2 ? ` ${d.final.join("–")}` : "");

function playHtml(d: ShareData, p: SharePlay, pics: boolean): string {
  const pic = pics && d.video && p.t != null ? `<img class="pic" src="/thumb/${d.id}/${Math.max(0, p.t).toFixed(1)}" alt="" onerror="this.remove()">` : "";
  const why = p.reasons
    .map((x) => `<li><b class="${x.pts == null ? "" : x.pts > 0 ? "pos" : x.pts < 0 ? "neg" : ""}">${x.pts == null ? "" : P(x.pts)}</b><span><i>${E(x.label.charAt(0).toUpperCase() + x.label.slice(1))}</i> ${E(x.text)}</span></li>`)
    .join("");
  return `<div class="play">${pic}<div class="ph"><span class="ck">${E(p.clock)}</span><b>${E(title(p.outcome))}${p.kills ? ` · ${p.kills} kill${p.kills > 1 ? "s" : ""}` : ""}</b><span class="pts ${!p.score ? "" : p.score > 0 ? "pos" : "neg"}">${P(p.score)}</span></div>
<div class="room">${E(p.room)}</div>${why ? `<ul>${why}</ul>` : ""}</div>`;
}

function roundHtml(d: ShareData, x: { r: ShareRound; whole: boolean; plays: SharePlay[] }, sel: ShareSel, head: boolean): string {
  const r = x.r;
  const team = r.team.map((o) => `<span class="op${o === r.operator ? " me" : ""}">${E(o)}</span>`).join("");
  const enemy = r.enemies.map((o) => `<span class="op en">${E(o)}</span>`).join("");
  const facts = [
    ["Result", r.won == null ? "" : `${r.won ? "Won" : "Lost"}${r.score ? `, ${r.score.join("–")}` : ""}`],
    ["Plant", r.plant ? `${r.plant}${r.plantNumbers ? ` · ${r.plantNumbers}` : ""}` : "no plant"],
    ["You", r.kills == null ? "" : `${r.kills} kill${r.kills === 1 ? "" : "s"}, ${r.died ? "died" : "alive"}`],
    ["Play score", r.total == null ? "" : P(r.total)],
  ].filter(([, v]) => v);
  const tl = r.timeline.map((t) => `<tr class="${t.kind}"><td>${E(t.clock)}</td><td>${E(t.text)}</td><td>${E(t.note)}</td></tr>`).join("");
  return `<section>${head ? `<p class="match">${E(matchLine(d))}</p>` : ""}<div class="top"><h2>Round ${E(r.round)}</h2>${WL(r.won)}</div>
<p class="sub">${[SIDE(r.side), r.operator].filter(Boolean).map(E).join(" · ")}</p>
${team ? `<small class="lbl">Your team</small><div class="ops">${team}</div>` : ""}${enemy ? `<small class="lbl">Enemies seen</small><div class="ops">${enemy}</div>` : ""}
${x.whole ? `<div class="facts">${facts.map(([k, v]) => `<div><small>${k}</small><b>${E(v)}</b></div>`).join("")}</div>` : ""}
${x.whole && tl ? `<h3>What happened</h3><table>${tl}</table>` : ""}
${x.plays.length ? `<h3>${x.whole ? "Your plays" : x.plays.length > 1 ? "Plays" : "Play"}</h3>${x.plays.map((p) => playHtml(d, p, sel.pics)).join("")}` : ""}</section>`;
}

function summaryHtml(d: ShareData, all: ReturnType<typeof picked>): string {
  const cards = all
    .map(({ r, whole, plays }) => `<div class="card"><div class="top"><b>Round ${E(r.round)}${r.operator ? ` · ${E(r.operator)}` : ""}</b>${WL(r.won)}</div>
<p>${[SIDE(r.side), r.plant ? `plant at <b>${E(r.plant)}</b>${r.plantNumbers ? `, <b>${E(r.plantNumbers)}</b>` : ""}` : "", r.kills == null ? "" : `you: <b>${r.kills}K, ${r.died ? "died" : "alive"}</b>`].filter(Boolean).join(" · ")}</p>
${r.enemies.length ? `<p>Vs ${r.enemies.map(E).join(", ")}</p>` : ""}${!whole ? `<p>${plays.length} play${plays.length > 1 ? "s" : ""}</p>` : ""}</div>`)
    .join("");
  return `<section class="bare"><h1>${E(d.map)}</h1><p class="match">${E(matchLine(d).split(" · ").slice(1).join(" · "))}</p>${cards}</section>`;
}

/** The report's page: every picture stacked (part null), or just one of them. */
export function shareHtml(d: ShareData, sel: ShareSel, part: number | null = null): string {
  const all = picked(d, sel);
  const parts: string[] = [];
  if (all.length > 1) parts.push(summaryHtml(d, all));
  all.forEach((x) => parts.push(roundHtml(d, x, sel, all.length === 1)));
  const body = part == null ? parts.join("") : parts[part] ?? "";
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>${E(d.map)}: shared from R6 Playbook</title><style>${CSS}</style></head>
<body><main>${body || '<p class="sub">Pick a round or a play to share.</p>'}<p class="foot">R6 Playbook</p></main></body></html>`;
}

const CSS = `:root{color-scheme:dark}body{margin:0;background:#0c0e12;color:#e8ecf2;font:15px/1.4 'Segoe UI',system-ui,sans-serif}main{width:400px;padding:14px 12px 10px;box-sizing:border-box}
h1{font-size:24px;margin:4px 0 2px;line-height:1.2}h2{margin:0;font-size:22px}.match{color:#8b95a5;margin:0 0 10px;font-size:13.5px}.sub{color:#8b95a5;margin:2px 0 4px;font-size:13.5px}
h3{font-size:11.5px;text-transform:uppercase;letter-spacing:.08em;color:#8b95a5;margin:16px 0 6px}
section{background:#13171d;border:1px solid #232a34;border-radius:14px;padding:14px 14px 16px;margin-bottom:12px}section.bare{background:none;border:0;padding:0}
.top{display:flex;align-items:center;justify-content:space-between;gap:8px}
.res{font-weight:700;letter-spacing:.08em;padding:3px 10px;border-radius:6px;font-size:12px}.res.w{background:rgba(80,200,120,.15);color:#5fd38a}.res.l{background:rgba(255,90,90,.15);color:#ff6b6b}
.lbl,.facts small{display:block;color:#8b95a5;font-size:10.5px;text-transform:uppercase;letter-spacing:.07em;margin:8px 0 4px}
.op{display:inline-block;padding:2px 8px;border-radius:6px;background:rgba(255,159,67,.12);color:#ffb067;margin:0 4px 4px 0;font-size:13.5px}.op.me{background:#ff9f43;color:#1a1206;font-weight:700}.op.en{background:rgba(90,169,255,.12);color:#7cb8ff}
.facts{display:grid;grid-template-columns:1fr 1fr;gap:2px 12px;margin-top:8px;background:#0f1318;border-radius:10px;padding:2px 12px 10px}.facts b{font-size:15.5px}
table{border-collapse:collapse;width:100%;font-size:14px}td{padding:4px 8px 4px 0;border-bottom:1px solid #1d232c}td:first-child{color:#8b95a5;font-variant-numeric:tabular-nums;white-space:nowrap;width:74px}td:last-child{padding-right:0}
tr.enemy td:nth-child(2){color:#7cb8ff}tr.ally td:nth-child(2){color:#ff8080}tr.mine td:nth-child(2){color:#5fd38a;font-weight:600}tr.plant td{color:#ffb547;font-weight:700}
.play{background:#0f1318;border-radius:10px;padding:10px 12px;margin-bottom:8px}.play .pic{width:100%;border-radius:7px;display:block;margin-bottom:8px}
.ph{display:flex;align-items:baseline;gap:8px}.ph .ck{color:#8b95a5;font-variant-numeric:tabular-nums}.ph b{flex:1}.pts{font-weight:700;font-variant-numeric:tabular-nums}
.pos{color:#5fd38a}.neg{color:#ff6b6b}.room{color:#8b95a5;font-size:13px;margin-top:1px}
.play ul{list-style:none;margin:6px 0 0;padding:0;font-size:13px}.play li{display:flex;gap:8px;padding:2px 0}.play li b{width:24px;flex:none;text-align:right;font-variant-numeric:tabular-nums}.play li i{font-style:normal;color:#8b95a5}
.card{background:#13171d;border:1px solid #232a34;border-radius:12px;padding:10px 12px;margin-bottom:8px}.card .top b{font-size:16px}.card p{margin:3px 0 0;color:#8b95a5;font-size:13.5px}.card p b{color:#e8ecf2;font-weight:600}
.foot{color:#4d5664;font-size:11px;text-align:right;margin:4px 2px 0;letter-spacing:.05em}`;
