"""r6playbook.teamfolder: setting up the squad's team folder on Google Drive or OneDrive."""
import json

import pytest

from r6playbook import snapshot, teamfolder


@pytest.fixture
def drives(tmp_path, monkeypatch):
    g = tmp_path / "G" / "My Drive"
    o = tmp_path / "home" / "OneDrive"
    g.mkdir(parents=True)
    o.mkdir(parents=True)
    monkeypatch.setattr(snapshot, "find_google_drive", lambda: g)
    for var in ("OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OneDrive", str(o))
    monkeypatch.setattr(teamfolder.os.path, "expanduser", lambda p: str(tmp_path / "home"))
    return g, o


def test_both_clouds_are_found(drives):
    g, o = drives
    cs = teamfolder.clouds()
    assert [(c["id"], c["root"]) for c in cs] == [("google", str(g)), ("onedrive", str(o))]


def test_create_makes_a_team_folder_with_you_as_igl(drives):
    g, o = drives
    me = {"profile_id": "p-1", "name": "yaboybleach"}
    f = teamfolder.create("onedrive", "Night Squad", me)
    assert f == o / "Night Squad" and snapshot.is_team_folder(f)
    roster = json.loads((f / "team.json").read_text())
    assert roster["igl"] == "p-1" and roster["members"][0]["name"] == "yaboybleach" and roster["name"] == "Night Squad"
    with pytest.raises(ValueError, match="already a team folder"):
        teamfolder.create("onedrive", "Night Squad", me)
    with pytest.raises(ValueError, match="isn't on this PC"):
        teamfolder.create("dropbox", "x", me)


def test_a_teammate_finds_the_shared_folder(drives):
    g, o = drives
    teamfolder.create("google", "Squad A", {"profile_id": "p-1", "name": "a"})
    (g / "Mine" / "Squad B").mkdir(parents=True)                 # a shortcut put inside a folder of your own
    (g / "Mine" / "Squad B" / "team.json").write_text(json.dumps({"name": "Squad B", "members": []}))
    (o / "Not a team").mkdir()
    found = teamfolder.team_folders()
    assert [(x["name"], x["cloud"]) for x in found] == [("Squad A", "Google Drive"), ("Squad B", "Google Drive")]


def test_names_are_safe():
    assert teamfolder.safe_name('  a<b>:c/d  ') == "abcd"
    assert teamfolder.safe_name("") == teamfolder.DEFAULT_NAME


def test_joining_needs_a_roster(service, tmp_path):  # noqa: F811 - the app's service fixture
    plain = tmp_path / "plain"
    plain.mkdir()
    with pytest.raises(ValueError, match="no team roster"):
        service.teamfolder_use(str(plain))
    team = tmp_path / "team"
    team.mkdir()
    (team / "team.json").write_text(json.dumps({"name": "Ours", "members": []}))
    v = service.teamfolder_use(str(team))
    assert v["current"] == str(team) and v["current_ok"] and v["current_name"] == "Ours"
    assert service.settings["snapshot_folder"] == str(team)


from tests.test_app import service  # noqa: E402,F401  (the fixture)
