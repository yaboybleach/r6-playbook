# Plan: the full-release GUI (declutter, custom layouts, app tour)

**Status (2026-12-04):** built for every tab (phase 8 of docs/plan_ow_electron.md).
- **Every tab is made of boxes, and any box can go on any tab** (the user's change on 2026-12-04,
  replacing "own page plus Home").
  - Layout units: Home; Matches (All matches, History & trends, Scrims); Playbook; Team
    (Overview, Weekly report, Film room, Focus); Messages; Profile; Tips; Scans; Settings
    (General, Audio, Team folder, Hotkeys). 17 units, 56 boxes.
  - The match page (one match) keeps a fixed layout.
- **How boxes are made:** at start, from the page's own blocks (`UNITS` in page.html): a heading and
  what follows it, a card, a list. Settings cards become boxes by their heading and keep their own
  heading.
  - The page's code fills a box by id wherever it sits.
  - When a tab opens, every box on it gets its data, whichever tab it came from (each unit's
    loader).
  - A sub-view's boxes moved to another tab aren't hidden by that tab's sub-tabs.
- **Unavailable boxes:** a box the app hides itself (the Privacy card outside the Overwolf app, the
  phone cards in it) steps out of its grid until it's shown again, keeping its place.
- **Edit +** (header):
  - drag a box by its heading, resize from the corner, take it off with ×;
  - drag tabs to reorder and × to hide them (not Home or Settings);
  - the sidebar's "Add to this page" lists every box grouped by its tab, with "Move here" for a box
    on another tab, a search field, and the hidden tabs;
  - Done saves, Cancel undoes, "Reset to default".
- **Layouts sidebar section:** a name, Export, Import.
  - Files go to the team folder's `Layouts` folder by default (the squad sees them), or the app's
    data folder without a team folder.
  - "Other folder…" picks any folder: Windows' folder dialog in the Overwolf app, a typed path in the
    desktop app.
  - `r6playbook/layouts.py`, `GET /api/layouts`, `POST /api/layouts/export|import`.
- **Saving:** the layout is kept in settings `layout`, checked by `service.clean_layout`.
  - A box an update adds comes in "New" only on a tab the player had arranged; elsewhere a tab
    just gets its defaults.
- **Default sizes:** Settings cards are measured once at start (their page is shown out of sight
  for a moment).
- **Narrow windows:** one column below 860 px; the tab bar tightens and scrolls inside itself.
- **The app tour:** 10 steps, on first run and from Settings > General > "Take the tour". The
  Overwolf ad rail hides while it runs.

**Left:** the top-bar search with "Unsorted", the "?" help popovers, sorting the remaining inline
notes, and a tour step on the match page.

The user's direction:
1. **No explanation text between sections.** For example, the Playbook footnote "Score per
   round: a win is 1, a lost attack round where you planted is ½…" goes, and so do the grey
   subtitles and descriptions like it.
2. **An edit mode:** an "Edit +" button in the corner. While it's on:
   - the tabs and a page's sections can be reordered by dragging;
   - a sidebar lists the boxes a page can show (metrics and info), which are dragged onto the
     page;
   - every box has a fixed size and scrolls when its content is longer.
3. **An app tour** for release, so everything has to be clear without the removed text.

## 1. Taking the explanations out (without losing them)

page.html has about 240 grey `sub` notes, the `<small>` subtitles beside headings and a few
`foot` footnotes. Some are needed (empty states, errors, status values); the rest explain.

- Each section heading gets a small **?** button. Clicking it shows that section's explanation
  in a popover. The text moves there, so nothing is lost and the page stays clean.
- The tour (section 3) uses the same texts, so they're written once: a `HELP` table in the page
  keyed by section id.
- Kept on the page:
  - empty states ("No plays for this side yet");
  - errors;
  - live status values;
  - one-line hints inside forms where a field would be unclear.
- Work: go through the 25 screens and sort every note into one of: remove, move to "?", keep.
  Size: M.

## 2. Edit mode: customizable pages

### What the player can do

- **Edit +** (top right, next to the recorder status) turns edit mode on. "Done" saves and
  "Reset to default" undoes everything.
- **Tabs:** drag to reorder, or hide. A hidden tab is listed in edit mode's sidebar, from where it
  can be dragged back. Settings can't be hidden.
- **Sections (boxes):**
  - drag to reorder;
  - resize with handles, snapping to a grid of 12 columns;
  - remove with ×.
