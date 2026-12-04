/**
 * Strat boards and blueprints (a port of r6playbook/boards.py): a drawing for a play on one map, step
 * by step, over your own screenshots; and your own map pictures imported in bulk. Pictures are
 * resized and kept as JPEG (core/images.ts).
 */
import * as crypto from "crypto";
import * as fs from "fs";
import * as path from "path";
import { UserError } from "./errors";
import { readJson } from "./files";
import { mapIds } from "./gameData";
import { toJpeg } from "./images";
import { isoLocal, pyFloat, pyInt, pyRound, pySlice } from "./py";

export const KINDS = ["path", "op", "drone", "breach", "smoke", "hold", "note", "draw"];
export const MAX_FLOORS = 6, MAX_STEPS = 12, MAX_ITEMS = 400, MAX_POINTS = 400, MAX_IMAGE_BYTES = 15_000_000, IMAGE_W = 1920, BLUEPRINT_W = 2560;
const IMG = /^[A-Za-z0-9_-]{1,160}\.jpg$/;
const ID = /^[A-Za-z0-9_-]{1,12}$/;
export const BP_INDEX = "index.json";
export const FLOOR_ORDER = ["Basement", "1F", "2F", "3F", "Roof"];


export const key = (playId: string, map: string | null | undefined) => `${playId}__${map || "any"}`.replace(/[^A-Za-z0-9_-]/g, "_").slice(0, 120);
const txt = (v: any, n: number) => pySlice(String(v || "").split(/\s+/).filter(Boolean).join(" "), n);
const now = () => isoLocal(new Date());

export function empty(playId: string, map: string | null | undefined): any {
  return { play_id: playId, map: map || "", floors: [{ id: "f1", name: "1F", image: null }], steps: [{ id: "s1", title: "Prep", text: "" }], items: [], updated: null, by: null };
}

/** A board as sent by the page, checked: sizes, kinds, points between 0 and 1. */
export function clean(board: any, playId: string, map: string | null | undefined): any {
  if (!board || typeof board !== "object" || Array.isArray(board)) throw new UserError("not a board");
  const floors: any[] = [];
  for (const f of (board.floors || []).slice(0, MAX_FLOORS)) {
    const fid = txt(f.id, 12);
    if (!ID.test(fid || "") || floors.some((x) => x.id === fid)) continue;
    const img = f.image;
    floors.push({ id: fid, name: txt(f.name, 20) || fid, image: typeof img === "string" && IMG.test(img) ? img : null, w: pyInt(f.w || 0) || null, h: pyInt(f.h || 0) || null });
  }
  const steps: any[] = [];
  for (const s of (board.steps || []).slice(0, MAX_STEPS)) {
    const sid = txt(s.id, 12);
    if (!ID.test(sid || "") || steps.some((x) => x.id === sid)) continue;
    steps.push({ id: sid, title: txt(s.title, 40), text: pySlice(String(s.text || "").trim(), 300) });
  }
  const f0 = floors.length ? floors : empty(playId, map).floors, s0 = steps.length ? steps : empty(playId, map).steps;
  const fids = new Set(f0.map((f: any) => f.id)), sids = new Set(s0.map((s: any) => s.id));
  const items: any[] = [];
  for (const it of (board.items || []).slice(0, MAX_ITEMS)) {
    if (!it || typeof it !== "object" || !KINDS.includes(it.kind) || !fids.has(it.floor)) continue;
    const pts: number[][] = [];
    for (const p of (it.pts || []).slice(0, MAX_POINTS)) {
      const x = Array.isArray(p) ? pyFloat(p[0]) : null, y = Array.isArray(p) ? pyFloat(p[1]) : null;
      if (x === null || y === null) continue;
      pts.push([pyRound(Math.min(1, Math.max(0, x)), 4), pyRound(Math.min(1, Math.max(0, y)), 4)]);
    }
    if (!pts.length || ((it.kind === "path" || it.kind === "draw") && pts.length < 2)) continue;
    items.push({ id: txt(it.id, 16) || crypto.randomBytes(4).toString("hex"), kind: it.kind, floor: it.floor, step: sids.has(it.step) ? it.step : null, pts, label: txt(it.label, 30) });
  }
  return { play_id: playId, map: map || "", floors: f0, steps: s0, items };
}

