# R6 Siege strategy knowledge base (ranked pool, Y11S3.2 era)

Compiled 2026-11-28. Notes are paraphrased; room and site names are listed as facts.

**Confidence tags used below**
- `[src]`: stated by the cited source(s).
- `[mem]`: general community knowledge from older (pre-2025-rework) play. It is likely still right but **verify in game**, because nearly every ranked map was reworked between June 2025 and June 2026 (see the table in section 1).
- `[?]`: sources disagree or the information may be outdated.

**Source quality caveat.** Liquipedia (403), the Fandom wiki (402), theclick.gg (403), gladiatorboost (403) and mobalytics (403) all blocked automated reading. The per-map detail therefore comes mainly from:
- stratbook.gg: site pairs, floors and per-site attack/defense themes.
- siegestrats.com: community defense setups and some callouts. The site itself flags many entries as "rough reads".
- Ubisoft map pages: release and rework dates.
- timesaver.gg: Villa's Y11S3 callouts.
- r6coaching.com: Casino detail. Its other map pages looked templated and were not trusted.

The user's recommended page (codingpenguin1 R6-Strats) is mostly empty templates. Its callouts are images only. Only Chalet, Consulate, Oregon and Villa carry a few text notes (summarised in the relevant map sections).

---

## 1) Current ranked map pool

**15 maps (Y11S3.2, since 2026-10-15)** `[src]`

| Map | In pro pool (9)? | Last rework (Ubisoft map page) |
|---|---|---|
| Bank | yes | Jun 2025 (Siege X) |
| Border | yes | Jun 2025 (Siege X) |
| Calypso Casino | no (new Jun 2026) | new map, Operation System Override |
| Chalet | yes | Jun 2025 (Siege X) |
| Clubhouse | yes | Jun 2025 (Siege X) |
| Coastline | no | Mar 2026 |
| Consulate | no `[?]` | Sep 2025 |
| Fortress | yes | Dec 2025 |
| Kafe Dostoyevsky | yes | Jun 2025 (Siege X) |
| Kanal | no | "Jun 2026" on the Ubisoft page `[?]`; no change detail found |
| Lair | yes | Sep 2025 |
| Nighthaven Labs | yes | Sep 2025 |
| Oregon | no | Mar 2026 |
| Outback | no | Ubisoft page says Jun 2026; bomb sites were moved in an earlier rework `[?]` |
| Villa | yes | Ubisoft page says Mar 2026; guides tie the basement-site rework to Y11S3 Split Fire (Sep 2026) `[?]` |

**Rotation history** `[src]`
- 2026-10-15 (Y11S3.2): Kanal, Outback and Oregon were added; Skyscraper and Theme Park were removed.
- Out of rotation now: Emerald Plains, Skyscraper, Theme Park.

**Pro pool (9)** `[?]`
- The list is Border, Bank, Chalet, Clubhouse, Villa, Fortress, Kafe, Lair and Nighthaven.
- It comes from a search snippet of theclick.gg, which I could not open (403).
- Ubisoft confirms that the ranked pool is about 15 maps including "the nine maps currently played in Pro", but the checkpoint does not name them.
- Legend Division reportedly uses the pro pool only.

**Ban phase** `[src, third-party]`
- Ranked 3.0 offers 5 maps: 3 from the pro pool and 2 from the seasonal pool.
- Maps new that season cannot be banned until midseason.

**Going forward** `[src]`
- Ubisoft (Community Checkpoint, 2026-11-02) says seasonal ranked rotations end from next season (Y11S4).
- It is moving to a stable "best of" pool of about 15 maps.
- The pool is expected not to change through Y11S4.

**Sources (checked 2026-11-28)**
- https://www.r6prep.com/ranked-map-pool ("checked in game Oct 16, 2026")
- https://siegestrats.com/maps (same 15 maps)
- https://news.ubisoft.com/en-us/article/0ASFwA0THZRM6wQCJeNEv/rainbow-six-siege-community-checkpoint-legend-division-ranked-map-pool-operator-balancing-hostage-mode-3v3-arcade-and-more
- https://www.ubisoft.com/en-us/game/rainbow-six/siege/news-updates/5K9s4APinlQlVsMNoMwR1Z/y11s32-patch-notes (contains no map list; operator balance only)
- https://mobalytics.gg/gamebase/guides/rainbow-six-siege-ranked-changes (ban-phase rules, via search snippet)
- Rework dates: `https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/maps/<map>`

I did not find an official Ubisoft page listing the 15 maps by name. Two independent third-party sites agree on the list.

---

## 2) General concepts glossary

The format is: **term** → meaning. *Spoken variants* are what a team might say on voice.

### Round structure and tempo
- **Prep phase** → the first 45 s. Attackers drone to find the site and defenders; defenders reinforce and place utility. *Variants:* "prep", "prep drone", "drone phase", "where's site", "site's at X".
- **Spawn peek** → an attacker shoots from outside at round start, or a defender peeks out a window at attacker spawns. *Variants:* "spawn peek", "peeking spawn", "watch spawn", "run out".
- **Run-out** → a defender leaves the building early to catch attackers. *Variants:* "run out", "runout", "he's running out".
- **Default** → two meanings.
  - (a) The slow phase where attackers take map control, clear roamers and drone, and save utility before committing to a plan.
  - (b) The "default plant": the most obvious safe plant spot.
  - *Variants:* "play default", "slow default", "default plant", "default spot", "just default".
- **Execute (hit)** → the coordinated commit onto site with breaching and utility. *Variants:* "execute", "exec", "hit", "hit site", "go go", "commit", "we're going", "on my go", "push now".
- **Fast hit / rush** → an early execute with little default. *Variants:* "rush", "fast", "fast hit", "early hit", "push early".
- **Late hit** → an execute in the final minute. *Variants:* "late hit", "last minute", "time's low", "we need to go".
- **Tempo** → the pace of the round; changing it (slow, then fast) is a tool. *Variants:* "slow down", "speed up", "tempo", "no rush", "take your time", "we've got time".
- **Map control** → owning areas next to site so defenders can't roam or rotate. *Variants:* "take control of X", "take top", "own 2F", "control X", "clear top".
- **Clear** → checking and removing defenders from rooms, often roamers. *Variants:* "clear", "clearing X", "clear roams", "roam clear", "X is clear", "clean".

### Plans and deception
- **Split** → attackers take two or more paths to site at once, so defenders face several directions. *Variants:* "split", "split hit", "two and three", "2-3", "go 3 X, 2 Y", "pincer", "both sides".
- **Fake** → making noise or using utility on one site or side to pull rotations, then hitting elsewhere. *Variants:* "fake", "fake it", "make noise", "show X", "pull them", "fake A go B".
- **Stack / one-side overload** → all five commit through one entry. *Variants:* "stack", "all together", "5 stack X", "group up", "together", "trade me".
- **Pocket pick** → an uncommon site or plan saved for a surprise. *Variants:* "pocket", "surprise", "off site".
- **Pivot / audible** → changing the plan mid-round from drone information. *Variants:* "switch", "audible", "change of plan", "rotate the hit", "go other site", "swap".
- **Lurk / flank watch** → one attacker stays off the main hit to catch rotations or flankers. *Variants:* "lurk", "watch flank", "flank watch", "hold flank", "I've got flank".

### Defense setups
- **Anchor** → a defender who stays on site to the end. *Variants:* "anchor", "I'll anchor", "on site", "site player", "I'm site".
- **Roamer** → a defender who plays away from site to delay and pick. *Variants:* "roam", "roamer", "I'm roaming", "roam X".
- **Flex / support** → plays between site and roam, reacting to need. *Variants:* "flex", "half roam", "I'll flex".
- **Setup** → how defenders reinforce walls and hatches, place utility and spread players. *Variants:* "setup", "setting up", "reinforce X", "rein X", "wall X", "hatch X".
- **Wall denial / anti-breach** → stopping hard breach with utility (Bandit or Kaid electricity, Mute, Wamai, Jäger and others). *Variants:* "deny wall", "batteries on", "claw it", "Bandit trick", "trick the wall".
- **Bandit trick** → an anti-breach defender times their electrified wall so the hard breach is wasted. *Variants:* "trick", "tricking", "Bandit trick", "Kaid trick".
- **Extension / delay** → defenders hold rooms outside site to burn attacker time and utility before falling back. *Variants:* "extend", "play out", "delay", "stall", "fall back", "hold X then fall".
- **Fallback** → the planned retreat position. *Variants:* "fall back", "back off", "get back on site".
- **Crossfire** → two defenders covering one entry from different angles. *Variants:* "crossfire", "cross", "double angle".
- **Vertical (vert) play** → shooting or breaking floors and ceilings. Attackers open the floor above to clear defenders below; defenders hold from above. *Variants:* "vert", "vertical", "open the floor", "play under", "play above", "drone holes", "hatch".
- **Hatch** → a reinforceable floor opening; attackers drop through or shoot down. *Variants:* "hatch", "open hatch", "drop hatch", "drop in".
- **Rotate (hole)** → a soft-wall opening defenders make between rooms, or the act of moving between sites. *Variants:* "rotate", "rotation", "rotate hole", "make a rotate", "rotate to X", "they're rotating".

