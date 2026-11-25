# Fight review: 11 clips (my own read, before your verdicts)

The clips are Outplayed captures from 2026-11-25 (`Rainbow 6 Siege_11-25-2026_3-52…4-4.mp4`).
Each was scanned at 4 frames a second (`out/clips/c1…c11`) and reviewed from frames every
half second around the fight. My verdicts are below; yours will be the reference.

| # | Map, side, place | What happened | My verdict | Why |
|---|---|---|---|---|
| 1 | Villa, defense, 2F Main Stairs | Shotgun kill on the defuser carrier at the doorway, then 10 s later re-peeked the same doorway on the pistol and died to Twitch | Kill **good**; death **bad** | Good: engaged enemy after they passed by without noticing you. Good: held a tight angle on a shotgun. Bad: left cover to attack, leaving rear exposed to the door. Bad: re-peeked an angle the enemy now knew about, with a pistol, into a long room |
| 2 | Villa, defense, 2F Astronomy | Held a doorway aimed down sights for ~5 s, crosshair at head height on the frame; kill, but took 39 damage | **Good** | Patient, pre-aimed hold. Could have held from deeper / an off-angle so the swinger had less time | Used audio cues to adjust aim |
| 3 | Villa, defense, B Old Office | Quick kill coming round the corner (2v2), then kept pushing toward Pantry Stairs and Buck killed him from the side | Kill **good**; death **bad** | Over-extended after the kill. Attackers on the bomb come in pairs: re-aim to the trade angle or reset | Bad: Buck's location was known but disregarded. Good: Blackbeard was killed while running across an open doorway from a safe angle. Bad: After the Blackbeard kill, player did not wait for a re-frag attempt by the Buck, instead ran out of site for no reason.
| 4 | Villa, attack, Terrace window into 2F Study | Held through the window, used a smoke grenade to cover a crossfire, vaulted in 2.5 s later after smoke detonation, 2 kills, round won | **Good** | Utility right before the entry, then fast follow-up. 37 damage on the second kill | Bad: swinging into site without intel of the next enemy's location, there was time to drone or rotate. Bad: swinging after a kill, always expect a re-frag.
| 5 | Villa, attack, Driveway garage | On 35 HP, grenade 7 s before, walked up to the garage gap; Goyo with a shotgun killed him instantly | **Bad** | Low health, an entry that was already held (a teammate died there), utility too early, no drone first |
| 6 | Villa, attack, Library to Main Entrance | Cleared ceiling cameras, then on 20 HP walked first into the open foyer at 5v2 and died to Warden | Cameras **good**; death **bad** | 20 HP into a room with many angles while the team had the numbers: let a healthy teammate entry | Good: utility usage on the floor, Buck's shotgun opened holes to fight vertically into 2F. Bad: the enemy knows that you are using Buck's shotgun to open the floor from underneath, meaning they know your position as well. Bad: running into the next room without preparing for a defender to be waiting. Bad: not droning or looking for an alternate path.
| 7 | Oregon, attack, Meeting Hall Roof | A red lion scan indicator inside of attic, off-angle hold, head shot through the barricade, reloaded behind cover | **Very good** | Information first, low risk, pre-aimed, and penetration through the barricade |
| 8 | Coastline, defense, 2F Hallway | Razorbloom shells helped a kill, then a teammate's spot was used for a kill through the wall, then their drone was destroyed | **Good** | Gadget and information used for kills; took the drone's information away. Rotating to different angles after getting a kill makes it harder for the enemy to re-frag. |
| 9 | Coastline, defense, 2F South Hallway | Checked the courtyard on cameras, then walked the long hallway aimed at the far doorway and killed the enemy coming through | **Good** | Fresh information from cameras, then pre-aimed down the long sightline |
| 10 | Coastline, attack, 2F Hallway | Gadget, then fight 1.2 s later; kill (3v1), but 68 damage taken, on the last magazine | **Mostly good** | Utility timing right; swung a held doorway and nearly lost it | Fighting without cover is bad, but opponent was forced out of safety by grenade usage |
| 11 | Chalet, attack, Blue Hallway to Wine Cellar | Reloaded in the safe hallway (1 → 31), then pre-aimed into the Wine Cellar and killed the last defender | **Good** | Reloaded before peeking, then a pre-aimed entry |

## What separates good from bad in these clips

