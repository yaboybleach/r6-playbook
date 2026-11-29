"""Label Studio tasks for labelling the player's own mic phrases as strategy calls
(docs/phrase_labelling.md). Reads <prefix>_phrases.csv (r6playbook listen --phrases-only), adds each
phrase's context from the scan (map, round, side, phase, the bomb sites, the phrases around it),
and cuts a short clip of the player's mic so the words can be checked by ear.

    python tools/labelling/make_phrase_tasks.py out/batch out/recorded out/kanal_full out/match_0325
    -> datasets/phrases/labelstudio_tasks.json (+ datasets/phrases/audio/*.wav)

Only the player's own mic is used: teammates' voices are never cut or stored.
The pick favours phrases that look like plans (so the rare ones get labelled), plus a share of
everything else (so "not a plan" is measured too).
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import re
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

PLAN_HINT = re.compile(
    r"\b(let'?s|lets|we('re| are)? (gonna|going to|should|need to)|you guys|everyone|guys|we should|"
    r"hold|anchor|roam|rotate|retake|fall back|default|wait|slow|rush|fast|execute|hit|push|go|take|"
    r"plant|defuse|post.?plant|play (time|together|it)|trade|save|keep|use your|throw|smoke|flash|"
    r"stack|site|a site|b site|spawn|flank|together|stick)\b", re.I)
CLIP_PAD = (1.0, 1.5)          # seconds of mic before and after the phrase
MIC_TRACK = 2                  # third audio stream: the player's own mic (r6playbook.audio)


def prefixes(paths: list[str]) -> list[Path]:
    out = []
    for p in paths:
        p = Path(p)
        found = sorted(p.rglob("*_phrases.csv")) if p.is_dir() else [Path(str(p) + "_phrases.csv")]
        out += [Path(str(f)[: -len("_phrases.csv")]) for f in found if f.exists()]
    return sorted(set(out))


def context(prefix: Path) -> tuple[dict, list[dict]]:
    meta = json.loads(Path(str(prefix) + "_meta.json").read_text(encoding="utf-8"))
    rows = []
    with open(str(prefix) + "_frames.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append({"t": float(r["video_s"]), "round": r.get("round") or "", "phase": r.get("phase") or "",
                         "side": r.get("side") or "", "objective": r.get("objective") or ""})
    return meta, rows


def at(rows: list[dict], t: float) -> dict:
    """The frame reading nearest before t (rows are in time order)."""
    lo, hi = 0, len(rows) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if rows[mid]["t"] <= t:
            lo = mid
        else:
            hi = mid - 1
    return rows[lo] if rows else {}


def objectives(rows: list[dict], map_name: str | None) -> dict:
    """round -> the defended bomb site's two rooms ('2F Party Room / 2F Office'), snapped to the
    map's real room names (r6playbook.callouts.round_sites); attack rounds and misreads give none."""
    from r6playbook.callouts import round_sites
    rr = [{"video_s": r["t"], "round": int(r["round"]) if r["round"].isdigit() else None,
           "objective": r["objective"]} for r in rows]
    return {str(k): " / ".join(v) for k, v in round_sites(rr, map_name).items()}


def cut_clip(video: str, start: float, end: float, out: Path) -> bool:
    """The player's mic from start to end as a 16 kHz mono WAV."""
    import av
    try:
        with av.open(video) as c:
            if len(c.streams.audio) <= MIC_TRACK:
                return False
            s = c.streams.audio[MIC_TRACK]
            c.seek(int(max(0.0, start) / s.time_base), stream=s)
            rs = av.AudioResampler(format="s16", layout="mono", rate=16000)
            buf = []
            for fr in c.decode(s):
                if fr.time is None or fr.time + fr.samples / fr.sample_rate < start:
                    continue
                if fr.time > end:
                    break
                for f2 in rs.resample(fr):
                    buf.append(f2.to_ndarray().reshape(-1))
        if not buf:
            return False
        a = np.concatenate(buf)
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(a.astype(np.int16).tobytes())
        return True
    except Exception as e:                                  # noqa: BLE001
        print(f"  no clip for {out.name}: {e}")
        return False


