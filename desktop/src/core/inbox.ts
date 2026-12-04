/**
 * The play inbox (a port of r6playbook/inbox.py): a strategy guide (a link, or pasted text such as a
 * YouTube transcript) turned into draft plays with the Claude API, for you or the IGL to check before
 * they join a playbook. Kept: the source's title and link, the drafts and what happened to each, the
 * cost. Never the guide's text: it's sent to Claude once and dropped. The API key comes from
 * ANTHROPIC_API_KEY (also read from the Windows user environment) and is never written anywhere.
 */
import Anthropic from "@anthropic-ai/sdk";
import { execFileSync } from "child_process";
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { UserError } from "./errors";
import { readJson } from "./files";
import { MAP_NAMES } from "./maps";
import * as playbook from "./playbook";
import { isoLocal, pyRound, pySlice } from "./py";

export const MODEL = "claude-opus-5-5";
export const MAX_TEXT = 120_000, MIN_TEXT = 200, FETCH_BYTES = 3_000_000, MARK_S = 30;
const PRICE_IN = 4.0, PRICE_OUT = 20.0; // $ per million tokens (claude-opus-5-5)

// ---- the API key --------------------------------------------------------------------------------

let regKey: string | null | undefined;
/** ANTHROPIC_API_KEY from this process, else from the Windows user environment (set without a restart). */
export function apiKey(): string | null {
  if (process.env.ANTHROPIC_API_KEY) return process.env.ANTHROPIC_API_KEY;
  if (process.platform !== "win32") return null;
  if (regKey === undefined) {
    try {
      const out = execFileSync("reg", ["query", "HKCU\\Environment", "/v", "ANTHROPIC_API_KEY"], { encoding: "utf8", windowsHide: true });
      regKey = /ANTHROPIC_API_KEY\s+REG_\w+\s+(\S+)/.exec(out)?.[1] || null;
    } catch {
      regKey = null;
    }
    setTimeout(() => (regKey = undefined), 60_000); // look again later: it can be set while the app runs
  }
  return regKey;
}

// ---- reading a guide ----------------------------------------------------------------------------

