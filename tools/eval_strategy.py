"""How well r6playbook.strategy agrees with your own labels (datasets/phrases/labels.json).

    python tools/eval_strategy.py [--show]

Precision: of the phrases it calls a plan of some kind, how many you labelled that kind.
Recall: of your plans of a kind, how many it found. "Enemy info" and "not a plan" both count as
not a plan here (enemy info is the callout parser's job). Scored on the words Whisper heard.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from r6playbook.strategy import parse_strategy  # noqa: E402

NOT = {"not a plan", "enemy info", None}


def evaluate(rows: list[dict], show: bool = False) -> dict:
    tp, fp, fn = Counter(), Counter(), Counter()
    for r in rows:
        text = r["text"]          # what Whisper heard; your fixes feed its vocabulary, not this score
        truth = None if r["type"] in NOT else r["type"]
        mp = (r.get("where") or "").split(" ")[0]
        got = parse_strategy(text, None if mp in ("", "Unknown") else mp)
        guess = got["kind"] if got else None
        if guess and guess == truth:
            tp[guess] += 1
        else:
            if guess:
                fp[guess] += 1
            if truth:
                fn[truth] += 1
        if show and guess != truth:
            print(f"  you: {truth or '-':18} it: {guess or '-':18} {text[:90]}"
                  + (f"   [matched: {got['match']}]" if got else ""))
    kinds = sorted(set(tp) | set(fp) | set(fn))
    out = {}
    for k in kinds:
        p = tp[k] / (tp[k] + fp[k]) if tp[k] + fp[k] else None
        r_ = tp[k] / (tp[k] + fn[k]) if tp[k] + fn[k] else None
        out[k] = (tp[k], fp[k], fn[k], p, r_)
    T, F, N = sum(tp.values()), sum(fp.values()), sum(fn.values())
    out["all plans"] = (T, F, N, T / (T + F) if T + F else None, T / (T + N) if T + N else None)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--labels", default="datasets/phrases/labels.json")
    ap.add_argument("--show", action="store_true", help="list every disagreement")
    ap.add_argument("--gate", type=float, default=0, help="exit 1 if overall precision is below this (0.9)")
    ap.add_argument("--kind-gate", type=float, default=0, help="exit 1 if any kind's precision is below this (0.85)")
    a = ap.parse_args(argv)
    rows = json.loads(Path(a.labels).read_text(encoding="utf-8"))
    res = evaluate(rows, a.show)
    print(f"{'kind':20} {'right':>5} {'wrong':>5} {'missed':>6} {'precision':>9} {'recall':>7}")
    f = lambda x: "  -" if x is None else f"{x:.0%}"
    for k, (t, fp, fn, p, r) in res.items():
        print(f"{k:20} {t:5} {fp:5} {fn:6} {f(p):>9} {f(r):>7}")
    low = [k for k, v in res.items() if k != "all plans" and v[3] is not None and v[3] < a.kind_gate]
    overall = res["all plans"][3] or 0
    if overall < a.gate or low:
        print(f"GATE FAILED: overall {overall:.0%} (needs {a.gate:.0%})" + (f"; low: {', '.join(low)}" if low else ""))
        sys.exit(1)


if __name__ == "__main__":
    main()
