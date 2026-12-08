# R6 Playbook (formerly r6hud)

Reads the Rainbow Six Siege HUD from POV footage and turns it into a time-ordered event list
(enemy deaths and spots, drone/camera use, gadget use, location callouts, score pop-ups, own death).
The goal is a standalone app that scores plans and plays live and shows a report at the end of a match.
This repo is step one: a reliable event stream from recordings.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

The clock and gadget counters are read by matching the game's own digits against templates
(`r6playbook/templates/clock.npz`), so they need no OCR. The text readers (room callout, pop-ups,
death card) need the **Tesseract** program: `winget install UB-Mannheim.TesseractOCR`, or set
`TESSERACT_CMD` to the tesseract executable. Without it those three are skipped.

### Digit templates

Built from footage with `python tools/build_digit_templates.py clipA.mp4 clipB.mp4`. Each clip
must be one continuous phase. The tool reads a few clocks with tesseract, fits
clock = floor(offset - t) and labels every frame from that. Use `--test other.mp4` to check
templates on a clip they weren't built from. The current templates were built from two 720p
Outplayed clips and also read 1080p footage from another player correctly.

## Usage

```powershell
r6playbook scan clip.mp4 --out out/round4              # auto-detects the HUD layout
r6playbook scan clip.mp4 --start 140 --end 204 --fps 4 # part of a video
r6playbook scan clip.mp4 --layout 3x2_stretched --side attack
r6playbook scan clip.mp4 --operator Ash --gadget "Breach Charge"   # loadout, overriding the footage
r6playbook scan match.mp4 --loadouts rounds.json       # {"1": {"operator": "mira", "gadget": "Nitro Cell"}, ...}
r6playbook analyze out/round4                          # redo events/fights/scores from the frames CSV
r6playbook analyze out/round4 --video clip.mp4         # ...re-check drone views for the destroyed X,
                                                  # re-read fights at 4 fps, and fill in readings
                                                  # added since the scan (lineup, icons)
r6playbook analyze out/round4 --video clip.mp4 --reread-icons   # after the icon templates changed
r6playbook import-operators                           # check operator loadouts against Ubisoft's pages
r6playbook import-operators --write --icons           # ...save them, plus starter icon templates
r6playbook overlay clip.mp4 --at 12 --out check.png   # draw a layout's regions on a frame
r6playbook layouts                                     # list HUD profiles
```

Writes `<out>_frames.csv` (one row per sampled frame), `<out>_events.csv`, `<out>_fights.csv`,
`<out>_items.csv`, `<out>_rounds.csv` and the end-of-match report `<out>_report.html`: one
self-contained page (match score, kills, best/worst plays, points by check, and per round a
timeline of fights, drone time, gadgets and Lion scans with every scored item and its reasons).
`analyze` reruns everything after frame reading in seconds, so changes to rooms, events,
fights or scoring don't need a rescan.

### Operators and loadouts (read from the footage)

Each round's operator and secondary gadget come from the footage, so `--operator` /
`--loadouts` are only needed to override them:

- **Lineup screen** (`r6playbook/lineup.py`): before each round the game shows five cards with every
  teammate's operator name. The names are OCR'd and matched to `operators.json`; the player's
  own card is the last one. A card shows whatever its player has selected so far, so the final
  pick counts. The screen shows between rounds, so it belongs to the next round.
- **Roster icons** (`r6playbook/roster_icons.py`): the icons in the round header are the same
  artwork as the lineup cards'. They are template-matched every frame, and they win over the
  lineup, because players can still switch after the cards stop showing (the screen moves on to
  loadouts; on one recording the cards said Maverick and the round was played on Grim). The
  player's operator also settles attack/defense where the drone-in-prep guess got it wrong.
- **Secondary gadget**: the icon left of the G counter, template-matched and voted per round
  among the gadgets that operator can take.
- **Loadout table without footage**: `r6playbook import-operators` reads Ubisoft's official operator
  pages (all 78 operators: name, side, secondary gadget options, unique) and shows what would
  change in `r6playbook/data/operators.json`; `--write` saves it. Our gadget/unique categories,
  accented names and operators missing from the pages are kept; a new operator arrives with
  `unique_category: null` for the team to set. Even the official pages can lag the game
  (Goyo's still lists the Impact Grenade), so the team's corrections go in
  `r6playbook/data/operator_overrides.json`, which is applied on every load and survives re-imports.
  (danielwerg/r6data was checked as a source and is behind the game: no Rauora/Skopós/Solid
  Snake, pre-rework uniques.)
- **Starter icons** (`--icons`): Ubisoft's badge images (the same artwork as the in-game
  roster, cut to the footage crop: median match 0.92) and r6data's gadget glyphs (looser, so
  they need a 0.4 match instead of 0.6, and only count when the operator can take that
  gadget). They let detection work for operators and gadgets never recorded; templates
  learned from footage always win.
