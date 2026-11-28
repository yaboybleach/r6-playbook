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
