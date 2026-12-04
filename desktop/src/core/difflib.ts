/**
 * Python's difflib.SequenceMatcher(None, a, b).ratio(), exactly (CPython's algorithm: the longest
 * matching block, then the same on each side; "popular" elements of b are ignored when b has 200
 * or more items, as autojunk does). Strings are compared by code points, as Python does.
 */
export function ratio(a0: string, b0: string): number {
  const a = Array.from(a0), b = Array.from(b0);
  const la = a.length, lb = b.length;
  if (la + lb === 0) return 1.0;
  const b2j = new Map<string, number[]>();
  b.forEach((x, i) => {
    if (!b2j.has(x)) b2j.set(x, []);
    b2j.get(x)!.push(i);
  });
  if (lb >= 200) {
    const ntest = Math.floor(lb / 100) + 1;
    for (const [x, idx] of [...b2j]) if (idx.length > ntest) b2j.delete(x);
  }
  const longest = (alo: number, ahi: number, blo: number, bhi: number): [number, number, number] => {
    let besti = alo, bestj = blo, bestsize = 0;
    let j2len = new Map<number, number>();
    for (let i = alo; i < ahi; i++) {
      const next = new Map<number, number>();
      for (const j of b2j.get(a[i]) || []) {
        if (j < blo) continue;
        if (j >= bhi) break;
        const k = (j2len.get(j - 1) || 0) + 1;
        next.set(j, k);
        if (k > bestsize) [besti, bestj, bestsize] = [i - k + 1, j - k + 1, k];
      }
      j2len = next;
    }
    // no junk: extend over equal elements (popular ones the table left out)
    while (besti > alo && bestj > blo && a[besti - 1] === b[bestj - 1]) [besti, bestj, bestsize] = [besti - 1, bestj - 1, bestsize + 1];
    while (besti + bestsize < ahi && bestj + bestsize < bhi && a[besti + bestsize] === b[bestj + bestsize]) bestsize += 1;
    return [besti, bestj, bestsize];
  };
  let matches = 0;
  const queue: [number, number, number, number][] = [[0, la, 0, lb]];
  while (queue.length) {
    const [alo, ahi, blo, bhi] = queue.pop()!;
    const [i, j, k] = longest(alo, ahi, blo, bhi);
    if (k) {
      matches += k;
      if (alo < i && blo < j) queue.push([alo, i, blo, j]);
      if (i + k < ahi && j + k < bhi) queue.push([i + k, ahi, j + k, bhi]);
    }
  }
  return (2.0 * matches) / (la + lb);
}
