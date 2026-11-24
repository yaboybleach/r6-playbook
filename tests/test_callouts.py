"""Callout cleaning and snapping to room names. Reads below are real OCR output from the clips."""
import pytest

from r6hud.callouts import clean, detect_map, load_rooms, match, resolve_rows

ROOMS = load_rooms("clubhouse")


@pytest.mark.parametrize("raw,expected", [
    ("IF Kitchen", "1F Kitchen"),
    ("TF Central Hallway", "1F Central Hallway"),
    ("a EXT Kennels", "EXT Kennels"),
    ("a EAT Trash", "EXT Trash"),
    ("FXT Rridae Roof", "EXT Rridae Roof"),
])
def test_clean_prefix(raw, expected):
    assert clean(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("EXT Kennels agi", "EXT Kennels"),          # junk after the name
    ("EXT Kennelggamammall", "EXT Kennels"),
    ("EXT Easter Roof", "EXT Eastern Subroof"),
    ("EXT Eastern Subtroof", "EXT Eastern Subroof"),
    ("2F Constructign", "2F Construction"),
    ("EXT Canstruction Site", "EXT Construction Site"),
    ("1F Kitchen Entrance i", "1F Kitchen Entrance"),  # not the shorter "1F Kitchen"
    ("IF Kitchen", "1F Kitchen"),
    ("2F Garane", "2F Garage"),
    ("be i og", None),                            # junk
    ("1F Mehen", None),                           # too garbled to trust
])
def test_match(raw, expected):
    assert match(raw, ROOMS)[0] == expected


def test_detect_map_and_resolve():
    rows = [{"callout_raw": "oF vonsucetion|2F Construction"}, {"callout_raw": "be i og"},
            {"callout_raw": ""}, {"callout_raw": "IF Kitchen"}]
    assert detect_map(["2F Construction", "IF Kitchen"])[0] == "clubhouse"
    assert resolve_rows(rows) == "clubhouse"
    assert [r["callout"] for r in rows] == ["2F Construction", "", "", "1F Kitchen"]


def test_resolve_without_room_list_keeps_prefixed_reads():
    rows = [{"callout_raw": "IF Kitchen"}, {"callout_raw": "be i og"}]
    resolve_rows(rows, "no_such_map")
    assert [r["callout"] for r in rows] == ["1F Kitchen", ""]