def pick(cands: list[dict], n: int, plan_share: float, seed: int) -> list[dict]:
    rng = random.Random(seed)
    planish = [c for c in cands if PLAN_HINT.search(c["text"])]
    other = [c for c in cands if not PLAN_HINT.search(c["text"]) and c["words"] >= 2]
    k = min(len(planish), round(n * plan_share))
    got = rng.sample(planish, k) + rng.sample(other, min(len(other), n - k))
    return sorted(got, key=lambda c: (c["recording"], c["video_s"]))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("scans", nargs="+", help="scan prefixes or folders holding *_phrases.csv")
    ap.add_argument("--out", default="datasets/phrases")
    ap.add_argument("-n", type=int, default=150, help="how many phrases")
    ap.add_argument("--plan-share", type=float, default=0.7, help="share picked from plan-like phrases")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--skip", nargs="*", default=[], help="labels.json files whose phrases are done (a fresh batch)")
    ap.add_argument("--name", default="labelstudio_tasks.json", help="the tasks file's name")
    a = ap.parse_args(argv)
    # matched by the words and their time, not the file name: recordings are renamed after their scan
    done = {(r["text"].strip(), round(float(r["video_s"]), 1)) for f in a.skip
            for r in json.loads(Path(f).read_text(encoding="utf-8"))}
    out = Path(a.out)
    cands = []
    for prefix in prefixes(a.scans):
        try:
            meta, rows = context(prefix)
        except (OSError, ValueError, KeyError) as e:
            print(f"skipped {prefix.name}: {e}")
            continue
        sites = objectives(rows, meta.get("map"))
        from r6playbook.app.service import map_title
        with open(str(prefix) + "_phrases.csv", encoding="utf-8") as f:
            said = list(csv.DictReader(f))
        for i, p in enumerate(said):
            t = float(p["video_s"])
            fr = at(rows, t)
            cands.append({"recording": prefix.name, "video": meta.get("video") or "", "video_s": t,
                          "end_s": float(p.get("end_s") or t + 2), "text": p["text"].strip(),
                          "words": int(p.get("words") or len(p["text"].split())),
                          "before": said[i - 1]["text"].strip() if i else "",
                          "after": said[i + 1]["text"].strip() if i + 1 < len(said) else "",
                          "map": map_title(meta.get("map")), "round": fr.get("round", ""),
                          "side": fr.get("side", ""), "phase": fr.get("phase", "") or "between rounds",
                          "sites": sites.get(fr.get("round", ""), "")})
    cands = [c for c in cands if (c["text"], round(c["video_s"], 1)) not in done]
    print(f"{len(cands)} phrases in {len({c['recording'] for c in cands})} recordings" + (f" ({len(done)} already labelled, left out)" if done else ""))
    chosen = pick(cands, a.n, a.plan_share, a.seed)
    tasks = []
    for c in chosen:
        name = re.sub(r"[^\w.-]+", "_", f"{c['recording']}_{c['video_s']:.1f}") + ".wav"
        wav = out / "audio" / name
        has = wav.exists() or (c["video"] and Path(c["video"]).exists()
                               and cut_clip(c["video"], c["video_s"] - CLIP_PAD[0], c["end_s"] + CLIP_PAD[1], wav))
        rel = wav.resolve().relative_to(ROOT) if has else None
        tasks.append({"data": {
            "text": c["text"], "before": c["before"] or "-", "after": c["after"] or "-",
            "audio": "/data/local-files/?d=" + str(rel).replace("\\", "/") if rel else "",
            "where": f"{c['map']} · round {c['round'] or '?'} · {c['side'] or '?'} · {c['phase']}"
                     + (f" · sites: {c['sites']}" if c["sites"] else ""),
            "recording": c["recording"], "video_s": round(c["video_s"], 2)}})
    out.mkdir(parents=True, exist_ok=True)
    f = out / a.name
    f.write_text(json.dumps(tasks, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(tasks)} tasks ({sum(1 for t in tasks if t['data']['audio'])} with a mic clip) -> {f}")


if __name__ == "__main__":
    main()
