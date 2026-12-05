/**
 * Global hotkeys (Settings > Hotkeys), the rules of r6playbook/app/hotkeys.py: which combos are
 * allowed and how they're written. The keys are registered by Electron's globalShortcut (the same
 * RegisterHotKey call): no keyboard hook, nothing reads other keys, nothing touches the game.
 *
 * A combo needs a modifier (Ctrl, Alt, Shift or Win), except keys games rarely use (F13-F24, Pause,
 * Scroll Lock, Insert and the numpad). The numpad play keys (1-9 call, 0 takes the last call back,
 * . switches attack/defense) are only held while Siege runs, unless the setting says always (or off).
 */

const MODS: Record<string, string> = { ctrl: "Ctrl", alt: "Alt", shift: "Shift", win: "Win" };
const MOD_ORDER = ["Ctrl", "Alt", "Shift", "Win"];

export const KEYS: string[] = [
  ...Array.from({ length: 26 }, (_, i) => String.fromCharCode(65 + i)),
  ...Array.from({ length: 10 }, (_, i) => String(i)),
  ...Array.from({ length: 24 }, (_, i) => `F${i + 1}`),
  ...Array.from({ length: 10 }, (_, i) => `Numpad${i}`),
  "Numpad*", "NumpadPlus", "Numpad-", "Numpad.", "Numpad/",
  "Pause", "ScrollLock", "Insert", "Delete", "Home", "End", "PageUp", "PageDown", "Up", "Down", "Left", "Right",
  "Space", "`", "-", "=", "[", "]", ";", "'", ",", ".", "/", "\\",
];
const ALONE_OK = new Set([...KEYS.filter((k) => k.startsWith("Numpad")), "Pause", "ScrollLock", "Insert", ...Array.from({ length: 12 }, (_, i) => `F${i + 13}`)]);

/** name: [label, default combo] */
export const ACTIONS: Record<string, [string, string]> = {
  record: ["Start / stop recording", "Ctrl+Alt+R"],
  window: ["Show the R6 Playbook window", "Ctrl+Alt+W"],
  scan: ["Start / stop scans", "Ctrl+Alt+S"],
  caller: ["Open the play caller", "Ctrl+Alt+P"],
  match: ["Mark a match start / match over (save it now)", "Ctrl+Alt+M"],
};
export const NUMPAD_MODES = ["game", "always", "off"];
export const NUMPAD: Record<string, string> = {
  ...Object.fromEntries(Array.from({ length: 9 }, (_, i) => [`slot${i + 1}`, `Numpad${i + 1}`])),
  undo: "Numpad0",
  side: "Numpad.",
};

export class HotkeyError extends Error {}

const capitalize = (s: string) => (s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : s);

/** "Ctrl+Alt+R" -> [modifiers in order, key]. Throws HotkeyError for one it won't register. */
export function parse(combo: string): [string[], string] {
  const parts = String(combo || "").split("+").map((p) => p.trim()).filter(Boolean);
  if (!parts.length) throw new HotkeyError("no key");
  let key = parts.pop()!;
  key = KEYS.includes(key) ? key : KEYS.includes(key.toUpperCase()) ? key.toUpperCase() : capitalize(key);
  if (!KEYS.includes(key)) throw new HotkeyError(`unknown key: ${key}`);
  const mods = new Set<string>();
  for (const x of parts) {
    const m = MODS[x.toLowerCase()];
    if (!m) throw new HotkeyError(`unknown modifier: ${x}`);
    mods.add(m);
  }
  if (!mods.size && !ALONE_OK.has(key)) throw new HotkeyError("add Ctrl, Alt, Shift or Win: on its own the key would stop working in games");
  return [MOD_ORDER.filter((m) => mods.has(m)), key];
}

/** The combo written one way: "alt+ctrl+r" -> "Ctrl+Alt+R". "" stays "" (off). */
export function normal(combo: string): string {
  if (!String(combo || "").trim()) return "";
  const [mods, key] = parse(combo);
  return [...mods, key].join("+");
}

/** Settings' hotkeys: every action, each a valid combo or "" (off); no combo twice. */
export function clean(hotkeys: any): Record<string, string> {
  const out: Record<string, string> = {}, seen = new Set<string>();
  const src = hotkeys && typeof hotkeys === "object" && !Array.isArray(hotkeys) ? hotkeys : {};
  const numpad = new Set(Object.values(NUMPAD));
  for (const [name, [, dflt]] of Object.entries(ACTIONS)) {
    let v = name in src ? src[name] : dflt;
    try {
      v = normal(v);
    } catch {
      v = "";
    }
    if (v && (seen.has(v) || numpad.has(v))) v = "";
    seen.add(v);
    out[name] = v;
  }
  return out;
}

const ACCEL: Record<string, string> = {
  Ctrl: "Control", Win: "Super", "Numpad*": "nummult", NumpadPlus: "numadd", "Numpad-": "numsub", "Numpad.": "numdec", "Numpad/": "numdiv",
  ScrollLock: "Scrolllock", "=": "=", ...Object.fromEntries(Array.from({ length: 10 }, (_, i) => [`Numpad${i}`, `num${i}`])),
};

/** The combo as an Electron accelerator ("Ctrl+Alt+R" -> "Control+Alt+R"). */
export function accelerator(combo: string): string {
  const [mods, key] = parse(combo);
  return [...mods, key].map((k) => ACCEL[k] ?? k).join("+");
}
