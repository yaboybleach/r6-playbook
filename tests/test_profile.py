import json

from r6playbook import operators, profile, tips


def rep(ops):
    """A replay where you played these (side, operator) rounds."""
    return {"key": "k", "started": "2026-11-28T20:00:00",
            "rounds": [{"round": i + 1, "side": s, "my_operator": o, "won": True} for i, (s, o) in enumerate(ops)]}


def test_every_operator_has_a_role():
    ops = operators.load()
    t = profile.table()
    for side, key in (("attack", "attackers"), ("defense", "defenders")):
        for slug, o in ops[key].items():
            got = profile.op_roles(o["name"], side, t)
            assert got and all(r in profile.roles(side) for r in got), (slug, got)


def test_save_cleans(tmp_path):
    st = tmp_path / "p.json"
    assert profile.load(st) == profile.DEFAULT
    p = profile.save({"team": "igl", "attack": "hard_breach", "defense": "nonsense", "x": 1}, st)
    assert p == {"team": "igl", "attack": "hard_breach", "defense": "auto", "name": ""}
    assert profile.save({"team": "boss"}, st)["team"] == "igl"
    assert profile.save({"name": "  Billy   the IGL  "}, st)["name"] == "Billy the IGL"
    assert profile.save({"team": "player"}, st)["name"] == "Billy the IGL"        # kept
    assert json.loads(st.read_text(encoding="utf-8"))["attack"] == "hard_breach"


def test_detect_and_effective():
    r = rep([("attack", "Thermite")] * 6 + [("attack", "Ash")] * 3 + [("defense", "Vigil")] * 2)
    d = profile.detect([r])
    assert d["attack"]["rounds"] == 9 and d["attack"]["role"] == "hard_breach"
    assert d["attack"]["operators"][0] == {"name": "Thermite", "rounds": 6, "roles": ["Hard breach"]}
    assert d["defense"]["role"] is None                      # too few rounds
    e = profile.effective({"team": "player", "attack": "auto", "defense": "anchor"}, d)
    assert e == {"team": "player", "attack": "hard_breach", "defense": "anchor"}


def fight(side="defense", moved=False, died=False, roles=None, **kw):
    r = {"side": side, "outcome": "died" if died else "won", "advancing": str(moved), "initiated": "player",
         "_map": "bank", "room": "", "round": "1", "start_s": "10", **kw}
    if roles:
        r["_roles"] = roles
    return r


def test_role_ranks_and_rewords_tips():
    # moving into fights on defense goes badly; a weaker push habit on attack ranks above it unprofiled
    rows = ([fight(moved=True, died=True)] * 9 + [fight(moved=True)] * 3 + [fight()] * 8 + [fight(died=True)] * 2)
    rows += ([fight("attack", moved=True, died=True, utility_before="")] * 9 + [fight("attack", moved=True, utility_before="")] * 3
             + [fight("attack", moved=True, utility_before="x")] * 10 + [fight("attack", moved=True, died=True, utility_before="x")] * 2)
    plain = [t.id for t in tips.find_tips(rows) if t.status == "tip"]
    assert plain.index("push_without_utility") < plain.index("roaming_on_defense")
    got = tips.find_tips(rows, {"attack": "intel", "defense": "anchor"})
    ids = [t.id for t in got if t.status == "tip"]
    assert ids.index("roaming_on_defense") < ids.index("push_without_utility")
    roam = next(t for t in got if t.id == "roaming_on_defense")
    assert roam.role == "Anchor" and "site" in roam.advice
    roamer = next(t for t in tips.find_tips(rows, {"attack": "intel", "defense": "roamer"}) if t.id == "roaming_on_defense")
    assert roamer.role is None and "Roaming is your job" in roamer.advice


def test_off_role_and_role_kinds():
    rows = ([fight("attack", died=True, roles=["fragger"])] * 7 + [fight("attack", roles=["fragger"])] * 1
            + [fight("attack", died=True, roles=["hard_breach"], unique_left="0")] * 1
            + [fight("attack", roles=["hard_breach"], unique_left="0")] * 7)
    got = {t.id: t for t in tips.find_tips(rows, {"attack": "hard_breach", "defense": None})}
    off = got["off_role:attack"]
    assert off.status == "tip" and off.role == "Hard breach" and "7 of 8" in off.evidence
    assert "breach_unused" not in got           # every breach fight came after the breach
    opening = [fight("attack", died=True, roles=["support"], team_alive="5", enemies_alive="5")] * 6 + \
              [fight("attack", roles=["support"], team_alive="3", enemies_alive="4")] * 6
    t = next(t for t in tips.find_tips(opening, {"attack": "support"}) if t.id == "opening_off_entry")
    assert t.status == "tip" and t.role == "Support"


def test_service_profile_and_tips(tmp_path):
    from r6playbook.app.service import Service
    reps = tmp_path / "replays"
    reps.mkdir()
    r = rep([("attack", "Grim")] * 10 + [("defense", "Thorn")] * 10)
    (reps / "Match-2026-11-28_20-00-00-1.json").write_text(json.dumps(r), encoding="utf-8")
    s = Service(settings_path=tmp_path / "s.json", scans_dir=tmp_path / "scans", db=tmp_path / "h.db",
                replay_store=reps, playbook_dir=tmp_path, profile_path=tmp_path / "profile.json")
    v = s.profile()
    assert v["effective"]["attack"] == "intel" and v["effective"]["defense"] == "trapper"
    assert v["names"] == {"attack": "Intel", "defense": "Trapper"}
    v = s.profile_save({"team": "igl", "defense": "anchor"})
    assert v["saved"] == {"team": "igl", "attack": "auto", "defense": "anchor", "name": ""}
