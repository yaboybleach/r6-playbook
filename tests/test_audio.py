"""Callouts from speech (r6hud.audio) and how they score. Word streams are written by hand, shaped
like faster-whisper's word timestamps; no model or audio needed."""
from r6hud.audio import callout_events, find_calls, parse_call, room_aliases, operator_aliases, tokens
from r6hud.plays import Play, score_play
from r6hud.score import callout_parts, score_callouts

ROOMS = ["2F Games Room", "2F Office", "1F Office", "1F Kitchen", "1F Bar", "1F Hookah Lounge", "2F Main Stairs",
         "EXT Fuel Pumps"]


def words(text, t0=100.0, p=0.9, gap=0.3):
    return [{"t": t0 + i * gap, "end": t0 + i * gap + 0.25, "word": " " + w, "p": p} for i, w in enumerate(text.split())]


def parts(text):
    return parse_call(text, room_aliases(ROOMS), operator_aliases())


def test_tokens_and_aliases():
    assert tokens("Games Room") == ["game", "room"] and tokens("Capitão") == ["capitao"]
    al = room_aliases(ROOMS)
    assert al[("game", "room")] == ("Games Room", ["2F Games Room"])
    assert al[("office",)] == ("Office", ["2F Office", "1F Office"])       # on two floors: both kept


def test_the_four_parts_of_a_callout():
    c = parts("Ash inside Hookah Lounge pushing Bar, half")
    assert c["operators"] == ["ash"] and c["locations"] == ["Hookah Lounge", "Bar"]
    assert c["actions"] == ["pushing"] and c["health"] == ["half"] and not c["ping"] and not c["self"]
    c = parts("one vert, spawn peeking")
    assert c["locations"] == ["vert"] and c["actions"] == ["spawn peeking"]
    assert parts("he's speeking")["actions"] == ["spawn peeking"]          # "speeking" heard as speaking too
    assert parts("Twitch one shot")["health"] == ["one shot"]
    c = parts("on my ping")
    assert c["ping"] and not (c["operators"] or c["locations"] or c["actions"] or c["health"])
    assert parts("caution ping")["ping"] and parts("on 1 ping")["ping"]
    assert parts("I'm holding Bar")["self"] and not parts("Ash holding Bar")["self"]


def test_phrases_and_repeats():
    calls = find_calls(words("Twitch in kitchen.") + words("Mute on site", t0=110), "team", ROOMS)
    assert [c["value"] for c in calls] == ["twitch · Kitchen", "mute · site"]
    assert calls[0]["text"] == ""                                           # teammates' words not kept
    mic = find_calls(words("Ash Ash Hookah Lounge pushing"), "mic", ROOMS)
    assert len(mic) == 1 and mic[0]["text"] == "Ash Ash Hookah Lounge pushing"
    # mumbled words (low confidence) don't count; a smoke grenade isn't Smoke
    assert find_calls(words("Twitch in kitchen", p=0.2), "team", ROOMS) == []
    assert find_calls(words("throw a smoke grenade"), "mic", ROOMS) == []


def test_announcer():
    c = find_calls(words("be advised your drone has located a bomb"), "team", ROOMS, with_announcer=True)
    assert [(x["source"], x["value"]) for x in c] == [("game", "site_found_own")]
    c = find_calls(words("drone has located the bomb"), "team", ROOMS, with_announcer=True)
    assert [x["value"] for x in c] == ["site_found"]


ROWS = [{"video_s": 90.0, "round": 3, "side": "defense", "phase": "action", "clock_s": 150},
        {"video_s": 200.0, "round": 3, "side": "defense", "phase": "action", "clock_s": 60}]


def event(text, t=100.0, source="mic"):
    return callout_events(find_calls(words(text, t0=t), source, ROOMS), ROWS)[0]


def test_enemy_operators_by_side():
    e = event("Bandit need a drone")                        # a teammate on defense: not an enemy
    assert e["operators"] == "" and not e["enemy"]
    e = event("Twitch in kitchen")
    assert e["operators"] == "twitch" and e["enemy"] and e["clock_s"] == 150


def test_points_per_part():
    items = score_callouts([event("Ash inside Hookah Lounge pushing Bar, half")])
    assert items[0]["score"] == 4 and "(all four parts)" in items[0]["reasons"]
    assert items[0]["reasons"].startswith('"Ash inside Hookah Lounge pushing Bar, half" at 2:30: operator ash')
    items = score_callouts([event("Twitch in kitchen")])
    assert items[0]["score"] == 2 and "(missing action, health)" in items[0]["reasons"]
    items = score_callouts([event("on my ping")])
    assert items[0]["score"] == 0 and "ping only" in items[0]["reasons"]
    assert score_callouts([event("I'm holding Bar")]) == []                 # about themselves
    assert score_callouts([event("Twitch in kitchen", source="team")]) == []   # teammates' calls: not the player's


def test_roaming_counts_early_only():
    early = event("one roaming Office", t=100.0)                           # 2:30
    late = event("one roaming Office", t=201.0)                            # 1:00
    assert callout_parts(early) == {"location": "Office", "action": "roaming"}
    assert callout_parts(late) == {"location": "Office"}


