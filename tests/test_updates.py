import json

from r6playbook import updates
from r6playbook.launcher import main
from r6playbook.paths import cli_cmd


def test_versions_order():
    k = updates.version_key
    assert k("1.0.0b1") < k("1.0.0b2") < k("1.0.0rc1") < k("1.0.0") < k("1.0.1") < k("1.1.0")
    assert k("nonsense") < k("0.0.1")


def test_update_from_the_team_folder(tmp_path):
    assert updates.check(None)["available"] is None
    rel = tmp_path / "Releases"
    rel.mkdir()
    assert updates.check(tmp_path)["available"] is None                    # no latest.json
    (rel / "latest.json").write_text(json.dumps({"version": "1.0.0b2", "installer": "R6PlaybookSetup-1.0.0b2.exe",
                                                 "notes": "Fixes"}), encoding="utf-8")
    assert updates.check(tmp_path, "1.0.0b1")["available"] is None         # installer not synced yet
    (rel / "R6PlaybookSetup-1.0.0b2.exe").write_bytes(b"x")
    u = updates.check(tmp_path, "1.0.0b1")
    assert u["available"] == "1.0.0b2" and u["installer"].endswith("R6PlaybookSetup-1.0.0b2.exe") and u["notes"] == "Fixes"
    assert updates.check(tmp_path, "1.0.0b2")["available"] is None         # already on it


def test_launcher_and_cli_cmd(capsys):
    from r6playbook import __version__
    assert main(["--version"]) == 0 and capsys.readouterr().out.strip() == __version__
    assert cli_cmd("scan", "x.mp4")[1:] == ["-m", "r6playbook.cli", "scan", "x.mp4"]
