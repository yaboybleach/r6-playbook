/** Writing the app's data files the way the Python app does: JSON with indent 1, non-ASCII kept,
 * written to a .tmp file and moved into place (so a reader never sees half a file). */
import * as fs from "fs";
import * as path from "path";

/** Python's json.dumps(d, indent=1, ensure_ascii=False). */
export function pyJson(d: any, indent = 1): string {
  return JSON.stringify(d, null, indent) ?? "null";
}

export function writeText(file: string, text: string): void {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = file.replace(/\.[^.\/]*$/, "") + ".tmp";
  fs.writeFileSync(tmp, text, "utf8");
  fs.renameSync(tmp, file);
}

export const writeJson = (file: string, d: any, indent = 1) => writeText(file, pyJson(d, indent));

export function readJson<T = any>(file: string, fallback: T): T {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return fallback;
  }
}
