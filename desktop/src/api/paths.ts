/**
 * Where the app keeps things (the same places the Python app uses: r6playbook/paths.py), so both read
 * and write the same files while parts move over.
 */
import * as os from "os";
import * as path from "path";

/** The data folder: %LOCALAPPDATA%\R6 Playbook (matches, settings, logs, replays store, ...). */
export const DATA = path.join(process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local"), "R6 Playbook");

export const data = (...parts: string[]) => path.join(DATA, ...parts);

/** The user's Videos folder + "R6 Playbook" (the default recordings folder). Electron's
 * app.getPath("videos") is the known folder, wherever the user moved it. */
export function defaultRecordings(videos: string): string {
  return path.join(videos, "R6 Playbook");
}

/** The page and its files (page.html, vendor/): in the repo in dev, in the app's resources when built. */
export function pageDir(o: { packaged: boolean; repoRoot: string; resourcesPath: string }): string {
  return o.packaged
    ? path.join(o.resourcesPath, "page") // copied there at build (package.json extraResources)
    : path.join(o.repoRoot, "r6playbook", "app");
}
