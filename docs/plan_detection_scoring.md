# Plan: scoring the player's reaction to being detected

**Status (2026-12-07): built.** Reader: `r6playbook/status.py` and `desktop/src/scan/read/status.ts`
(icon templates from `tools/status_labels.json` via `tools/build_status_templates.py`). Events:
`events.status_events`. Rules: `score.score_detections` (items `detected`). Tests:
`tests/test_status.py`, `desktop/test/status.test.ts`. Matches scanned before this have no status
columns, so they get no detection items until they're scanned again.

When an enemy ability detects the player, the game shows it on the player's own HUD:
- a red **debuff ring** in the status slots right of the health bar;
- sometimes a red **alert line** above the crosshair ("SPOTTED BY SCAN", "Position revealed to
  Deimos").

These rules score what the player did about it. Like all scoring, they run only on the player's
recording after the match, never live. They read only what the game showed the player.

## The signals each rule needs

| Signal | Where it comes from | Status |
|---|---|---|
| Debuff start, end and which operator | The status-slot reader: three slots, ring colour (blue buff, red debuff) and the glyph matched against templates. `status` column, `buff` / `debuff` events | Built. Templates: Finka, Rook, Kona, Mute, Doc (buffs); Lion, Snake, Dokkaebi, Deimos, Grim, Jackal (debuffs). Doc's icon has a white ring while his heal targets you (`doc:w`) and a blue one while it heals; a white ring only counts round Doc's glyph. Jackal's Eyenox is his operator icon on a red ring. Read only while the health bar is on screen (the spectator screen's tiles sit there) |
| Lion detected you | The alert line: "PINGED BY LION'S EE-ONE-D" (`lion_pinged`) | Built. The game says it directly, so the movement reader isn't needed for Lion |
| The alert line | Red text at y 0.38 h, OCR'd only when red text is there: `lion_pinged`, `spotted_by_scan`, `revealed_to_deimos` (`alert` column) | Built |
| Who killed you | The operator named on the death card, above "KILLED BY" (`death_op` column, `killer` event) | Built |
| Moving, turning or still | The motion reader (`motion` column): 0.1 s frame pairs, pure turns told apart from moving | Exists (88% right on your labelled moments) |
| Damage taken | The health readings (`damage` events) | Exists |
| Shots fired | Ammo drops (`shots` events, excluding wall and gadget destruction) | Exists |
| Kills, and who was killed | Kill pop-ups (yours); kill feed entries for the victim's operator (82% found) | Exists |
| Death | `death` events and the match record | Exists |

## Lion (EE-ONE-D)

**Your rule:** moving during the live scan gets you detected.
- If damage forced the move, no points are taken.
- If you moved willingly without taking damage, points are taken.

- **The scan window:** while Lion's icon is in the status slots (it has a countdown number beside
  it, and its disc flashes light grey at the moment the player is caught).
- **Detected:** the game prints "PINGED BY LION'S EE-ONE-D" on the alert line. That's the scan
  catching movement, slow or crouched too, so it's used instead of the movement reader.
- **Forced:** damage taken from 1 s before the scan up to 0.5 s after the ping. Being shot is a
  reason to move.

| What happened in the live scan | Points | Reason shown |
|---|---|---|
| Moved, with no damage before it | **−2** | "moved during Lion's scan without being forced: you were detected" |
| Moved after taking damage | 0 | "forced to move by damage during Lion's scan" |
| Didn't move | 0 (avoids the penalty, no reward) | "held still through Lion's scan" |

**Replaces**, on defense, for scans that have the status column: the `enemy_scan` play rule (−1 for
moving then dying, +1 for holding still then winning) and the old Lion icon under the round number.
Older scans keep the old rule. On attack the old icon still marks a teammate's scan to push on.

## Solid Snake (Soliton Radar Mk. III)

**Your rule:** when Snake's radar detects you, the game plays a sound from where Snake is
standing.
- If you play off that cue and get a kill, you earn points.
- If you stand still without reacting, or die, you lose points.

- **The cue:** the radar debuff appears (red ring with the radar icon), as in Skyscraper 12-01,
  R3, 573–576 s. The sound itself isn't read: the debuff arriving marks the moment it played.
