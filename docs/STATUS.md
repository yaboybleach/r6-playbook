# r6playbook status (2026-11-25)

## What it does

r6playbook reads your own HUD and your own audio from Outplayed recordings or from the screen,
splits each round into plays, scores every play, and writes a match report. It never touches
the game: it uses screen pixels and recording files only, and heavy jobs run at low priority.
Anything that reads the game world (players, walls, cover) runs on recordings only. That is
enforced in code by `r6playbook/guard.py`.

| Command | What |
|---|---|
| `r6playbook scan <video> --out out/x [--jobs 4]` | Read a recording (2 fps, fights re-read at 4 fps, motion), analyse, write the report. `--jobs` reads the video in parallel parts (about 2× faster on 4 minutes). |
| `r6playbook analyze out/x [--video <video>]` | Re-analyse a scan. `--video` fills in signals added since the scan was made. |
| `r6playbook listen out/x` | Callouts from the audio: your mic, the team's voice track, the announcer. |
| `r6playbook live [--lan] [--replay <video>]` | Read the screen during a match. Live page at http://localhost:8765/. Ctrl+C writes the report. |
| `r6playbook import-operators [--write --icons]` | Update operator loadouts from Ubisoft's site. |
| `r6playbook record [--now] [--scan]` | Record the screen with separate audio tracks into replays/ (docs/recorder.md). Waits for Siege, stops when it closes. |
| `r6playbook app` | The app: a window (Home, Tips, Settings) plus a tray icon. Watches for Siege and records it, scans each recording, shows your tips. Closing the window keeps it in the tray. |
| `r6playbook tips out/batch out/demo ...` | Add analysed matches to the history (out/history.db), then the top tips from your own numbers (out/tips.md). |

## What it reads (all from your own screen)

- **Your own HUD:** clock, health (white or red), ammo (an early reload shows the chambered
  round), gadget counters, room name, drone or camera view, pop-ups, death card, the planted
  defuser.
- **Both rosters:** enemies known or dead; your team's dead teammates; the "N VS M" banner.
- **Enemy operators:** from the enemy roster icons, voted per round. Reads that are an
  operator of your own side are dropped. Shown in the report ("Enemies seen") and on the live
  page.
- **Lineup screen:** your operator and gadget, your team, the bomb site on defense.
- **Round labels:** "ROUND N" and MATCH POINT.
- **Motion:** still, turning or moving, from optical flow.
- **Audio:** callouts, scored by their parts (operator, location, action, health).
- **HUD model (YOLO, v2 in use):** pop-ups and the kill feed in about 26 ms a frame.

## Scoring

Each fight is a play, scored in four stages: intel before, utility (5 s before), the fight,
and intel after.

| Rule | Points |
|---|---|
| Engagement: clean kill | +3 |
| Engagement: died without returning fire | −3 |
| Initiative: you shot first / you were caught | ±1 |
| Outcome | ±1 |
| Info before an attack push | +2 / +1 / −2 |
| Utility used in the 5 s before | +2 / −1 |
| Offensive play on low health | 0 to −3 |
| Your callouts | +1 per part |
| Teammates' callouts and Lion scans | count as info |
| Defense: cameras on the fight's room / elsewhere | +2 / +1 |
| **Clip-review rules:** pushing on after a kill into damage or death | −2 |
| **Clip-review rules:** re-peeking the angle of your kill | −2 |
| **Clip-review rules:** rotating to a new angle or holding for the re-frag | +1 |
| **Clip-review rules:** taking the entry under 50 HP while your team has the numbers | −2 |
| **Clip-review rules:** reloading before a fight you start | +1 |
| **Clip-review rules:** starting a fight on ≤25% of the magazine | −1 |

Round items: prep intel, defense setup, unique gadget uses, unused gadgets, wasted grenades,
and holding one spot too long.

All 11 review clips score in the same direction as your verdicts
(docs/clip_review_2026-11-25.md).

## Tips (r6playbook/history.py, r6playbook/tips.py)

No AI model: each tip kind compares your fights in one situation with your other fights of the
same kind (pushing with no utility, low health, low ammo, peeking with the numbers, roaming on
defense, rooms where you keep dying). A tip needs at least 5 fights on each side, a clear gap
after shrinking toward your average, and 80% certainty. It always shows your numbers, the fights
behind it, and your own fights where you did it right. Weaker patterns are listed as "watching".
Each run is logged, so a tip shows whether it's getting better.

On the 10 matches so far (95 fights with contact), one tip has the evidence: pushing without
utility (died 11 of 38 vs 1 of 12). Fresh info before a push did *not* go with fewer deaths
(6 of 31 without, 6 of 19 with), so that tip stays silent.

## Verified

- **Team and enemy counts:** against 41 clearly read "N VS M" banners on 9 matches, both rosters were right 40 of 41 times (each checked 1 s after the banner, without using that banner). Before the health-bar fix, your team was right 33 of 41.
- **HUD model v2:** mAP50 0.976 on a video it never saw. It agrees with the readers 94–100%,
  and where they differ on pop-ups the model is usually the one that's right.
- **Health:** reading red digits recovered 412 readings, and damage events went from 23 to 56.
- **Map guess:** right on every recording from its last third alone (as a mid-match live start).
- **Enemy operators:** on the Bank match every round's picks are on the right side. One misread
  was seen in a single frame (Smoke as Mute), and the vote outweighs it.
  Across all 9 matches, 66% of enemy slots are named. The rest showed the game's own "?" (the
  enemy was never revealed), not failed matches: in a 120-slot sample, every visible icon was
  matched correctly, including dead ones.
- **Tests:** 243 passing.

## Not done or known limits

- **Kill feed:** each entry is now followed across frames (r6playbook/killfeed.py). On 9 matches it
  finds 82% of roster deaths, and 86% of its entries are real deaths. The side is wrong 8% of the
  time. Most misses happen while you're spectating, where the model sees no entries.
  - That isn't accurate enough to count deaths on its own, so it's used as a second witness:
    a banner reading that says more have died than the roster shows needs the kill feed to agree,
    or must be read the same 4 frames in a row.
  - That rejects the Bank R1 misread, where "2 VS 5" was read as 2v3.
- **Players who left the match:** shown as a grey plug tile with no X. They're now read as out
  (roster letter L), as the game's banner counts them.
  - That was the main source of "roster lag": with it, the enemy roster matches 71 of 72
    banner readings, and the one left is a misread banner.
  - Dead marks now reset each round even when the roster never shows all-unknown (match
    8-4-41 had two enemies leave).
- **Scene model** (walls, doorways, holes, shields, cover): frames sampled, labelling tools
  ready (docs/scene_labelling.md). It needs your labels, about 4–6 hours.
- **Player detection** (recordings only, blocked live by r6playbook/guard.py): 1,891 frames sampled
  from fights, kills and spots. Batch 1 (260 frames, 60 of them from the held-out Bank match) is
  ready to box in Label Studio, with one-click SAM boxes (docs/player_labelling.md). After it, a first
  model drafts the rest.
- **Live:** voice callouts aren't live yet. Motion is: holding too long works live, from a second
  frame 0.1 s later.
- **Depth baseline 2 (93 fights):** "died after looking at nearer things" held up on new
  fights, though it's weak. "Caught with fewer angles in view" faded
  (docs/scene_baseline_results.md).
- **Rules that need the scene model:** pre-aim and crosshair placement, cover, and
  "known enemy location ignored".
- **Data:** only the 7 Nov 21 recordings, 1 export, the Nov 25 Bank match and 11 clips.
  More matches would firm up every number.
