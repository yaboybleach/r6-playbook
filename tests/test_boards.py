"""Strat boards (r6playbook.boards) and the service's board routes."""
import base64
import io
import json

import pytest
from PIL import Image

from r6playbook import boards


def png_data_url(w=2400, h=1350):
    b = io.BytesIO()
    Image.new("RGB", (w, h), (40, 60, 80)).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_clean_keeps_what_fits_and_drops_the_rest():
    raw = {"floors": [{"id": "f1", "name": "  2F   east "}, {"id": "f1", "name": "dup"}, {"id": "bad id!", "name": "x"}],
           "steps": [{"id": "s1", "title": "Prep", "text": "drones"}, {"id": "s2", "title": "Hit"}],
           "items": [{"kind": "path", "floor": "f1", "step": "s2", "pts": [[0.1, 0.2], [1.7, -3]], "label": "Ash"},
                     {"kind": "path", "floor": "f1", "pts": [[0.5, 0.5]]},                     # a path needs 2 points
                     {"kind": "laser", "floor": "f1", "pts": [[0.5, 0.5]]},                    # not a kind
                     {"kind": "drone", "floor": "f9", "pts": [[0.5, 0.5]]},                    # no such floor
                     {"kind": "op", "floor": "f1", "step": "zz", "pts": [[0.3, 0.3]], "label": "x" * 80}]}
    b = boards.clean(raw, "p1", "Bank")
    assert [f["name"] for f in b["floors"]] == ["2F east"] and [s["id"] for s in b["steps"]] == ["s1", "s2"]
    assert [i["kind"] for i in b["items"]] == ["path", "op"]
    assert b["items"][0]["pts"][1] == [1.0, 0.0] and b["items"][1]["step"] is None and len(b["items"][1]["label"]) == 30
    assert boards.clean({}, "p1", None)["floors"][0]["name"] == "1F"
    with pytest.raises(boards.BoardError):
        boards.clean("nope", "p1", None)


def test_save_load_and_screenshots(tmp_path):
    b = boards.clean({"items": [{"kind": "smoke", "floor": "f1", "pts": [[0.2, 0.2]]}]}, "p1", "Calypso Casino")
    saved = boards.save(tmp_path, b, by="Billy")
    assert saved["by"] == "Billy" and boards.load(tmp_path, "p1", "Calypso Casino")["items"][0]["kind"] == "smoke"
    assert boards.load(tmp_path, "p1", "Bank") is None and boards.has_board([tmp_path], "p1", "Calypso Casino")
    img = boards.save_image(tmp_path, "p1", "Calypso Casino", "f1", png_data_url())
    assert (img["w"], img["h"]) == (boards.IMAGE_W, 1080) and boards.image_file(tmp_path, img["image"])
    assert boards.image_file(tmp_path, "../secret.jpg") is None and boards.image_file(tmp_path, "x.png") is None
    with pytest.raises(boards.BoardError):
        boards.save_image(tmp_path, "p1", None, "f1", "data:text/plain;base64,aGk=")
    with pytest.raises(boards.BoardError):
        boards.save_image(tmp_path, "p1", None, "f1", "data:image/png;base64," + base64.b64encode(b"not a png").decode())
    other = tmp_path / "other"                                  # another editor's save copies the screenshot
    b2 = {**b, "floors": [{**b["floors"][0], "image": img["image"]}]}
    boards.save(other, b2, by="Backup", images_from=tmp_path)
    assert (other / img["image"]).exists()


def test_team_board_newest_wins(tmp_path):
    a, c = tmp_path / "a", tmp_path / "c"
    boards.save(a, boards.clean({"steps": [{"id": "s1", "title": "old"}]}, "t-1", "Bank"))
    b = boards.clean({"steps": [{"id": "s1", "title": "new"}]}, "t-1", "Bank")
    saved = boards.save(c, b)
    data = json.loads((c / f"{boards.key('t-1', 'Bank')}.json").read_text())
    data["updated"] = "2099-01-01T00:00:00"
    (c / f"{boards.key('t-1', 'Bank')}.json").write_text(json.dumps(data))
    best, where = boards.team_board(None, [a, c], "t-1", "Bank")
    assert best["steps"][0]["title"] == "new" and where == c and saved["play_id"] == "t-1"