- **The sidebar** ("Add to this page") lists every box the page can show that isn't on it yet,
  and the hidden tabs. A box is dragged from the sidebar onto the page. A search field at the top
  filters the sidebar by name (and by the words in each box's help text).
- **Every box scrolls inside itself** when its content is taller than the box, and its header
  stays visible.

### Which pages

| Page | Customizable? | Example boxes |
|---|---|---|
| Home | Yes, first | Last match, Round by round, Moments, Work on next, This session, Your calls, Storage |
| Matches > one match | Yes | Video, Score by round, Fights, Rounds list, Players, Calls |
| Matches > History & trends | Yes | Win rate chart, Maps, Operators, Trends, By side |
| Team > Overview | Yes | Record, Weak points, Maps, Players, Squad stats |
| Profile | Yes | Roles, Operators, Focus |
| Playbook, Messages, Scans, Settings, the editors | No: working pages and forms keep a fixed layout | |

**Where a box can go (decided):** on its own page, and on Home. Home's sidebar offers every
page's boxes, grouped by page; no other page offers another page's boxes. Each box declares the
data it needs, so a box placed on Home loads its own data.

**Search outside edit mode (decided):** a search field in the top bar finds tabs, boxes and
sections by name. Hidden tabs, and boxes not placed on any page, still show up there under an
**"Unsorted"** heading. Opening one shows it on its own page (a hidden tab opens normally; an
unplaced box opens on its own in a panel), so nothing is lost by hiding it.

### How it's built

- **A box registry** in the page:
  `{id, title, page(s), help, render(el), load(), minW, minH, defaultW, defaultH}`.
  Today's hand-built sections are split into these boxes, page by page. Home goes first as the
  pilot. This is the largest part of the work.
- **Grid and dragging:** GridStack, MIT licence, about 80 KB, copied into the app so it works
  offline. It does drag, resize, snapping and collisions on mouse and touch. Writing our own on
  HTML5 drag and drop is possible, but resizing and collisions are where the bugs would be.
  Tabs reorder with plain HTML5 drag and drop, because a single row is simple.
- **Saved layouts:** `settings.json` → `layout: {tabs: [...], pages: {home: [{id, x, y, w, h}], ...}}`,
  per install. **Layouts stay local (decided):** they're never synced to other PCs or the team.
  - A box that no longer exists after an update is dropped.
  - New default boxes are added at the end, marked "New".
  - Reset restores the defaults.
- **Phones** keep the fixed layout. Phone view is a separate page, and narrow windows fall back
  to one column in the saved order.
- **Speed:** boxes outside the window load when they're scrolled to, so a crowded page doesn't
  slow down.

## 3. App tour

- Starts on first run, and from Settings > General > "Take the tour".
- Steps point at a box or tab by its id, so the tour still works after a player rearranges
  things. A step whose box isn't on the page is skipped, or offers "Add it".
- Order:
  1. Recorder status;
  2. Home's Last match;
  3. Matches;
  4. one match's page;
  5. Playbook and the play caller;
  6. Team;
  7. Messages;
  8. Settings;
  9. Edit + ("make it yours").
- The texts come from the `HELP` table in section 1.
- Size: M.

## Order and size

| Step | What | Size |
|---|---|---|
| 1 | Sort the notes: remove, move to "?" or keep; build the "?" popovers and the `HELP` table | M |
| 2 | Box registry and GridStack; Home as the pilot; Edit +, the sidebar, saving, reset | L |
| 3 | Tab reorder and hide | S |
| 4 | Boxes for one match, History & trends, Team overview and Profile | L |
| 5 | The app tour | M |
| 6 | A full pass at the window sizes players use (1080p, 1440p, ultrawide, a small window) | S |

The tab rework from the screenshot notes (nine tabs; Scans and Tips could move under Matches
and Home) should be settled before step 3, because it changes the default tab list.

## Decisions (2026-12-02)

- ~~A box can go on its own page and on Home, nowhere else.~~ Changed 2026-12-04: any box on any tab, and every tab is editable.
- Layouts are local, per install.
- Search: edit mode's sidebar has a search field. The top-bar search outside edit mode finds
  everything, with hidden tabs and unplaced boxes under "Unsorted".
- Hidden tabs live in edit mode's sidebar; there's no "More" menu.

## For the Overwolf release (see docs/plan_ow_electron.md, "Ads")

Overwolf's ad rules say an ad box must not change when the view changes, so the ad isn't a box on
each page. It's **one 400×600 rail on the right of the window frame**:
- it stays put across tabs, and each tab retags it;
- it's hidden on Settings, the editors, first run and empty or error states;
- it hides below about 1200 px of window width.

Edit mode's grid fills the space left of the rail and can't move, hide or resize it. Plan the
grid's width for that before building step 2.
