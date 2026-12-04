# R6 Playbook desktop shell (ow-electron)

The Overwolf version of the app; the plan is in `docs/plan_ow_electron.md`. Electron owns the window,
tray and Overwolf's packages (game events, recorder). The Python app runs headless as its helper
(`r6playbook app --headless`) and serves the page and API as it always has.

## Run it in dev

1. Node 22.12 or newer, and the repo's Python `.venv` set up.
2. `cp .env.example .env` and fill in your Overwolf Developer Console email and API key
   (Profile > API Keys). Keep the single quotes. `.env` is never committed.
3. `npm install`, then `npm start`.

Without the credentials the app still runs, but Overwolf's packages (game events, recorder) don't
load. `shell.log` in `%LOCALAPPDATA%\R6 Playbook\logs` says which packages are ready.

Only one R6 Playbook runs at a time: quit an installed beta (its tray icon) first.

## Build the installer

1. The helper, without voice recognition (to stay under Overwolf's 400 MB):
   `python tools/build.py --overwolf` (from the repo root). It goes to `dist/helper/R6 Playbook/`.
2. `npm run build:qa` in `desktop/`: an unsigned installer in `desktop/build/`, with the helper in
   `resources/helper/`. This is the kind Overwolf's first QA submission wants. Overwolf signs it
   for QA.
3. From the first release on: `npm run build:ow-electron`, which signs with `OW_BUILD_KEY` and our
   certificate (see docs/plan_ow_electron.md).

An installed build that isn't signed opens and runs the helper, but Overwolf's game events and
recorder only load in dev mode (`npm start`) or once signed.

## Files

- `src/main.ts`: the window, the play caller window, the tray, single instance, the analytics
  opt-out, the quit flow (the helper finishes a recording before the app exits).
- `src/helper.ts`: starts the helper with a token it makes, waits for its API, collects its
  requests (show, play caller, notifications, quit) and asks it to quit.
- `r6playbook/app/shell.py` (the Python side of that link).

## Options (in `.env`)

- `R6PB_PYTHON`: the Python that runs the helper (default: the repo's `.venv`).
- `R6PB_HELPER_EXE`: run a frozen helper instead, for example `..\dist\R6 Playbook\R6 Playbook.exe`.
- `R6PB_PORT`: the helper's port (default 8766).
- `R6PB_OW_RECORDER=0`: record with the helper's own recorder instead of Overwolf's (dev only).
