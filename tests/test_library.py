"""The YouTube play library (r6playbook.library): chapters and tags; the API is never called here."""
import json

from r6playbook import library


def test_chapters_need_a_real_list_from_zero():
    desc = "Watch more!\n0:00 Intro\n1:30 Goyo Basement Setup\n12:05 Ace Warehouse Push https://x.y\n1:02:03 Outro"
    got = library.chapters(desc, duration_s=4000)
    assert [(c["t"], c["title"]) for c in got] == [(0, "Intro"), (90, "Goyo Basement Setup"), (725, "Ace Warehouse Push"),
                                                   (3723, "Outro")]
    assert library.chapters("1:00 a\n2:00 b\n3:00 c") == []                 # doesn't start at 0:00
    assert library.chapters("0:00 a\n2:00 b") == []                       # too few
    assert library.chapters("0:00 a\n5:00 b\n3:00 c") == []               # out of order


def test_tags_name_map_side_site_and_plan():
    terms = library.load_terms()
    t = library.tag("Bank Defense: CEO Office anchor setup", terms)
    assert t["maps"] == ["bank"] and t["side"] == "defense" and "setup" in t["plans"]
    assert any(s["site"].startswith("CEO") for s in t["sites"])
    assert library.tag("Ela CCTV hold", terms)["plans"] == ["hold"]


def test_build_keeps_titles_and_chapters_not_descriptions(tmp_path, monkeypatch):
    def fake(path, key, **p):
        if path == "channels":
            return {"items": [{"id": "C1", "snippet": {"title": "Creator"}, "contentDetails": {"relatedPlaylists": {"uploads": "U1"}}}]}
        if path == "playlistItems":
            return {"items": [{"contentDetails": {"videoId": "aaaaaaaaaaa"}}]}
        return {"items": [{"id": i, "snippet": {"title": "Oregon Attack guide", "channelTitle": "Creator", "publishedAt": "2026-11-20T00:00:00Z",
                                                "description": "secret words\n0:00 Intro\n1:00 Basement hit\n2:00 Plant"},
                           "contentDetails": {"duration": "PT10M"}} for i in p["id"].split(",")]}
    monkeypatch.setattr(library, "_get", fake)
    lib = library.build(["@Creator"], ["bbbbbbbbbbb"], key="k", store=tmp_path / "lib.json", log=lambda *a: None)
    assert [v["id"] for v in lib["videos"]] == ["aaaaaaaaaaa", "bbbbbbbbbbb"]
    saved = (tmp_path / "lib.json").read_text(encoding="utf-8")
    assert "secret words" not in saved and json.loads(saved)["videos"][0]["chapters"][1]["title"] == "Basement hit"
    assert lib["videos"][0]["tags"]["maps"] == ["oregon"] and lib["videos"][0]["tags"]["side"] == "attack"
