# Siege's game events (Overwolf GEP, game id 10826)

From Overwolf's Rainbow Six Siege page (dev.overwolf.com/ow-electron/live-game-data-gep/supported-games/
rainbow-six-siege, read 2026-12-04). The "Seen" column counts what arrived in our own logs
(`%LOCALAPPDATA%\R6 Playbook\gep\*.jsonl`, 5 matches, 2026-12-03/04). "—" means it never arrived.

**Features:** gep_internal, game_info, match, match_info, roster, kill, death, me, defuser, damage.
The shell asks Siege for its features (always an empty list so far), then falls back to this list
(desktop/src/gep.ts `DOCUMENTED`).

| Feature | Kind | Key | What it gives | Seen |
|---|---|---|---|---|
| gep_internal | info | version_info | GEP's local and public version | — |
| game_info | info | phase | Scene: lobby, teammates, announce, variation_setup, operator_select, loading, round_results (we also saw pending_round_setup, preparation, action) | 142 |
| game_info | info | steam_id | Your Steam id | 14 |
| match_info | info | pseudo_match_id | Overwolf's id for the match | 25 |
| match_info | info | game_mode | {playlist, game_type, mode_name}, e.g. RANKED_SOLO_DUO / ESSENTIALS / BOMB | 21 |
| match_info | info | match_id | The game's match id | 12 |
| match_info | info | map_id | The map, e.g. OUTBACK, FAVELA, KAFE DOSTOYEVSKY | 12 |
| match_info | info | round_outcome_type | How the last round ended: team_has_been_eliminated, bomb_detonated, bomb_deactivated, objective_secured, objective_protected, time_has_expired, extracted_thehostages, killed_hostages | — |
| match_info | event | match_start | A match starts | 5 |
| match_info | event | match_end | A match ends | 5 |
| match_info | event | kill_feed | {attacker, victim, weapon_type, headshot} for each kill (misses and misnames some) | 160 |
| match | info | number | The round number | 34 |
| match | info | score | {blue, orange}: you are always blue | 37 |
| match | event | roundStart | A round starts | 24 |
| match | event | roundEnd | A round ends | 24 |
| match | event | roundOutcome | victory / defeat | 24 |
| match | event | matchOutcome | victory / defeat | 4 |
| roster | info | roster_0 … roster_9 | Each player: name, is_anonymous, suffix, player_id, is_local, team, role, operator (enemies: NONE), kills, deaths, assists, score, ping, health. null when a player leaves | 3,883 |
| roster | info | health, score, kills, deaths | The local player's values (health includes 20 for the knocked-down stage) | (inside the roster) |
| kill | event | kill | You killed an enemy | 21 |
| kill | event | headshot | You killed an enemy with a headshot | — |
| death | event | knockedout | You were knocked down | — |
| death | event | death | You died | 17 |
| death | event | killer | Your killer's player id | — |
| me | info | name | Your in-game name | 14 |
| defuser | event | defuser_planted | The defuser was planted | — (no plant in the logged matches) |
| defuser | event | defuser_disabled | The defuser was disabled | — |
| damage | info | round_damage_report | After each round: for every opponent you traded damage with, damage dealt and taken by body part (head, body, pelvis, arms, legs), hits and hit types (bullet, explosive, melee) | 2 |

Notes:
- `damage` wasn't in the shell's fallback list until 2026-12-04, which is why only 2 reports
  arrived. It is now.
- Never seen yet: `headshot`, `knockedout`, `killer`, the defuser events and `round_outcome_type`.
  Overwolf's examples put the kill, death and defuser events under feature names that don't
  match their own tables; the next logged matches will show which they use.
- What the app uses today: r6playbook/gep_match.py (match records) and desktop/src/recorder.ts
  (start and stop).