export function load(folder: string, playId: string, map: string | null | undefined): any | null {
  const d = readJson<any>(path.join(folder, `${key(playId, map)}.json`), null);
  return d && typeof d === "object" && !Array.isArray(d) ? d : null;
}

function writeAtomic(f: string, text: string): void {
  fs.mkdirSync(path.dirname(f), { recursive: true });
  const tmp = f.replace(/\.[^.\\/]*$/, "") + ".tmp";
  fs.writeFileSync(tmp, text, "utf8");
  fs.renameSync(tmp, f);
}

/** Write a (cleaned) board; its screenshots come along from imagesFrom (another editor's folder,
 * your blueprints). */
export function save(folder: string, board: any, by: string | null = null, imagesFrom: (string | null | undefined)[] = []): any {
  fs.mkdirSync(folder, { recursive: true });
  for (const fl of board.floors) {
    if (!fl.image || fs.existsSync(path.join(folder, fl.image))) continue;
    for (const d of imagesFrom)
      if (d && path.resolve(d) !== path.resolve(folder) && fs.existsSync(path.join(d, fl.image))) {
        fs.copyFileSync(path.join(d, fl.image), path.join(folder, fl.image));
        break;
      }
  }
  const out = { ...board, updated: now(), by };
  writeAtomic(path.join(folder, `${key(out.play_id, out.map)}.json`), JSON.stringify(out, null, 1));
  return out;
}

/** A picture sent by the page (a data: URL), resized to maxW wide at most, kept as JPEG. */
async function storeImage(folder: string, stem: string, dataUrl: string, maxW = IMAGE_W): Promise<{ image: string; w: number; h: number }> {
  const m = /^data:image\/(png|jpeg|jpg|webp|bmp);base64,(.+)$/s.exec(dataUrl || "");
  if (!m) throw new UserError("that isn't a picture (PNG, JPEG, WebP or BMP)");
  const raw = Buffer.from(m[2], "base64");
  if (!raw.length) throw new UserError("the picture couldn't be read");
  if (raw.length > MAX_IMAGE_BYTES) throw new UserError("the picture is too big (15 MB at most)");
  let img: { data: Buffer; w: number; h: number };
  try {
    img = await toJpeg(raw, maxW);
  } catch {
    throw new UserError("the picture couldn't be read");
  }
  fs.mkdirSync(folder, { recursive: true });
  const name = `${stem.slice(0, 140)}_${crypto.randomBytes(3).toString("hex")}.jpg`;
  fs.writeFileSync(path.join(folder, name), img.data);
  return { image: name, w: img.w, h: img.h };
}

/** A screenshot for one floor: resized to IMAGE_W wide at most and kept as JPEG. */
export async function saveImage(folder: string, playId: string, map: string | null | undefined, floorId: string, dataUrl: string): Promise<any> {
  if (!ID.test(floorId || "")) throw new UserError("no such floor");
  return storeImage(folder, `${key(playId, map)}__${floorId}`, dataUrl);
}

export function imageFile(folder: string, name: any): string | null {
  if (typeof name !== "string" || !IMG.test(name)) return null;
  const f = path.join(folder, name);
  try {
    return fs.statSync(f).isFile() ? f : null;
  } catch {
    return null;
  }
}

/** The newest of the editors' copies of a team board, and the folder it was read from. */
export function teamBoard(dirs: string[], playId: string, map: string | null | undefined): [any, string | null] {
  let best: any = null, where: string | null = null;
  for (const d of dirs) {
    const b = load(d, playId, map);
    if (b && (!best || (b.updated || "") > (best.updated || ""))) [best, where] = [b, d];
  }
  return [best, where];
}

// ---- blueprints -------------------------------------------------------------------------------

