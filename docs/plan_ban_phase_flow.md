# Plan: the ban-phase workflow

This is how the in-game playbook guides the player from the moment a match loads, using the site
strats library ([plan_site_strats.md](plan_site_strats.md)). How the app ranks strats is decided
later; this plan leaves a slot for it.

Revised 2026-12-06 with your answers:
- there's no side switch;
- bans are entered by the player (revised 2026-12-08 for the per-round bans, see "The ban rules");
- `` ` `` shows the strats on both sides in prep;
- `-` and `=` change tabs.

## The flow

```
loading ──► map arrives ──► side known ──► ban phase ──────► operator select ──► prep ──────► action
            │ load sites    │ (roster)     │ Bans tab:        │ defense: site,    │ ` = strats  │ ` = scoreboard
            │ + strats      │              │ ours + theirs    │ team picks,       │ (both sides)│
            │ (background)  │              │ (kept all match) │ strats            │ attack: site│
```

1. **The match loads.**
   - The map arrives (`match_info/map_id`), 18–91 s after loading started in your logs.
   - The app loads that map's sites and strats in the background.
   - The overlay opens on its own at this natural pause. It closes at the round start, and `` ` ``
     closes it sooner.
2. **The side comes from the game.**
   - Your roster entry carries your `role`, up to 7 s after the map and sometimes before it.
   - There's no switch. Until the side arrives the panel says "Waiting for your side…".
   - It changes by itself at half time and in overtime.
