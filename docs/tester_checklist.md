# R6 Playbook (Overwolf build): tester checklist

Thanks for testing. This is an early build of the new Overwolf version of R6 Playbook. Before we
send it to Overwolf for review, we want to find the bugs in everything that works without the game.

## Before you start

- **This build can't record or see your matches yet.** Recording, live match data and the in-game
  overlays (the playbook, the scoreboard and Pick / Ban) need a build signed by Overwolf. That comes
  later. In this build they stay off. That's expected, so don't report it.
- **Windows will warn you** that the app is from an unknown publisher. Click **More info**, then
  **Run anyway**.
- **If you have an earlier R6 Playbook beta installed:**
  - Quit it first (right-click its tray icon > Quit). The two can't run at the same time.
  - This build uses the same data, so your matches, plays and settings will show up in it.
  - It takes over the "R6 Playbook" desktop shortcut. To get back to the old beta, start it from
    the Start menu.
- You don't need Overwolf installed.

## Install

1. Run `R6PlaybookOverwolf-Setup-….exe`.
2. [ ] The installer shows the licence (our Terms of Use) and lets you choose a folder.
3. [ ] The app starts at the end of the install, or from the desktop shortcut.
4. [ ] It's listed in Windows Settings > Apps, so you can uninstall it.

## Checklist

Tick each item that works. For anything that doesn't, write what you did and what happened.

### First start
- [ ] A privacy / ads consent prompt shows (if your region needs one). Your choice is remembered
      after you restart the app.
- [ ] The app tour runs, and you can skip it.
- [ ] An ad shows in the side panel. It may be a blank or test ad, which is fine.

### Main window
- [ ] Every tab opens without an error: Home, Matches, Playbook, Team, Messages, Tips, Scans,
      Profile, Settings.
- [ ] Resizing, maximising and minimising the window looks right.
- [ ] Closing the window sends the app to the tray, and the tray icon brings it back.
- [ ] Right-click the tray icon > Quit closes it completely. Nothing is left in Task Manager.

### Matches (if you had earlier beta data)
- [ ] Your old matches are listed, with the right maps, scores and dates.
- [ ] A match page opens, with rounds, impact ratings and each player's numbers.
- [ ] A match with a recording plays back.
- [ ] Fullscreen playback hides the ad panel.

### Scans
- [ ] Settings > Recording: pick the folder where your Siege recordings are.
- [ ] Scans lists your recordings. Start a scan of one.
- [ ] The scan shows progress and finishes. Note how long a 10-minute video takes.
- [ ] Stopping a scan partway works.

### Playbook
- [ ] Browsing plays by map and side works.
- [ ] Starring a play keeps it starred after you restart the app.
- [ ] Adding and editing your own play works.

### Settings
- [ ] Each setting stays changed after you restart the app.
- [ ] Settings > In-game playbook lets you change the scoreboard key.
- [ ] Privacy > Manage opens the ad privacy settings.
- [ ] The Terms of Use and Privacy Policy links open in your browser.
- [ ] Report a problem > Make a diagnostics file creates a file.

### Uninstall (last)
- [ ] Uninstalling from Windows Settings removes the app.
- [ ] If you're keeping the old beta, check that it still starts afterwards.

## Reporting

Send what you find to **r6playbook.dev@gmail.com**, or straight to me. For each problem, include:

- what you did;
- what happened, and what you expected to happen;
- a screenshot, if you can;
- the diagnostics file (Settings > Report a problem > Make a diagnostics file).

Also tell us your Windows version, your screen resolution and your monitor setup (one screen or more).