const FLOOR_WORDS: [RegExp, string][] = [
  [/^(b|bsmt|basement|cellar|underground|-1|b1|0f|minus 1)$/, "Basement"],
  [/^(1|1f|1st|f1|first|ground|ground floor|floor 1|1st floor|first floor|level 1|l1|gf)$/, "1F"],
  [/^(2|2f|2nd|f2|second|floor 2|2nd floor|second floor|level 2|l2)$/, "2F"],
  [/^(3|3f|3rd|f3|third|floor 3|3rd floor|third floor|level 3|l3)$/, "3F"],
  [/^(r|roof|rooftop|roofs)$/, "Roof"],
];
export const MAP_ALIASES: Record<string, string> = {
  kafe: "Kafe Dostoyevsky", cafe: "Kafe Dostoyevsky", casino: "Calypso Casino", nighthaven: "Nighthaven Labs", hereford: "Hereford Base",
  plane: "Presidential Plane", bartlett: "Bartlett University", emerald: "Emerald Plains",
};
export const MAP_FLOORS: Record<string, string[]> = {
  Bank: ["Basement", "1F", "2F", "Roof"], Border: ["1F", "2F", "Roof"], "Calypso Casino": ["Basement", "1F", "2F", "Roof"], Chalet: ["Basement", "1F", "2F", "Roof"],
  Clubhouse: ["Basement", "1F", "2F", "Roof"], Coastline: ["1F", "2F", "Roof"], Consulate: ["Basement", "1F", "2F", "Roof"], Fortress: ["1F", "2F", "Roof"],
  "Kafe Dostoyevsky": ["1F", "2F", "3F", "Roof"], "Nighthaven Labs": ["Basement", "1F", "2F", "Roof"], Oregon: ["Basement", "1F", "2F", "3F", "Roof"],
  Outback: ["1F", "2F", "Roof"], Skyscraper: ["1F", "2F", "Roof"], "Theme Park": ["1F", "2F", "Roof"], Villa: ["Basement", "1F", "2F", "Roof"],
};
const NOISE = new Set(["r6", "r6s", "rainbow", "six", "siege", "rainbowsix", "maps", "map", "blueprint", "blueprints", "floorplan", "floorplans", "layout", "layouts", "y11"]);
const NUMBERED = /(?:^|[\s_.-])(?:blueprint|bp|floorplan|map|layout)s?[\s_.-]*(\d{1,2})$/i;

export const mapNames = (): string[] => [...new Set(Object.values(mapIds()))].sort();
const letters = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : s);

/** A floor from what's left of a file name: '2nd floor' -> 2F, 'bsmt' -> Basement. */
export function floorName(words: string): string | null {
  const w = words.replace(/[_.]+|(?<!\S)-(?!\d)|-(?=\s)/g, " ").toLowerCase().split(/\s+/).filter(Boolean).join(" ");
  if (!w) return null;
  for (const [pat, name] of FLOOR_WORDS) if (pat.test(w)) return name;
  return pySlice(w.split(" ").map((x) => (/\d/.test(x) ? x.toUpperCase() : cap(x))).join(" "), 20);
}

/** macOS leftovers in zip files (__MACOSX, ._name) and other hidden files. */
export function junkFile(p: string): boolean {
  const parts = String(p || "").split(/[\\/]/).filter(Boolean);
  return !parts.length || parts.includes("__MACOSX") || parts[parts.length - 1].startsWith(".");
}

/** {map, floor, index} from a file's name and the folders above it. */
export function matchName(p: string, maps = mapNames()): { map: string | null; floor: string | null; index: number | null } {
  const parts = String(p || "").split(/[\\/]/).filter(Boolean);
  if (!parts.length) return { map: null, floor: null, index: null };
  let stem = parts[parts.length - 1].replace(/\.[A-Za-z0-9]{2,5}$/, "");
  const num = NUMBERED.exec(stem);
  const index = num ? Number(num[1]) : null;
  if (num) stem = stem.slice(0, num.index);
  const bySlug: Record<string, string> = Object.fromEntries(maps.map((m) => [letters(m), m]));
  for (const [k, v] of Object.entries(MAP_ALIASES)) if (maps.includes(v)) bySlug[k] = v;
  const slugs = Object.keys(bySlug).sort((a, b) => b.length - a.length);
  const wordsOf = (t: string) => t.trim().split(/[\s_.]+|\s*-\s*/).filter(Boolean).filter((w) => !NOISE.has(w.toLowerCase()));
  const lead = (t: string): [string | null, string] => {
    const words = wordsOf(t);
    for (let n = words.length; n > 0; n--) {
      const s = letters(words.slice(0, n).join(""));
      if (s in bySlug) return [bySlug[s], words.slice(n).join(" ")];
    }
    const s = letters(words.join(""));
    for (const sl of slugs) if (s.startsWith(sl) && s.length > sl.length) return [bySlug[sl], s.slice(sl.length)];
    return [null, t];
  };
  let [m, rest] = lead(stem);
  if (m === null)
    for (const folder of parts.slice(0, -1).reverse()) {
      const [fm, frest] = lead(folder);
      if (fm && !frest.trim()) {
        [m, rest] = [fm, stem];
        break;
      }
    }
  if (index !== null) return { map: m, floor: null, index };
  return { map: m, floor: floorName(m ? wordsOf(rest).join(" ") : rest), index: null };
}

