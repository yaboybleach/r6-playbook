/**
 * The replay store: <data>/replays/Match-*.json, one per match (r6playbook/replays.py writes the
 * replay files' records, core/gepMatch.ts the game events' ones). This side reads it so far.
 */
import * as fs from "fs";
import * as path from "path";

export function readAll(store: string): any[] {
  const out: any[] = [];
  let files: string[] = [];
  try {
    files = fs.readdirSync(store).filter((f) => f.startsWith("Match-") && f.endsWith(".json"));
  } catch {
    return out;
  }
  for (const f of files) {
    try {
      out.push(JSON.parse(fs.readFileSync(path.join(store, f), "utf8")));
    } catch {
      /* half-written: next time */
    }
  }
  return out.sort((a, b) => String(a.started).localeCompare(String(b.started)));
}

/** The season of the newest replay file (game events don't say which season it is). */
export function latestSeason(store: string): string | null {
  const files = readAll(store).filter((m) => m.source !== "gep" && m.season);
  return files.length ? files[files.length - 1].season : null;
}
