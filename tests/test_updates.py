import json
import sys

import pytest

from r6playbook import updates
from r6playbook.launcher import main
from r6playbook.paths import cli_cmd


def test_versions_order():
    k = updates.version_key
    assert k("1.0.0b1") < k("1.0.0b2") < k("1.0.0rc1") < k("1.0.0") < k("1.0.1") < k("1.1.0")
    assert k("nonsense") < k("0.0.1")


def _keys():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    k = Ed25519PrivateKey.generate()
    priv = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    pub = k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return priv, pub


def _release(team, version="1.0.0b2", payload=b"installer bytes" * 1000, priv=None):
    rel = team / "Releases"
    rel.mkdir(parents=True, exist_ok=True)
    inst = rel / f"R6PlaybookSetup-{version}.exe"
    inst.write_bytes(payload)
    meta = {"version": version, "installer": inst.name, "source": "src.zip", "notes": "Fixes", "date": "2026-11-30",
            "size": len(payload), "sha256": updates.sha256(inst)}
    if priv:
        meta["signature"] = updates.sign(meta, priv)
    (rel / "latest.json").write_text(json.dumps(meta), encoding="utf-8")
    return inst, meta


def test_update_from_the_team_folder(tmp_path):
    priv, pub = _keys()
    assert updates.check(None)["available"] is None
    (tmp_path / "Releases").mkdir()
    assert updates.check(tmp_path, public_pem=pub)["available"] is None              # no latest.json
    inst, meta = _release(tmp_path, priv=priv)
    u = updates.check(tmp_path, "1.0.0b1", public_pem=pub)
    assert u["available"] == "1.0.0b2" and u["installer"].endswith(inst.name) and u["notes"] == "Fixes" and not u["error"]
    assert updates.check(tmp_path, "1.0.0b2", public_pem=pub)["available"] is None    # already on it
    inst.unlink()
    assert updates.check(tmp_path, "1.0.0b1", public_pem=pub)["available"] is None    # installer not synced yet


def test_unsigned_or_tampered_releases_are_refused(tmp_path):
    priv, pub = _keys()
    other, _ = _keys()
    _release(tmp_path)                                                                 # no signature
    assert updates.check(tmp_path, "1.0.0b1", public_pem=pub)["error"] and not updates.check(tmp_path, "1.0.0b1", public_pem=pub)["available"]
    _release(tmp_path, priv=other)                                                     # someone else's key
    assert "isn't signed" in updates.check(tmp_path, "1.0.0b1", public_pem=pub)["error"]
    inst, meta = _release(tmp_path, priv=priv)
    meta["sha256"] = "0" * 64                                                          # a changed field
    (tmp_path / "Releases" / "latest.json").write_text(json.dumps(meta), encoding="utf-8")
    assert updates.check(tmp_path, "1.0.0b1", public_pem=pub)["error"]
    meta = {**meta, "installer": r"..\..\evil.exe"}
    meta["signature"] = updates.sign(meta, priv)
    (tmp_path / "Releases" / "latest.json").write_text(json.dumps(meta), encoding="utf-8")
    assert updates.check(tmp_path, "1.0.0b1", public_pem=pub)["available"] is None     # only a file in Releases


def test_prepare_checks_the_copy(tmp_path):
    priv, pub = _keys()
    inst, meta = _release(tmp_path / "team", priv=priv)
    out = tmp_path / "updates"
    (out).mkdir()
    (out / "R6PlaybookSetup-1.0.0b1.exe").write_bytes(b"old")
    seen = []
    p = updates.prepare(inst, meta, out, progress=lambda d, t: seen.append((d, t)))
    assert p.read_bytes() == inst.read_bytes() and updates.is_prepared(meta, out) and seen[-1] == (meta["size"], meta["size"])
    assert [f.name for f in out.iterdir()] == [p.name]                                 # the old copy is gone
    with pytest.raises(updates.UpdateError, match="paused"):
        p.unlink()
        updates.prepare(inst, meta, out, should_stop=lambda: True)
    assert not list(out.iterdir())                                                     # no half copy left
    inst.write_bytes(b"swapped after signing" * 100)                                   # tampered or still syncing
    with pytest.raises(updates.UpdateError, match="doesn't match"):
        updates.prepare(inst, {**meta, "size": inst.stat().st_size}, out)
    assert not list(out.iterdir())


