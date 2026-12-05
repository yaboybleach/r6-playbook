import { describe, expect, it } from "vitest";
import { mean32, sum32 } from "../src/scan/read/np32";

describe("NumPy float32 sums", () => {
  it("pairwise summation in float32, like NumPy (expected values from NumPy)", () => {
    const xs = Float32Array.from({ length: 1000 }, (_, i) => Math.fround(Math.fround(i * Math.fround(0.1)) + 1e4));
    expect([sum32(xs), mean32(xs)]).toEqual([10049950.0, 10049.9501953125]);
  });
});
