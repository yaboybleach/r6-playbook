/**
 * The app's key sounds (r6playbook/app/sounds.py): short, soft chimes made here, no sound files
 * shipped. Sine notes with a 5 ms fade-in and a quick fall-off, at the volume the player sets
 * (Settings > Hotkeys). Played from a hidden window, so a key press never waits for it.
 */
import type { BrowserWindow } from "electron";

export const RATE = 44100;
export const DEFAULT_VOLUME = 35;
const C5 = 523.25, E5 = 659.25, G5 = 783.99, D4 = 293.66;
/** kind -> notes as [frequency, start s, loudness 0-1, decay s]. Other kinds are silent. */
export const SOUNDS: Record<string, [number, number, number, number][]> = {
  on: [[C5, 0.0, 0.7, 0.1], [E5, 0.06, 0.8, 0.1], [G5, 0.12, 1.0, 0.16]], // up: started
  off: [[G5, 0.0, 0.7, 0.1], [E5, 0.06, 0.8, 0.1], [C5, 0.12, 1.0, 0.16]], // down: stopped / saved
  error: [[D4, 0.0, 0.9, 0.07], [D4, 0.13, 0.9, 0.07]], // two short low knocks
};

/** Volume percent -> peak amplitude: loudness is heard roughly logarithmically. */
export const gain = (volume: number) => 0.7 * (Math.max(0, Math.min(100, Math.trunc(volume))) / 100) ** 2;

export function samples(kind: string, volume = DEFAULT_VOLUME): Float64Array {
  const notes = SOUNDS[kind];
  const length = Math.max(...notes.map(([, start, , decay]) => start + decay * 5)) + 0.01;
  const n = Math.trunc(length * RATE), out = new Float64Array(n), attack = Math.trunc(0.005 * RATE);
  for (const [f, start, loud, decay] of notes) {
    const i0 = Math.trunc(start * RATE);
    for (let i = 0; i < n - i0; i++) {
      const t = i / RATE;
      const env = Math.exp(-t / decay) * (i < attack ? i / attack : 1);
      const v = Math.sin(2 * Math.PI * f * t) + 0.18 * Math.exp(-t / (decay / 3)) * Math.sin(2 * Math.PI * 2 * f * t) + 0.05 * Math.exp(-t / (decay / 4)) * Math.sin(2 * Math.PI * 3 * f * t);
      out[i0 + i] += loud * env * v;
    }
  }
  let peak = 1e-9;
  for (const x of out) peak = Math.max(peak, Math.abs(x));
  const g = gain(volume) / peak, fade = Math.trunc(0.008 * RATE);
  for (let i = 0; i < fade; i++) out[n - 1 - i] *= i / fade;
  return out.map((x) => x * g);
}

/** A mono 16-bit WAV. */
export function wav(kind: string, volume = DEFAULT_VOLUME): Buffer {
  const s = samples(kind, volume), b = Buffer.alloc(44 + 2 * s.length);
  b.write("RIFF", 0, "latin1");
  b.writeUInt32LE(36 + 2 * s.length, 4);
  b.write("WAVEfmt ", 8, "latin1");
  b.writeUInt32LE(16, 16);
  b.writeUInt16LE(1, 20);
  b.writeUInt16LE(1, 22);
  b.writeUInt32LE(RATE, 24);
  b.writeUInt32LE(RATE * 2, 28);
  b.writeUInt16LE(2, 32);
  b.writeUInt16LE(16, 34);
  b.write("data", 36, "latin1");
  b.writeUInt32LE(2 * s.length, 40);
  s.forEach((x, i) => b.writeInt16LE(Math.trunc(Math.max(-1, Math.min(1, x)) * 32767), 44 + 2 * i));
  return b;
}

let player: BrowserWindow | null = null;
const cache = new Map<string, string>();

/** Play a sound without waiting for it. Volume 0, or a kind with no sound: nothing. */
export function play(kind: string, volume = DEFAULT_VOLUME): void {
  if (Math.trunc(volume) <= 0 || !(kind in SOUNDS)) return;
  const key = `${kind}_${Math.trunc(volume)}`;
  if (!cache.has(key)) cache.set(key, wav(kind, volume).toString("base64"));
  if (!player || player.isDestroyed()) {
    const { BrowserWindow: Win } = require("electron") as typeof import("electron"); // only in the app (tests use samples())
    player = new Win({ ...({ name: "sounds" } as object), show: false, webPreferences: { autoplayPolicy: "no-user-gesture-required", sandbox: true, contextIsolation: true } });
    player.webContents.on("will-navigate", (e) => e.preventDefault());
    void player.loadURL("data:text/html;charset=utf-8,<title>sounds</title>");
  }
  const src = `data:audio/wav;base64,${cache.get(key)}`;
  const go = () => void player?.webContents.executeJavaScript(`new Audio(${JSON.stringify(src)}).play().catch(()=>{})`).catch(() => {});
  if (player.webContents.isLoading()) player.webContents.once("did-finish-load", go);
  else go();
}

export function closeSounds(): void {
  if (player && !player.isDestroyed()) player.destroy();
  player = null;
}