**Good:**
- **A pre-aimed crosshair** on the angle the enemy will use, at head height (2, 7, 9, 11).
- **Information first:** cameras, a teammate's spot or marker (7, 8, 9).
- **Utility right before** the entry: within ~2–3 s (4, 10).
- **Off-angles and penetration:** killing through a barricade or soft wall at low risk (7, 8).
- **Reloading in safety** before peeking (11).
- **Taking the enemy's information away:** shooting cameras and drones (6, 8).

**Bad:**
- **Re-peeking the angle you just revealed** (1).
- **Pushing on after a kill** without re-aiming to the trade angle (3).
- **Low health into a held entry or an open room** (5: 35 HP; 6: 20 HP).
- **Utility too early** for the push it was meant for (5).
- **Taking the first entry at low HP when the team has the numbers** (6).

## How the app scores these clips today

| # | App's play score | Agrees? |
|---|---|---|
| 1 | Kill +5; death 0 | The kill yes; the death isn't marked down (no re-peek rule) |
| 2 | +2 | Yes |
| 3 | 0 (kill and death in one fight) | No over-extension rule |
| 4 | +8 (but −2 "no drone this round") | Mostly; the clip starts mid-round, so it can't see an earlier drone |
| 5 | −5 (died without returning fire) and −1 (stun too early) | Yes, but low health isn't counted: the app thought he was holding, not entering |
| 6 | No play found | Missed |
| 7 | +5 | Yes |
| 8 | +8 | Yes |
| 9 | +5 | Yes, but the camera information isn't credited on defense |
| 10 | No play found | Missed |
| 11 | +5 | Yes; the reload isn't credited |

The app already gets the clearly good fights right. The bad decisions are mostly missing,
because the app has no rule for them yet.

## Rules these clips suggest (once your verdicts confirm them)

| Rule | Measured from | Clips |
|---|---|---|
| **Re-peek:** a new fight in the same room within ~15 s of a kill, where you take damage first: −2 | rooms, fight times, initiative | 1 |
| **Over-extension:** still moving forward in the 2 s after a kill, and dying within ~5 s: −2 | motion, kills, deaths | 3 |
| **Walking into a held angle counts as offensive:** "reacting" should only mean being shot while *still*, not while walking into it. That makes the health rule apply to clip 5. | motion before the fight | 5 |
| **Low-HP entry with the numbers:** taking the first fight under 50 HP while your team has more players alive: −2 | health, the "5 VS 2" counts | 6 |
| **Camera information on defense:** cameras on the room of the fight in the 15 s before: +2, like a drone on attack | camera view and room | 9 |
| **Reload discipline:** entering a fight with under ~25% of the magazine left when you had a safe moment: −1; topping up before a peek: +1 | ammo | 10, 11 |
| **Pre-aimed crosshair:** needs the scene model (plan step 7) | scene model | 2, 7, 9, 11 |

**Two clips (6 and 10) produced no play.** Each clip starts mid-round, and the round and
side detection probably needs more of the round than the clip contains. Worth fixing so
short clips score on their own.

## After the rules from your notes (2026-11-25, later)

Rules built from your notes: the re-frag rules, low-HP entry with the numbers, cameras on
defense, reload discipline, and a teammate's Lion scan as info. Plus three fixes:
- health is read when it turns red;
- quick drops of single readings count as damage;
- clips that start late in a round are no longer taken for prep.

Every clip's score now points the same way as your verdict:

| # | Your verdict | App's play score | Decided by |
|---|---|---|---|
| 1 | Kill good, re-peek bad | +5, then −2 | "re-peeked 1F Main Stairs 9 s after your kill there" |
| 2 | Good | +2 | shot first, won |
| 3 | Kill good, push bad | −1 (one fight) | "pushed on after your kill and died 1 s later" −2 |
| 4 | Mixed: no information, swung after the kill | 0 | "entered 2F Study with no info" −2, "pushed on after your kill and took damage" −2, utility +2, kills |
| 5 | Bad | −5 | died without returning fire, stun too early |
| 6 | Bad | −6 | "took the entry on 20 HP while up 5v2" −2, died |
| 7 | Very good | +5 | clean kill |
| 8 | Good | +9 | 2 clean kills, "rotated after your kill and took the next fight cleanly" +1 |
| 9 | Good | +6 | "checked cameras in the 15 s before" +1 |
| 10 | Mostly good | +2 | utility first, won, damage taken |
| 11 | Good | +6 | "reloaded before taking the fight" +1 |