const SKIP = new Set(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "iframe"]);
const BLOCK = new Set(["p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "br", "tr", "section", "article", "blockquote"]);
const ENTITIES: Record<string, string> = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " ", rsquo: "’", lsquo: "‘", rdquo: "”", ldquo: "“", hellip: "…", mdash: "—", ndash: "–" };
export const unescape = (s: string) =>
  s.replace(/&(#x[0-9a-f]+|#\d+|[a-z]+);?/gi, (m, e: string) => {
    if (e[0] === "#") {
      const n = e[1] === "x" || e[1] === "X" ? parseInt(e.slice(2), 16) : parseInt(e.slice(1), 10);
      return Number.isFinite(n) && n > 0 && n <= 0x10ffff ? String.fromCodePoint(n) : m;
    }
    return ENTITIES[e.toLowerCase()] ?? m;
  });

/** (title, text) of an HTML page: no scripts, styles, menus or footers; block tags break lines. */
export function pageText(raw: string): [string, string] {
  const out: string[] = [];
  let skip = 0, inTitle = false, title = "";
  const re = /<!--[\s\S]*?-->|<(\/?)([a-zA-Z][\w:-]*)\b[^>]*?(\/?)>|([^<]+|<)/g;
  for (let m: RegExpExecArray | null; (m = re.exec(raw)); ) {
    if (m[4] !== undefined) {
      const data = unescape(m[4]);
      if (inTitle) title += data;
      else if (!skip) out.push(data);
      continue;
    }
    if (!m[2]) continue;
    const tag = m[2].toLowerCase(), end = m[1] === "/";
    if (!end) {
      if (SKIP.has(tag)) skip++;
      if (tag === "title") inTitle = true;
      if (BLOCK.has(tag)) out.push("\n");
      if (m[3] === "/") {
        if (SKIP.has(tag) && skip) skip--;
        if (tag === "title") inTitle = false;
        if (BLOCK.has(tag)) out.push("\n");
      }
    } else {
      if (SKIP.has(tag) && skip) skip--;
      if (tag === "title") inTitle = false;
      if (BLOCK.has(tag)) out.push("\n");
    }
  }
  let text = out.join("").replace(/[ \t\r\f\v]+/g, " ");
  text = text.split("\n").map((l) => l.trim()).join("\n").replace(/\n{3,}/g, "\n\n").trim();
  return [title.trim(), text];
}

/** (title, text) of a guide's page. Pages that need a browser or block apps don't work. */
export async function fetchPage(url: string): Promise<[string, string]> {
  if (!/^https?:\/\//.test(url || "")) throw new UserError("the link must start with http:// or https://");
  let r: Response;
  try {
    r = await fetch(url, { headers: { "User-Agent": "Mozilla/5.0 (R6 Playbook play inbox)", Accept: "text/html,text/plain" }, signal: AbortSignal.timeout(30_000) });
  } catch (e: any) {
    throw new UserError(`couldn't open the page (${e?.cause?.code || e?.message || e})`);
  }
  if (!r.ok) throw new UserError(`the page answered ${r.status}: copy the guide's text and paste it instead`);
  const raw = Buffer.from(await r.arrayBuffer()).subarray(0, FETCH_BYTES);
  const ctype = (r.headers.get("content-type") || "").toLowerCase();
  const charset = /charset=([\w-]+)/.exec(ctype)?.[1] || "utf-8";
  let body: string;
  try {
    body = new TextDecoder(charset).decode(raw);
  } catch {
    body = new TextDecoder("utf-8").decode(raw);
  }
  if (ctype.split(";")[0].trim() === "text/plain") return ["", body];
  return pageText(body);
}

// ---- YouTube videos -----------------------------------------------------------------------------

const YT = /^https?:\/\/(?:www\.|m\.|music\.)?(?:youtube\.com\/(?:watch\?(?:[^#]*&)?v=|shorts\/|live\/|embed\/)|youtu\.be\/)([\w-]{11})/;
const TS = /^(?:(\d{1,2}):)?(\d{1,2}):(\d{2})(?:\s+(.*))?$/;
const NOISE = /^(?:\d+\s+(?:hours?|minutes?|seconds?)(?:,\s*\d+\s+(?:hours?|minutes?|seconds?))*|\[[^\]]{1,30}\]|transcript|search in video|chapters?|sync to video time)$/i;
export const YT_HOW =
  "For a YouTube video, paste its transcript too: on the video press ...more, then Show transcript, select all of it and copy. The app doesn't download captions itself.";

export const youtubeId = (url: string | null | undefined) => YT.exec((url || "").trim())?.[1] ?? null;

/** The video's title and channel from YouTube's public oEmbed, or "" when it can't be had. */
export async function youtubeTitle(vid: string): Promise<string> {
  const q = encodeURIComponent(`https://www.youtube.com/watch?v=${vid}`);
  try {
    const r = await fetch(`https://www.youtube.com/oembed?format=json&url=${q}`, { signal: AbortSignal.timeout(15_000) });
    if (!r.ok) return "";
    const d: any = await r.json();
    const t = String(d.title || "").trim(), a = String(d.author_name || "").trim();
    return t && a ? `${t} (${a})` : t;
  } catch {
    return "";
  }
}

const secs = (h: any, m: any, s: any) => Number(h || 0) * 3600 + Number(m) * 60 + Number(s);
export const mss = (t: number) => (t >= 3600 ? `${Math.floor(t / 3600)}:${String(Math.floor(t / 60) % 60).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}` : `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`);
const lines = (s: string) => s.split(/\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/);

/** A transcript copied from YouTube's panel as [(seconds, words)], or null when it isn't one. */
export function parseTranscript(text: string): [number, string][] | null {
  const ls = lines(text || "").map((l) => l.trim()).filter(Boolean);
  const ms = ls.map((l) => TS.exec(l));
  const stamps = ms.filter(Boolean).length;
  if (stamps < 5 || stamps < 0.2 * ls.length) return null;
  const above = ms.filter((m) => m && !m[4]).length > stamps / 2;
  const out: [number, string][] = [];
  let t = 0, fresh = false;
  ls.forEach((ln0, i) => {
    let ln = ln0;
    const m = ms[i];
    if (m) {
      t = secs(m[1], m[2], m[3]);
      ln = (m[4] || "").trim();
      fresh = !ln;
      if (!ln) return;
    } else if (!(above && fresh) || NOISE.test(ln)) return;
    else fresh = false;
    ln = ln.replace(/\[(?:music|applause|laughter|__)\]/gi, "").trim();
    if (ln) out.push([t, ln]);
  });
  return out.length ? out : null;
}

/** The spoken words as running text, with a [m:ss] marker at least every MARK_S seconds. */
export function transcriptText(segs: [number, string][]): string {
  const parts: string[] = [];
  let last: number | null = null;
  for (const [t, words] of segs) {
    if (last === null || t - last >= MARK_S) {
      parts.push(`\n[${mss(t)}] `);
      last = t;
    }
    parts.push(words + " ");
  }
  return parts.join("").replace(/ +/g, " ").trim();
}

export function atSeconds(v: any): number | null {
  const m = TS.exec(String(v || "").trim().replace(/^\[+|\]+$/g, ""));
  return m && !m[4] ? secs(m[1], m[2], m[3]) : null;
}
export const momentUrl = (vid: string, t: number | null) => `https://www.youtube.com/watch?v=${vid}` + (t ? `&t=${t}s` : "");

// ---- asking Claude ------------------------------------------------------------------------------

export function schema(): any {
  const play = {
    type: "object", additionalProperties: false, required: ["name", "side", "map", "site", "kind", "summary", "steps", "operators", "aliases", "at"],
    properties: {
      name: { type: "string", description: "short play name a team would say, max 60 characters" },
      side: { type: "string", enum: [...playbook.SIDES] },
      map: { type: "string", description: "one of the maps listed, or empty if the play works on any map" },
      site: { type: "string", description: "one of that map's sites as listed, or empty" },
      kind: { type: "string", enum: [...playbook.KINDS] },
      summary: { type: "string", description: "one or two sentences, in your own words" },
      steps: { type: "array", items: { type: "string" }, description: "2 to 8 short steps, own words" },
      operators: { type: "array", items: { type: "string" } },
      aliases: { type: "array", items: { type: "string" }, description: "1 to 3 short phrases a player might say to call it" },
      at: { type: "string", description: "for a video transcript: the [m:ss] marker where the play starts being explained, as m:ss; otherwise empty" },
    },
  };
  return {
    type: "object", additionalProperties: false, required: ["plays", "skipped"],
    properties: { plays: { type: "array", items: play }, skipped: { type: "string", description: "one sentence on what in the guide wasn't a concrete play" } },
  };
}

export const SYSTEM = `You turn Rainbow Six Siege strategy guides into plays for a squad's playbook.

A play is something a team can call before a round and run: a site hit, a defensive setup, a retake, a
utility plan, a tempo. Only extract plays the guide actually describes with enough detail to run; leave
out general advice (aim, crosshair placement, "communicate more"). If the guide has no concrete plays,
return an empty list.

Rules:
- Write every summary and step in your own words, short and direct, as an IGL would explain it. Never
  copy sentences from the guide.
- map must be exactly one of the map names given, or empty if the play isn't tied to a map.
- site must be exactly one of that map's sites as given, or empty. Match the guide's room names to the
  site that contains them.
- side: attack or defense; "any" only if it truly works on both.
- operators: the operators the play depends on, by their in-game names.
- Prefer fewer, solid plays over many thin ones; at most 10.
- at: empty, unless the guide is a video transcript (see below).

A video transcript is speech, often from automatic captions: no punctuation, filler words, and
operator, gadget, map and room names misheard ("tea pot" for "Thatcher's EMP", "male" for "Maestro").
Work out the real names from context and use them. It carries [m:ss] markers; for each play, give in
"at" the marker closest before the point where the speaker starts explaining it.`;

/** Python's json.dumps(x, ensure_ascii=False): ", " and ": " between items. */
const pyDumps = (x: any): string =>
  Array.isArray(x) ? `[${x.map(pyDumps).join(", ")}]` : x && typeof x === "object" ? `{${Object.entries(x).map(([k, v]) => `${JSON.stringify(k)}: ${pyDumps(v)}`).join(", ")}}` : JSON.stringify(x);

export function prompt(text: string, title: string, mapHint: string | null, video = false): string {
  const sites: Record<string, string[]> = {};
  for (const m of MAP_NAMES) {
    const s = playbook.sites(m);
    if (s.length) sites[m] = s;
  }
  const hint = mapHint ? `The guide is about ${mapHint}.\n` : "";
  const kind = video ? "This guide is a video transcript.\n" : "";
  return `Maps and their sites (use these exact names):\n${pyDumps(sites)}\n\n${hint}${kind}Guide title: ${title || "(none)"}\n\n<guide>\n${text}\n</guide>`;
}

export type Ask = (text: string, title: string, mapHint: string | null, video?: boolean) => Promise<any>;

/** Claude's drafts for a guide: {plays, skipped, usage, model}. */
export const askClaude: Ask = async (text, title, mapHint, video = false) => {
  const key = apiKey();
  if (!key) throw new UserError("set ANTHROPIC_API_KEY first (platform.claude.com, API keys)");
  const client = new Anthropic({ apiKey: key });
  let resp: any;
  try {
    // long guides: stream, then take the finished message (no HTTP timeout on a long answer)
    resp = await client.beta.messages
      .stream({
        model: MODEL, max_tokens: 16000, betas: ["server-side-fallback-2026-07-01"], fallbacks: "default",
        output_config: { effort: "medium", format: { type: "json_schema", schema: schema() } }, system: SYSTEM,
        messages: [{ role: "user", content: prompt(text, title, mapHint, video) }],
      } as any)
      .finalMessage();
  } catch (e) {
    if (e instanceof Anthropic.AuthenticationError) throw new UserError("the API key was refused: check ANTHROPIC_API_KEY");
    if (e instanceof Anthropic.RateLimitError) throw new UserError("rate limited by the API: try again in a minute");
    if (e instanceof Anthropic.APIConnectionError) throw new UserError("couldn't reach the API: check the internet connection");
    if (e instanceof Anthropic.APIError) throw new UserError(`the API answered ${e.status}: ${e.message}`);
    throw e;
  }
  if (resp.stop_reason === "refusal") throw new UserError("Claude declined to read this guide");
  if (resp.stop_reason === "max_tokens") throw new UserError("the answer was cut off: try a shorter part of the guide");
  const raw = (resp.content || []).find((b: any) => b.type === "text")?.text || "";
  let data: any;
  try {
    data = JSON.parse(raw);
  } catch {
    throw new UserError("Claude's answer wasn't readable: try again");
  }
  const u = resp.usage;
  return { ...data, model: resp.model, usage: { input: u.input_tokens, output: u.output_tokens, cost: pyRound((u.input_tokens * PRICE_IN + u.output_tokens * PRICE_OUT) / 1e6, 4) } };
};

// ---- drafts -------------------------------------------------------------------------------------

/** A draft as a playbook play, or null; a map or site Claude got wrong is emptied, not refused. */
export function cleanDraft(p0: any, source: any): any | null {
  const p = { ...p0 };
  if (!MAP_NAMES.includes(p.map)) [p.map, p.site] = ["", ""];
  else if (p.site && !playbook.sites(p.map).includes(p.site)) p.site = "";
  if (!playbook.KINDS.includes(p.kind)) p.kind = "site / hit";
  let q: any;
  try {
    q = playbook.cleanPlay({ ...p, id: "" });
  } catch (e) {
    if (e instanceof UserError) return null;
    throw e;
  }
  q.operators = (p.operators || []).filter((o: any) => String(o).trim()).map((o: any) => playbook.cleanText(o, 24)).slice(0, 8);
  q.source = source;
  return q;
}

const read = (store: string): any => {
  const d = readJson<any>(store, null);
  return d && typeof d === "object" && Array.isArray(d.items) ? d : { items: [] };
};
function write(store: string, data: any): void {
  fs.mkdirSync(path.dirname(store), { recursive: true });
  const tmp = store.replace(/\.[^.\\/]*$/, "") + ".tmp";
  fs.writeFileSync(tmp, JSON.stringify(data, null, 1), "utf8");
  fs.renameSync(tmp, store);
}

export const items = (store: string): any[] => read(store).items;

/** A new inbox item, "working" until its drafts come back. */
export function start(store: string, title: string, url: string | null): any {
  const item = {
    id: "i-" + crypto.randomBytes(4).toString("hex"), title: pySlice(title || url || "Pasted guide", 120), url: url || null, status: "working", error: null,
    created: isoLocal(new Date()), drafts: [], skipped: "", usage: null,
  };
  const d = read(store);
  d.items.unshift(item);
  write(store, d);
  return item;
}

function update(store: string, id: string, kw: any): any {
  const d = read(store);
  const it = d.items.find((x: any) => x.id === id);
  if (!it) throw new UserError("no such inbox item");
  Object.assign(it, kw);
  write(store, d);
  return it;
}

/** Fetch (for a link), ask Claude and store the drafts. Errors are kept on the item. */
export async function run(store: string, id: string, text: string | null, url: string | null, mapHint: string | null, ask: Ask = askClaude): Promise<any> {
  try {
    let title = "";
    const vid = youtubeId(url);
    if (vid && !(text || "").trim()) throw new UserError(YT_HOW);
    if (vid) title = (await youtubeTitle(vid)) || "YouTube video";
    else if (url && !text) [title, text] = await fetchPage(url);
    const segs = parseTranscript(text || "");
    if (segs) text = transcriptText(segs);
    text = (text || "").trim();
    if (Array.from(text).length < MIN_TEXT) throw new UserError("there's too little text to read: paste the guide itself");
    const cut = Array.from(text).length > MAX_TEXT;
    const sent = pySlice(text, MAX_TEXT);
    const got = segs ? await ask(sent, title, mapHint, true) : await ask(sent, title, mapHint);
    const drafts: any[] = [];
    for (const p of got.plays || []) {
      const t = segs ? atSeconds(p.at) : null;
      const source = vid
        ? { title: t !== null ? `${title} · ${mss(t)}` : title, url: momentUrl(vid, t) }
        : { title: t !== null ? (title ? `${title} · ${mss(t)}` : mss(t)) : title || null, url };
      const d = cleanDraft(p, source);
      if (d) drafts.push(d);
    }
    for (const d of drafts) d.state = "new";
    const kw: any = { status: "done", drafts, skipped: got.skipped || "", usage: got.usage ?? null, cut, model: got.model ?? null, video: Boolean(segs) };
    if (title) kw.title = pySlice(title, 120);
    return update(store, id, kw);
  } catch (e: any) {
    return update(store, id, { status: "failed", error: e instanceof UserError ? e.message : `${e?.name || "Error"}: ${e?.message || e}` });
  }
}

/** Mark a draft added (to "mine" or "team"), "discarded", or "new" again. */
export function decide(store: string, id: string, index: number, state: string): any {
  if (!["mine", "team", "discarded", "new"].includes(state)) throw new UserError("unknown choice");
  const d = read(store);
  const it = d.items.find((x: any) => x.id === id);
  if (!it || !(index >= 0 && index < it.drafts.length)) throw new UserError("no such draft");
  it.drafts[index].state = state;
  write(store, d);
  return it.drafts[index];
}

export function remove(store: string, id: string): boolean {
  const d = read(store);
  const n = d.items.length;
  d.items = d.items.filter((x: any) => x.id !== id);
  write(store, d);
  return d.items.length < n;
}
