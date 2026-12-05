/**
 * The global hotkeys (Settings > Hotkeys), held with Electron's globalShortcut (Windows'
 * RegisterHotKey: no keyboard hook). A registered key belongs to the app while it's held, so the
 * numpad play keys are only held while Siege runs (or always, or never: the setting), checked every
 * two seconds. The rules for combos are core/hotkeys.ts.
 */
import { globalShortcut } from "electron";
import { accelerator, NUMPAD } from "./core/hotkeys";

export class Shortcuts {
  private bindings: Record<string, string> = {};
  private state: Record<string, string> = {};
  private held = new Map<string, string>(); // accelerator -> action
  private numpadHeld = false;
  private timer: NodeJS.Timeout | null = null;

  constructor(
    private onFire: (name: string) => void,
    private numpadOn: () => boolean,
    private log: (line: string) => void,
  ) {}

  start(bindings: Record<string, string>): void {
    this.bind(bindings);
    this.timer = setInterval(() => this.checkNumpad(), 2000);
  }

  /** The actions' combos ({name: "Ctrl+Alt+R" or "" (off)}). */
  bind(bindings: Record<string, string>): void {
    for (const [acc, name] of this.held) if (!name.startsWith("slot") && name !== "undo" && name !== "side") {
      globalShortcut.unregister(acc);
      this.held.delete(acc);
    }
    this.bindings = { ...bindings };
    const st: Record<string, string> = {};
    for (const [name, combo] of Object.entries(this.bindings)) {
      if (!combo) continue;
      st[name] = this.register(name, combo);
      if (st[name] !== "ok") this.log(`hotkey ${combo} (${name}) not set: ${st[name]}`);
    }
    this.state = st;
    this.checkNumpad();
  }

  private register(name: string, combo: string): string {
    let acc: string;
    try {
      acc = accelerator(combo);
    } catch (e) {
      return (e as Error).message;
    }
    try {
      if (!globalShortcut.register(acc, () => this.fire(name))) return "another app already uses this combo";
    } catch {
      return "this key can't be used as a hotkey here";
    }
    this.held.set(acc, name);
    return "ok";
  }

  private fire(name: string): void {
    try {
      this.onFire(name);
    } catch (e) {
      this.log(`hotkey ${name}: ${(e as Error).message}`);
    }
  }

  /** Hold or let go of the numpad play keys, as the setting and Siege say. */
  checkNumpad(): void {
    let want = false;
    try {
      want = this.numpadOn();
    } catch {
      want = false;
    }
    if (want === this.numpadHeld) return;
    for (const [acc, name] of [...this.held]) if (name in NUMPAD) {
      globalShortcut.unregister(acc);
      this.held.delete(acc);
    }
    if (want) {
      const bad = Object.entries(NUMPAD).filter(([name, key]) => this.register(name, key) !== "ok");
      if (bad.length) this.log(`numpad play keys: ${bad.length} key(s) held by another app`);
    }
    this.numpadHeld = want;
  }

  /** {action: "ok" | why it isn't held}, plus "numpad": "held" | "not held". */
  status(): Record<string, string> {
    return { ...this.state, numpad: this.numpadHeld ? "held" : "not held" };
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    globalShortcut.unregisterAll();
    this.held.clear();
    this.numpadHeld = false;
  }
}
