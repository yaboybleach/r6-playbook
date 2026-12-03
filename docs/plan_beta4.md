# Plan: beta 4 (1.0.0b4)

**Status (2026-12-02): started.** Beta 3 went out on Drive on 2026-11-30. Sizes: S = under half a day,
M = about a day, L = several days. The standing rules still hold: no overlay, no memory reading, no
live enemy information, no auto-downloaded YouTube captions, map art never shipped or committed.

## Done

- **Map blueprints** (8d18e6f): Playbook > Blueprints imports a folder of floor pictures. Map and floor
  come from the file names, or from each map's floors bottom up for numbered packs. New boards start
  with them; "Use blueprints" on old boards. `/maps/` is in .gitignore.
- **Y11S4 queues and maps** (f361ca2):
  - Ranked Solo/Duo is type 22 with playlist 459529061869.
  - Ranked Flex kept type 2 and the old Ranked playlist (245225348570).
  - Five new map versions: House, Nighthaven Labs, Theme Park, Kanal, Skyscraper.
  - A name learned on a new-season match no longer relabels the old season's matches.
- **Recorder** (c4e52c1):
  - Saving takes seconds: the sound is encoded to AAC while recording, and video pieces are 10 s.
  - "Match over: saving 42%" and "last saved" in the status.
  - A warning when the replay folder isn't found; Ubisoft Connect installs are found from the registry.
  - logs/recorder.log, and Settings > Report a problem (a diagnostics zip).
- **Matches start and end without the HUD:**
  - Siege's replay folder starts the match. It appears when round 1 ends and its name holds the
    start time, so the recorder keeps the last 12 minutes and starts the match from there.
  - The match ends on a decided round, the next match's folder, 10 minutes with no new round, or
    Siege closing. The HUD is now only the fallback, for players without Match Replay.
  - Ctrl+Alt+M and a "Match started" / "Match over: save it now" button cover anything missed.
- **Siege privacy rules (for Overwolf, and right anyway):** players are followed across matches
  only if they're you, on the team roster, or shared their stats in the team folder.
  - The Roster window offers those players, plus your team in your latest match, under the names
    they had there and without a match count.
  - History's "Your squad" lists roster players only.
- **Soft key sounds:** only recording start, stop and error, with a volume slider and "Try it".
- **Capture branch planned:** docs/plan_capture_branch.md. It waits on your answers.
- **Checked on the first Y11S4 replays:** r6-dissect still decodes Y11S4 replays: players, operators
  (Doc, Thunderbird), kills, plants and sites.

## 1. Season follow-up

| # | What | Size |
|---|------|------|
| 1.1 | **Bank's new map id.** Not seen yet. The app asks for the name on the first Bank match; then add it to MAP_IDS. | S |
| 1.2 | **New Bank rooms** in r6playbook/maps/bank.txt (the new 2F entry and the exterior cover). Needs a Bank replay or recording. | S |
| 1.3 | **Doc and Thunderbird data:** run import-operators for the new season. | S |
| 1.4 | **HUD reading on a Y11S4 recording.** Scan one new-season recording and compare with its replay. | S |

## 2. Gaps left by beta 3

| # | What | Size |
|---|------|------|
| 2.1 | **Team weekly report counts scrims.** Leave them out, as the rest of the app does. | S |
| 2.2 | **App version in the snapshot.** The Team tab shows each player's version, so you can see who's still on an old beta. | S |
| 2.3 | **Strat board on a real phone.** Check the read-only viewer, with blueprints. | S |
| 2.4 | **Phone offline screen** on iPhone with Tailscale off. | S |

## 3. Carried over

| # | What | Size |
|---|------|------|
| 3.1 | Recording storage limit (oldest first, only after scanning), disk use in Settings. | S |
| 3.2 | "Copy diagnostics" button for testers' bug reports. | S |
| 3.3 | First-run setup: team folder, profile, recorder check. | M |
| 3.4 | Scan queue: move a recording to the front or skip it. | M |
| 3.5 | Matches: side and squad/solo filters; load 30 rows at a time. | M |
| 3.6 | Team messages on phones, pinned messages, quiet hours. | M |
| 3.7 | Team playbook: per-map match plans; team view on phones. | M |
| 3.8 | Speed: skip unchanged HUD regions, a lighter tray app, cached team folder. | M |
| 3.9 | **Done:** installer 1.28 GB to 0.63 GB (no CUDA libraries: voice on the CPU in float32; only Tesseract's English data; no OpenCV FFmpeg). | M |
| 3.10 | Needs you: review roles.json; measure the recorder's FPS cost (desktop test); optional signed roster. | S |

## 4. Features waiting on your go

- Discord match summary (on hold).
- Team stats from replays and Tracker.
- Per-operator gadget rules; plays off a teammate's intel (push off a Lion scan).
- Player-detection model: pretrain on the public set, fine-tune on your footage.
- Clip export, map ban and pick helper, operator pool, session card, comms review, CSV export.

## Order

1. Section 1 as matches come in (Bank needs a Bank match).
2. Section 2.
3. Quick wins from section 3: 3.1, 3.2, then 3.9 (every update is a 1.3 GB download).
4. One or two features from section 4.
5. Bump to 1.0.0b4, build, test here, publish. Move b3 to "Old versions - do not install" and update the
   install guide.