### Engagement and trading
- **Trade** → killing the enemy who just killed a teammate. A refrag on the same opponent is "trading". *Variants:* "trade", "trade me", "refrag", "re-frag", "frag him", "I'll trade".
- **Entry** → the first attacker into a contested area. *Variants:* "entry", "entry frag", "I'll entry", "first in".
- **Peek / swing / jiggle** → challenging an angle: a fast exposure, a full swing or a small shift. *Variants:* "peek", "swing", "jiggle", "wide swing", "shoulder peek".
- **Hold** → keeping an angle and waiting. *Variants:* "hold", "hold X", "hold angle", "hold that", "watch X", "eyes on X".
- **Pre-fire / spam / wallbang** → shooting a likely spot without sight, often through soft walls. *Variants:* "spam", "wallbang", "pre-fire", "shoot through".
- **Numbers** → the player-count advantage. *Variants:* "4v5", "we're up", "we're down one", "man advantage", "numbers", "they've got three".

### Planting and post-plant
- **Plant** → placing the defuser. *Variants:* "plant", "planting", "plant for me", "cover the plant", "default plant", "open plant", "I'll plant".
- **Post-plant** → attackers protect the defuser from outside or nearby angles rather than sitting on it. *Variants:* "post plant", "watch the defuser", "play post plant", "deny the defuse".
- **Deny / disable** → defenders destroy or disable the defuser, or shoot it through walls. Grenades, Goyo fire, Smoke gas and Thorn are common tools. *Variants:* "deny", "disable", "tap it", "kill the defuser", "burn it", "nitro the plant".
- **Retake** → defenders re-enter a site that attackers control to stop the plant or recover it. *Variants:* "retake", "retaking", "take it back", "go back in", "everyone to site".
- **Clutch** → the last player alive, winning against several opponents. *Variants:* "clutch", "1v2", "last alive", "you got this".

### Information
- **Drone / intel** → reconnaissance with drones and cameras. *Variants:* "drone", "drone me in", "drone for me", "dead drone", "cam", "intel", "info".
- **Callout** → naming an enemy location, usually as operator + action + place. *Variants:* "one X", "two X", "X is in Y", "he's hurt", "one shot", "lit".
- **Tagged / lit** → an enemy has been damaged. *Variants:* "lit", "one tap", "hurt", "low", "one shot".

---

## 3) Per map

For each map: **Sites** (floor), **Defense**, **Attack**, **Key callouts**, **Sources**. Floors are written as 3F, 2F, 1F or B (basement).

---

### Bank (pro pool)

**Sites** `[src]`
- 2F CEO Office / Executive Lounge
- 1F Open Area / Staff Room
- 1F Tellers' Office / Archives (rarely picked)
- B CCTV Room / Lockers (the most common pick)

**Defense**
- **CEO/Exec:**
  - Deny the Skylight wall and anchor from Janitor `[src]`.
  - Use Castle to shut the Banana side `[src]`.
  - There is no playable floor above the site, so no vertical play from above `[src]`.
- **Open/Staff:**
  - Shut the hatches and deny the Square wall with Kaid/Castle, keeping one roamer in Archives `[src]`.
  - Alternatively, extend upstairs to delay, then fall back onto 1F `[src]`.
- **CCTV/Lockers:**
  - Deny the Server wall and put a Mira on the Red Hallway side `[src]`.
  - Variants:
    - a Tachanka hold in Lockers with three players denying from above;
    - Echo below;
    - trench positions with Mira and Warden.
  - The classic idea `[mem]`: reinforce the Lockers walls, CCTV walls and the hatches above (Admin and Vault side), and roam 1F to slow the vertical setup.

**Attack**
- **CEO:**
  - Pressure from rappel, windows and adjacent rooms such as Janitor and Stock/Terrace while working the hard breaches `[src]`.
  - Take Square/Skylight and Janitor early `[mem]`.
- **Open/Staff:**
  - Clear the 2F extensions first, then open the floor for vertical play onto site `[src]`.
- **CCTV/Lockers:**
  - Win the hatches and control 1F above, then combine vertical play with a hard breach and execute late `[src]`.
  - Typical sequence `[mem]`:
    - default by taking 1F (Lobby, Tellers, Admin);
    - open the Admin hatch onto CCTV and the Vault-area hatch;
    - hard breach a Lockers or CCTV wall from the Garage/Server side;
    - plant Lockers or CCTV while a lurk watches Main Stairs and Square.

**Key callouts** (`[src]` siegestrats; `[mem]` items marked)
- 1F: Lobby (ATMs off the Main Entrance), Main Stairs, Square / Skylight Stairwell (NE), Admin (hatch to B CCTV), Tellers, Open Area, Staff Room, Archives.
- 2F: Janitor, Banana (curved hall above the teller windows), Stock, Terrace, CEO, Executive Lounge, Meeting Hallway.
- B: Red Hallway (between CCTV and Lockers), Server (NE), Vault Lobby, Blue Stairs, Lockers, CCTV.
- Exterior: Tunnel (sewer near Jewelry, into Server), Jewelry, Main Entrance, Garage `[mem]`.

**Sources**
- https://stratbook.gg/maps/bank
- https://siegestrats.com/maps/bank
- https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/maps/bank (rework Jun 2025)

---

### Border (pro pool)

**Sites** `[src]`
- 2F Armory Lockers / Archives
- 1F Workshop / Ventilation Room
- 1F Customs Inspection / Supply Room
- 1F Bathroom / Tellers

**Defense**
- **Armory/Archives:**
  - Deny the West Balcony with a desk crossfire `[src]`.
  - Alternatively, show East with Clash, then fall back `[src]`.
  - Contest CCTV, Fountain and the Office side `[src]`.
- **Workshop/Vent:**
  - Hold 2F over Workshop vertically; Warden opens holes over Vents `[src]`.
  - Extend upstairs to waste drones and time, then return to 1F `[src]`.
- **Customs/Supply:**
  - Trick the Passport Check walls and hold over open hatches from the Security Room `[src]`.
- **Bathroom/Tellers:**
  - Smoke shields the site, with vertical play through the bathroom hatch and a Fountain bunker `[src]`.
  - Alternatively, hold Tellers below while others fight upstairs or on West `[src]`.

**Attack**
- **Armory:**
  - Develop fast through the exterior breaches (East and West Balconies) and adjacent rooms `[src]`.
  - Win cross-pressure trades over CCTV, Fountain and Office `[src]`.
- **1F sites:**
  - Win the floor above (2F) first, then turn it into vertical pressure: open the floor over Vents, Customs, Bathroom and Tellers `[src]`.
  - Usual default `[mem]`:
    - take East Balcony / East Stairs and West;
    - clear the 2F roamers (Offices, Break Room, Security);
    - then open floors or drop hatches while one player watches Main Lobby.

**Key callouts**
- 1F: Main Lobby, Customs Desk (hatch from 2F Security), Passport Check, Waiting Room, Tellers, Bathroom, Ventilation Room, Workshop, Supply Room `[src]`.
- 2F: Security Room, Offices, Break Room, Armory Lockers, Archives, Fountain, CCTV, East Stairs, East Entrance / East Balcony, West Balcony `[src]`.
- Spawns `[mem]`: Valley, Parking Lot, Border Checkpoint.

**Sources**
- https://stratbook.gg/maps/border
- https://siegestrats.com/maps/border
- Ubisoft map page (rework Jun 2025)

---

### Calypso Casino (new Jun 2026, Operation System Override)

