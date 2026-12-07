/** A scan's per-frame readings, as cli.load_frames reads them back from <prefix>_frames.csv. */
import { readCsv } from "../core/csv";
import { pyFloat, pyInt } from "../core/py";

export const RAW_INT = ["drone_view", "drone_lost", "lion_scan", "planted", "clock_s", "unique", "row_upper", "row_lower", "health", "ammo_1", "ammo_2"];
export const RAW_STR = ["enemies", "team_roster", "versus", "enemy_ops", "callout_raw", "death", "popups", "map_name", "motion", "lineup", "objective", "round_label", "killfeed", "kf_boxes", "icon_upper", "icon_lower", "team", "status", "alert", "death_op"];

/** The raw readings (derived columns are worked out again); a string column the CSV doesn't have
 * (scanned before it existed) is null. */
export function loadFrames(file: string): any[] {
  return readCsv(file).map((r) => {
    const row: any = { video_s: pyFloat(r.video_s) };
    for (const k of RAW_INT) {
      const v = r[k];
      if (v == null || v === "") row[k] = null;
      else {
        const n = pyInt(v);
        if (n === null) throw new Error(`invalid literal for int(): '${v}'`);
        row[k] = n;
      }
    }
    for (const k of RAW_STR) row[k] = k in r ? r[k] || "" : null;
    row.drone_view = row.drone_view || 0;
    row.drone_lost = row.drone_lost || 0;
    return row;
  });
}
