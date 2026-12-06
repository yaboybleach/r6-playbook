# Plan: site strats from the game's map

When Siege tells us the map, the in-game playbook lists the popular strats for each of that map's
four bomb sites, for the side you're on. This is a library that ships with the app: no Claude API
key is needed. Turning guides into plays with Claude stays a premium feature, run on our own server.

## What the game gives us

- **Map:** `match_info/map_id` arrives at the end of loading, before operator bans and picks. It took
  18–91 s after loading started in your logs, and there were 8–84 s left before the first round.
  - On app start in the lobby, Overwolf repeats the last match's map. Only a map that arrives after
    a new `loading` phase counts.
- **Side:** comes from your roster entry (`role`). It changes at half time and in overtime.
- **Site:** never sent, on either side (see the GEP notes). So the overlay can't know which site
  your team chose or which one the attackers are hitting.
  - It shows all four sites, short.
  - The player can open one in interactive mode (a middle click, as on the scoreboard).

## The content: `r6playbook/data/site_strats.json`

One file, shared by both editions, in the same style as `starter_plays.json` and keyed by the site
names in `strategy_terms.json`:

```
{ "season": "Y11S4", "updated": "2026-12-06",
  "maps": { "bank": { "sites": [ {
      "site": "Lockers / CCTV Room", "floor": "B",
      "defense": [ { "id": "bank-cctv-d-server-deny", "name": "Server wall deny",
                     "summary": "...", "operators": ["Kaid","Mira","Smoke","Wamai","Vigil"],
                     "reinforce": "...", "roams": "...", "confidence": "medium",
                     "reviewed": false, "sources": ["siegestrats.com/maps/bank"] } ],
      "attack":  [ { "id": "...", "name": "Server take, CCTV breach", "summary": "...",
                     "operators": [...], "entry": "...", "plant": "...", ... } ] } ] } } }
```

Rules for the text:
- Summaries in our own words, short (a name, 1–2 sentences, key operators). Nothing copied from a guide.
- Sources are kept per strat and listed on a Credits page.

### Where it comes from: no API at run time

1. **Research (done, 2026-12-06):** an independent first pass over all 15 maps, about 2–4 setups and
   strats per site, is in [site_strats_research_2026-12.md](site_strats_research_2026-12.md).
   - Confidence is medium for the pro maps (Bank, Border, Chalet, Clubhouse, Kafe, Villa) and low
     for Kanal, Outback, Coastline, Calypso, Nighthaven and Consulate.
   - Most of it is read from strat titles on aggregator sites.
2. **Your input:** guides and corrections for thin sites and your most-played maps. Plant spots,
   reinforcements and rotates are mostly missing from the research.
3. **Writing it:** done here at development time (Claude in this repo), into the JSON.
   - Each entry is marked `reviewed: false` until you approve it in the app's review view (step 5).
   - Release builds show only reviewed entries, or label unreviewed ones "Unchecked". That's your call.
4. **Keeping it current without an app release:**
   - The app also checks a copy of the file on GitHub Pages (`docs/content/site_strats.json`) about
     once a day.
   - The copy is signed with the release key the app already trusts (`release_key.pub`).
   - A newer, validly signed copy replaces the bundled one. A missing or bad copy is ignored.
   - So a map rework or a meta change is a data push, not an installer. No tokens are involved.

### Premium later: guides into plays with Claude, without the user's key

- The Play inbox (guide or transcript → draft plays) moves behind our own small server.
  - The server holds the Anthropic key, checks the user's premium status and limits use.
  - The app sends only the text the user pasted.
- Needs:
  - accounts or licence keys;
  - a server;
  - a Privacy Policy update (the pasted text is sent to us and to Anthropic).
- Out of scope here.
- Free users keep the shipped library and their own hand-written plays.

## In the overlay (hold `` ` `` before a round)

> Superseded by the ban-phase workflow in [plan_ban_phase_flow.md](plan_ban_phase_flow.md)
> (2026-12-06): the overlay opens with the map, has an Attack / Defense switch, a site choice,
> bans, and team picks on defense.

Once the map is known, the Maps column (only useful before the map is picked) gives way to a
**Sites** column for this map and your side:

```
Bank · ATTACK                         | Ban attackers | Your plays
Sites                                 | ...           | 1 Fast Hit
 B  Lockers / CCTV                    | Ban defenders | 2 Split Push
    Server take, CCTV breach          | ...           | ...
    Ace Thatcher Hibana Nomad Iana    | Pick · attack |
 1F Staff / Open                      | ...           |
    Square control, floor open        |               |
 ...                                  |               |
```

- **Each site:** the top 1–2 strats, with a name and operators.
  - In interactive mode, clicking a site opens its full card: summary, entry or reinforcement,
    plant or roams, and sources.
  - The window grows to fit, up to the game's height.
- **Order:**
  - Attack: the sites you've attacked most often first, then the rest.
  - Defense: the same idea.
  - Until per-site history exists, the order is the map's own.
- **Width:** stays within today's 3 columns. Outside a match, the Maps pane comes back.

## In the app

- **Playbook tab:**
  - A "Site strats" section per map: sites, then attack and defense, with full cards.
  - **Add to my plays** copies a strat into your plays (map, site and side set). From there you can
    star it, give it a numpad slot and edit it.
  - A copied play remembers its library id, so a later library update can offer "the library
    version changed".
- **Review view** (dev and beta builds): each entry with Approve, Edit or Hide, saved into the JSON
  by the dev server. This is how you sign off the content before release.

## Built how

1. **Data:**
   - the `site_strats.json` schema and a loader in `desktop/src/core/sitestrats.ts` (plus Python's
     `sitestrats.py` if the desktop edition gets it), with validation tests;
   - a check that every site matches `strategy_terms.json`.
2. **Content:** convert the research into entries (unreviewed), then fold in your guides.
3. **Route:** `GET /api/sitestrats?map=&side=` returns the sites with their entries for the overlay
   and the tab.
4. **Overlay:**
   - the Sites column, the map trusted only after `loading`, and the side from the roster;
   - interactive mode (middle click) and a site card.
5. **Playbook tab:** the section, Add to my plays and the review view.
6. **Content updates:** a signed file on Pages, the app's daily check and verification, and tests
   with a bad signature and an old season.
7. **Credits page:** in Settings > About, listing the sources.

## Rules check

- This uses Siege's map and your own side only. There's no information about the enemy and nothing
  live during a round, so it shows only before rounds, when the player holds the key.
- The strat text is our own, the sources are credited, and the UI isn't copied from other apps.

## Questions for you

1. ~~Check the ranked pool in game.~~ Confirmed by the player on 2026-12-06: the same 15 maps as the
   research (Bank, Border, Calypso Casino, Chalet, Clubhouse, Coastline, Consulate, Fortress, Kafe
   Dostoyevsky, Kanal, Lair, Nighthaven Labs, Oregon, Outback, Villa). It's in `data/maps.json`
   (`ranked_pool`). Pick / Ban's top maps use only these.
2. Check these site names in game:
   - the Consulate site list;
   - ~~Outback 2F~~: the game's replay files say "2F Laundry / Piano Room";
   - Clubhouse 1F (Bar / Stock Room, or Bar / Stage);
   - Nighthaven (is Control Room / Storage a site?);
   - Fortress after its rework;
   - Lair (is Armory / Weapon Maintenance a site?).
3. Which maps should your guides cover first? The thinnest are Kanal, Outback, Coastline, Calypso and Nighthaven.
4. Release: show only reviewed strats, or show unreviewed ones labelled "Unchecked"?