**Sites** `[src]`
- 2F Cigar Room / Pool
- 1F Blackjack / Poker. One guide put this on 2F `[?]`.
- 1F Bar / Betting (Betting Lounge)
- B CCTV / Vault Checkpoint

**Map features** `[src]`
- A rooftop crane for rappelling, scaling the facade from the basement spawn, and breaching into the basement Vault.
- An expanded network of vertical drone vents.
- Callouts are still settling, so names may change `[?]`.

**Defense** `[src]` (community setups)
- **Cigar/Pool:**
  - Stall at Barista, folding back to the Cigar desk.
  - Reinforce the Pool wall and the hatch above it.
  - Kaid / Mute / Valkyrie are typical.
- **Blackjack/Poker:**
  - A vertical hold from Humidor above Blackjack, extending toward Roulette.
  - Defend the Poker wall (Bandit trick or Kaid).
- **Bar/Betting:**
  - Lock the Janitor stairs and set a Roulette crossfire.
  - Electrify and reinforce the Betting Lounge wall.
- **CCTV/Vault:**
  - A Kaid on the Vault wall and a stair lock at Lockers.
  - Hold tight angles and hatches.

**Attack** `[src]`
- **Cigar/Pool:**
  - Hard breach the Pool wall (Thermite) with Thatcher clearing the denial.
  - Use roof/exterior pressure but isolate the adjacent rooms first.
- **Blackjack/Poker:**
  - Hard breach the Poker wall (Ace + Thatcher).
  - Strong pressure is available from the floor above.
- **Bar/Betting:**
  - Hard breach the Betting Lounge wall.
  - Win the floor above and the horizontal routes to stop rotations.
- **CCTV/Vault:**
  - A layered clear: hatches, vertical control, then basement routes before the execute.

**Key callouts** `[src]`
- Pool, Pool Hallway, South Mezzanine, Cigar Room, Barista, High Roller, Upper Balcony, VIP Balcony, Weapon Cache, Cash Counting, Roulette, Humidor, Janitor (stairs), Open Lobby / Main Hall, Main Entrance, Side Hall, Aquarium (Aquarium Hallway), Slot Machine Room, Vault, Surveillance, Lockers, Rooftop, Crane.
- Attacker spawns: Poolside, Helipad, Low Spawn (basement), Garden Ruins.

**Sources**
- https://r6coaching.com/guides/calypso-casino.html (the free section only)
- https://stratbook.gg/maps/casino
- https://siegestrats.com/maps/calypso-casino
- https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/maps/calypso-casino

---

### Chalet (pro pool)

**Sites** `[src]`
- 2F Master Bedroom / Office
- 1F Bar / Gaming Room
- 1F Kitchen / Dining Room
- B Wine Cellar / Snowmobile Garage

**Defense**
- **Master/Office:**
  - Contest the stairs and central rooms.
  - Wall play with the Library ivy holes and a vertical hold from top Solarium `[src]`.
  - Echo anchors Master while doors are locked `[src]`.
- **Bar/Gaming:**
  - Hold Bar and Gaming while controlling Mezzanine above Fireplace `[src]`.
  - A popular style: one or two anchors in Bar, with others extending into Master/Library on 2F for picks `[src]`.
- **Kitchen/Dining:**
  - Trick the Fireplace wall and hold from 2F Office vertically `[src]`.
  - Alternatively, concede Kitchen and retake from above `[src]`.
  - Extend upstairs to delay the attackers' vertical setup `[src]`.
- **Wine/Snowmobile:**
  - Trick the Snowmobile wall, using the Wine Cellar windows `[src]`.
  - Deny the direct Library-side push; funnel attackers to predictable entries `[src]`.

**Attack**
- **Master/Office:**
  - Use balconies, windows and exterior breaches, but take adjacent rooms and stairs first `[src]`.
  - R6-Strats suggests: take Library, then use Catwalk and the Master window; for Master, clear Solarium stairs and Bathroom first, then breach the hallway ceiling and plant behind the Master couch.
- **Bar/Gaming:**
  - Combine vertical play from 2F with horizontal takes through 1F rooms `[src]`.
  - R6-Strats suggests:
    - take Solarium/Bedroom/Bathroom/Piano/Office upstairs;
    - breach the box from the west (safer) or south (can rotate to the Catwalk door but is exposed to Lobby);
    - clear Closet via the hatch or Fireplace stairs.
- **Kitchen/Dining:**
  - Vertical destruction from above to displace anchors, then commit `[src]`.
  - R6-Strats suggests: take Library, Lobby and Piano upstairs, then drop the Kitchen hatch with a planter following.
- **Wine/Snowmobile:**
  - A structured hard-breach execute using Garage pressure, the Blue-side routes and the hatches `[src]`.

**Key callouts**
- B: Wine Cellar, Wine Stock, Snowmobile Garage, Main Garage `[mem]`, Blue (stairs/hall) `[src]`.
- 1F: Fireplace (also Secure Area), Bar, Gaming Room, Trophy Room, Kitchen, Dining, Lobby, Closet, Fireplace stairs, Catwalk door.
- 2F: Mezzanine (above Fireplace), Library, Library Stairs, Solarium, Piano Room, Master Bedroom, Master Bathroom, Office, Catwalk.
- Exterior: Cliffside, Front Yard, Backyard, Campfire.

**Sources**
- https://stratbook.gg/maps/chalet
- https://siegestrats.com/maps/chalet
- https://codingpenguin1.github.io/R6-Strats/maps/chalet/chalet.html
- Ubisoft map page (rework Jun 2025)

---

### Clubhouse (pro pool)

**Sites** `[src]`
- 2F Bedroom / Gym
- 2F Cash Room / CCTV Room
- 1F Bar / Stage (a pocket pick)
- B Church / Arsenal Room

**Defense**
- **Church/Arsenal:**
  - Lock the Church wall and deny the Kitchen hatch `[src]`.
  - Smoke holds the Tunnel, with Mira watching Arsenal `[src]`.
  - Deny vertical play from above `[src]`.
  - Alternatively, a solo anchor with four roamers upstairs `[src]`.
- **Cash/CCTV:**
  - Trick the CCTV wall and lock the Garage Rafters `[src]`.
  - Burn the Garage stairs; wire both stairs; use Castle panels on 1F `[src]`.
- **Gym/Bedroom:**
  - Deny the breaches and play crossfires in nearby extensions (no specific setup in sources).
- **Bar/Stage:**
  - Hard to hold compactly because of exposure from above `[src]`.

**Attack**
- **Church/Arsenal:**
  - Win the hatches and 1F/2F control, then work Blue, Dirt and Kitchen-side pressure with denial cleared into a coordinated execute `[src]`.
- **Cash/CCTV:**
  - Solve the CCTV wall breach with a coordinated hard breach and cross-pressure, while holding Garage, Rafters and the support rooms `[src]`.
  - Classic `[mem]`: take Garage and Rafters plus the Construction side, then hard breach CCTV.
- **Gym/Bedroom:**
  - Exterior breach pressure and cutting rotations and flanks, then commit through the opened walls `[src]`.

**Key callouts**
- Garage (1F, also Secure Area), Rafters, Logistic Office (2F, roof hatch), Strip Club, Church, Arsenal, CCTV, Cash, Gym, Bedroom, Bar, Stage, Kitchen, Blue (stairs/tunnel), Dirt (tunnel) `[src]`.
- Construction Site is an attacker spawn `[src]`.

**Sources**
- https://stratbook.gg/maps/clubhouse
- https://siegestrats.com/maps/clubhouse
- Ubisoft map page (rework Jun 2025)

---

### Coastline (reworked Mar 2026; layout changes not checked) `[?]`

**Sites** `[src]`
- 2F Hookah Lounge / Billiards Room
- 2F Penthouse / Theater
- 1F Kitchen / Service Entrance
- 1F Blue Bar / Sunrise Bar

**Defense**
- **Hookah/Billiards:**
  - Mute denies the VIP approach, with barriers in Billiards `[src]`.
  - Balance the interior positions against exterior isolation `[src]`.
- **Penthouse/Theater:**
  - A crossfire on the Theater 90 `[src]`.
  - VIP, the hallway and windows can compress the defense `[src]`.
- **Kitchen/Service:**
  - Own the floor above and burn the plant (Goyo) `[src]`.
