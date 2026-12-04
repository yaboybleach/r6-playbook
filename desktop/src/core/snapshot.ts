/** The team folder's player folders (a port of the naming in r6playbook/snapshot.py). */
import { pySlice } from "./py";

export const NAME = "snapshot.json", APP = "r6playbook", DRIVE_DIR = "R6 Playbook", VERSION = 1;

export function safeDir(name: string | null | undefined): string {
  const s = (name || "").replace(/[^\p{L}\p{N}_.-]+/gu, "_").replace(/^[._]+|[._]+$/g, "");
  return pySlice(s, 40) || "me";
}

/** A player's folder: from their Ubisoft account id, which never changes. */
export const playerDir = (profileId: string | null | undefined, name?: string | null) => (profileId ? "player-" + pySlice(safeDir(String(profileId)), 8) : safeDir(name));

/** Your name in the game, from the newest match report. */
export function playerName(reps: any[]): string | null {
  for (const r of [...reps].sort((a, b) => ((b.started || "") < (a.started || "") ? -1 : (b.started || "") > (a.started || "") ? 1 : 0))) {
    const me = (r.team || []).find((p: any) => p.me);
    if (me && me.name) return me.name;
  }
  return null;
}
