"""Callouts from speech (r6hud.audio) and how they score. Word streams are written by hand, shaped
like faster-whisper's word timestamps; no model or audio needed."""
from r6hud.audio import callout_events, find_callouts, room_aliases, tokens
from r6hud.plays import Play, score_play

ROOMS = ["2F Games Room", "2F Office", "1F Office", "1F Kitchen", "1F Bar", "2F Main Stairs", "EXT Fuel Pumps"]


def words(text, t0=100.0, p=0.9):
    return [{"t": t0 + i * 0.3, "end": t0 + i * 0.3 + 0.25, "word": " " + w, "p": p} for i, w in enumerate(text.split())]


def test_tokens_and_aliases():
    assert tokens("Games Room") == ["game", "room"] and tokens("Capitão") == ["capitao"]
    al = room_aliases(ROOMS)
    assert al[("game", "room")] == ("Games Room", ["2F Games Room"])
    assert al[("office",)] == ("Office", ["2F Office", "1F Office"])       # on two floors: both kept


def test_rooms_and_operators_in_speech():
    c = find_callouts(words("uh Twitch just walked in game room"), "team", ROOMS)
    assert [(x["kind"], x["value"]) for x in c] == [("operator", "twitch"), ("room", "Games Room")]
    assert c[1]["rooms"] == "2F Games Room" and c[1]["video_s"] == 101.5
    # a smoke grenade isn't Smoke; 'mute me' isn't Mute; 'bar' must be exact
    assert find_callouts(words("throw a smoke grenade then mute me"), "mic", ROOMS) == []
    assert [x["value"] for x in find_callouts(words("one in bar"), "mic", ROOMS)] == ["Bar"]
    assert find_callouts(words("one in car"), "mic", ROOMS) == []
    # mumbled words (low confidence) don't count
    assert find_callouts(words("Twitch in kitchen", p=0.2), "team", ROOMS) == []


def test_repeats_and_announcer():
    c = find_callouts(words("kitchen kitchen kitchen"), "team", ROOMS)
    assert len(c) == 1                                                      # one callout, said three times
    c = find_callouts(words("be advised your drone has located a bomb"), "team", ROOMS, with_announcer=True)
    assert [x["value"] for x in c] == ["site_found_own"]
    c = find_callouts(words("drone has located the bomb"), "team", ROOMS, with_announcer=True)
    assert [x["value"] for x in c] == ["site_found"]


def test_callout_events_mark_enemies_by_side():
    rows = [{"video_s": 90.0, "round": 3, "side": "defense", "phase": "action", "clock_s": 120},
            {"video_s": 200.0, "round": 3, "side": "defense", "phase": "action", "clock_s": 10}]
    calls = [{"video_s": 100.0, "source": "mic", "kind": "operator", "value": "bandit", "conf": 0.9},
             {"video_s": 101.0, "source": "team", "kind": "operator", "value": "twitch", "conf": 0.9},
             {"video_s": 102.0, "source": "team", "kind": "room", "value": "Kitchen", "rooms": "1F Kitchen", "conf": 0.9}]
    ev = callout_events(calls, rows)
    assert [e["enemy"] for e in ev] == [False, True, True]         # Bandit is a teammate on defense
    assert ev[1]["detail"] == "team operator: twitch" and ev[1]["round"] == 3 and ev[1]["clock_s"] == 120


def fight(**kw):
    f = {"round": 1, "fight": 1, "side": "attack", "outcome": "died", "room": "1F Kitchen", "moved_in": True,
         "clock": 120, "initiated": "enemy", "kills": 0, "drone_rooms_before": "", "spots_before": 0,
         "last_drone_ago_s": 40.0, "drones_left": 1, "utility_before": "", "secondary_left": 0,
         "unique_left": 0, "start_s": 100.0, "end_s": 103.0}
    f.update(kw)
    return f


def check(res, name):
    return next((p, why) for _, c, p, why in res["checks"] if c == name)


def test_a_teammates_callout_is_intel_before():
    r = score_play(Play(fight=fight(team_callouts_before="Kitchen", team_callout_rooms_before="1F Kitchen")))
    assert check(r, "info") == (2, "a teammate called out 1F Kitchen in the 15 s before")
    r = score_play(Play(fight=fight(team_callouts_before="twitch")))
    assert check(r, "info") == (1, "some info: teammate called out twitch, not on this area")


def test_calling_out_after_dying_is_intel_after():
    after = {"window_s": 10, "said": ["twitch", "Kitchen"], "summary": "called out twitch, Kitchen"}
    r = score_play(Play(fight=fight(), after=after))
    assert check(r, "intel_after") == (1, "called out twitch, Kitchen after dying, in the 10 s after")
    r = score_play(Play(fight=fight(outcome="won", kills=1), after={**after, "drone_s": 0}))
    assert check(r, "intel_after")[0] == 1


def test_defense_callouts():
    d = dict(side="defense", moved_in=False)
    r = score_play(Play(fight=fight(**d, team_callouts_before="Kitchen|twitch", team_callout_rooms_before="1F Kitchen")))
    assert check(r, "info") == (2, "a teammate called out 1F Kitchen in the 15 s before")
    r = score_play(Play(fight=fight(**d, team_callouts_before="twitch|twitch")))
    assert check(r, "info") == (1, "a teammate called out twitch in the 15 s before")
    assert check(score_play(Play(fight=fight(**d))), "info")[0] == 0          # no warning: no penalty
    after = {"window_s": 10, "said": ["ash"], "drone_s": 8.0, "summary": ""}
    r = score_play(Play(fight=fight(**d), after=after))
    assert check(r, "intel_after") == (1, "called out ash after dying, in the 10 s after")
    r = score_play(Play(fight=fight(**d, outcome="won", kills=1), after={**after, "said": []}))
    assert check(r, "intel_after")[0] == 0                                    # cameras alone: not scored
