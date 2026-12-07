/**
 * The detection scoring rules (docs/plan_detection_scoring.md): the TypeScript port gives the same
 * events and items as Python on the scenarios in tests/test_status.py (their inputs and Python's
 * results are in fixtures/detections.json).
 */
import * as fs from "fs";
import * as path from "path";
import { describe, expect, it } from "vitest";
import { statusEvents } from "../src/scan/events";
import { alertKey } from "../src/scan/read/status";
import { scoreDetections } from "../src/scan/score";

const cases = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "detections.json"), "utf8"));
const keyed = (o: Record<string, any>) => new Map(Object.entries(o).map(([k, v]) => [/^\d+$/.test(k) ? Number(k) : k, v]));

describe("detection scoring: TypeScript = Python", () => {
  for (const [name, c] of Object.entries<any>(cases)) {
    it(name, () => {
      const events = [...statusEvents(c.rows), ...c.extra].sort((a, b) => a.video_s - b.video_s);
      expect(events).toEqual(c.events);
      expect(scoreDetections(c.rows, events, c.fights, keyed(c.sides), keyed(c.lineups), keyed(c.won), keyed(c.sites || {}))).toEqual(c.items);
    });
  }
});

describe("the alert line's messages", () => {
  it("keys the game's wording", () => {
    expect(alertKey("PINGED BY LION'S EE-ONE-D")).toBe("lion_pinged");
    expect(alertKey("SPOTTED BY SCAN")).toBe("spotted_by_scan");
    expect(alertKey("Position revealed to Deimos")).toBe("revealed_to_deimos");
    expect(alertKey("YOUR TEAM")).toBe("other");
    expect(alertKey("~ |")).toBe("");
  });
});
