# Drive multiplayer play report

- URL: http://192.168.1.238:8780/drive
- City: Phoenix · room free-for-all · players: 2
- Played: 21.5 s of 20 s
- Started: True in 35499 ms
- Findings: 2 (0 error, 2 warn)
- Leave test: tested=True, observed=True in 899 ms (observer scoreboard 2 -> 2)

## Room metrics

| Metric | Value |
|---|---|
| players | 2 |
| players_joined | 2 |
| modes | {'drive': 1, 'fly': 1} |
| scoreboard_modes | {'drive': 1, 'fly': 1} |
| scoreboard_max_players | 2 |
| others_seen_min | 1 |
| others_seen_max | 1 |
| paint_fired | True |
| paint_feed_samples | 13 |
| paint_feed_rows_max | 2 |
| paint_feed_unique | ['Driver 06 → you', 'Phoenix → Driver 06', 'Phoenix → you', 'You → Pilot 72'] |
| cross_mode_hit_samples | 10 |
| cross_mode_hits_unique | 1 |
| cross_mode_hits | ['Driver 06 → Pilot 72'] |
| cross_mode_drive_to_fly | 1 |
| cross_mode_fly_to_drive | 0 |
| joined_scores | {'Driver 06': 8, 'Pilot 72': 0} |
| max_points | 8 |
| min_separation_m | None |
| avg_separation_m | None |
| max_speed_mph | 51.0 |
| avg_speed_mph | 4.4 |
| distance_m | 43.7 |
| collisions_total | 0 |
| max_impact_mph | 0.0 |
| over_limit_samples | 0 |
| max_over_limit_mph | 0.0 |
| fps_avg_headless | 1.9 |
| leave_tested | True |
| leave_observed | True |

## Players

| Player | Name | Ride | Joined | Join ms | Max mph | Avg mph | Distance m | Collisions | Max impact mph | Score pts |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Driver 06 | drive | True | 3152 | 51.0 | 8.7 | 43.7 | 0 | 0.0 | 8 |
| 2 | Pilot 72 | fly | True | 11018 | 0.0 | 0.0 | 0.0 | 0 | 0.0 | 0 |

## Input segments

| Player | Action | Keys | ms | Speed mph | Heading change | Collisions |
|---|---|---|---|---|---|---|
| P1 | wait | none | 450 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 2600 | 0 -> 0 | +0.0 | 0 |
| P1 | accelerate | w | 1601 | 0 -> 0 | +0.0 | 0 |
| P1 | arm-turret | s+t | 452 | 0 -> 0 | +0.0 | 0 |
| P1 | brake | s | 1001 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1801 | 0 -> -9 | +0.0 | 0 |
| P1 | coast | none | 2086 | -9 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1547 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 450 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 2600 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1601 | 0 -> 0 | +0.0 | 0 |
| P2 | fire | Space | 452 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1001 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1801 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 2086 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1547 | 0 -> 0 | +0.0 | 0 |

## Timeline

| t s | Player | Action | Speed | Bearing | Collision | FPS |
|---|---|---|---|---|---|---|
| 0.76 | P1 | ready | 0 mph | 359.1 |  |  |
| 1.51 | P2 | ready | 0 mph | 359.1 |  |  |
| 12.44 | P1 | coast | 51 mph | 359.1 |  | 2.1 |
| 13.19 | P2 | hover | 0 mph | 359.1 |  | 2.1 |
| 14.02 | P1 | coast | 9 mph R | 359.1 |  | 1.9 |
| 14.82 | P2 | hover | 0 mph | 359.1 |  | 1.9 |
| 16.13 | P1 | coast | 1 mph R | 359.1 |  | 1.9 |
| 16.91 | P2 | hover | 0 mph | 359.1 |  | 1.9 |
| 17.73 | P1 | coast | 0 mph | 359.1 |  | 1.9 |
| 18.47 | P2 | hover | 0 mph | 359.1 |  | 1.9 |
| 19.26 | P1 | coast | 0 mph | 359.1 |  | 1.9 |
| 20.02 | P2 | hover | 0 mph | 359.1 |  | 1.9 |
| 20.80 | P1 | coast | 0 mph | 359.1 |  | 2.0 |
| 21.55 | P2 | hover | 0 mph | 359.1 |  | 2.0 |

## Room, HUD and controls observed

### Player 1 (Driver 06)

- Status: Room connected · driving · 120 mph top speed Leave room
- HUD: 0 mph 45 mph limit Less info Hold W to go ↑ ⛳ Gate 1/5 · 74 m · lap 0 street level 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 06 8 pts · lap 0 2. 🚁 Pilot 72 🚁 70 m up · 0 pts
- Hit feed: Phoenix → you, You → Pilot 72

### Player 2 (Pilot 72)

- Status: Room connected · flying · 180 mph top speed Leave room
- HUD: 0 mph Less info 🚁 70 m up 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 06 8 pts · lap 0 2. 🚁 Pilot 72 🚁 70 m up · 0 pts
- Hit feed: Phoenix → Driver 06, Driver 06 → you

- Controls: Controls✕ Close⌨ Keyboard🎮 Controller Click a binding, then press the key you want. Escape cancels — and no key is bound to two actions, so the one that had it is swapped rather than silenced. AcceleratePedal down — also climbs while flyingWBrake / reverseBrake, then reverse once stopped — descends while flyingSSteer leftTurn the wheel leftASteer rightTurn the wheel rightDFirePaintballs — the roof turret, or the Gatling in flightSpaceJumpHop the car off the roadJTurret modeManual, nearest car, or the street’s foeTLook leftTurn the camera left in free lookQLook rightTurn the camera right in free lookELook upTip the camera toward the horizonRLook downTip the camera back to the roadFClimb / raise viewClimb while flying, or lift the camera over the street↑Descend / lower viewDescend while flying, or bring the camera back down↓ Page shortcuts: Esc closes the round result, and Shift+R puts a moved result back and unpins it. Map size How far either side of the street is in the map. Online the room takes the change at once and pulls every car inside it. 1 mi2 mi3 mi5 mi10 mi20 mi ↻ Reset keyboard to defaults

## Findings

- **warn** `drive-mp-slow-start` http://192.168.1.238:8780/drive: the room took 35499 ms for every player to join
- **warn** `drive-mp-one-way-paint` http://192.168.1.238:8780/drive: only one direction scored: the plane never painted a car

## Recommendations

Model recommendations skipped (--no-model).
