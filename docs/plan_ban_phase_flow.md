# Plan: the ban-phase workflow

This is how the in-game playbook guides the player from the moment a match loads, using the site
strats library ([plan_site_strats.md](plan_site_strats.md)). How the app ranks strats is decided
later; this plan leaves a slot for it.

Revised 2026-12-06 with your answers:
- there's no side switch;
- bans are entered by the player and kept for the whole match;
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
3. **The Bans tab (the ban phase)**
   - Two rows: **Your team banned** and **They banned**, with an attacker slot and a defender slot in
     each.
   - Clicking a slot opens a short operator list for that side, the most-banned operators first
     plus a search box.
   - Siege shows its cursor in the ban phase, and the window takes the mouse, so clicking works here.
   - The bans are **kept for the whole match**: they hold through every round and an app restart
     (see "Bans for the match").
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
| **Bans** | Your team's bans and theirs (clicking) |
| **Maps** | Today's Pick / Ban panel: your best maps, the operators you lose to, your best operators |

- **`-` and `=`** move to the previous and next tab. Clicking isn't needed.
  - They're registered only while the panel is up and passed through to the game, so whatever else
    the player has bound to them still works.
- **Keys 1–4** choose a site on the Strats tab, matching the order of the site buttons. They work
  in prep while `` ` `` is held, and before the round.
- **The panel opens on** the Bans tab in the ban phase, and on the Strats tab otherwise.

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

- **Where they're stored:**
  - Your team's bans and theirs are saved under the match being played
    (`<data>/live/bans.json`, keyed by the game's match id).
  - When the match is saved, they go into its match record (`bans: {ours: [...], theirs: [...]}`).
- **What they're used for during the match:**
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
