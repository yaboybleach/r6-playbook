# Plan: team messages and notifications

**Status (2026-11-30): built into beta 2** (r6playbook/messages.py, the Messages tab, tray notifications). Not built yet: the phone view's Messages list, push notifications to phones, quiet hours, pinned messages.

**Goal.** The IGL and the players can send each other plans, guides and links inside
R6 Playbook, and see when something new has arrived, without a separate chat app. It builds
on what the team folder already does for comments on team plays (r6playbook/teamplay.py).

**Hard rules.**
- **Nothing over the game.** No overlay, no pop-up drawn on top of Siege, nothing during a
  round (see the anti-cheat rules in r6playbook/guard.py and the project notes). While Siege
  is running, notifications wait: they show when Siege closes, or in the tray tooltip.
- **No new servers or accounts.** Messages travel through the shared Google Drive team folder,
  like snapshots and comments. Nothing passes through anyone else's server.
- **The app never fetches a link by itself.** Links open in the player's own browser when they
  click them. A YouTube link keeps its moment (`&t=`), as the play inbox does.

---

## What a message is

One message:
- who sent it (profile id and team name, as comments do);
- when it was sent;
- who it's for: the whole team, or chosen players;
- what it is:
  - **text**, up to 2,000 characters;
  - **plan**: a link to a team play, or to a round plan for a map, side and site; it opens
    that play in the Playbook tab;
  - **guide**: a play inbox source, with its drafts if it has any; it opens it in the inbox,
    where the receiver can add the drafts to their own plays;
  - **link**: an http or https address with a title. Any other kind of address is refused.
- an optional reply-to, so replies thread under the message they answer.

## How it travels (the team folder)

As with comments, every app writes only its own file, so two people never change the same
Drive file at once:
- `<team folder>/player-xxxxxxxx/messages.json`: the messages that player sent, plus their
  edits and deletions. A player can edit or delete their own messages. The IGL and backups
  can hide anyone's, with a mark in their own file, the same way comments work in beta 2.
- **Read receipts stay on the player's own PC**, in the data folder, not in Drive. Nobody sees
  who has read what. A receipt from the IGL could be added later if the squad wants it.
- Only the newest 500 messages are kept in each file. Older ones move to
  `messages-archive.json` in the same folder, so a file never grows without limit.

**How fast it arrives.** The app reads the team folder every 30 seconds while it's running.
Drive for desktop usually syncs a small file in seconds to a minute. The page should say
"arrives within a minute or two", not promise instant delivery.

## Where it shows

- **A Messages tab:** a team thread, plus a thread per player. Plans, guides and links show as
  cards that open the thing they point to.
- **Share buttons:** "Send to team" next to a team play, a play inbox source, a match moment
  ("watch round 3 at 1:24") and a tip.
- **Notifications:**
  - The tray icon gets a dot and its tooltip says "3 new messages".
  - A Windows notification, only while Siege isn't running. Anything that arrives during a
    session is summed up in one notification when Siege closes.
  - A count on the Messages tab.
  - Settings: notifications on or off, and quiet hours.
- **Phone view:** messages show on the paired phone (read only at first). Sending from the
  phone needs a new permission, like "Can call plays", and would come later.
- **Phone push notifications:** later, and only with HTTPS on. A web push needs a push service
  run by the browser's maker, which breaks the "no one else's server" rule. Ask the squad
  before doing it.

## Building it

1. `r6playbook/messages.py`:
   - send, edit and delete; the IGL's hide mark; the merged team view;
   - local read state; the archive;
   - checks: lengths, http/https only, recipients on the roster.
   - The same shape as teamplay.py.
2. Service and API:
   - `/api/messages` (the threads, the unread count);
   - `/api/messages/send`, `/edit`, `/delete`, `/read`.
3. A poller in the service, every 30 s: new messages → the unread count → the tray and the
   notification (held while Siege runs).
4. Windows notifications from the app process, not the window process: the window may be
   closed (beta 2 closes it while Siege runs).
5. The page: the Messages tab, the share buttons, the unread badges.
6. The phone view: a read-only Messages list.
7. Tests:
   - only your own file is written;
   - a member can't fake the IGL's hide mark;
   - links that aren't http/https are refused;
   - nothing is notified while Siege runs;
   - old messages move to the archive.

## Open questions for the squad

- Are direct messages between two players wanted, or only team-wide messages and messages
  to the IGL?
- Should the IGL be able to pin a message, such as tonight's plan?
- Should messages show in a short "since your last match" summary on the Home tab?
