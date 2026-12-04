/**
 * The player's profile (a port of r6playbook/profile.py): team role (IGL or player), a role per
 * side (picked, or "auto" from the operators you played), and the name teammates see.
 */
import * as fs from "fs";
import { readJson, writeJson } from "./files";
import { gameFile, operators } from "./gameData";
import { mostCommon, pyRound, pySlice, pySum } from "./py";

export const TEAM_ROLES: Record<string, string> = { igl: "IGL (in-game leader)", player: "Player" };
export const SIDES = ["attack", "defense"] as const;
export const MIN_ROUNDS = 8, OTHER_ROLE = 0.5, NAME_MAX = 24;
export const DEFAULT: Record<string, string> = { team: "player", attack: "auto", defense: "auto", name: "" };

let tableCache: any = null;
export const table = (): any => (tableCache ||= JSON.parse(fs.readFileSync(gameFile("roles.json"), "utf8")));
export const roles = (side: string): Record<string, any> => table()[`${side}_roles`];
export const roleName = (side: string, role: string | null | undefined): string | null => (role ? (roles(side)[role] || {}).name ?? null : null);

/** 'Capitão' -> 'capitao', 'Solid Snake' -> 'solid-snake', 'NØKK' -> 'nokk' (operators.slug). */
export const opSlug = (name: string) =>
  name.toLowerCase().replaceAll("ã", "a").replaceAll("ø", "o").replaceAll("ä", "a").replaceAll("ó", "o").replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");

/** An operator's roles, main first: from roles.json, else its unique gadget's category. */
export function opRoles(name: string | null | undefined, side?: string | null, t = table()): string[] {
  if (!name) return [];
  const s = opSlug(name);
  if (s in t.operators) return [...t.operators[s]];
  const ops = operators();
  side = side || (s in ops.attackers ? "attack" : s in ops.defenders ? "defense" : null);
  const cat = side ? ((side === "attack" ? ops.attackers : ops.defenders)[s] || {}).unique_category : null;
  const r = (t.from_category[side || ""] || {})[cat];
  return r ? [r] : [];
}

export function clean(p: Record<string, any>): Record<string, string> {
  const out = { ...DEFAULT };
  if (p.team in TEAM_ROLES) out.team = p.team;
  for (const side of SIDES) {
    const v = p[side];
    if (v === "auto" || (typeof v === "string" && v in roles(side))) out[side] = v;
  }
  out.name = pySlice(String(p.name || "").split(/\s+/).filter(Boolean).join(" "), NAME_MAX);
  return out;
}

export function load(store: string): Record<string, string> {
  const p: Record<string, any> = { ...DEFAULT };
  const got = readJson<any>(store, null);
  if (got && typeof got === "object") for (const [k, v] of Object.entries(got)) if (k in DEFAULT) p[k] = v;
  return clean(p);
}

/** Keeps the stored value of anything missing or not valid in p. */
export function save(p: Record<string, any>, store: string): Record<string, string> {
  const old = load(store);
  const out: Record<string, any> = {};
  for (const k of Object.keys(DEFAULT)) out[k] = k in p && clean({ [k]: p[k] })[k] === p[k] ? p[k] : old[k];
  if ("name" in p) out.name = clean({ name: p.name }).name;
  writeJson(store, out);
  return out;
}

/** Per side, from your operator every round: rounds, roles by share, top operators, the role. */
export function detect(reps: any[]): any {
  const t = table(), out: any = {};
  for (const side of SIDES) {
    const ops = mostCommon(reps.flatMap((r) => (r.rounds || []).filter((x: any) => x.side === side && x.my_operator).map((x: any) => x.my_operator)));
    const n = ops.reduce((a, [, k]) => a + k, 0);
    const weight = new Map<string, number>();
    for (const [op, k] of ops) opRoles(op, side, t).forEach((role, i) => weight.set(role, (weight.get(role) || 0) + k * (i === 0 ? 1 : OTHER_ROLE)));
    const total = pySum(weight.values()) || 1;
    const ranked = [...weight].sort((a, b) => b[1] - a[1]).map(([r, w]) => ({ id: r, name: roleName(side, r) || r, share: pyRound(w / total, 3) }));
    out[side] = {
      rounds: n, roles: ranked,
      operators: ops.slice(0, 8).map(([op, k]) => ({ name: op, rounds: k, roles: opRoles(op, side, t).map((r) => roleName(side, r) || r) })),
      role: ranked.length && n >= MIN_ROUNDS ? ranked[0].id : null,
    };
  }
  return out;
}

/** The picked roles, with "auto" replaced by the detected one (null while too few rounds). */
export function effective(p: Record<string, string>, found: any): Record<string, any> {
  const out: Record<string, any> = { team: p.team };
  for (const s of SIDES) out[s] = p[s] === "auto" ? found[s].role : p[s];
  return out;
}

/** The Profile tab. */
export function view(store: string, reps: any[]): any {
  const saved = load(store), found = detect(reps), eff = effective(saved, found);
  return {
    saved, effective: eff, detected: found, team_roles: TEAM_ROLES, roles: Object.fromEntries(SIDES.map((s) => [s, roles(s)])), min_rounds: MIN_ROUNDS,
    names: Object.fromEntries(SIDES.map((s) => [s, roleName(s, eff[s])])),
  };
}