- **Blue/Sunrise:**
  - Smoke anchors Sunrise, and Blue is played as a retake `[src]`.
  - Crossfires and fast rotations `[src]`.

**Attack**
- **2F sites:**
  - Use the exterior windows, balconies, Aquarium and adjacent rooms for immediate pressure `[src]`.
  - Classic `[mem]`: take VIP and Aquarium, then split the hit through Hookah and Billiards.
- **1F sites:**
  - Take the rooms above, open the floor, and combine that with direct 1F entries `[src]`.

**Key callouts**
- 1F: Blue Bar, Sunrise Bar, Kitchen, Service Entrance, Main Lobby `[mem]`.
- 2F: VIP Lounge, Theater, Penthouse, Hookah Lounge, Billiards Room, Aquarium, Hallway `[src]`.
- Attacker spawn: Ruins `[src]`.

**Sources**
- https://stratbook.gg/maps/coastline
- https://siegestrats.com/maps/coastline
- Ubisoft map page (rework Mar 2026)

---

### Consulate (reworked Sep 2025)

**Sites** `[src]` `[?]`
- 2F Meeting Room / Consul(ate) Office
- 1F Piano Room / Exposition Room
- 1F/B Tellers / Servers
- B Cafeteria / Garage

The Tellers site was "Archives/Tellers" before the rework. Two current sources name the pair "Tellers / Servers"; verify in game.

**Defense**
- **Meeting:**
  - Warden in the "Coffin" spot, Castle in the Break Room, crossfire on site `[src]`.
  - Seal the Admin side `[src]`.
- **Piano/Expo:**
  - Lock the Lounge wall and cover the 2F (Meeting) vertical `[src]`.
  - Use traps under the plant, with two up and three down `[src]`.
- **Tellers/Servers:**
  - A bunker in Servers under Tellers `[src]`.
  - Keep links between the levels; cover the stairs and openings `[src]`.
- **Garage/Cafeteria:**
  - Keep the breach denial on the Garage walls (Mira/Kaid) with two roamers upstairs `[src]`.
  - Force the push through narrow routes `[src]`.

**Attack**
- **Meeting:**
  - Take the surrounding offices and stairs, then hard breach from outside `[src]`.
  - R6-Strats example "Admin take":
    - rappel the Admin and Copy windows into a crossfire on Admin;
    - breach the Admin wall;
    - plant Meeting off a drone;
    - post-plant from Vending, the Meeting window and Office (watching the bottom Visa stairs).
- **Piano/Expo:**
  - Vertical play from 2F plus coordinated 1F entries `[src]`.
- **Tellers/Servers:**
  - Isolate one half of the split site, then collapse onto the other `[src]`.
- **Garage/Cafe:**
  - Clear the breach denial and win the upper floor before executing; classic `[mem]` is a Garage wall hard breach.

**Key callouts**
- Administration Office (Admin), Manager's Office, Break Room, Copy, Long Hall, Long Desk, Vending, Meeting Balcony, Meeting Window, Connector, Top Spiral, Visa Office, Visa double door, bottom Visa stairs, Lobby, Tellers, Servers, Garage, Cafeteria `[src]`.
- Attacker spawns: Riot Barricade, Police Line, Gas Station `[src]`.

**Sources**
- https://stratbook.gg/maps/consulate
- https://siegestrats.com/maps/consulate
- https://codingpenguin1.github.io/R6-Strats/maps/consulate/consulate.html
- Ubisoft map page (rework Sep 2025)

---

### Fortress (pro pool; reworked Dec 2025) `[?]`

**Sites** `[src]`
- 2F Commander's Office / Bathroom. This was "Commander's Office / Bedroom" in older versions `[?]`.
- 2F Dormitory / Games Room. One source says Dormitory / Briefing Room `[?]`.
- 1F Hammam / Sitting Room
- 1F Waiting Room / Cafeteria (older name: Kitchen / Cafeteria) `[?]`

**Defense** `[src]`
- **2F sites:**
  - Use fallback routes and crossfires through the reworked room connections, so attackers must re-clear the floor.
- **Hammam:**
  - Run an active upper extension with disciplined fallbacks so the site is not isolated.
- **Waiting/Cafe:**
  - Hold connected extensions, then retreat to site.

**Attack** `[src]`
- **2F sites:**
  - Isolate the adjacent rooms and overlapping lanes; cut rotations before committing.
  - Commander's is tagged as a hard-breach site.
- **1F sites:**
  - Vertical pressure from 2F plus the 1F routes, after removing nearby defensive positions.
  - Hammam is rarely picked.

**Key callouts** (mix of sources; verify after the rework) `[?]`
- Commander's Office, Bedroom, Dormitory, Games Room, Briefing Room, Hammam, Sitting Room, Kitchen, Cafeteria, Waiting Room, Courtyard, Old Tower, Tower Renovation, Tower Hallway, Museum, Central Stairs (Hall), Main Hallway, Unloading Zone.
- Spawns `[?]`: Parking, Garden, Stable, Main Gate.

**Sources**
- https://stratbook.gg/maps/fortress
- https://siegestrats.com/maps
- r6coaching fortress page (low confidence)
- Ubisoft map page (rework Dec 2025)

---

### Kafe Dostoyevsky (pro pool)

**Sites** `[src]`
- 3F Bar / Cocktail Lounge
- 2F Fireplace Hall / Mining Room
- 2F Reading Room / Fireplace Hall
- 1F Kitchen Service / Kitchen Cooking

**Defense**
- **Cocktail/Bar:**
  - Hold the key interior spots to stop a top-floor collapse from the roof and skylights `[src]`.
- **2F sites:**
  - Use 3F, the stairs and connected rooms to make control expensive `[src]`.
  - Contest both levels `[src]`.
- **Kitchen:**
  - Waste time upstairs but save the site utility for the end `[src]`.
  - R6-Strats has a "Kitchen Freezer" defense image only.

**Attack**
- **3F:**
  - Roof access, skylights, windows and utility plus horizontal pressure `[src]`.
  - Classic `[mem]`: a Cocktail/Bar hit off the roof and the White Corridor side.
- **2F:**
  - Clear the 3F extensions, then open vertical pressure before committing horizontally `[src]`.
- **Kitchen:**
  - Take 2F, open the floor, and combine it with Bakery, Freezer and hard-breach pressure `[src]`.

**Key callouts**
- Bakery, Freezer, Kitchen Service, Kitchen Cooking, Cocktail Lounge, Bar, Reading Room, Fireplace Hall, Mining Room `[src]`.
- Older names `[mem]`: Train Museum, Laundry, White Corridor, Red Stairs, Main Stairs, Pillar Room, Cigar.

**Sources**
- https://stratbook.gg/maps/kafe-dostoyevsky
- https://siegestrats.com/maps
- Ubisoft map page (rework Jun 2025)

---

### Kanal

**Sites** `[src]`
- 2F Server Room / Radar Room
- 1F Security Room / Map Room
- 1F Coast Guard Meeting Room / Lounge (a pocket pick)
- B Kayaks / Supply Room

**Defense** `[src]`
- **Server/Radar:**
  - Contest with connected lanes from several angles.
- **Security/Map:**
  - Hold the upper layer long to delay the breach.
- **Coast Guard:**
  - Use connected positions and avoid long sightlines.
- **Kayaks/Supply:**
  - Burn time from the upper layer, with crossfires below; deny the drop.

**Attack** `[src]`
- **Server/Radar:**
  - Breach the exterior Main wall, then secure "90", a bridge crossing and the nearby stairs to stop rotations.
- **Security/Map:**
  - Clear 2F, contain Red, Green and the Printer-side routes, then use hatches and vertical play.
- **Coast Guard:**
  - Contain the floor between the back-wall pressure and the bridge/Printer routes.
- **Kayaks/Supply:**
  - Take 1F above, open both hatches, then split through Trench + Yellow or Scuba + Main.

**Key callouts** `[src]`
- Server Room, Radar Room, Security Room, Map Room (Corridor), Coast Guard Meeting Room, Lounge, Kayaks, Supply Room (Corridor), Control Room, Radio Room Hallway, Printer, Pipes, Balcony, Balcony Renovations, Front Lawn, Bridge(s), Red, Green, Yellow, Trench, Scuba, Main, 90, Lighthouse, Quay.
- Spawns: Sailboats, Floating Dock, Construction Site.

