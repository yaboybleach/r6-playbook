"""r6playbook.layouts and the app's export / import (Edit + > Layouts)."""
import json

import pytest

from r6playbook import layouts
from r6playbook.app import service as svc
from tests.test_app import service  # noqa: F401  (the fixture)

L = {"tabs": {"order": ["home", "team"], "hidden": ["tips"]},
     "pages": {"home": [{"id": "home.last", "x": 0, "y": 0, "w": 12, "h": 6}, {"id": "team.weak", "x": 0, "y": 6, "w": 7, "h": 6}],
               "team.week": [{"id": "week.tiles", "x": 0, "y": 0, "w": 12, "h": 3}]},
     "seen": ["home.last", "team.weak", "week.tiles"]}


def test_export_list_and_read(tmp_path):
    f = layouts.export(L, "Night / layout", tmp_path / "Layouts", by="yaboybleach")
    assert f.name == "Night  layout.json"
    [x] = layouts.listing(tmp_path / "Layouts")
    assert x["name"] == "Night  layout" and x["by"] == "yaboybleach" and x["path"] == str(f)
    assert layouts.read(f)["layout"] == L


def test_other_files_are_refused(tmp_path):
    (tmp_path / "x.json").write_text(json.dumps({"app": "something else", "layout": {}}))
    (tmp_path / "y.txt").write_text("hi")
    (tmp_path / "z.json").write_text("not json")
    assert layouts.listing(tmp_path) == []
    for n in ("x.json", "y.txt", "z.json"):
        with pytest.raises(ValueError, match="isn't an R6 Playbook layout"):
            layouts.read(tmp_path / n)


def test_any_page_or_sub_view_is_a_layout_unit():
    c = svc.clean_layout(L)
    assert set(c["pages"]) == {"home", "team.week"} and c["pages"]["home"][1]["id"] == "team.weak"
    assert svc.clean_layout({"pages": {"bad page!": [{"id": "a", "x": 0, "y": 0, "w": 1, "h": 1}]}})["pages"] == {}


def test_the_app_exports_and_imports(service, tmp_path):  # noqa: F811
    with pytest.raises(ValueError, match="Edit \\+"):
        service.layouts_export("x", str(tmp_path))                  # nothing arranged yet
    r = service.layouts_export("Mine", str(tmp_path), L)            # the layout on screen
    assert r["path"].endswith("Mine.json") and [f["name"] for f in r["files"]] == ["Mine"]
    v = service.layouts_view(str(tmp_path))
    assert v["folder"] == str(tmp_path) and len(v["files"]) == 1
    got = service.layouts_import(r["path"])
    assert got["name"] == "Mine" and service.settings["layout"]["pages"]["team.week"][0]["id"] == "week.tiles"
    assert service.layouts_view()["default"].endswith("layouts")    # no team folder: the app's own folder
    team = tmp_path / "team"
    team.mkdir()
    service.settings["snapshot_folder"] = str(team)
    assert service.layouts_view()["default"] == str(team / "Layouts")
