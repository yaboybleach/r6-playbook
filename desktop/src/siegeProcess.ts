/**
 * Is Siege running? From Windows' process list (as capture/procs.py does for the desktop edition), so
 * the answer is right from the app's first second: Overwolf's packages say it too, but only once
 * they've loaded, and a scan started before that would compete with the game.
 */
import { execFile } from "child_process";

export const GAME_EXES = ["RainbowSix.exe", "RainbowSix_Vulkan.exe", "RainbowSix_DX11.exe"];

let running = false;
let timer: NodeJS.Timeout | null = null;

/** One look at the process list (tasklist, in the background). */
export function checkSiege(): Promise<boolean> {
  return new Promise((resolve) => {
    execFile("tasklist", ["/FO", "CSV", "/NH"], { windowsHide: true, maxBuffer: 8 << 20 }, (err, out) => {
      if (!err) {
        const names = new Set(String(out).split(/\r?\n/).map((l) => (l.split(",")[0] || "").replace(/"/g, "").toLowerCase()));
        running = GAME_EXES.some((e) => names.has(e.toLowerCase()));
      }
      resolve(running);
    });
  });
}

/** Keeps the answer fresh (every few seconds); the first look is awaited. */
export async function watchSiege(everyMs = 5000): Promise<void> {
  await checkSiege();
  if (!timer) timer = setInterval(() => void checkSiege(), everyMs);
}

export const siegeRunning = () => running;
