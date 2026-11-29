> Archived handoff from the proof-of-concept phase (Claude chat, Nov 2026). Kept for history.
> Since then: regions moved into layout profiles (`r6playbook/layouts/`), since the regions below only
> fit 3:2-stretched footage; the roster dead/unknown checks no longer assume red; drone view is
> detected from the Q/E keycaps alone; `--start/--end` exist; events are sorted by time.

# Handoff: R6 Siege HUD scanner (proof of concept)

## Goal
Billy leads a competitive R6 Siege team (gold lobbies; Dawson, Drew, Anna, Scott). Replay JSON (r6-dissect) only has kills, deaths, plants/defuses. It has NO drone, camera, gadget, or position data. So we read the HUD from POV recordings (Outplayed, 1280x720, 90 fps, 6000 kbps; 1080p60 expected later) and validate against the replay JSON. Longer term: possible Electron UI rebuild of the parser (user said "later").

## What exists
`hud_scan.py` (Python; needs opencv-python, numpy, pytesseract + tesseract binary).
`python hud_scan.py round.mp4 --fps 2 --out round` writes `<out>_frames.csv` (per sample) and `<out>_events.csv`.
Speed: about 1.3 s of processing per sampled frame, so about 6 min for a 200 s round at 2 fps. No start/end flags yet; cut clips with ffmpeg.

All regions are fractions of frame size (x0,y0,x1,y1), measured on 1920x1080 and checked on 1280x720:
- clock (0.470,0.008,0.530,0.062)
- callout (0.420,0.815,0.580,0.852): room name, also shown while on a drone (= drone location)
- unique (0.866,0.822,0.892,0.872): operator gadget counter; its y shifts with the held gadget, so the ROI is tall
- secondary (0.748,0.887,0.768,0.920): G-key counter (grenade / barbed wire)
- drones (0.748,0.920,0.768,0.955): attack HUD, key 6 = THROW drone count (key 5 = control drone via phone)
- popups (0.790,0.440,0.975,0.680): score pop-ups
- death (0.068,0.805,0.270,0.860): "KILLED BY <name>" card
- enemy roster: 5 slots at x centers 0.6133, 0.6427, 0.6724, 0.7016, 0.7313, y 0.005-0.066

## Detectors
- Clock: OCR. Counters: border-polarity Otsu, tesseract digit vote (a counter drop = gadget used).
- Pop-ups: token match on bright text: Drone Destroyed, Camera Destroyed, Gadget Destroyed, Razorbloom, Head Shot, Center Denied, Enemy Identified (+10), Kill, Assist.
- Drone view: Q/E keycap strip bottom-left (white fraction > 0.05) plus thin vertical frame lines at x about 0.045 (contrast > 10). Gives `drone_on`/`drone_off` with the room. Counters are ignored while on the drone.
- Death: OCR "KILLED BY" gives killer name.
- Enemy roster (new): per slot, a red X in the lower part (R>200, G<100, B<100, >2.5% of pixels) = dead (D). Otherwise NCC against an embedded "?" template (threshold 0.75) = unknown (U). Anything else = known (K). Columns: enemies_stable (e.g. "DKKDK"), enemies_known, enemies_alive, enemies_known_alive. Events: `enemy_known` (slot n), `enemy_down` (slot n, N alive). A state must hold for 2 consecutive samples.
- Ignore the Outplayed overlays ("Kill saved", "Death saved", playback bar).

## Validation so far
- Thorn defense round (Kanal, Nov 21 round 2, 203 s clip): scanner Kill pop-ups at clock 1:07 and 0:57; JSON kills 1:08 and 0:57. Video is about 1 s behind the JSON clock.
- Attack Round 4 (Kanal), full 203 s: prep drone 0:00-0:45 route (Construction Site -> Stairs -> Entrance -> Map Room -> Model Room -> Red Stairs -> Radar Room [Enemy Identified at 0:22] -> Control Room -> Upper Bridge -> Printer Room). Drone thrown about 0:54, Camera Destroyed 0:56, 2nd drone view 1:23-1:26. Death by rOyal_Knife at the end.
- Roster test on the last 64 s of Round 4 (video 140-204 s): slot 1 down at about 151.5 s (4 alive), slots 2, 3, 4 become known at about 184.5 s (the second Enemy Identified), slot 4 down at about 185.5 s (3 alive), then the player's death at about 201.5 s. Screenshots at those times match.

## Known issues
- Digit 1 is sometimes read as 7 (shows as spurious "7->1" drops); clock sometimes garbled at the prep to action boundary (values like 219, 574). Needs a smoothing/sanity pass.
- Callout OCR is noisy on transition frames; stable() keeps it usable.
- Enemy slot 5 shows as "known" from the start of the round (icon visible before any spot), so "known" is not the same as "identified by us". The first frame can read UUUUU before the roster settles.
- Gadget counters in dim grey (0) are less reliable. Unique-gadget identity depends on the operator (not yet mapped).
- Phone view ("RAINBOW CONNECTING") is not detected as its own event; drone_on is detected from the drone strip instead.
- 720p only tested. Re-derive thresholds at 1080p (template size is normalised, ROIs are fractional).
- Operator icon recognition for the known enemy slots: not built yet (user: "later").

## Suggested next steps
1. Add --start/--end flags and speed up (lower OCR calls per frame, run roster/drone detectors every frame and OCR every other).
2. Smoothing pass for 1/7 misreads and clock glitches (clock is monotonic within a phase; a jump upward marks prep to action).
3. Align to replay JSON: video offset about -1 s; compare kills, deaths, plants against the scanner's pop-ups and roster.
4. Build per-round metrics: drone time and rooms covered, spots (Enemy Identified), drone survival, utility used, enemies alive over time.
5. Operator icon templates for the roster; own-team bar on the left has the same layout.
6. Test on the other players' recordings and 1080p.

## Files
hud_scan.py, roster_test_events.csv (test output), thorn_round_*.csv and attack_round4_*.csv (earlier full-round outputs).
Inputs: Rainbow_6_Siege_11-23-2026_18-13-55-895.mp4 (Thorn defense, Kanal), Rainbow_6_Siege_11-23-2026_19-41-16-140.mp4 (attack Round 4, Kanal). Match JSONs are the r6-dissect exports (15 Match-*.json).