- **Templates** are learned from the recordings: `tools/learn_operator_icons.py` takes icons
  from lineup cards (labelled by the OCR'd names; 57 operators so far), and
  `tools/build_gadget_templates.py` groups the G icons across rounds and names each group from
  the operators who carried it (`tools/gadget_labels.json` settles the ones the table can't;
  10 of the 14 secondary gadgets so far). Rerun both as new operators and gadgets show up.
- Not covered yet: enemy operator icons, the lineup screen on native 16:9 (measured on
  3:2-stretched footage), and gadgets not seen yet (Breach Charge, Hard Breach Charge,
  Deployable Shield, Observation Blocker, Proximity Alarm).

### Rounds, fights and scores

- **Rounds and phases** come from the clock: it falls one second per second within a phase,
  a confirmed jump to 3:00 starts the action phase, and a drop to 0:45 after a clock-less gap
  (scoreboard, operator select) starts a new round. Attack/defense is decided per round.
- **Fight timing**: after the 2 fps scan, every fight (plus 2.5 s either side) is re-read at
  4 fps (`--fight-fps`, 0 = off). Who shot first and the 2 s engagement windows need it: at
  2 fps a short burst right before a death often doesn't hold for the two samples a reading
  needs.
- **Fights** are bursts of the player's own signals in the action phase (shots = magazine
  drops, damage = health drops, death, Kill/Head Shot pop-ups) less than 8 s apart; going on a
  drone in between splits them (shots before the drone were something else). Small ammo-only
  drops (up to 3 rounds) count as fights only when damage, a Kill/Head Shot, or
  Assist pop-up is within 3 s; otherwise they're tagged as destruction. Defense prep ammo drops
  are tagged as site prep unless a Drone Destroyed pop-up is within 3 s. Each fight has a room,
  whether the player walked in or was holding, who shot first, an outcome (won, traded,
  died, survived, destroyed drone/camera/gadget, no contact), and the context before it: drone
  time and drone rooms in the 15 s before, spots, cameras/drones destroyed (Destroyed pop-ups
  count as info, not as a fight), the player's own drone destroyed while watching it (red X on
  its ring in the switcher: an enemy was right there), and utility used in the 5 s before.
