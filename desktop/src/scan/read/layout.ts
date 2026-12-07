/**
 * The HUD layout model (a port of r6playbook/layout.py): every HUD element pinned to an anchor, with
 * offsets in frame-height units; a profile adds stretch, HUD margin and scale.
 */
import * as fs from "fs";
import * as path from "path";
import { gameFile } from "../../core/gameData";

export const layoutDir = () => path.join(path.dirname(gameFile("x")), "..", "layouts");
type Box = [number, number, number, number];
const pyRound = (x: number) => {
  const f = Math.floor(x), d = x - f;
  return d > 0.5 ? f + 1 : d < 0.5 ? f : f % 2 === 0 ? f : f + 1;
};

export class Layout {
  base: any;
  constructor(public name: string, public stretch = 1.0, public inset_x = 0.0, public inset_y = 0.0, public scale = 1.0, public overrides: Record<string, number[]> = {}, public description = "") {
    this.base = JSON.parse(fs.readFileSync(path.join(layoutDir(), "base.json"), "utf8"));
  }
  private anchorPx(ax: number, ay: number, w: number, h: number): [number, number] {
    return [w * (this.inset_x + ax * (1 - 2 * this.inset_x)), h * (this.inset_y + ay * (1 - 2 * this.inset_y))];
  }
  private place(anchor: number[], box: number[], w: number, h: number): Box {
    const [px, py] = this.anchorPx(anchor[0], anchor[1], w, h);
    const sx = h * this.stretch * this.scale, sy = h * this.scale;
    const [x0, y0, x1, y1] = box;
    return [pyRound(px + x0 * sx), pyRound(py + y0 * sy), pyRound(px + x1 * sx), pyRound(py + y1 * sy)];
  }
  /** Pixel rectangle (x0, y0, x1, y1) of a HUD element in a w x h frame. */
  box(name: string, w: number, h: number): Box {
    if (name in this.overrides) {
      const [x0, y0, x1, y1] = this.overrides[name];
      return [Math.trunc(x0 * w), Math.trunc(y0 * h), Math.trunc(x1 * w), Math.trunc(y1 * h)];
    }
    const e = this.base.elements[name];
    return this.place(e.anchor, e.box, w, h);
  }
  /** Status-effect slots left to right: [the slot's box with its ring, the inner box with the glyph]. */
  statusSlots(w: number, h: number): [Box, Box][] {
    const s = this.base.status_slots, y = s.y, r = s.ring, g = s.glyph;
    return (s.centers as number[]).map((c) => [this.place(s.anchor, [c - r, y - r, c + r, y + r], w, h), this.place(s.anchor, [c - g, y - g, c + g, y + g], w, h)]);
  }
  /** The five roster slots, left to right. side: enemy or own. */
  slots(side: string, w: number, h: number): Box[] {
    const r = this.base.roster, sign = side === "enemy" ? 1 : -1;
    const centers: number[] = side === "enemy" ? r.centers : [...r.centers].reverse();
    const hw = r.half_width, [y0, y1] = r.y;
    return centers.map((c) => this.place(r.anchor, [sign * c - hw, y0, sign * c + hw, y1], w, h));
  }
  get elements(): string[] {
    return Object.keys(this.base.elements);
  }
}

export function loadLayout(name: string): Layout {
  const p = path.join(layoutDir(), `${name}.json`);
  if (!fs.existsSync(p)) throw new Error(`unknown layout '${name}'; available: ${availableLayouts().join(", ")}`);
  const d = JSON.parse(fs.readFileSync(p, "utf8"));
  const overrides = Object.fromEntries(Object.entries<any>(d.overrides || {}).filter(([k]) => !k.startsWith("_")));
  return new Layout(d.name, d.stretch ?? 1.0, d.inset_x ?? 0.0, d.inset_y ?? 0.0, d.scale ?? 1.0, overrides, d.description ?? "");
}

export const availableLayouts = () => fs.readdirSync(layoutDir()).filter((f) => f.endsWith(".json") && f !== "base.json").map((f) => f.slice(0, -5)).sort();
