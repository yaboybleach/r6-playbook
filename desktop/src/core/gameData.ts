/**
 * The game's data the app shares with the Python app: operators (r6playbook/data/operators.json with
 * operator_overrides.json applied, as r6playbook/operators.py loads it) and maps (data/maps.json).
 * In dev it's read from the repo; a built app has it in resources/data.
 */
import * as fs from "fs";
import * as path from "path";

let DIR = "";
export function setDataDir(dir: string): void {
  DIR = dir;
  ops = null;
  maps = null;
}
/** A file of the game's data (starter_plays.json, ...). */
export const gameFile = (name: string) => path.join(DIR, name);
export function dataDir(o: { packaged: boolean; repoRoot: string; resourcesPath: string }): string {
  return o.packaged ? path.join(o.resourcesPath, "data") : path.join(o.repoRoot, "r6playbook", "data");
}

const FIELDS = ["name", "unique", "unique_category", "gadgets"];
let ops: any = null;
let maps: Record<string, string> | null = null;

/** The ranked map pool (maps.json "ranked_pool"; the player checks it each season), or null. */
export function rankedPool(): string[] | null {
  try {
    const p = JSON.parse(fs.readFileSync(path.join(DIR, "maps.json"), "utf8")).ranked_pool?.maps;
    return Array.isArray(p) && p.length ? p.map(String) : null;
  } catch {
    return null;
  }
}

export function operators(): any {
  if (ops) return ops;
  const d = JSON.parse(fs.readFileSync(path.join(DIR, "operators.json"), "utf8"));
  const of = path.join(DIR, "operator_overrides.json");
  if (fs.existsSync(of)) {
    const over = JSON.parse(fs.readFileSync(of, "utf8")).operators || {};
    for (const [key, o] of Object.entries<any>(over)) {
      let cur = d.attackers[key] || d.defenders[key];
      if (!cur) {
        const side = { attack: "attackers", defense: "defenders" }[o.side as string];
        if (!side || !o.name) continue; // (Python raises; the app keeps going)
        cur = d[side][key] = { name: o.name, unique: null, unique_category: null, gadgets: [] };
      }
      for (const k of FIELDS) if (k in o) cur[k] = o[k];
    }
  }
  return (ops = d);
}

/** Siege's map ids -> the names the app uses. */
export function mapIds(): Record<string, string> {
  if (maps) return maps;
  return (maps = JSON.parse(fs.readFileSync(path.join(DIR, "maps.json"), "utf8")).maps);
}
