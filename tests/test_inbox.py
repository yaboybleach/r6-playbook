import json
from types import SimpleNamespace

import pytest

from r6hud import inbox, playbook

GUIDE = ("Bank defense guide. On CEO / Executive Lounge, Mute jams the Executive Lounge wall while Kaid covers "
         "the CEO hatch. Smoke holds Janitor. Roamer plays Stock and falls back through Skylight. " * 4)

DRAFT = {"name": "CEO Electric Hold", "side": "defense", "map": "Bank", "site": "",
         "kind": "setup / hold", "summary": "Deny the CEO walls with electricity and hold from inside.",
         "steps": ["Mute on the Lounge wall", "Kaid on the hatch", "Smoke anchors Janitor"],
         "operators": ["Mute", "Kaid", "Smoke"], "aliases": ["ceo hold"]}


def fake_ask(plays, skipped="general aim tips"):
    def ask(text, title, map_hint):
        assert len(text) <= inbox.MAX_TEXT
        return {"plays": plays, "skipped": skipped, "model": "claude-opus-5-5",
                "usage": {"input": 9000, "output": 800, "cost": 0.052}}
    return ask


def test_page_text_drops_scripts_and_menus():
    t, text = inbox.page_text("<html><title>Bank &amp; CEO</title><nav>Home Menu</nav><script>x=1</script>"
                              "<h1>CEO hold</h1><p>Mute on the wall.</p><footer>(c)</footer></html>")
    assert t == "Bank & CEO" and "Menu" not in text and "x=1" not in text and "(c)" not in text
    assert text.splitlines()[0] == "CEO hold" and "Mute on the wall." in text


def test_clean_draft_fixes_wrong_map_and_site():
    src = {"title": "Guide", "url": "https://example.com/g"}
    bank_site = playbook.sites("Bank")[0]
    d = inbox.clean_draft({**DRAFT, "site": bank_site}, src)
    assert d["map"] == "Bank" and d["site"] == bank_site and d["operators"] == ["Mute", "Kaid", "Smoke"]
    assert d["source"] == src
    assert inbox.clean_draft({**DRAFT, "site": "Nowhere Room"}, src)["site"] == ""
    assert inbox.clean_draft({**DRAFT, "map": "Atlantis"}, src)["map"] == ""
    assert inbox.clean_draft({**DRAFT, "kind": "nonsense"}, src)["kind"] == "site / hit"
    assert inbox.clean_draft({**DRAFT, "name": " "}, src) is None


def test_run_stores_drafts_not_the_guide(tmp_path):
    st = tmp_path / "inbox.json"
    it = inbox.start(st, "", "https://example.com/g")
    assert it["status"] == "working"
    got = inbox.run(st, it["id"], GUIDE, "https://example.com/g", "Bank", ask=fake_ask([DRAFT, {**DRAFT, "name": ""}]))
    assert got["status"] == "done" and len(got["drafts"]) == 1 and got["drafts"][0]["state"] == "new"
    assert got["usage"]["cost"] == 0.052 and got["skipped"] == "general aim tips"
    assert "Janitor. Roamer plays" not in st.read_text(encoding="utf-8")       # the guide's text isn't kept
    short = inbox.start(st, "x", None)
    assert "too little" in inbox.run(st, short["id"], "tiny", None, None, ask=fake_ask([DRAFT]))["error"]
    bad = inbox.start(st, "x", "ftp://nope")
    assert "http" in inbox.run(st, bad["id"], None, "ftp://nope", None)["error"]
    assert inbox.decide(st, it["id"], 0, "discarded")["state"] == "discarded"
    with pytest.raises(inbox.InboxError):
        inbox.decide(st, it["id"], 5, "mine")
    assert inbox.remove(st, it["id"]) and len(inbox.items(st)) == 2


class FakeClient:
    def __init__(self, text, stop="end_turn"):
        self.calls = []
        resp = SimpleNamespace(stop_reason=stop, model="claude-opus-5-5",
                               content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
                               usage=SimpleNamespace(input_tokens=10000, output_tokens=1000))
        outer = self

        class _M:
            def create(self, **kw):
                outer.calls.append(kw)
                return resp
        self.beta = SimpleNamespace(messages=_M())


def test_ask_claude_request_and_answer():
    c = FakeClient(json.dumps({"plays": [DRAFT], "skipped": ""}))
    got = inbox.ask_claude(GUIDE, "Bank guide", "Bank", client=c)
    kw = c.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["output_config"]["format"]["type"] == "json_schema" and "thinking" not in kw
    assert "Bank" in kw["messages"][0]["content"] and "<guide>" in kw["messages"][0]["content"]
    assert got["plays"][0]["name"] == "CEO Electric Hold" and got["usage"]["cost"] == pytest.approx(0.06)
    with pytest.raises(inbox.InboxError):
        inbox.ask_claude(GUIDE, "", None, client=FakeClient("", stop="refusal"))
    with pytest.raises(inbox.InboxError):
        inbox.ask_claude(GUIDE, "", None, client=FakeClient("not json"))


def test_service_inbox_add(tmp_path, monkeypatch):
    from r6hud.app.service import Service
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path, playbook_dir=tmp_path,
                profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    it = inbox.start(s.inbox_store, "", "https://example.com/g")
    inbox.run(s.inbox_store, it["id"], GUIDE, "https://example.com/g", None, ask=fake_ask([DRAFT, DRAFT]))
    v = s.inbox()
    assert v["new"] == 2 and v["spent"] == 0.052
    p = s.inbox_add({"item_id": it["id"], "index": 0, "to": "mine", "play": {"name": "CEO Hold (ours)"}})
    assert p["origin"] == "mine" and p["name"] == "CEO Hold (ours)" and p["operators"] == ["Mute", "Kaid", "Smoke"]
    assert p["source"]["url"] == "https://example.com/g"
    mine = next(x for x in playbook.load(s.play_store) if x["id"] == p["id"])
    assert mine["source"]["url"] == "https://example.com/g"
    again = playbook.save({k: v for k, v in mine.items() if k not in ("operators", "source")} | {"summary": "edited"}, s.play_store)
    assert again["summary"] == "edited" and again["operators"] == ["Mute", "Kaid", "Smoke"] and again["source"]
    assert s.inbox()["new"] == 1
    with pytest.raises(ValueError):
        s.inbox_add({"item_id": it["id"], "index": 1, "to": "team"})        # no team folder or roster
    monkeypatch.setattr(inbox, "api_key", lambda: None)
    with pytest.raises(inbox.InboxError):
        s.inbox_import({"url": "https://example.com"})
