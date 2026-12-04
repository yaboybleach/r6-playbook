/** Scrim tags (a port of r6playbook/scrims.py, reading): <data>/scrims.json, {match key: {scrim, opponent, note}}. */
import * as fs from "fs";
import { isRanked, NEW_QUEUE } from "./replays";

export function load(file: string): Record<string, any> {
  try {
    const d = JSON.parse(fs.readFileSync(file, "utf8"));
    return d && typeof d === "object" && !Array.isArray(d) ? d : {};
  } catch {
    return {};
  }
}

/** A scrim unless the report says a Ranked queue (or doesn't say). */
export function isDefaultScrim(matchType: string | null | undefined): boolean {
  if (String(matchType || "").startsWith(NEW_QUEUE)) return false;
  return Boolean(matchType) && !isRanked(matchType);
}

export function tag(key: string | null, matchType: string | null | undefined, store: Record<string, any>) {
  const o = store[key || ""] || {};
  return { key, on: "scrim" in o ? o.scrim : isDefaultScrim(matchType), auto: !("scrim" in o), opponent: o.opponent || "", note: o.note || "" };
}
