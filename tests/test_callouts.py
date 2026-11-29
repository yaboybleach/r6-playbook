"""Callout cleaning and snapping to room names. Reads below are real OCR output from the clips."""
import pytest

from r6playbook.callouts import (clean, consensus, correct_word, detect_map, load_rooms, match, match_map_name,
                            resolve_rows)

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
    ("EXT Easter Roof", None),                    # ambiguous: Eastern Subroof or Western Roof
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


@pytest.mark.parametrize("reads,expected", [
    (["EXT Kennets", "EXT Kennels", "EXT Kennel samy"], ("EXT Kennels", True)),
    (["2F Garane", "2F Garana", "F Garane"], ("2F Garage", True)),     # no read was right
    (["EXT Eastern Subtroof", "EXT Eastern Subroof", "EXT Easter Roof"], ("EXT Eastern Subroof", True)),
    (["EXT Trash", "EXT Trash A", "EXT Trash on"], ("EXT Trash", True)),  # junk word at the end
    (["1F Kitchen Entrance i", "1F Kitchen Entrance"], ("1F Kitchen Entrance", True)),
    (["IF Central Hallway", "1F Centra Hallway", "1F vena Hallway"], ("1F Central Hallway", True)),
    (["1F Mtehen", "1F Mehen", "1F Mnehen"], ("1F Mtehen", False)),     # garbled: flag, don't guess
])
def test_consensus(reads, expected):
    assert consensus(reads) == expected


def test_consensus_never_returns_bare_prefix_as_confirmed():
    name, ok = consensus(["EXT mee", "EXT mes", "EXT cee"])
    assert not ok


def test_correct_word():
    assert correct_word("Kennets") == ("Kennels", True)
    assert correct_word("CCTV") == ("CCTV", True)
    assert correct_word("Mtehen")[1] is False


@pytest.mark.parametrize("raw,expected", [
    ("COASTLINE", "coastline"), ("CLUB HOUSE", "clubhouse"), ("NIGHTHAVEN LABS", "nighthavenlabs"),
    ("BANK", "bank"), ("CHALET", "chalet"), ("KAFE DOSTOYEVSKY", "kafedostoyevsky"),
    ("KRANKEU", None), ("", None),
])
def test_match_map_name(raw, expected):
    assert match_map_name(raw) == expected