def fight(**kw):
    f = {"round": 1, "fight": 1, "side": "attack", "outcome": "died", "room": "1F Kitchen", "moved_in": True,
         "clock": 120, "initiated": "enemy", "kills": 0, "drone_rooms_before": "", "spots_before": 0,
         "last_drone_ago_s": 40.0, "drones_left": 1, "utility_before": "", "secondary_left": 0,
         "unique_left": 0, "start_s": 100.0, "end_s": 103.0}
    f.update(kw)
    return f


def check(res, name):
    return next((p, why) for _, c, p, why in res["checks"] if c == name)


def test_a_teammates_callout_is_intel_before_on_both_sides():
    r = score_play(Play(fight=fight(team_callouts_before="Kitchen", team_callout_rooms_before="1F Kitchen")))
    assert check(r, "info") == (2, "a teammate called out 1F Kitchen in the 15 s before")
    r = score_play(Play(fight=fight(team_callouts_before="twitch")))
    assert check(r, "info") == (1, "some info: teammate called out twitch, not on this area")
    d = dict(side="defense", moved_in=False)
    r = score_play(Play(fight=fight(**d, team_callouts_before="twitch|Kitchen", team_callout_rooms_before="1F Kitchen")))
    assert check(r, "info")[0] == 2
    assert check(score_play(Play(fight=fight(**d))), "info")[0] == 0          # no warning: no penalty


def test_chatter_is_not_a_callout():
    long_talk = "honestly I feel like the tracking mode is the weakest part because you rotate too much"
    assert find_calls(words(long_talk), "mic", ROOMS) == []                       # too long for a call
    assert parts("so for statuary playing buck might low-key be good")["health"] == []
    for text in ("Yeah, let's get rid of Kaid", "I called Warden too", "she was running up"):
        e = event(text)
        assert score_callouts([e]) == [], text
    assert score_callouts([event("I see Ash in kitchen")])[0]["score"] == 2      # still gives an enemy and a place


def test_calls_between_rounds_dont_count():
    rows = ROWS + [{"video_s": 230.0, "round": 3, "side": "defense", "phase": "action", "clock_s": None}]
    e = callout_events(find_calls(words("Twitch in kitchen", t0=220.0), "mic", ROOMS), rows)[0]
    assert e["live"] is False and score_callouts([e]) == []                      # scoreboard chatter
    e = callout_events(find_calls(words("Twitch in kitchen", t0=202.0), "mic", ROOMS), rows)[0]
    assert e["live"] is True


def test_more_actions_and_spellings():
    c = parts("Kaid going up to kitchen")
    assert c["operators"] == ["kaid"] and c["actions"] == ["going up"] and c["locations"] == ["Kitchen"]
    assert parts("Denari playing back in kitchen")["actions"] == ["playing"]
    assert parts("Ash repelled on kitchen")["actions"] == ["repelled"]           # rappelled, as heard
    assert parts("they got a Lesion, a Thorn, Scopus")["operators"] == ["lesion", "thorn", "skopos"]
    assert parts("Kade on main stairs")["operators"] == ["kaid"]
    assert parts("Pulse is gonna C4 through kitchen")["actions"] == ["c4"]


def test_reparse_updates_your_stored_calls():
    from r6hud.audio import reparse
    calls = [{"video_s": 100.0, "source": "mic", "kind": "call", "text": "Kade going up to kitchen",
              "operators": "", "locations": "Kitchen", "actions": "", "health": "", "ping": 0, "self": 0},
             {"video_s": 101.0, "source": "team", "kind": "call", "text": "", "operators": "twitch"}]
    assert reparse(calls, [(0, 999, "outback")]) == 1
    assert calls[0]["operators"] == "kaid" and calls[0]["actions"] == "going up"
    assert calls[1]["operators"] == "twitch"                                       # teammates' calls unchanged


def test_opinions_and_picks_are_not_callouts():
    assert parts("so for kitchen I feel like playing Buck might be good")["self"]
    assert parts("we should push kitchen")["self"]
    assert parts("Bandit playing Mute in kitchen")["actions"] == []            # picking an operator
    assert not parts("I think Ash is in kitchen")["self"]                       # a hedged call is still a call


def test_short_words_need_an_exact_match():
    assert parts("all of them are playing kitchen")["operators"] == []


def test_a_call_from_an_unknown_voice_scores_when_it_was_useful():
    mix = [dict(e, source="mix") for e in callout_events(find_calls(words("Twitch pushing kitchen"), "mix", ROOMS), ROWS)]
    assert mix[0]["operators"] == "twitch"
    fight = {"round": 3, "fight": 4, "start_s": 108.0, "room": "1F Kitchen", "site": ""}
    items = score_callouts(mix, [fight])
    assert items[0]["item"] == "team callout" and items[0]["score"] == 3
    assert "useful, fight #4 in 1F Kitchen 8 s later" in items[0]["reasons"]
    items = score_callouts(mix + [{"round": 3, "video_s": 111.0, "event": "enemy_down"}], [])
    assert items[0]["score"] == 3 and "an enemy died 11 s later" in items[0]["reasons"]
    items = score_callouts(mix, [dict(fight, start_s=130.0)])                # 30 s later: too late
    assert items[0]["score"] == 0 and "nothing followed it" in items[0]["reasons"]


def test_your_calls_note_when_they_were_useful():
    e = event("Twitch in kitchen")
    items = score_callouts([e], [{"round": 3, "fight": 2, "start_s": 105.0, "room": "1F Kitchen"}])
    assert items[0]["score"] == 2 and items[0]["reasons"].endswith("useful: fight #2 in 1F Kitchen 5 s later")
