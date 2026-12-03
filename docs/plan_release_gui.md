# Plan: the full-release GUI (declutter, custom layouts, app tour)

**Status (2026-12-02):** planned for the full release, after the betas. Nothing built yet.
The screenshots this starts from are in `out/gui_screens/` (beta 4, 25 screens).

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

- A box can go on its own page and on Home, nowhere else.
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
