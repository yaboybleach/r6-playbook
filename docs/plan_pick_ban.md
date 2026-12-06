# Plan: the pick and ban overlay

An in-game overlay that helps the player choose map bans, operator bans and their own operator pick.
It uses only the player's own match history, the records the app already keeps. A fallback for
players with no history comes later.

## What it shows

One overlay with two panes side by side.

| Maps (left) | Operators (right) |
|---|---|
| Every map in the current pool, best to worst for you: matches, match win %, attack / defence round win % | **Ban**: enemy operators you lose most to on this map and side |
| Marked *ban* (your worst) and *pick* (your best) | **Protect**: your best operators here, so you don't ban them yourself |
| | **Pick** (in operator select): your operators for this map and side, best first, with rounds, round win %, KPR and impact |

Each pane changes with the phase:

- **Map ban / vote:** the Maps pane leads. The Operators pane shows your overall ban list until the map is known.
- **Operator ban:** the map is known, so the Operators pane shows the Ban and Protect lists for this map and your starting side.
- **Operator select (each round):** the Operators pane switches to Pick, for the current side.
- **In a round:** never shown. These are natural pauses only, which is Overwolf's overlay rule.

## The numbers (core/pickban.ts)

Everything comes from the stored match records. Each round already has `side`, `won`,
`my_operator`, `team_operators` and `enemy_operators`, from both Siege's replay files and the game
events.

- **Maps:** matches, match win %, round win % on attack and on defence, and the last 10 matches.
  Filtered to the queue being played (ranked vs. the rest) when there is enough data, else all queues.
- **Operators you lose to (ban):** for each enemy operator, your team's round win % in rounds where
  the enemy had them, minus your round win % on that map and side. Most negative first.
- **Your operators (pick / protect):** for each operator you played, rounds, round win %, KPR and
  the impact rating on those rounds.

Small samples are pulled toward your average, the same idea as the impact rating's shrink:
`(wins + k × your average) / (rounds + k)`, with k = 6 rounds for operators and k = 3 matches for
maps. Rows with too little data are greyed out and say how many rounds they're based on.

When the map has too few rounds, the operator lists fall back to all maps for that side, and say so.

## What the game doesn't tell us

Siege's game events give the map only once it's chosen (`map_id`). They don't list the map
candidates in a vote, which operators were banned, or the phase names for the ban steps with any
certainty. So:

- The Maps pane lists the whole pool, ranked. The player finds the offered maps in it.
  Optionally, in interactive mode (middle click, as on the scoreboard), clicking maps narrows the list.
- Operators the game banned can't be removed automatically. Optionally the player clicks them off
  the Pick list in interactive mode.
- **First step:** record a ranked match's game-event log, and note which `game_info/phase` values
  cover the map vote, operator bans and operator select, and when `map_id` arrives. The overlay's
  phase list (overlay.ts `SHOW`) is then set from that.

## How it's built

1. **core/pickban.ts:** `mapTable(reps, queue)` and `operatorTables(reps, map, side)`, plus tests,
   built from synthetic records like test/scoreboard.test.ts.
2. **Route:** `GET /api/pickban?map=&side=&queue=`.
3. **Page:** `?view=pickban` in page.html, the two panes. It has the same look as the in-game
   playbook and is not copied from other apps.
4. **Window:** it joins the existing in-game playbook overlay, which already shows from loading to
   operator select. One window that widens to hold the panes, not a second window. The plays stay
   where they are; the Ctrl+Shift+O hotkey hides it all. A setting switches the panes on or off.
5. **Desktop edition:** the page is shared, so either the Python service gets the same route, or
   the view only appears in the Overwolf app. The recommendation is Overwolf-only to start.

## Rules check

- These are the player's own records and their team's own rounds. Nothing about other players is
  looked up, and no enemy player is named; operators are counted, not people.
- It shows at pauses only, and never during a round.

## Later

- The fallback when there's no history: general pick and ban data, or the team folder's combined
  history.
- Team-wide ban suggestions from teammates who share their records in the team folder.