def test_install_hands_over_silently(tmp_path):
    priv, pub = _keys()
    inst, meta = _release(tmp_path, priv=priv)
    calls = []
    updates.install(inst, meta, tmp_path, popen=lambda cmd, **kw: calls.append((cmd, kw)))
    cmd, kw = calls[0]
    assert cmd[0] == str(inst) and "/SILENT" in cmd and "/RELAUNCH=1" in cmd and any(c.startswith("/LOG=") for c in cmd)
    if sys.platform == "win32":
        assert kw["creationflags"] & updates.CREATE_BREAKAWAY_FROM_JOB                 # outlives the app
    inst.write_bytes(b"changed")
    with pytest.raises(updates.UpdateError):
        updates.install(inst, meta, tmp_path, popen=lambda *a, **k: None)


def test_service_updater(tmp_path, monkeypatch):
    from r6playbook.app.service import Service
    priv, pub = _keys()
    monkeypatch.setattr(updates, "verify", lambda latest, public_pem=None, _v=updates.verify: _v(latest, pub))
    monkeypatch.setattr(updates, "__version__", "1.0.0b1")
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path,
                playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    team = tmp_path / "team"
    team.mkdir()
    s.settings["snapshot_folder"] = str(team)
    _release(team, priv=priv)
    game = {"on": True}
    s._game_running = lambda: game["on"]
    monkeypatch.setattr(updates, "check", lambda f, current="1.0.0b1", public_pem=None, _c=updates.check: _c(f, "1.0.0b1", pub))
    assert s.prepare_update()["state"] == "none"                                       # Siege running: not even copied
    game["on"] = False
    notes = []
    s.notify_fn = lambda t, x: notes.append(t)
    assert s.prepare_update()["state"] == "ready" and notes == ["R6 Playbook 1.0.0b2 is ready"]
    s.prepare_update()
    assert len(notes) == 1
    info = s.update_info()
    assert info["available"] == "1.0.0b2" and info["update"]["state"] == "ready" and info["blocked"] is None
    with pytest.raises(ValueError):
        s.install_update()                                                             # no quit_fn: can't hand over
    started, quit_called = [], []
    monkeypatch.setattr(updates, "install", lambda *a, **k: started.append(a))
    s.quit_fn = lambda: quit_called.append(1)
    game["on"] = True
    with pytest.raises(ValueError, match="close Siege"):
        s.install_update()
    game["on"] = False
    assert s.install_update()["state"] == "installing" and started
    import time
    time.sleep(1.5)
    assert quit_called == [1]


def test_launcher_and_cli_cmd(capsys):
    from r6playbook import __version__
    assert main(["--version"]) == 0 and capsys.readouterr().out.strip() == __version__
    assert cli_cmd("scan", "x.mp4")[1:] == ["-m", "r6playbook.cli", "scan", "x.mp4"]


def test_outcome_after_the_restart(tmp_path):
    priv, pub = _keys()
    inst, meta = _release(tmp_path / "team", priv=priv)
    out = tmp_path / "updates"
    p = updates.prepare(inst, meta, out)
    assert updates.outcome(out, "1.0.0b1") is None                                     # nothing installed yet
    updates.install(p, meta, out, popen=lambda *a, **k: None, current="1.0.0b1")
    o = updates.outcome(out, "1.0.0b1")
    assert o["state"] == "installing" and o["to"] == "1.0.0b2" and o["notes"] == "Fixes"
    log = out / "install.log"
    log.write_text("2026-11-30 10:00:01.000   Rolling back changes.\n2026-11-30 10:00:02.000   Log closed.\n")
    o = updates.outcome(out, "1.0.0b1")
    assert o["state"] == "failed" and "Rolling back" in o["why"] and p.exists()        # kept for Try again
    log.unlink()
    assert updates.outcome(out, "1.0.0b1", now=__import__("time").time() + 3600)["state"] == "failed"   # never finished
    o = updates.outcome(out, "1.0.0b2")
    assert o["state"] == "updated" and not p.exists()                                  # the 1.3 GB copy is gone
    updates.dismiss(out)
    assert updates.outcome(out, "1.0.0b2") is None and (out / updates.LAST).exists()


def test_install_log_result(tmp_path):
    log = tmp_path / "install.log"
    assert updates.install_log_result(log)[0] == "running"
    log.write_text("2026-11-30 10:00:00.000   Setup version: Inno Setup 6\n")
    assert updates.install_log_result(log)[0] == "running"
    log.write_text("x   Installation process succeeded.\nx   Log closed.\n")
    assert updates.install_log_result(log) == ("ok", "")