**Sources**
- https://stratbook.gg/maps/kanal
- r6coaching kanal page (callouts only)
- Ubisoft map page (rework listed Jun 2026 `[?]`)

---

### Lair (pro pool; reworked Sep 2025)

**Sites** `[src]`
- 2F Master Office / R6 Room
- 1F Bunks / Briefing
- 1F Armory / Weapon Maintenance
- B Lab / Lab Support

**Defense** `[src]`
- **2F:** deep horizontal extensions to burn time.
- **Bunks:** delay the setup and threaten late flanks.
- **Armory:**
  - Prepared crossfires and active extensions; anchor-heavy setups struggle.
  - It is hard to hold compactly because of the surrounding routes and vertical exposure.
- **Lab:** keep threats alive across several levels.

**Attack** `[src]`
- **2F:** segment the floor and stop late rotations.
- **Bunks:** clear the extensions, then use vertical control.
- **Lab:** get good information and control of the floor above and the hatches, and leave enough time.

**Key callouts** (low-confidence source) `[?]`
- Mezzanine, Main Stairs, Main Entrance, Master Office, R6 Room, Mask Room, Lab, Warehouse, Lockers, North Dock, Kid Room, Toxin, Missile Hallway, Sniper Nest, Garage.
- Spawns: Gate, Dock, Lift, Shooting Range.

**Sources**
- https://stratbook.gg/maps/lair
- https://siegestrats.com/maps
- r6coaching lair page (callouts only)
- Ubisoft map page (rework Sep 2025)

---

### Nighthaven Labs (pro pool; reworked Sep 2025)

**Sites** `[src]`
- 2F Command Center / Servers
- 1F Control Room / Storage
- 1F Kitchen / Cafeteria
- B Tank / Assembly

**Defense** `[src]`
- **Command:** strong interior positions with flexible fallbacks.
- **Control:** extend upstairs and keep rotations open.
- **Kitchen/Cafe:** well-connected positions and good information.
- **Tank:** use the levels above to burn time against a direct basement take.

**Attack** `[src]`
- **Command:**
  - Exterior access and breaching give early pressure.
  - Control the surrounding rooms and stairs to cut rotations.
- **Control:** upper control and vertical destruction plus 1F horizontal pressure.
- **Kitchen:** several approaches plus vertical play; pick the route that isolates the site best.
- **Tank:** manage the upper extensions, vertical openings and lower routes before executing.

**Key callouts**
- Only the site rooms were found, plus the HQ and R&D lab (Ubisoft).
- No reliable room list was found; this is a gap.

**Sources**
- https://stratbook.gg/maps/nighthaven-labs
- https://siegestrats.com/maps
- Ubisoft map page (rework Sep 2025)

---

### Oregon (reworked Mar 2026)

**Sites** `[src]`
- 2F Kids' Dorms / Dorms Main Hall
- 1F Kitchen / Dining Hall
- 1F Meeting Hall / Kitchen
- B Laundry Room / Supply Room

**Defense** `[src]`
- **Dorms:** use the surrounding rooms and support from below to keep crossfires and avoid a single-lane fight.
- **Kitchen/Dining:** extend into Small Tower, Showers and 2F for crossfires and vertical pressure.
- **Meeting/Kitchen:** an upper extension, close rotations and late plant denial.
- **Laundry/Supply:** hold the narrow channels with layered crossfires.

**Attack**
- **Dorms:**
  - At least two coordinated lanes while controlling White and Main Stairs `[src]`.
  - Pressure from Master Bedroom, Armory, Attic and Big Window `[src]`.
- **Kitchen/Dining:**
  - You can breach the exterior Dining wall, but isolate Small Tower, Showers and the floor above first `[src]`.
  - R6-Strats suggests Thermite to beat electricity placed from vertical, and watching the Meeting hatch flank.
- **Meeting/Kitchen:**
  - Work through Big Tower and Attic for vertical pressure, plus same-floor control `[src]`.
  - R6-Strats suggests clearing the vertical position before planting.
- **Laundry/Supply:**
  - Coordinate through Bunker, Freezer, Laundry, the Tower stairs and the hatches above, while watching flanks `[src]`.

**Key callouts** `[src]`
- Kids' Dorms, Dorms Main Hall, Master Bedroom, Armory, Attic, Big Window, Big Tower, Small Tower, White (stairs), Main Stairs, Showers, Meeting Hall, Kitchen, Dining Hall, Laundry, Supply, Bunker, Freezer, Tower stairs.
- R6-Strats also lists Games and Bunks.

**Sources**
- https://stratbook.gg/maps/oregon
- https://siegestrats.com/maps/oregon
- https://codingpenguin1.github.io/R6-Strats/maps/oregon/oregon.html
- Ubisoft map page (rework Mar 2026)

---

### Outback (site layout changed by a rework; Ubisoft lists Jun 2026) `[?]`

**Sites** `[src]` (two sources agree)
- 2F Laundry Room / Piano Room
- 2F Party Room / Office
- 1F Green Bedroom / Red Bedroom
- 1F Mechanic Shop / Kitchen

The older Outback site names (Compressor/Gear Store, Kitchen/Dining, Laundry/Games, Party/Office) no longer apply.

**Defense** `[src]`
- **Laundry/Piano:** contest both approaches with the surrounding rooms and short rotations.
- **Party/Office:** same-floor crossfires and layered utility at the doorways.
- **Bedrooms:** extend through Bunks and Piano, use the hatches and stairs, then fall back to the hallway.
- **Mechanic/Kitchen:** a deliberate upper extension with protected fallbacks.

**Attack** `[src]`
- **Laundry/Piano:** a second group works through Picnic, Games or the Garage side, while a flank watch contains Shark and Connector.
- **Party/Office:** clear or contain Electrical and Garage, and deny the Shark and Garage-stairs rotations.
- **Bedrooms:** decide between a full upper clear and containing its exits, then commit.
- **Mechanic/Kitchen:** exterior access for direct pressure; contain the Garage and Restaurant links.

**Key callouts** `[src]`
- Picnic, Games, Garage, Garage Stairs, Shark, Connector, Electrical, Bunks, Piano, Restaurant, Laundry, Party Room, Office, Green Bedroom, Red Bedroom, Mechanic Shop, Kitchen.

**Sources**
- https://stratbook.gg/maps/outback
- https://siegestrats.com/maps
- https://www.ubisoft.com/en-us/game/rainbow-six/siege/game-info/maps/outback

---

### Villa (pro pool; basement-site rework, Y11S3)

**Sites** `[src]`
- 2F Aviator Room / Games Room
- 2F Trophy Room / Statuary Room. stratbook lists this as 1F; timesaver as top floor `[?]`.
- 1F Kitchen / Dining
- B Art Storage / Old Office (new in Y11S3)

The old 1F Living Room / Library site was removed. Garage is now an interior area.

**Defense**
- **Aviator/Games:**
  - Use Villa's depth to burn time, then consolidate `[src]`.
  - Watch Red Stairs `[src]`.
- **Trophy/Statuary:**
  - Contest through the connected rooms; Astro, Red Stairs and Main Stairs are the rotation pivots `[src]`.
- **Kitchen/Dining:**
  - Extend upstairs to delay the vertical setup; Red Hall is the rotation/flank path `[src]`.
- **Art Storage/Old Office:**
  - Noor shoots staging areas through the ceiling, and Smoke denies the plant `[src]`.
  - Trap the Garage doorway, the Wine Cellar entry and the hatches (Pantry, Hallway) `[src]`.
  - Rotate through Gallery (lower), Library and the 1F hallway `[src]`.
  - A Garage roamer burns attacker utility but has few exits `[src]`.

**Attack** `[src]`
- **Aviator/Games:**
  - Take Study first and control 90 Hall; without Study, defenders hold the Vault angles freely.
  - Check Red Stairs before planting.
- **Trophy/Statuary:**
  - Win Astro first, then push Statuary from Classical Hall so Trophy opens from two sides.
- **Kitchen/Dining:**
  - Drone Pantry and Dining, take the floor above, secure Red Stairs, then plant via Pantry.
- **Art Storage/Old Office:**
  - Three approaches: Garage (east), Wine Cellar/Crypt (west) and the hatches above.
  - Cut the link between the two rooms.
  - Drone before committing, because most of the ceiling is masonry (little vertical play).
- R6-Strats (old layout): "Avi take", "Study take", "Red take" and "Bar take" (needs 4–5 players), and "Master take" for Trophy/Statue.

