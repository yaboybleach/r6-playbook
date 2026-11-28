"""Strategy calls (r6hud.strategy), on the player's own labelled phrases (datasets/phrases)."""
import pytest

from r6hud.strategy import parse_strategy

PLANS = [
    ("Do a garage hold.", "setup / hold", "team"),
    ("Hold the same sight.", "setup / hold", "team"),
    ("Focus on getting some reinforces up as well, guys.", "setup / hold", "team"),
    ("Alright, let's get rid of Fortress.", "pick / ban", "team"),
    ("Go ahead and get Twitch out of here.", "pick / ban", "team"),
    ("Alright, time to go Goyo, show them.", "pick / ban", "team"),
    ("Dustin you can rotate through back entrance and go up, you'll be safe.", "rotate / retake", "teammate"),
    ("Let's not contest that.", "rotate / retake", "team"),
    ("Yeah, we wanna slow them down.", "tempo", "team"),
    ("Just let him jump in.", "tempo", "team"),
    ("I'm gonna frag that rotate hole.", "utility", "self"),
    ("Let's get traps for bull, like a Wamai and Melusi would be good.", "utility", "team"),
    ("Actually, I'm gonna take armory.", "role", "self"),
    ("Do Blackbeard for a bunker take, Loki.", "site / hit", "team"),
    ("We can probably just play main, easy entry, or we go backside.", "site / hit", "team"),
    ("You guys have got to get diffuser.", "plant / defuse", "team"),
]
NOT_PLANS = [
    "Smoke I think is in game room.",                     # enemy info
    "Oh Oh, he was he was diamond.",
    "What are you talking about?",
    "These are the guys we just lost against, bro.",
    "Hold on, my arctic strategy tool is telling me to drone now",
    "yeah take it out fucking",
    "Let's go!",
]


@pytest.mark.parametrize("text,kind,who", PLANS)
def test_plans_in_your_own_words(text, kind, who):
    got = parse_strategy(text)
    assert got and (got["kind"], got["who"]) == (kind, who)


@pytest.mark.parametrize("text", NOT_PLANS)
def test_talk_and_enemy_info_are_not_plans(text):
    assert parse_strategy(text) is None


def test_round_plans_are_placed_in_their_round_and_deduped():
    from r6hud.strategy import round_plans
    rows = [{"video_s": v, "round": r, "phase": ph, "clock_s": c} for v, r, ph, c in
            [(100, 1, "prep", 30), (110, 1, "prep", 20), (150, 1, "action", 160), (400, 2, "action", 120),
             (410, 2, "action", 110)]]
    phrases = [{"video_s": 105, "text": "Let's do a garage hold."},
               {"video_s": 108, "text": "Guys let's do a garage hold."},          # the same call again
               {"video_s": 152, "text": "Ash in bar."},                          # info, not a plan
               {"video_s": 402, "text": "You guys rotate to kitchen."},
               {"video_s": 900, "text": "Let's do a garage hold."}]              # after the match's rows
    got = round_plans(phrases, rows)
    assert [(p["round"], p["phase"], p["kind"]) for p in got] == [(1, "prep", "setup / hold"), (2, "action", "rotate / retake")]
    assert got[0]["clock_s"] == 30 and got[1]["who"] == "team"
