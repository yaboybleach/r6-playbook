import pytest

from r6playbook.app import hotkeys as hk
from r6playbook.app import service as svc


def test_combos_parse_and_normalise():
    assert hk.parse("Ctrl+Alt+R") == (hk.MOD_CONTROL | hk.MOD_ALT, ord("R"))
    assert hk.normal("alt+ctrl+r") == "Ctrl+Alt+R"
    assert hk.normal("Shift+F5") == "Shift+F5"
    assert hk.normal("Numpad7") == "Numpad7"                                   # the numpad works alone
    assert hk.normal("F15") == "F15" and hk.normal("Ctrl+NumpadPlus") == "Ctrl+NumpadPlus"
    assert hk.normal("") == ""
    with pytest.raises(hk.HotkeyError, match="Ctrl, Alt"):
        hk.parse("R")                                                          # a plain letter: games need it
    with pytest.raises(hk.HotkeyError):
        hk.parse("Ctrl+Banana")
    with pytest.raises(hk.HotkeyError):
        hk.parse("Hyper+R")


def test_settings_keep_only_usable_combos():
    d = hk.clean(None)
    assert d == {k: v[1] for k, v in hk.ACTIONS.items()}                       # the defaults
    d = hk.clean({"record": "alt+ctrl+r", "window": "Ctrl+Alt+R", "scan": "Q", "caller": "Numpad5"})
    assert d["record"] == "Ctrl+Alt+R" and d["window"] == ""                   # twice: the second is dropped
    assert d["scan"] == "" and d["caller"] == ""                              # no modifier; a numpad play key
    assert svc.clean_settings({"hotkeys": {"record": ""}, "numpad_calls": "x", "caller_side": "defense"},
                              svc.DEFAULTS)["numpad_calls"] == "game"


@pytest.fixture
def service(tmp_path):
    s = svc.Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path / "rs",
                    playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    s._game_running = lambda: False
    return s


def test_numpad_slots_call_undo_and_side(service):
    from r6playbook import playbook
    plays = playbook.load(service.play_store)
    atk = [p for p in plays if p["side"] == "attack"][:2]
    dfn = [p for p in plays if p["side"] == "defense"][:1]
    for p in atk + dfn:
        service.play_favorite({"id": p["id"], "on": True})
    v = service.caller_view()
    assert [p["id"] for p in v["slots"]["attack"]] == [p["id"] for p in atk]
    assert [p["n"] for p in v["slots"]["defense"]] == [1] and v["side"] == "attack"
    with pytest.raises(ValueError, match="slot 5"):
        service.caller_call(5)
    c = service.caller_call(2)
    assert c["play_id"] == atk[1]["id"] and c["source"] == "hotkey"
    assert [x["play_id"] for x in playbook.calls(service.play_calls)] == [atk[1]["id"]]
    assert service.caller_view()["last"]["play"] == atk[1]["name"]
    assert service.caller_undo()["play_id"] == atk[1]["id"]
    assert playbook.calls(service.play_calls) == [] and service.caller_undo() is None
    assert service.caller_side() == "defense" and service.settings["caller_side"] == "defense"
    assert service.caller_call(1)["play_id"] == dfn[0]["id"]
    order = service.play_favorites_order([atk[1]["id"], atk[0]["id"]])
    assert order[:2] == [atk[1]["id"], atk[0]["id"]]
    assert [p["id"] for p in service.caller_slots()["attack"]] == [atk[1]["id"], atk[0]["id"]]


def test_numpad_is_held_only_when_wanted(service):
    game = {"on": False}
    service._game_running = lambda: game["on"]
    assert not service.numpad_wanted()
    game["on"] = True
    assert service.numpad_wanted()
    service.settings["numpad_calls"] = "off"
    assert not service.numpad_wanted()
    service.settings["numpad_calls"] = "always"
    game["on"] = False
    assert service.numpad_wanted()


def test_scan_toggle(service, tmp_path):
    import sys
    folder = tmp_path / "replays"
    folder.mkdir()
    (folder / "a.mp4").write_bytes(b"x")
    service.settings["replays"] = str(folder)
    service.scans_dir = tmp_path / "recorded"
    service._scan_cmd = lambda video, out: [sys.executable, "-c", "import time; time.sleep(60)"]
    service._game_running = lambda: True                    # Siege open: the hotkey scans anyway
    assert service.scan_toggle() == "started"
    import time
    for _ in range(50):
        if service.scans:
            break
        time.sleep(0.1)
    assert service.scans and service.scans[0]["proc"].poll() is None     # running, though Siege is open
    assert service.scan_toggle() == "stopped"
    service.scans_dir.mkdir(exist_ok=True)
    (service.scans_dir / "a_fights.csv").write_text("round\n")
    assert service.scan_toggle() == "none"