/** matchName for a whole import, skipping junk files; a numbered pack gets its floors from MAP_FLOORS. */
export function matchNames(names: string[], maps = mapNames()): any[] {
  const out = names.filter((n) => !junkFile(n)).map((n) => ({ name: n, ...matchName(n, maps) }));
  const top: Record<string, number> = {};
  for (const r of out) if (r.map && r.index) top[r.map] = Math.max(top[r.map] || 0, r.index);
  for (const r of out) {
    const fl = MAP_FLOORS[r.map || ""];
    if (r.index && fl && top[r.map!] === fl.length && r.index >= 1 && r.index <= fl.length) r.floor = fl[r.index - 1];
  }
  return out;
}

const floorRank = (n: string): [number, string] => [FLOOR_ORDER.includes(n) ? FLOOR_ORDER.indexOf(n) : FLOOR_ORDER.length, n.toLowerCase()];

/** {map: {floor: {image, w, h}}} */
export function bpLoad(folder: string): Record<string, Record<string, any>> {
  const d = readJson<any>(path.join(folder, BP_INDEX), {});
  return d && typeof d === "object" && !Array.isArray(d) ? d : {};
}
const bpWrite = (folder: string, d: any) => writeAtomic(path.join(folder, BP_INDEX), JSON.stringify(d, null, 1));

/** [{name, image, w, h}] for one map, floors in order (Basement, 1F, 2F, 3F, Roof, others). */
export function blueprints(folder: string, map: string | null | undefined): any[] {
  const floors = bpLoad(folder)[map || ""] || {};
  return Object.keys(floors)
    .sort((a, b) => {
      const [x, y] = [floorRank(a), floorRank(b)];
      return x[0] - y[0] || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0);
    })
    .map((n) => ({ name: n, ...floors[n] }));
}

/** Add (or replace) one floor's blueprint. */
export async function bpAdd(folder: string, map: string, floor: string, dataUrl: string): Promise<any> {
  if (!mapNames().includes(map)) throw new UserError(`no such map: ${map}`);
  floor = txt(floor, 20);
  if (!floor) throw new UserError("which floor?");
  const r = await storeImage(folder, "bp_" + key(map, floor), dataUrl, BLUEPRINT_W);
  const d = bpLoad(folder);
  const old = (d[map] || {})[floor];
  (d[map] ||= {})[floor] = r;
  bpWrite(folder, d);
  if (old && old.image !== r.image) fs.rmSync(path.join(folder, old.image), { force: true });
  return { map, floor, ...r, replaced: Boolean(old) };
}

/** Remove one floor's blueprint, or (floor null) all of a map's. */
export function bpRemove(folder: string, map: string, floor: string | null = null): void {
  const d = bpLoad(folder), floors = d[map] || {};
  for (const n of floor ? [floor] : Object.keys(floors)) {
    const o = floors[n];
    delete floors[n];
    if (o) fs.rmSync(path.join(folder, o.image), { force: true });
  }
  if (!Object.keys(floors).length) delete d[map];
  bpWrite(folder, d);
}

/** A new board whose floors are the map's blueprints. */
export function fromBlueprints(playId: string, map: string | null | undefined, bps: any[]): any {
  const b = empty(playId, map);
  if (bps.length) b.floors = bps.slice(0, MAX_FLOORS).map((x, i) => ({ id: `f${i + 1}`, name: x.name, image: x.image, w: x.w, h: x.h }));
  return b;
}