- **Scores** (`r6playbook/score.py`): engagement, the heaviest check, on both sides: +3 per clean
  kill (no damage taken within 2 s either side), -3 for dying without firing in the 2 s before.
  Attack fights also get info +2/+1/-2 and utility +2/-1. Both sides: initiative +1/-1, outcome +1/0/-1 (kept small: decisions matter more than results). Every
  check is met, missed or n/a with a reason. No penalty for tools the player didn't have
  (loadout from `--operator`/`--loadouts`, gadget categories in `r6playbook/data/operators.json`),
  when holding a position, or with under 20 s left. A frag/stun/EMP thrown with no pop-up in 10 s and
  no fight within 5 s is wasted (-1; needs the loadout). Prep intel: at the start of the
  action phase, +1 per enemy operator known on the roster and -1 per unknown one (-5..+5).
  Defense: +1 per attacker identified during the round (no penalty for unknowns: attackers
  can't be seen in prep), +1 per secondary gadget placed in prep or the first 15 s of the
  action phase (wire, cameras, shields, blockers, alarms, and nitro cells / impacts as rotation
  setup), +1 per unique gadget use at any time, and -2 per secondary gadget still unused at the
  end of the round (-4 each if the player dies with it).
  Stale holds, both sides: holding one spot or angle (not moving) for over 30 s with no kill,
  shots, damage, gadget or drone use costs -1 per 5 s past 30 s. Leaving the spot means moving
  for most of 2 s; post-plant holds and stretches where motion can't be read (smoke) don't count.
  Motion comes from `r6playbook/motion.py` (prototype: still / turning / moving from optical flow).
  All of these are in `<out>_items.csv`.
- **Lion scans** (a teammate's scan before an attack fight counts as info): the scan icon under the round header
  is template-matched (`r6playbook/templates/lion_scan.png`). One `lion_scan` event per scan,
  "teammate" on attack, "enemy" on defense; each fight lists scans from 15 s before it to its end
  (`lion_scans`, seconds relative to the fight's start). `analyze --video` fills the column into
  older scans. Each round gets a point total (`<out>_rounds.csv`).
- **Live (tester)** (`r6playbook/live.py`): `r6playbook live` reads the main screen 2x a second and
  serves a live page at http://localhost:8765/ (round, clock, health, ammo, room, operator,
  latest events, this round's plays and scored items, round totals); `--lan` for a phone on
  the same network; `--replay <video>` plays a recording back in real time to test without
  playing. Ctrl+C writes the full report. Play Siege borderless: exclusive fullscreen can
  capture as black. Reads 4x a second for 6 s after a shot, hit or kill pop-up; the HUD model
  is loaded and warmed up before capture; the page shows "you v them". Movement (for holding too long) is measured
  from a second frame 0.1 s later. Not live yet: voice callouts.
- **Callouts from audio** (`r6playbook/audio.py`, `r6playbook listen <prefix>` -> `<prefix>_callouts.csv`,
  then `analyze` uses them; `pip install -e .[audio,gpu]`). Recordings have three audio tracks:
  the mix, game + teammates' voice + announcer, and the player's own mic. Both voice tracks are
  transcribed locally (faster-whisper small.en, GPU when there is one) and split into phrases.
  A good callout has four parts: **operator, location, action, health** ("Ash inside Hookah
  pushing Bar, half"). Your mic's callouts score 1 point per part on both sides (operator =
  an enemy; location = a room, "vert", "site"; action = pushing, peeking, holding, spawn
  peeking/"speeking", roaming before 2:00...; health = half, one shot, lit...). "On my ping",
  "on 1 ping", "caution ping" alone score 0; talking about yourself ("I'm holding Bar") isn't a
  callout. A teammate calling out the fight's room in the 15 s before is intel for that play
  (+2; another enemy callout +1), both sides. "Your drone has located the bomb" is +1 on
  attack. Your own words are kept for the report; teammates' words are never stored.
- **Plays** (`r6playbook/plays.py`, `<out>_plays.csv`): each fight with the 15 s before it and up to
  10 s after it, scored in stages: intel before, utility (5 s before), the fight, intel after.
  Checks are rules registered per stage (`@rule`), so a new value is one function.
  Health: an offensive play (walked into another room, still moving, shot first) costs 0 / -1 /
  -2 / -3 at 75+ / 50+ / 25+ / under 25 health. Exempt: attack with under 20 s left, and
  defenders stepping out of the bomb site into the next room at 1:30 or later. The bomb site
  comes from the lineup screen's objective bar (defense; the last location vote counts).
- **Rules from the team's clip review** (docs/clip_review_2026-11-25.md):
  - after a kill, expect a re-frag: pushing on into damage or death -2 (also inside one
    fight); re-peeking the angle of your kill and dying there -2; rotating to a new angle with
    a clean next kill, or holding for the re-frag, +1;
  - taking the entry under 50 HP while your team has more alive: -2;
  - defense: cameras on the fight's room in the 15 s before +2, elsewhere +1;
  - reloading before a fight you start +1; starting it on <= 25% of the magazine -1.
  All 11 review clips score in the direction of the team's verdicts.
- **Team counts**: your team's roster (top left) is read like the enemy's (an X under a dead
  teammate): `team_alive` per frame, `ally_down` events, and "you v them" per fight. The
  "N VS M" banner shown after a death caps both counts when it's read (exact, but readable for
  only some deaths). The kill feed is read too (HUD model) but not used: its counts didn't
  match the banner.
- **Health** is read when it turns red after damage, and a quick drop seen in single readings
  (100 -> 63 -> 37) counts. `analyze --video` re-reads older scans once.
- **Planted defuser**: the clock box turns red; a `plant` event, and post-plant fights are timed
  from it.
- **Round numbers** come from the "ROUND N" label when the footage starts mid-match; a clip
  starting under 0:45 isn't prep when a roster already shows a dead player.

### HUD model (YOLO)

`r6playbook/models/hud.pt` (local, not in git): a YOLO detector for HUD elements only (pop-ups,
death card, drone bar, both rosters' slots, planted defuser, kill feed entries). Trained on
labels the readers produce automatically (`tools/build_hud_dataset.py`, `tools/hud_labels.py`,
`tools/train_hud.py`); v2 scores mAP50 0.976 on a video it never saw, reads everything in
~26 ms a frame (pop-up OCR alone: ~145 ms). Scans and live use it for pop-ups and the kill feed
when a GPU is there (`--no-hud-model` turns it off). `tools/eval_hud_model.py` compares it with
the readers. Needs `pip install ultralytics` and PyTorch with CUDA.

### Game-world models: recordings only

Reading the game world (players, walls, cover) is what cheats do live, so it is blocked in
`r6playbook live` by `r6playbook/guard.py` (a live process can't load it, it only takes recording files,
and a test fails if the live code can reach it). `r6playbook/scene.py` + `tools/scene_baseline.py`:
depth (Depth Anything V2 Small) before fights (docs/scene_baseline_results.md).
`tools/sample_scene_frames.py`: frames around fights, HUD blurred, ready to label
(docs/plan_scene_model.md). Heavy jobs run at low priority (`r6playbook/priority.py`) so the game
comes first.

### Room names

The room callout is OCR'd twice (white cut-off and Otsu) and snapped to the closest name in
`r6playbook/maps/<map>.txt`; reads that match nothing well enough are dropped. The map is
auto-detected from which room list matches most reads (`--map` overrides). Room lists hold the
exact names the game prints, learned from footage rather than community callout sites (which
use nicknames):

```powershell
python tools/learn_callouts.py clubhouse match1.mp4 match2.mp4   # review the suggestions
python tools/learn_callouts.py clubhouse match1.mp4 --write      # append new names
```

The tool groups similar reads, then builds each name by voting word by word, spell-correcting
each word against `r6playbook/maps/_words.txt` (room-name words from community callout lists plus
general building words) and every word in the existing room lists. So "2F Garane" / "2F Garana"
become "2F Garage" even if no single read was right. Each suggestion is tagged:

- `NEW`: every word is a known word. `--write` adds these.
- `CHECK`: contains a word the dictionary doesn't know. Usually a misread ("1F Mtehen"); if it's
  a real word (a proper name, say), add it to `_words.txt` and rerun.
- `rare`: seen fewer than `--min-count` (3) times.

On the two test clips, a cold start (no room list) gives exactly the 11 hand-checked Clubhouse
rooms as `NEW`, and all OCR garbage lands in `CHECK`. Room lists exist for 8 maps (Bank, Chalet,
Clubhouse, Coastline, Kanal, Nighthaven Labs, Oregon, Outback), learned from round 1 of the
team's recordings; they grow as more footage is learned.

## How the HUD layout works

Players differ in aspect ratio (stretched 3:2 vs native 16:9), HUD margin and team colours, so
nothing is hard-coded as fixed fractions of the frame.

- `r6playbook/layouts/base.json` pins every HUD element to an anchor on the screen (an edge, corner
  or the centre) with offsets in frame-height units, measured for native 16:9.
- A profile (`16x9.json`, `3x2_stretched.json`, `16x9_margin.json`) sets `stretch`
  (1.185 for 3:2 stretched to 16:9), `inset_x`/`inset_y` (HUD margin) and `scale`, plus
  `overrides` for any element that doesn't follow the model.
- The scanner picks the profile automatically by checking which one puts a centred icon in
  every enemy roster slot. `--layout` overrides it.
- Team colours aren't assumed: dead enemies are found by the X's shape and brightness against the
  slot, and unknown enemies by the white "?" glyph, so red, orange and blue enemy colours all work.

To add a player's profile: copy the closest profile, run `r6playbook overlay` on one of their frames,
adjust `inset_*`/`scale` until the boxes line up, and add a labelled frame to the tests.

## Layout of the code

| File | Role |
|---|---|
| `r6playbook/layout.py` | layout model: element name -> pixel box for a frame size |
| `r6playbook/detectors.py` | per-frame readers (roster, drone view, clock, counters, OCR readers) |
| `r6playbook/digits.py` | digit template matching for the clock and gadget counters |
| `r6playbook/reader.py` | reads a frame into a row; runs tesseract only when its region changed |
| `r6playbook/calibrate.py` | detects which layout profile fits the footage |
| `r6playbook/source.py` | frame sources (video file now; live capture later, same interface) |
| `r6playbook/events.py` | smoothing and the event list |
| `r6playbook/rounds.py` | rounds and prep/action phases from the clock |
| `r6playbook/fights.py` | groups events into fights with their context |
| `r6playbook/score.py` | attack fight scoring rules |
| `r6playbook/operators.py`, `r6playbook/data/operators.json` | attacker and defender loadouts, gadget categories |
| `r6playbook/lineup.py` | lineup screen reader, gadget icons, per-round loadouts from the footage |
| `r6playbook/roster_icons.py` | operator icons in the round header (own team) |
| `r6playbook/importer.py`, `r6playbook/data/operator_overrides.json` | `import-operators`; the team's corrections |
| `r6playbook/callouts.py`, `r6playbook/maps/` | room names per map, map detection |
| `r6playbook/cli.py` | `r6playbook` command |
| `docs/HANDOFF_hud_scanner.md` | notes from the original proof of concept |

## Tests

`.\.venv\Scripts\python.exe -m pytest`. Detector tests use labelled frames in `samples/`
(kept local, not committed) and skip when the frames are missing.

## Licence

R6 Playbook is licensed under the GNU Affero General Public License v3.0 ([LICENSE](LICENSE)).
The HUD and player models are trained with Ultralytics YOLO (AGPL-3.0), so everyone who gets the
app can also get its source: `tools/build.py` puts `r6playbook-<version>-source.zip` next to each
installer. The bundled third-party parts and their licences are listed in `THIRD_PARTY_NOTICES.txt`
in the installed app.