**Key callouts** `[src]`
- 2F: Aviator, Games Room, Study, Vault, 90 Hall, Classical Hall, Red Stairs, Main Stairs, Trophy, Statuary, Astronomy (Astro), Master Bedroom, Bathroom.
- 1F: Kitchen, Dining, Pantry, Red Hall, Living Room, Library, Piano, Gallery, Main Entrance / Lobby.
- B: Art Storage, Old Office, Garage (interior), Wine Cellar, Crypt, Gallery (lower), Hallway hatch, Pantry hatch.

**Sources**
- https://timesaver.gg/blog/rainbow-six-siege-villa-callouts-y11s3
- https://stratbook.gg/maps/villa
- https://siegestrats.com/maps
- https://codingpenguin1.github.io/R6-Strats/maps/villa/villa.html
- Ubisoft map page (rework listed Mar 2026)

---

## 4) Machine-friendly appendix

### 4a) Map → sites

- `names` are spoken variants: each half of the pair, the pair itself, common shortenings and the floor-plus-name form.
- `rooms` are rooms that matter for that site: on-site rooms plus the key approach rooms.
- Lower-case everything for matching.

```json
{
  "bank": [
    {"site": "CEO Office / Executive Lounge", "floor": "2F",
     "names": ["ceo", "ceo office", "exec", "executive", "executive lounge", "exec lounge", "ceo exec", "top floor", "2f"],
     "rooms": ["ceo", "executive lounge", "janitor", "stock", "terrace", "square", "skylight", "banana", "meeting hallway"]},
    {"site": "Open Area / Staff Room", "floor": "1F",
     "names": ["open area", "open", "staff", "staff room", "open staff"],
     "rooms": ["open area", "staff room", "admin", "archives", "square", "main stairs", "lobby"]},
    {"site": "Tellers' Office / Archives", "floor": "1F",
     "names": ["tellers", "tellers office", "archives", "tellers archives"],
     "rooms": ["tellers", "archives", "lobby", "admin", "banana"]},
    {"site": "CCTV Room / Lockers", "floor": "B",
     "names": ["lockers", "cctv", "lockers cctv", "basement", "base", "b site", "downstairs"],
     "rooms": ["lockers", "cctv", "red hallway", "server", "vault", "vault lobby", "blue stairs", "admin", "tunnel", "garage"]}
  ],
  "border": [
    {"site": "Armory Lockers / Archives", "floor": "2F",
     "names": ["armory", "armory lockers", "archives", "armory archives", "top", "2f"],
     "rooms": ["armory lockers", "archives", "east balcony", "west balcony", "fountain", "office", "cctv", "break room", "east stairs"]},
    {"site": "Workshop / Ventilation Room", "floor": "1F",
     "names": ["workshop", "vents", "ventilation", "vent room", "workshop vents"],
     "rooms": ["workshop", "ventilation room", "main lobby", "east stairs"]},
    {"site": "Customs Inspection / Supply Room", "floor": "1F",
     "names": ["customs", "customs inspection", "supply", "supply room", "customs supply"],
     "rooms": ["customs inspection", "supply room", "customs desk", "passport check", "security room"]},
    {"site": "Bathroom / Tellers", "floor": "1F",
     "names": ["tellers", "bathroom", "bathroom tellers"],
     "rooms": ["tellers", "bathroom", "fountain", "waiting room", "main lobby"]}
  ],
  "calypso casino": [
    {"site": "Cigar Room / Pool", "floor": "2F",
     "names": ["cigar", "cigar room", "pool", "cigar pool", "top", "2f"],
     "rooms": ["cigar room", "pool", "pool hallway", "barista", "high roller", "upper balcony", "vip balcony", "south mezzanine"]},
    {"site": "Blackjack / Poker", "floor": "1F",
     "names": ["blackjack", "poker", "blackjack poker"],
     "rooms": ["blackjack", "poker", "humidor", "roulette", "side hall", "main entrance"]},
    {"site": "Bar / Betting", "floor": "1F",
     "names": ["bar", "betting", "betting lounge", "bar betting"],
     "rooms": ["bar", "betting lounge", "janitor", "roulette", "main entrance", "upper balcony"]},
    {"site": "CCTV / Vault Checkpoint", "floor": "B",
     "names": ["cctv", "vault", "vault checkpoint", "basement", "base"],
     "rooms": ["cctv", "vault checkpoint", "vault", "surveillance", "lockers", "cash counting"]}
  ],
  "chalet": [
    {"site": "Master Bedroom / Office", "floor": "2F",
     "names": ["master", "master bedroom", "office", "master office", "top", "2f"],
     "rooms": ["master bedroom", "master bathroom", "office", "library", "solarium", "catwalk", "library stairs"]},
    {"site": "Bar / Gaming Room", "floor": "1F",
     "names": ["bar", "gaming", "gaming room", "games", "bar gaming", "bar games"],
     "rooms": ["bar", "gaming room", "fireplace", "mezzanine", "closet", "trophy room", "fireplace stairs"]},
    {"site": "Kitchen / Dining Room", "floor": "1F",
     "names": ["kitchen", "dining", "kitchen dining"],
     "rooms": ["kitchen", "dining", "office", "lobby", "piano room", "fireplace"]},
    {"site": "Wine Cellar / Snowmobile Garage", "floor": "B",
     "names": ["wine", "wine cellar", "snowmobile", "snowmo", "garage", "wine snowmobile", "basement", "base"],
     "rooms": ["wine cellar", "wine stock", "snowmobile garage", "main garage", "blue"]}
  ],
  "clubhouse": [
    {"site": "Bedroom / Gym", "floor": "2F",
     "names": ["gym", "bedroom", "gym bedroom"],
     "rooms": ["gym", "bedroom", "logistic office"]},
    {"site": "Cash Room / CCTV Room", "floor": "2F",
     "names": ["cctv", "cash", "cash room", "cctv cash"],
     "rooms": ["cctv", "cash", "garage", "rafters", "logistic office", "construction site"]},
    {"site": "Bar / Stage", "floor": "1F",
     "names": ["bar", "stage", "bar stage"],
     "rooms": ["bar", "stage", "kitchen", "strip club"]},
    {"site": "Church / Arsenal Room", "floor": "B",
     "names": ["church", "arsenal", "church arsenal", "basement", "base"],
     "rooms": ["church", "arsenal", "blue", "dirt", "kitchen", "tunnel"]}
  ],
  "coastline": [
    {"site": "Hookah Lounge / Billiards Room", "floor": "2F",
     "names": ["hookah", "billiards", "pool", "hookah billiards", "hookah lounge"],
     "rooms": ["hookah lounge", "billiards room", "vip lounge", "aquarium", "hallway"]},
    {"site": "Penthouse / Theater", "floor": "2F",
     "names": ["penthouse", "theater", "theatre", "penthouse theater"],
     "rooms": ["penthouse", "theater", "vip lounge", "hallway"]},
    {"site": "Kitchen / Service Entrance", "floor": "1F",
     "names": ["kitchen", "service", "service entrance", "kitchen service"],
     "rooms": ["kitchen", "service entrance"]},
    {"site": "Blue Bar / Sunrise Bar", "floor": "1F",
     "names": ["blue bar", "blue", "sunrise", "sunrise bar", "blue sunrise"],
     "rooms": ["blue bar", "sunrise bar", "main lobby"]}
  ],
  "consulate": [
    {"site": "Meeting Room / Consul Office", "floor": "2F",
     "names": ["meeting", "meeting room", "consul", "consul office", "ceo", "office", "meeting consul", "top", "2f"],
     "rooms": ["meeting room", "consul office", "admin", "copy", "long hall", "long desk", "vending", "break room", "meeting balcony", "connector", "top spiral"]},
    {"site": "Piano Room / Exposition Room", "floor": "1F",
     "names": ["piano", "expo", "exposition", "piano expo"],
     "rooms": ["piano room", "exposition room", "lounge", "lobby", "visa office"]},
    {"site": "Tellers / Servers", "floor": "1F/B",
     "names": ["tellers", "servers", "archives", "tellers servers", "tellers archives"],
     "rooms": ["tellers", "servers", "archives", "visa office"]},
    {"site": "Cafeteria / Garage", "floor": "B",
     "names": ["garage", "cafe", "cafeteria", "garage cafe", "basement", "base"],
     "rooms": ["garage", "cafeteria"]}
  ],
  "fortress": [
    {"site": "Commander's Office / Bathroom", "floor": "2F",
     "names": ["commander", "commanders", "commander's office", "bathroom", "bedroom", "commander bedroom"],
     "rooms": ["commander's office", "bathroom", "bedroom", "tower hallway", "central stairs"]},
    {"site": "Dormitory / Games Room", "floor": "2F",
     "names": ["dorms", "dormitory", "games", "games room", "briefing", "dorms games"],
     "rooms": ["dormitory", "games room", "briefing room", "old tower", "tower renovation"]},
    {"site": "Hammam / Sitting Room", "floor": "1F",
     "names": ["hammam", "sitting", "sitting room", "hammam sitting"],
     "rooms": ["hammam", "sitting room", "courtyard"]},
    {"site": "Waiting Room / Cafeteria", "floor": "1F",
     "names": ["cafe", "cafeteria", "waiting", "waiting room", "kitchen", "kitchen cafe"],
     "rooms": ["cafeteria", "waiting room", "kitchen", "main hallway", "museum"]}
  ],
  "kafe dostoyevsky": [
    {"site": "Bar / Cocktail Lounge", "floor": "3F",
     "names": ["cocktail", "cocktail lounge", "bar", "cocktail bar", "top", "3f"],
     "rooms": ["cocktail lounge", "bar", "cigar", "white corridor"]},
    {"site": "Fireplace Hall / Mining Room", "floor": "2F",
     "names": ["mining", "mining room", "fireplace", "fireplace mining", "train", "train museum"],
     "rooms": ["mining room", "fireplace hall", "train museum", "pillar room"]},
    {"site": "Reading Room / Fireplace Hall", "floor": "2F",
     "names": ["reading", "reading room", "fireplace", "reading fireplace"],
     "rooms": ["reading room", "fireplace hall", "red stairs", "main stairs"]},
    {"site": "Kitchen Service / Kitchen Cooking", "floor": "1F",
     "names": ["kitchen", "kitchen service", "kitchen cooking", "service", "cooking", "bottom", "1f"],
     "rooms": ["kitchen service", "kitchen cooking", "bakery", "freezer"]}
  ],
  "kanal": [
    {"site": "Server Room / Radar Room", "floor": "2F",
     "names": ["server", "servers", "radar", "server radar", "top", "2f"],
     "rooms": ["server room", "radar room", "90", "bridge", "control room", "radio room hallway"]},
    {"site": "Security Room / Map Room", "floor": "1F",
     "names": ["security", "security room", "map", "map room", "security map"],
     "rooms": ["security room", "map room", "map room corridor", "red", "green", "printer"]},
    {"site": "Coast Guard Meeting Room / Lounge", "floor": "1F",
     "names": ["coast guard", "coastguard", "meeting", "lounge", "coast guard lounge"],
     "rooms": ["coast guard meeting room", "lounge", "bridge", "printer"]},
    {"site": "Kayaks / Supply Room", "floor": "B",
     "names": ["kayaks", "kayak", "supply", "supply room", "kayaks supply", "basement", "base"],
     "rooms": ["kayaks", "supply room", "supply room corridor", "trench", "yellow", "scuba", "main"]}
  ],
  "lair": [
    {"site": "Master Office / R6 Room", "floor": "2F",
     "names": ["master office", "master", "r6", "r6 room", "master r6", "top", "2f"],
     "rooms": ["master office", "r6 room", "mezzanine", "main stairs"]},
    {"site": "Bunks / Briefing", "floor": "1F",
     "names": ["bunks", "briefing", "bunks briefing"],
     "rooms": ["bunks", "briefing"]},
    {"site": "Armory / Weapon Maintenance", "floor": "1F",
     "names": ["armory", "weapon maintenance", "maintenance", "armory maintenance"],
     "rooms": ["armory", "weapon maintenance", "missile hallway"]},
    {"site": "Lab / Lab Support", "floor": "B",
     "names": ["lab", "lab support", "labs", "basement", "base"],
     "rooms": ["lab", "lab support", "toxin"]}
  ],
  "nighthaven labs": [
    {"site": "Command Center / Servers", "floor": "2F",
     "names": ["command", "command center", "servers", "server", "command servers", "top", "2f"],
     "rooms": ["command center", "servers"]},
    {"site": "Control Room / Storage", "floor": "1F",
     "names": ["control", "control room", "storage", "control storage"],
     "rooms": ["control room", "storage"]},
    {"site": "Kitchen / Cafeteria", "floor": "1F",
     "names": ["kitchen", "cafe", "cafeteria", "kitchen cafe"],
     "rooms": ["kitchen", "cafeteria"]},
    {"site": "Tank / Assembly", "floor": "B",
     "names": ["tank", "assembly", "tank assembly", "basement", "base"],
     "rooms": ["tank", "assembly"]}
  ],
  "oregon": [
    {"site": "Kids' Dorms / Dorms Main Hall", "floor": "2F",
     "names": ["kids", "kids dorms", "dorms", "main hall", "dorms main hall", "kids dorms", "top", "2f"],
     "rooms": ["kids' dorms", "dorms main hall", "master bedroom", "armory", "attic", "big window", "white stairs", "main stairs"]},
    {"site": "Kitchen / Dining Hall", "floor": "1F",
     "names": ["kitchen", "dining", "dining hall", "kitchen dining"],
     "rooms": ["kitchen", "dining hall", "small tower", "showers"]},
    {"site": "Meeting Hall / Kitchen", "floor": "1F",
     "names": ["meeting", "meeting hall", "meeting kitchen"],
     "rooms": ["meeting hall", "kitchen", "big tower", "attic"]},
    {"site": "Laundry Room / Supply Room", "floor": "B",
     "names": ["laundry", "supply", "laundry supply", "basement", "base"],
     "rooms": ["laundry room", "supply room", "bunker", "freezer", "tower stairs"]}
  ],
  "outback": [
    {"site": "Laundry Room / Piano Room", "floor": "2F",
     "names": ["laundry", "piano", "laundry piano"],
     "rooms": ["laundry room", "piano room", "picnic", "games", "shark", "connector"]},
    {"site": "Party Room / Office", "floor": "2F",
     "names": ["party", "party room", "office", "party office"],
     "rooms": ["party room", "office", "electrical", "garage stairs", "shark"]},
    {"site": "Green Bedroom / Red Bedroom", "floor": "1F",
     "names": ["green", "green bedroom", "red", "red bedroom", "bedrooms", "green red"],
     "rooms": ["green bedroom", "red bedroom", "bunks", "piano"]},
    {"site": "Mechanic Shop / Kitchen", "floor": "1F",
     "names": ["mechanic", "mechanic shop", "kitchen", "mechanic kitchen"],
     "rooms": ["mechanic shop", "kitchen", "garage", "restaurant"]}
  ],
  "villa": [
    {"site": "Aviator Room / Games Room", "floor": "2F",
     "names": ["aviator", "avi", "games", "games room", "avi games", "aviator games"],
     "rooms": ["aviator", "games room", "study", "vault", "90 hall", "red stairs"]},
    {"site": "Trophy Room / Statuary Room", "floor": "2F",
     "names": ["trophy", "statuary", "statue", "trophy statuary", "trophy statue"],
     "rooms": ["trophy", "statuary", "astronomy", "astro", "classical hall", "master bedroom", "main stairs", "red stairs"]},
    {"site": "Kitchen / Dining", "floor": "1F",
     "names": ["kitchen", "dining", "kitchen dining"],
     "rooms": ["kitchen", "dining", "pantry", "red hall", "red stairs"]},
    {"site": "Art Storage / Old Office", "floor": "B",
     "names": ["art storage", "art", "old office", "art office", "basement", "base"],
     "rooms": ["art storage", "old office", "garage", "wine cellar", "crypt", "gallery", "pantry hatch", "hallway hatch"]}
  ]
}
```

