import pytest

from r6playbook import operators as ops


def test_table_is_consistent():
    d = ops.load()
    cats = set(d["categories"])
    assert set(d["pre_fight_categories"]) <= cats
    assert set(d["gadgets"].values()) <= cats
    # Ubisoft's operator index (2026-11-24): 78 operators, 39 a side (the ban grids show 39 too)
    assert len(d["attackers"]) == 39 and len(d["defenders"]) == 39
    for side, gadgets in (("attackers", d["gadgets"]), ("defenders", d["defender_gadgets"])):
        for key, op in d[side].items():
            assert key == ops.slug(op["name"]), key
            assert op["unique_category"] in cats | {None}, key
            for g in op["gadgets"]:
                assert g in gadgets, (key, g)


def test_loadout():
    lo = ops.loadout("Capitão", "impact emp grenade")
    assert (lo.operator, lo.gadget, lo.gadget_category) == ("capitao", "Impact EMP Grenade", "clear")
    assert lo.has_pre_fight_utility() == {"gadget": True, "unique": True}
    lo = ops.loadout("Thermite", "Smoke Grenade")
    assert lo.has_pre_fight_utility() == {"gadget": True, "unique": False}   # exothermic = breach


def test_loadout_rejects_what_the_operator_cannot_take():
    with pytest.raises(ValueError):
        ops.loadout("Ash", "Frag Grenade")
    with pytest.raises(ValueError):
        ops.loadout("Mute", "Barbed Wire")
    with pytest.raises(ValueError):
        ops.loadout("Nobody")


def test_defender_loadouts():
    lo = ops.loadout("Mira", "Nitro Cell")
    assert (lo.side, lo.gadget, lo.gadget_category) == ("defense", "Nitro Cell", "setup")
    assert ops.loadout("Tubarao").name == "Tubarão"
    assert len(ops.loadout("Sentry").unique or "") == 0
    assert len(ops.load()["defenders"]["sentry"]["gadgets"]) == 7