- **The reaction window:** the 10 s after the debuff appears.
- **Reacting:** in the window, you moved (any `moving` reading) or fired.
- **A kill on Snake:** a kill pop-up in the window that the kill feed shows was Snake. When the
  kill feed entry wasn't read (about 1 in 5), the kill earns nothing and the reason says the
  victim couldn't be confirmed.

| What happened in the 10 s after Snake's radar found you | Points | Reason shown |
|---|---|---|
| Killed Snake | **+2** | "played off Snake's radar cue and killed him" |
| Killed someone else | 0 | "kill after Snake's radar cue, but not on Snake" |
| Didn't move or fire, then died | **−2** | "stood still after Snake's radar cue and died" |
| Survived, whatever you did | 0 | "survived Snake's radar cue" |

## Dokkaebi (Logic Bomb)

**Your note:** when Dokkaebi calls, the player chooses between two things, and the scoring should
weigh them.
- **Hang up:** no damage, and you keep camera access. But your phone can be called again.
- **Let it blow:** the explosion damages you and you lose camera access. But the phone is destroyed,
  so she can't call it again.
- **Healers change the trade:** with Doc or Thunderbird alive on your team, the health comes back,
  so letting it blow to stop further calls can be worth losing the cameras.

**Signals:**
- **The call:** the Dokkaebi debuff ring (found).
- **The choice:** damage at the end of the call means it blew. The ring ending with no damage
  means you hung up.
- **Healers alive:** your team's roster icons and dead marks (the own roster reader).
- **Your health:** the health readings before the call.

**The explosion:** 40 damage straight away, then a burn around it. So **60 HP** is the lowest health
at which letting it blow is worth it.

**Healers:**
- **Doc's** E-heal reaches the player from anywhere on the map, so Doc being alive is enough.
- **Thunderbird** heals from placed Kona stations. The HUD can't show whether one is nearby: the
  Kona buff ring only appears once it's healing. So **Thunderbird on the team counts as Konas up**,
  since they're far more likely to be placed than not. The stations keep working after he dies, so
  he doesn't need to be alive.
- **"Regained HP"** means any rise in the health readings after the explosion: a heal, Kona or
  Doc.

**Decided (2026-12-06):**

| What happened after the call | Points |
|---|---|
| Hung up | 0 |
| Let it blow at 60 HP or more and survived the explosion | **+1** |
| … and then won a fight or the round within 30 s of the explosion | **+1** more |
| Let it blow **below 60 HP** | **−1**, and no +1 for surviving. It's never worth the risk |
| Let it blow and died without regaining any HP | **−2** (replaces the −1 below 60, not added to it) |

- **The 60 HP line:** the health reading just before the explosion is shown in the reason ("let it
  blow at 85 HP").
- **Dying after regaining HP** is 0: the call didn't cost the round, so the death is judged by
  the fight rules as usual.
- **Weights in the config:** `dokkaebi_survived` (+1), `dokkaebi_followup_win` (+1),
  `dokkaebi_blew_low` (−1) and `dokkaebi_died_unhealed` (−2).

## Playing around Mute's jammers

**Your rule:** standing near a Mute jammer cancels Deimos's, Dokkaebi's and Snake's detection. So
when your team has Mute and one of those operators is already identified on the enemy team, you
should be playing around the jammers. Dying to that operator costs **an extra −1**.

**When it applies:**
- **Side:** defense (Mute is a defender; the three are attackers).
- **Mute on your team:** read from your team's roster icons. Placed jammers keep working after Mute
  dies, so like Thunderbird's Konas, Mute only needs to be on the team, not alive.
- **Identified:** that operator was revealed on the enemy roster (the '?' replaced by their
  icon) **before** your death in that round.
- **Died to them:** the killer's operator on your death card ("KILLED BY", with their portrait),
  backed up by the kill feed. When the killer can't be read, there's no extra point.

**How it adds up:** the −1 is added to whatever that operator's own rule gave, for example −2 for
staying still and dying after Snake's radar, so −3 in all.

**Only after their ability was used on you (decided 2026-12-06):** the −1 applies only when that
operator's detection (Deimos's mark, Dokkaebi's call, Snake's radar) hit you earlier in the round.
You can't be expected to stay inside a jammer's range all round just in case. A death to them
without a detection gets no extra point.

## Spotted by scan (drone or camera)