3. **The Bans tab (each round's ban phase, rounds 1–6)**
   - One round at a time, with buttons to step back to earlier rounds of the match (green: the
     enemy's ban is in).
   - **They banned** (required): the one of your side's operators the enemy banned. It's pre-filled
     with the likeliest, and **✓ Confirm** saves it; the next likeliest are one-click chips, and
     **More…** lists the rest of your side.
   - **Your team banned** (optional): the same, for the other side's operator your team banned.
     **✓ Confirm both** saves the two likeliest at once. It can be filled in later in the match.
   - The likeliest: your earlier bans of that kind (on this map counted three times), then (your
     team's ban) the operators you lose most rounds against, then the common bans, never one
     already banned this half (`likelyBans`).
   - Siege shows its cursor in the ban phase, and the window takes the mouse, so clicking works here.
   - The panel opens by itself on Bans in each ban phase until the enemy's ban for that round is in.

## The ban rules (the user's, 2026-12-08)

- Before each of rounds 1–3, each team bans one operator of the other side: the attackers ban a
  defender, the defenders ban an attacker. They add up: by round 3, three of each.
- **A ban only stops the other team.** Your team's bans never limit your picks, so the strats only
  use the enemy's bans.
- At the side swap after round 3 the bans clear; rounds 4–6 repeat it.
- Overtime (from round 7): no ban phase. Round 7 keeps round 6's sides, then the sides swap every
  round, and each round uses the bans of the half in which the teams had those sides.
- The round number comes from the game (`match/number`, at `announce`, before the ban phase). Your
  side each round follows from round 1's (`sideFor`): before a round the roster can still show the
  last round's side, so it's trusted only in prep and the action phase.
- Stored per round in `<data>/match_bans.json` (`core/matchBans.ts`); matches saved before
  2026-12-08 (one ban each for the match) still count.
4. **Defense**
   - The player picks the site they're defending, by clicking or with keys 1–4.
   - The **Strats** tab then shows:
     - **Operator picks for the whole team:** five operators, one per role, with banned operators
       swapped out (see "Team operator picks").
     - **The strats for that site**, best first. A strat whose operators are banned is marked
       (see "Bans for the match").
5. **Attack**
   - **Until the site is found:** one strat for each of the four sites.
   - **Once it's found:** the player picks it with keys 1–4 (see "Prep"), and only that site's
     strats show, with the full card for the first one.

## Tabs and keys

| Tab | What's on it |
|---|---|
| **Strats** | Sites, your team's picks (defense), the strats |
| **Bans** | Each round's bans, pre-filled: the enemy's (required) and your team's (optional) |
| **Maps** | Today's Pick / Ban panel: your best maps, the operators you lose to, your best operators |

- **`-` and `=`** move to the previous and next tab. Clicking isn't needed.
  - They're registered only while the panel is up and passed through to the game, so whatever else
    the player has bound to them still works.
- **Keys 1–4** choose a site on the Strats tab, matching the order of the site buttons. They work
  in prep while `` ` `` is held, and before the round.
- **The panel opens on** the Bans tab in a ban phase whose enemy ban isn't in yet, and on the Strats
  tab otherwise.

## Prep: `` ` `` shows the strats on both sides

- **In prep (`preparation`)**, holding `` ` `` shows the Strats tab for your side:
  - **On defense**, to check your role and setup.
  - **On attack**, to pick the site the drones found (keys 1–4) and read its strat.
- **In the action phase**, `` ` `` shows the scoreboard, as now.
- **Clicking isn't needed in prep:** the keys do everything. That matters because clicking during a
  round needs exclusive mode, which isn't working in Siege yet.
- **The attack site is kept for that round only** and cleared at the next round start, because
  attackers usually change site. The defense site is kept until the player changes it.

## Bans for the match

- **Where they're stored:** each round's bans under the match being played
  (`<data>/match_bans.json`, keyed by the game's match id, which is also the match record's id).
- **What they're used for during the match** (only the enemy's bans in effect this round; yours
  only stop the other team):
  - **Strats:** each strat has a lineup (see below). A strat that needs a banned operator is marked
    **"Can't run as written: Thatcher banned"** and shows its substitute ("use Kali's lance or
    Twitch for the wall"), or drops down the list when there's no substitute.
  - **Team picks:** banned operators are never suggested.
- **What they're used for over time:**
  - Your matches build up ban history: what your team bans, what opponents ban on each map and
    side, and which strats get blocked most by bans.
  - That feeds the strat ranking later (for example, avoid strats whose key operator is banned in
    half your matches on that map), and Pick / Ban's ban suggestions.
- **Automatic reading (later, optional):** reading the four bans from the app's own recording of
  the ban screen.
  - The recorder starts at loading, so the screen is in the file.
  - If it works, it fills the slots for the player to confirm.
  - First check that a recording can be read while it's being written, then ask DevRel. It isn't
    in the first version.

## Team operator picks (defense)

- **Lineups:** each strat lists a lineup by role, for example "shock/deny, intel, anchor, roam,
  utility". Each role has a usual operator and alternatives (`roles.json` already groups operators
  by role).
- **For the chosen site:** take the top strat's lineup and replace each banned operator with that
  role's next alternative.
- **Personalise it:**
  - **You:** your own operator win rates, from Pick / Ban, decide between alternatives.
  - **Teammates:** only those who share their stats in the team folder, and only their own operator
    records. Names are shown as the game shows them, and nothing is shown for a player in private
    mode.
- **Live:** teammates' operators arrive in the roster as they pick, so a slot already filled
  updates the rest ("Mira's taken: Kaid → Bandit").
- **Attack works the same way later:** a lineup for the chosen strat, with bans removed. That's not
  in the first version.

## Choosing strats (to decide later)

One function stands in for it now: `rankStrats(site, side, { bans, lineup, map, history })` returns
the strats in order.
- **Version 1:** the library's order, with strats that can't run as written (banned operators, no
  substitute) moved down.
- **Later:** whatever you decide, e.g. your round win rate on that site with similar lineups, the
  team's own results with the strat, or how often its operators get banned.

## Built how

1. **Overlay states and keys:**
   - opens with the map;
   - the side from the roster;
   - Strats, Bans and Maps tabs;
   - `-` and `=` for tabs, 1–4 for sites;
   - `` ` `` shows the strats in prep and the scoreboard in the action phase.
2. **The Bans tab:**
   - four slots and the operator list;
   - `POST /api/live/bans` and `GET /api/live/bans`;
   - storing them for the match and in its record.
3. **Library fields:** a lineup by role for each strat, plus each operator's substitutes, with a
   validation test.
4. **Strats with bans:**
   - "can't run as written" and its substitute;
   - team picks with bans removed;
   - `GET /api/sitestrats?map=&side=&site=` reading the match's bans.
5. **Ban history:** counted from the match records for Pick / Ban and the ranking later.

## Checks first

- Log a ranked match end to end and note:
  - when the map vote, the bans and the defenders' site selection happen, against the game's phases
    (`pending_round_setup` seems to cover bans and picks);
  - whether the map arrives before the operator bans, so the Bans tab can open on the right map.
- Check that `-` and `=` are free in your Siege key bindings. Lean is on Q and E by default, so they
  probably are. If not, the setting's key list gets another pair.
