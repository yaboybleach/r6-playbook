"""For remux.test.ts. Two commands:
  frag SRC OUT FLAGS  a fragmented copy of a recording (as Overwolf's recorder writes them)
  packets FILE...     each file's packets (stream, pts, dts, keyframe, md5) and streams, as JSON
  remux FILE          r6playbook.remux on FILE (in place)
"""
import hashlib
import json
import sys

import av


def frag(src, out, flags):
    with av.open(src) as inp, av.open(out, "w", format="mp4", options={"movflags": flags}) as o:
        ss = [s for s in inp.streams if s.type in ("video", "audio")]
        m = {s.index: o.add_stream_from_template(s) for s in ss}
        for p in inp.demux(*ss):
            if p.dts is None:
                continue
            p.stream = m[p.stream.index]
            o.mux(p)


def packets(f):
    with av.open(f) as c:
        streams = [[s.type, str(s.time_base), s.codec_context.name] for s in c.streams]
        h = {}
        for p in c.demux():
            if p.dts is None:
                continue
            h.setdefault(p.stream.index, hashlib.md5())
            h[p.stream.index].update(f"{p.pts},{p.dts},{p.is_keyframe},{hashlib.md5(bytes(p)).hexdigest()};".encode())
    first = []
    with av.open(f) as c:                       # again: the demux above reached the end
        v = c.streams.video[0]
        for fr in c.decode(v):
            first.append(float(fr.pts * v.time_base))
            if len(first) >= 5:
                break
    return {"streams": streams, "packets": {str(k): x.hexdigest() for k, x in h.items()}, "first_frames": first}


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "frag":
        frag(*sys.argv[2:5])
    elif cmd == "remux":
        from r6playbook import remux
        print(remux.remux(sys.argv[2]))
    else:
        print(json.dumps({f: packets(f) for f in sys.argv[2:]}))