**Your rule:** the right response is to **shoot the drone and move**, not one or the other.
- Shooting the drone only confirms you were in that spot. The enemy can still challenge it knowing
  you're there.
- Moving as well lowers the risk of being prefired.

**Signals:**
- **The spot:** the red "SPOTTED BY SCAN" alert line (`spotted_by_scan`; needs the alert-line text
  reader).
- **Shot it:** an ammo drop just after the alert. Shots at a drone are short bursts that the fight
  detector files as "destruction". Here they count as shooting the drone.
- **Moved:** `moving` readings (two in a row) after the shots, or after the alert.

**Draft points** (the window lengths are the plan's suggestion):

| What happened after being spotted | Points |
|---|---|
| Shot the drone **and** moved, within 5 s | 0 (the expected response) |
| Did only one of them, or neither, then died within 15 s | **−1** |
| Did only one of them, or neither, and survived | 0 |

Being droned is often unavoidable, so there's no reward and only a light penalty. The penalty
applies only when the risk it describes, being prefired at a known spot, actually happened.

## Grim (Kawan Hive) — decided 2026-12-07

**Your rule:** Grim's job is stopping roams and flanks, and the way to avoid dying to him is staying
out of the bees. The only misplay is fighting while marked away from the site.

| Where you were when the bees marked you | What happened | Points |
|---|---|---|
| On site (the bomb site's rooms) | marked | 0 |
| On site | killed Grim while marked | **+1** |
| Off site (roaming) | marked, not in a fight | **−1** |
| Off site | started a fight while marked | **−2** |
| Off site | marked while they fought you (they started it) | 0 |

- **On site** = the room you were in when the bees landed is one of the site's two rooms (read from
  the lineup screen before the round). When either isn't read, it shows with 0 points.
- **Killed Grim** is confirmed from the enemy roster, like Snake.

## Jackal (Eyenox) — decided 2026-12-07

**Your rule:** like Lion: once he's tracking you, keep moving.

| While tracked (until 5 s after his icon goes) | Points |
|---|---|
| Stayed still and died | **−2** |
| Moved but died | **−1** |
| Moved and survived | 0 |
| Stayed still and survived | 0 |

## Where they go in the scoring

- **Items:** each detection is its own item (`item: "detected"`), like the operator gadget rules.
  It shows in the round total and on the match timeline.
- **When a fight is involved:** the points also show in that fight's play, under the Fight stage,
  so it isn't counted twice.
- **Side:** defense only to start with (Lion and Snake are attackers). Attack-side detections (by
  defender cameras or gadgets) can follow the same pattern later.
- **Weights** (`score.WEIGHTS`): `lion_moved_unforced` −2, `snake_killed` +2, `snake_still_died` −2,
  `dokkaebi_survived` +1, `dokkaebi_followup_win` +1, `dokkaebi_blew_low` −1,
  `dokkaebi_died_unhealed` −2, `mute_jammer_death` −1, `spotted_still_died` −1, `grim_killed_on_site` +1,
  `grim_marked_off_site` −1, `grim_fight_off_site` −2, `jackal_still_died` −2, `jackal_moved_died` −1.
- **Shown, not scored yet:** Deimos's mark (a 0-point item).
- **Killing Snake** is confirmed from the enemy roster: Snake's slot turns dead (D) within a second
  of your kill pop-up. The kill feed doesn't name operators.

## Still to do

- **Doc's white ring** (targeted, not yet healing) is built from your description; no recording has
  it yet (in Skyscraper 12-01 you were down, and the heal went straight to blue). Add a moment to
  `tools/status_labels.json` when one turns up and run `python tools/build_status_templates.py`.
- **Rules not decided:** Deimos.
- **Unconfirmed against your rounds:** points come from the rules above on your matches; check the
  items on the next scanned matches and adjust weights or windows.

## Decided (2026-12-06)

1. **Lion, holding still:** it only avoids the penalty. There's no reward.
2. **Lion, movement:** the scan detects any movement, slow or crouched too.
3. **Snake, surviving:** no penalty either way.
4. **Snake, kills:** only a kill on Snake earns points.
5. **Snake, window:** 10 s.

The point values (−2, +2, −2) are the plan's. Change them in the config if they feel off once you
see them in your matches.
