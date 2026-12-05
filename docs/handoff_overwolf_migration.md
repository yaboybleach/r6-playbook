# Handoff: Overwolf migration

Updated: 2026-12-05

## Goal and scope

Move the Overwolf build off the Python helper while keeping the desktop edition on Python. The
Python implementation remains a reference, but OCR differences must be checked against the actual
frame rather than blindly treated as regressions.

The user has decided to **defer `.rec` support in the Overwolf build**. Do not port `r6-dissect`
to WASM for this release. The user may build a native Overwolf `.rec` reader later.

## Current repository state

- Repository: `F:\dev\R6 Analytics`
- Current `HEAD`: `77e533f` (`In-app conversion: fragmented recordings made ordinary in the app`)
- Migration commits run from `e236d25` through `77e533f`.
- The migration diff since `5a00472` covers 119 committed files.
- The worktree is dirty. Do not reset, checkout, or discard changes.
- `desktop/src/helper.ts` is staged for deletion. There are additional staged/unstaged/untracked
  migration changes under `desktop/`.
- There are also unrelated pending changes: fight filtering in `r6playbook/fights.py` and
  `tests/test_fights.py`, prior planning docs, `.vscode/`, and other README/scene-plan changes.
  Keep unrelated changes separate.

## Migration status

Steps 1–5 are implemented in the app:

- The page is served by the in-app Node API. Unported routes return 404; they are not proxied to
  Python.
- Match ingestion from game events, match pages/reports/video, Home/History, coaching, Team,
  boards, play inbox, scoring, frame readers, recording scan, and fragmented-recording remuxing
  have TypeScript implementations.
- The recording scanner runs through the app worker. The package build excludes the Python helper.
- `.rec` replay decoding is intentionally deferred. The app relies on game-event data and video
  scans until the future native reader exists.

See `plan_in_app.md` for the maintained progress summary.

## Validation completed

- `npm test` without the parity gate: 28 passed; 19 real-data parity tests skipped.
- Full gated suite passed: 23 test files / 47 tests. Use this command because the default test
  timeout and high worker concurrency caused runner timeouts:

  ```powershell
  $env:R6PB_PARITY = '1'
  npm test -- --testTimeout=300000 --maxWorkers=2 --reporter=dot
  ```

- The saved-scan parity test compared 45 scans with 0 differences (16,913 events, 728 fights, 373
  plays).
- `npm run build` passed.
- `npm run build:qa` passed and produced
  `desktop/build/R6PlaybookOverwolf-Setup-1.0.0-beta.5.exe` (about 181 MB). The archive was checked
  and contains no Python/helper payload.
- `git diff --check` passed; Git printed only existing LF/CRLF conversion warnings.
- The development app was launched without the Python helper and API routes responded. A two-minute
  scanner-worker run completed, and cancellation returned `stopped`.
- A read-only review of the migration commits and pending migration changes found no high-confidence
  correctness issues.

## Known review notes

- The QA installer is **unsigned**: `npm run build:qa` doesn't read `desktop/.env` and turns signing
  off. The builder warned that Overwolf packages will not load from an unsigned build.
  `npm run build:ow-electron` loads `desktop/.env` (the developer credentials the dev app already
  uses to load Overwolf's packages); whether that signs the installer is still to be confirmed.
- Checked in the dev app (not an install): all four Overwolf packages (utility, gep, recorder,
  overlay) load without the helper, and the GPU check and scans run the HUD model on DirectML.
- Not yet verified: a signed install, a live match through Overwolf's recorder (save, remux, scan,
  rename, match page, seeking), the overlay and ads in game.
- Scans read in parts at once, as Python's do (`desktop/src/scanJob.ts`): a quarter of the CPU's
  threads, 2 to 6 parts (2 while Siege runs), one scanner window each, then one window for the
  passes after reading. 10 minutes of video scan in 131 s with 6 parts (0.22 s per second of
  video; Python's full-match scans ran at 0.20-0.37). Events, fights, plays and rounds are
  identical with 1, 2 and 4 parts; a few frame rows at part boundaries differ in OCR text only
  (each part's reader starts fresh, as Python's parts do). Check:
  `npx ow-electron test/electron/parts-main.cjs` (R6PB_JOBS, R6PB_RANGE).
- The microphone list fills only once Overwolf's recorder package has loaded (a few seconds after
  start), and its "Default" entry isn't marked as the default.
- `R6PB_OW_RECORDER` in `desktop/.env` is no longer read: the app always records with Overwolf.
- The two-minute scan produced one more `location` event in TypeScript than Python at 213.5 s.
  Python OCR read `1F ae Stairs`; TypeScript read `1F sue Stairs`. The actual frame clearly shows
  `1F Blue Stairs`, so TypeScript was correct. Do not change the Overwolf reader to force parity for
  this case. The captured image is currently at `%TEMP%\r6_location_diff_213_5s.png` and may not
  persist.
- The full saved-scan scoring parity test uses already-saved frame rows; it does not prove that the
  two OCR engines always return identical text.

## Next steps

1. Obtain Overwolf signing credentials and build a signed installer.
2. Install it cleanly and verify Overwolf packages load; exercise recording, scanning, match
   list/detail/video seeking, settings, play caller, and overlays.
3. Test a complete real recording through scan and remux, including cancellation/restart behavior.
4. Keep `.rec` support deferred for this release. Treat the future native Overwolf reader as a
   separate project.
5. Review and commit only the intended migration changes; preserve unrelated pending work.