Matching notes:
- Many names are shared between maps or sites: "kitchen", "garage", "basement", "top", "bar", "cctv", "office", "piano", "lockers", "red". Resolve them using the current map, and within a map prefer the more specific name. For example, on Kafe, "fireplace" is ambiguous between two 2F sites.
- Generic site tokens like "A" or "B" are not used by Siege; teams usually say the room name or the floor ("top", "bottom", "basement").

### 4b) Plan terms

Each entry is a term with its kind and spoken variants. In the `numbers` entry, `N` stands for a digit.

```json
[
  {"term": "pick", "kind": "pick/ban", "variants": ["pick", "we pick", "our pick", "map pick", "pick site", "site pick"]},
  {"term": "ban", "kind": "pick/ban", "variants": ["ban", "ban it", "we ban", "map ban", "operator ban", "op ban", "ban thatcher", "ban mira"]},

  {"term": "prep phase", "kind": "tempo", "variants": ["prep", "prep phase", "drone phase", "prep drone"]},
  {"term": "default", "kind": "tempo", "variants": ["default", "play default", "slow default", "slow", "go slow", "take our time", "no rush"]},
  {"term": "fast hit", "kind": "tempo", "variants": ["rush", "fast", "fast hit", "early hit", "go fast", "quick"]},
  {"term": "late hit", "kind": "tempo", "variants": ["late hit", "last minute", "time", "time's low", "we need to go", "thirty seconds"]},
  {"term": "spawn peek", "kind": "tempo", "variants": ["spawn peek", "spawnpeek", "peek spawn", "watch spawn", "spawn kill"]},
  {"term": "run out", "kind": "tempo", "variants": ["run out", "runout", "running out", "he's running out", "runner"]},
  {"term": "wait", "kind": "tempo", "variants": ["wait", "hold up", "wait for me", "don't push", "stop"]},

  {"term": "rotate", "kind": "rotate", "variants": ["rotate", "rotation", "rotating", "they're rotating", "rotate to", "rotate hole", "make a rotate"]},
  {"term": "fall back", "kind": "rotate", "variants": ["fall back", "fall", "back off", "get back", "back to site", "go back"]},
  {"term": "flank", "kind": "rotate", "variants": ["flank", "flanking", "watch flank", "flank watch", "behind us", "he's flanking"]},
  {"term": "switch site", "kind": "rotate", "variants": ["switch", "swap", "audible", "change of plan", "other site", "go other", "pivot"]},

  {"term": "retake", "kind": "retake", "variants": ["retake", "retaking", "take it back", "go back in", "everyone to site", "group for retake"]},

  {"term": "plant", "kind": "plant", "variants": ["plant", "planting", "plant it", "plant for me", "cover me", "cover the plant", "default plant", "open plant", "i'll plant", "planted", "it's down"]},
  {"term": "post-plant", "kind": "plant", "variants": ["post plant", "post-plant", "play post plant", "watch the defuser", "watch the plant", "deny the defuse"]},

  {"term": "defuse / disable", "kind": "defuse", "variants": ["defuse", "disable", "deny", "tap it", "kill the defuser", "shoot the defuser", "burn it", "nitro it", "nitro the plant", "grenade it", "stick it"]},

  {"term": "anchor", "kind": "role", "variants": ["anchor", "anchoring", "i'll anchor", "on site", "site player", "i'm site"]},
  {"term": "roamer", "kind": "role", "variants": ["roam", "roamer", "roaming", "i'm roaming", "half roam"]},
  {"term": "entry", "kind": "role", "variants": ["entry", "entry frag", "i'll entry", "first in", "i'm first"]},
  {"term": "support", "kind": "role", "variants": ["support", "i'll support", "utility", "util player", "hard breach", "breacher", "thermite", "thatcher"]},
  {"term": "flex", "kind": "role", "variants": ["flex", "i'll flex"]},
  {"term": "lurk", "kind": "role", "variants": ["lurk", "lurker", "lurking", "i'll lurk"]},
  {"term": "igl", "kind": "role", "variants": ["igl", "call it", "who's calling", "your call", "i'll call"]},

  {"term": "setup", "kind": "setup", "variants": ["setup", "set up", "setting up", "reinforce", "rein", "wall", "walls", "hatch", "reinforce hatch", "rotate hole", "castle", "barricade"]},
  {"term": "wall denial", "kind": "setup", "variants": ["deny wall", "deny", "batteries", "bandit", "claw", "kaid", "trick", "tricking", "bandit trick", "mute", "jammer"]},
  {"term": "extension", "kind": "setup", "variants": ["extend", "extension", "play out", "delay", "stall", "burn time", "waste time"]},

  {"term": "hold", "kind": "hold", "variants": ["hold", "holding", "hold angle", "hold that", "watch", "eyes on", "i've got", "i got"]},
  {"term": "crossfire", "kind": "hold", "variants": ["crossfire", "cross", "double angle", "two angles"]},
  {"term": "vertical", "kind": "hold", "variants": ["vert", "vertical", "play under", "play above", "open the floor", "open floor", "drone hole", "from above", "from below"]},

  {"term": "site", "kind": "site", "variants": ["site", "site is", "site's", "where's site", "objective", "bomb", "bombs", "top floor", "top", "bottom", "basement", "base"]},

  {"term": "execute", "kind": "hit", "variants": ["execute", "exec", "hit", "hit site", "go", "go go", "commit", "push", "push now", "we're going", "on my go", "send it"]},
  {"term": "split", "kind": "hit", "variants": ["split", "split hit", "two and three", "pincer", "both sides", "from two sides"]},
  {"term": "fake", "kind": "hit", "variants": ["fake", "fake it", "make noise", "show", "pull them", "show them"]},
  {"term": "map control", "kind": "hit", "variants": ["take control", "control", "take top", "own", "clear", "clearing", "clear roams", "roam clear", "it's clear", "clean"]},
  {"term": "breach", "kind": "hit", "variants": ["breach", "open wall", "open it", "hard breach", "soft breach", "charge", "thermite the wall", "ace the wall", "blow it"]},
  {"term": "drop hatch", "kind": "hit", "variants": ["drop", "drop hatch", "drop in", "open hatch", "hatch it"]},

  {"term": "drone", "kind": "utility", "variants": ["drone", "drone me", "drone me in", "drone for me", "dead drone", "drone out", "intel", "info", "cam", "camera"]},
  {"term": "flash", "kind": "utility", "variants": ["flash", "flashing", "flash in", "blind", "ying"]},
  {"term": "smoke", "kind": "utility", "variants": ["smoke", "smoke it", "smoke the plant", "cover smoke"]},
  {"term": "frag / nitro", "kind": "utility", "variants": ["nade", "frag", "grenade", "nitro", "c4", "impact"]},
  {"term": "emp / clear utility", "kind": "utility", "variants": ["emp", "thatcher it", "clear utility", "clear util", "kill the batteries", "clear electronics"]},

  {"term": "trade", "kind": "together", "variants": ["trade", "trade me", "refrag", "re-frag", "frag him", "i'll trade", "follow me", "behind you"]},
  {"term": "stack", "kind": "together", "variants": ["together", "group up", "stack", "all together", "five stack", "on me", "with me", "same time"]},

  {"term": "numbers", "kind": "numbers", "variants": ["NvN", "5v4", "4v5", "4v4", "3v3", "1vN", "up one", "down one", "we're up", "we're down", "man advantage", "they've got", "last one", "one left", "clutch"]},
  {"term": "lit", "kind": "numbers", "variants": ["lit", "hurt", "one shot", "one tap", "low", "tagged"]}
]
```

---

## Gaps and caveats

- **Liquipedia, Fandom and Siege.gg could not be read.**
  - Liquipedia (403) and Fandom (402) are blocked for automated reading.
  - Siege.gg's glossary was surfaced but not fetched.
  - Pro-level per-site setups therefore come from community strat sites (siegestrats, stratbook), not from recorded pro matches.
- **Reworks:** Ubisoft lists a rework date between Jun 2025 and Jun 2026 for every ranked map.
  - The `[mem]` notes describe pre-rework play; treat them as hints.
  - Especially uncertain: Fortress (site names), Consulate (Tellers/Archives versus Servers), Outback (new sites), Coastline, Oregon and Kanal (rework scope unknown).
- **Thin callout lists:** Nighthaven Labs and Lair callouts are thin or low-confidence. Your own recordings, through Whisper voice transcripts, will be the best source for the real room names your teams use.
- **Pro pool:** the nine map names are from a blocked source's snippet. Ubisoft confirms only the count.
- **R6-Strats (user's link):**
  - Callouts are images only; Clubhouse, Coastline and Kafe have no text strategy.
  - It reflects pre-Siege-X layouts. For example, Villa's "Bar take" refers to a site that no longer exists in that form.
