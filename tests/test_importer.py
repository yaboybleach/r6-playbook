"""Operator import (Ubisoft's pages) and the team overrides. No network: page snippets are
shaped like the real markup (checked 2026-11-24)."""
import json

import numpy as np
import pytest

from r6playbook.importer import _tidy, merge, parse_index, parse_operator_page, write_table
from r6playbook.operators import apply_overrides

GADGETS = ["Frag Grenade", "Stun Grenade", "Smoke Grenade", "Impact EMP Grenade", "Breach Charge",
           "Hard Breach Charge", "Claymore", "Barbed Wire", "Bulletproof Camera", "Deployable Shield",
           "Nitro Cell", "Impact Grenade", "Observation Blocker", "Proximity Alarm"]


def page(name, side, gadgets, unique):
    items = ",".join(f'{{"ccid":"x{i}","title":"{g}","subtitle":null,"weaponType":"gadget"}}'
                     for i, g in enumerate(gadgets))
    uniq = ('<h2 class="operator__loadout__category__title"><span data-innertext="Unique Ability">'
            f'Unique Ability</span></h2><div><p>{unique}</p></div>') if unique else ""
    return (f'{{"header":{{"operatorName":"{name}","ccid":"c","armor":2,"side":{side},"speed":2,'
            f'"operatorIcon":{{"url":"https://example.test/{name}.png"}}}}}}'
            f'[{items},{{"ccid":"w","title":"P229","subtitle":"HANDGUN","weaponType":"secondary"}}]'
            f'<h2 class="operator__loadout__category__title"><span>Gadget</span></h2>{uniq}')


def test_parse_operator_page():
    op = parse_operator_page(page("CAPITÃO", "true", ["Claymore", "HARD BREACH CHARGE", "Impact EMP Grenade"],
                                  "Tactical Crossbow"), GADGETS)
    assert op["side"] == "attack" and op["name"] == "CAPITÃO"
    assert op["gadgets"] == ["Claymore", "Hard Breach Charge", "Impact EMP Grenade"]
    assert op["unique"] == "Tactical Crossbow" and op["unknown"] == []
    op = parse_operator_page(page("Goyo", "false", ["PROXIMITY ALARM", "Bulletproof camera", "Laser Mine"], None),
                             GADGETS)
    assert op["side"] == "defense" and op["unique"] is None
    assert op["gadgets"] == ["Proximity Alarm", "Bulletproof Camera"] and op["unknown"] == ["Laser Mine"]


def test_parse_index():
    html = '<a href="/en-us/game/rainbow-six/siege/game-info/operators/solid-snake">' \
           '<a href="/en-us/game/rainbow-six/siege/game-info/operators/ash">x' \
           '<a href="/en-us/game/rainbow-six/siege/game-info/operators/ash">'
    assert parse_index(html) == ["ash", "solid-snake"]


@pytest.mark.parametrize("raw,clean", [
    ("E.G.S. Disruptor (Electronic Gear Scanner Disruptor)", "E.G.S. Disruptor"),
    ("SOLITON RADAR MK III", "Soliton Radar MK III"), ("G52-TACTICAL SHIELD", "G52-Tactical Shield"),
    ("Volcán Canister", "Volcán Canister")])
def test_tidy_unique_names(raw, clean):
    assert _tidy(raw) == clean


def table():
    return {"gadgets": {}, "defender_gadgets": {},
            "attackers": {"capitao": {"name": "Capitão", "unique": "Tactical Crossbow", "unique_category": "entry",
                                      "gadgets": ["Claymore"]},
                          "newop": {"name": "Newop", "unique": None, "unique_category": None, "gadgets": []}},
            "defenders": {}}


def test_merge_keeps_our_names_categories_and_unlisted_operators():
    ops = {"capitao": {"name": "CAPITÃO", "side": "attack", "gadgets": ["Claymore", "Hard Breach Charge"],
                       "unique": "Tactical Crossbow", "unknown": []},
           "blitz": {"name": "BLITZ", "side": "attack", "gadgets": ["Smoke Grenade"], "unique": "G52-Tactical Shield",
                     "unknown": []}}
    new, changes = merge(table(), ops)
    cap = new["attackers"]["capitao"]
    assert cap["name"] == "Capitão" and cap["unique_category"] == "entry"
    assert cap["gadgets"] == ["Claymore", "Hard Breach Charge"]
    assert new["attackers"]["blitz"] == {"name": "Blitz", "unique": "G52-Tactical Shield",
                                         "unique_category": None, "gadgets": ["Smoke Grenade"]}
    assert "newop" in new["attackers"]                       # not on the pages: kept
    assert any(c.startswith("+ Blitz") for c in changes)
    assert any(c.startswith("~ Capitão gadgets: +Hard Breach Charge") for c in changes)


def test_merge_flags_a_side_change():
    ops = {"capitao": {"name": "Capitão", "side": "defense", "gadgets": ["Claymore"], "unique": None, "unknown": []}}
    new, changes = merge(table(), ops)
    assert "capitao" in new["attackers"] and any(c.startswith("! Capitão") for c in changes)


def test_write_table_round_trips(tmp_path):
    t = table()
    t["_about"] = ["a note"]
    write_table(t, tmp_path / "ops.json")
    assert json.loads((tmp_path / "ops.json").read_text(encoding="utf-8")) == t


def test_overrides():
    d = {"gadgets": {"Claymore": "denial"}, "defender_gadgets": {"Proximity Alarm": "setup", "Bulletproof Camera": "setup"},
         "attackers": {}, "defenders": {"goyo": {"name": "Goyo", "unique": "Volcán Canister", "unique_category": "denial",
                                                 "gadgets": ["Proximity Alarm", "Bulletproof Camera", "Impact Grenade"]}}}
    apply_overrides(d, {"goyo": {"gadgets": ["Proximity Alarm", "Bulletproof Camera"], "why": "team"},
                        "newdef": {"name": "Newdef", "side": "defense", "gadgets": ["Proximity Alarm"]}})
    assert d["defenders"]["goyo"]["gadgets"] == ["Proximity Alarm", "Bulletproof Camera"]
    assert "why" not in d["defenders"]["goyo"]
    assert d["defenders"]["newdef"]["gadgets"] == ["Proximity Alarm"]
    with pytest.raises(ValueError, match="unknown gadget"):
        apply_overrides(d, {"goyo": {"gadgets": ["Prox Alarm"]}})
    with pytest.raises(ValueError, match="needs 'name' and 'side'"):
        apply_overrides(d, {"other": {"gadgets": []}})


def test_starter_operator_templates_match_footage_size():
    from r6playbook.roster_icons import starter_templates, templates
    s = starter_templates(1.185185)
    if not s or "ash" not in templates():
        pytest.skip("no icon templates")
    assert s["ash"].shape == templates()["ash"].shape
    assert np.abs(s["ash"].astype(int) - templates()["ash"].astype(int)).mean() < 40