def test_service_board_for_your_own_play(tmp_path):
    from r6playbook.app.service import Service
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                replay_store=tmp_path / "r", playbook_dir=tmp_path, profile_path=tmp_path / "p.json",
                phone_devices=tmp_path / "d.json")
    g = s.board_get("s-fast-hit", "Bank")
    assert g["new"] and g["editable"] and not g["team"] and g["play"]["name"] == "Fast Hit"
    img = s.board_image({"play": "s-fast-hit", "map": "Bank", "floor": "f1", "data": png_data_url(800, 450)})
    board = {**g["board"], "floors": [{**g["board"]["floors"][0], **img}],
             "items": [{"kind": "path", "floor": "f1", "step": "s1", "pts": [[0.1, 0.9], [0.5, 0.4]], "label": "Ash"}]}
    s.board_save({"play": "s-fast-hit", "map": "Bank", "board": board})
    g2 = s.board_get("s-fast-hit", "Bank")
    assert not g2["new"] and g2["board"]["items"][0]["label"] == "Ash" and g2["board"]["floors"][0]["w"] == 800
    assert s.board_image_file("s-fast-hit", "Bank", img["image"]).exists()
    assert s.board_list("Bank", ["s-fast-hit", "s-split"]) == {"s-fast-hit": True}
    with pytest.raises(boards.BoardError):
        s.board_get("t-123", "Bank")                                # a team play without a team folder


@pytest.mark.parametrize("name,want", [
    ("Bank 2F.png", ("Bank", "2F")), ("bank_basement.jpg", ("Bank", "Basement")),
    ("Bank/1st floor.png", ("Bank", "1F")), ("Kafe - Roof.webp", ("Kafe Dostoyevsky", "Roof")),
    ("calypso casino b.png", ("Calypso Casino", "Basement")), ("StadiumBravo_2F.png", ("Stadium Bravo", "2F")),
    ("bank2f.png", ("Bank", "2F")), ("Villa Ground Floor.png", ("Villa", "1F")),
    ("maps/Clubhouse/Clubhouse 3rd floor.png", ("Clubhouse", "3F")), ("Bank.png", ("Bank", None)),
    ("random.png", (None, "Random")), ("Coastline/east wing.png", ("Coastline", "East Wing")),
])
def test_blueprint_names(name, want):
    m = boards.match_name(name)
    assert (m["map"], m["floor"]) == want


def test_blueprint_library_and_new_boards(tmp_path):
    from r6playbook.app.service import Service
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                replay_store=tmp_path / "r", playbook_dir=tmp_path, profile_path=tmp_path / "p.json",
                phone_devices=tmp_path / "d.json")
    for fl in ("Roof", "2F", "Basement", "1F"):
        s.blueprint_add({"map": "Bank", "floor": fl, "data": png_data_url(3000, 1500)})
    lib = s.blueprints_view()["library"]
    assert lib[0]["map"] == "Bank" and [f["name"] for f in lib[0]["floors"]] == ["Basement", "1F", "2F", "Roof"]
    assert lib[0]["floors"][0]["w"] == boards.BLUEPRINT_W
    with pytest.raises(boards.BoardError):
        s.blueprint_add({"map": "Nowhere", "floor": "1F", "data": png_data_url()})
    m = s.blueprints_match(["Bank 2F.png", "Bank/3F.png", "x.png"])
    assert [(x["map"], x["floor"], x["exists"]) for x in m] == [("Bank", "2F", True), ("Bank", "3F", False), (None, "X", False)]

    g = s.board_get("s-fast-hit", "Bank")                       # a new board starts with the blueprints
    assert [f["name"] for f in g["board"]["floors"]] == ["Basement", "1F", "2F", "Roof"] and len(g["blueprints"]) == 4
    assert s.board_image_file("s-fast-hit", "Bank", g["board"]["floors"][1]["image"]).exists()
    s.board_save({"play": "s-fast-hit", "map": "Bank", "board": g["board"]})
    img = g["board"]["floors"][1]["image"]
    assert (s.board_dir / img).exists()                         # the board keeps its own copy
    s.blueprint_add({"map": "Bank", "floor": "1F", "data": png_data_url(800, 450)})   # replacing one...
    assert not (s.blueprint_dir / img).exists() and s.board_image_file("s-fast-hit", "Bank", img).exists()
    assert boards.from_blueprints("p", "Bank", [])["floors"][0]["name"] == "1F"
    assert s.board_get("s-split", "Chalet")["board"]["floors"][0]["image"] is None    # no blueprints for Chalet
    left = s.blueprint_remove({"map": "Bank", "floor": "Roof"})["library"][0]["floors"]
    assert [f["name"] for f in left] == ["Basement", "1F", "2F"]
    assert s.blueprint_remove({"map": "Bank"})["library"] == []
