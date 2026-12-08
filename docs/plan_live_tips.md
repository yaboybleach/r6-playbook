# Live tips window

A small desktop window for a second monitor. While a round is played it shows the round's
**Stage**, the **players alive** on each team, the **defuser** once planted, and a short reminder of
what your Stage and man-advantage rules (docs/plan_stages.md) call for. It's never drawn on the
game. Asked for on 2026-12-07.

## What it shows

| Part | Where it comes from |
|---|---|
| Stage and clock | 3:00 counted from the moment the action phase starts (Siege's `phase` game event). Prep shows "Prep" and what the Opening is for. |
| Players alive (`4v2`) | The roster's deaths against each player's deaths when the round started, plus the kill feed. These are the numbers the top of the HUD shows to everyone. |
| Defuser planted, time left | The game's plant event, then the defuser's 45 s. |
| Numbers reminder | Up or down two or more: your man-advantage rule for your side. After the plant, the post-plant rules instead (up two on either side; none yet for down two), see plan_stages.md. |
| Stage reminder | Your Stage rule for your side, shortened. |
| Your numbers | Your own tip, or a pattern being watched, for this Stage or these numbers (the Tips page's evidence), refreshed every 10 minutes. |

**Not shown:** whether the defuser is carried or dropped. Overwolf has no event for it, and
getting it would mean reading the HUD live. A defender's HUD never shows it either, so on
defense it would be enemy info. The plant event hasn't arrived in a logged match yet (still
unconfirmed); until it does, the Plant stage starts from the clock at 0:30.

## How it opens

- When a match starts, if Settings → In-game playbook → "Live tips" is on (it is by default). It
  opens without taking the keyboard from the game.
- Tray menu → Live tips, or the "open it now" link in Settings.
- It keeps its position (`shell_livetips.json`): drag it to the second monitor once.

## Where it lives

- `desktop/src/core/liveStage.ts`: the data. Test: `desktop/test/liveStage.test.ts`.
- `desktop/src/main.ts`: `GET /api/live/stage`, the window, and opening it at the match start.
- `r6playbook/app/page.html`: `?view=livetips`.

## Before release

- Check Overwolf's and Ubisoft's rules for Siege on live advice during rounds.
- Confirm the plant event name in a logged match (`defuser_planted`).
- Round length: 3:00 is assumed for every mode.
