# Stages and man advantage in the tips

Your Stages (2026-12-07) split the action phase so the advice matches the moment of the round. The
Tips page uses them with your man-advantage rules. Like every tip, they come from your own fights
and only show when your numbers back them: at least 5 fights on each side of the comparison, a clear
gap, and 80% sure.

## The stages

A fight's stage comes from the round clock when it started. After the plant the clock is the
defuser's, so any fight after a plant is in the Plant stage.

| Stage | Clock | Attack | Defense |
|---|---|---|---|
| **Opening** | 3:00–2:30 (the first 30 s) | Quick eliminations to force a man advantage | Quick eliminations to force a man advantage |
| **Early** | 2:30–2:00 | Find out the defenders' win condition; win back Opening losses | Read the attackers' win condition; win back Opening losses |
| **Mid** | 2:00–1:00 | Build pressure and angles for the late push | Build pressure and angles for the hold |
| **Late** | 1:00–0:30 | Turn the pressure into an opening for the plant | Kill the carrier and deny the pickup |
| **Plant** | 0:30–0:00, or after a plant | Take the plant if the angles are open | Carrier denied: hold the case and play for time. They still have it: keep them out of site until the timer forces a rush, then take the initiative |

**The tips:** one per stage and side (`stage_late_defense`...). They compare your death rate in
fights in that stage with your other fights on that side. The advice is the stage's goal above,
worded as what to do.

## Man advantage

Players alive on your team minus theirs when the fight started.

| Situation | Your rule | The tip compares |
|---|---|---|
| Defense, up 2+ | Play safer, make the attackers move | Fights you started vs fights they started |
| Defense, down 2+ | Take the initiative, isolate players, close the gap | Fights you let them start vs fights you started |
| Attack, up 2+ | Flood the site with utility, rapid controlled plant | Fights with no utility first vs with utility |
| Attack, down 2+ | Use the time: traps, let them come, isolate solo hunters | Fights you started vs fights they started |

**After the plant** (the user's rules, 2026-12-07; shown in the live tips window, core/liveStage.ts):

| Situation | Rule |
|---|---|
| Defense, up 2+ | Push to take control of the defuser quickly with utility: one player disables it while the others block the enemy from killing the disabler |
| Attack, up 2+ | One player watches the defuser; the others watch for flanks or set up a re-frag if the defuser watcher is killed |
| Either side, down 2+ | No rule yet: only the Planted reminder shows |

## Where it lives

- `r6playbook/tips.py`: `STAGES`, `stage()`, `margin()`, `STAGE_ADVICE`, `ADVANTAGE`.
- `desktop/src/core/tips.ts`: the same.
- Tests: `tests/test_tips.py`; the Tips parity check is `desktop/test/parity/coach.test.ts`.

## On the match page

Each fight in the play list ends with its stage and the numbers when it started: "Fight · died ·
EXT Shisha · Plant, 1v2" (`stage_tag()` / `stageTag()`, joined to the play by its fight number).

## Later

- Use the stage when choosing which saved play to suggest.
