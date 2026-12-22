# Drive multiplayer play report

- URL: http://192.168.1.238:8780/drive
- City: Phoenix · room free-for-all · players: 2
- Played: 36.0 s of 35 s
- Started: True in 31101 ms
- Findings: 1 (0 error, 1 warn)
- Leave test: tested=True, observed=True in 745 ms (observer scoreboard 2 -> 2)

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
| paint_feed_samples | 22 |
| paint_feed_rows_max | 5 |
| paint_feed_unique | ['Driver 11 → Phoenix', 'Driver 11 → you', 'Phoenix → Driver 11', 'Phoenix → you', 'Pilot 24 → Phoenix', 'You → Driver 11', 'You → Phoenix', 'You → Pilot 24'] |
| cross_mode_hit_samples | 32 |
| cross_mode_hits_unique | 2 |
| cross_mode_hits | ['Driver 11 → Pilot 24', 'Pilot 24 → Driver 11'] |
| cross_mode_drive_to_fly | 1 |
| cross_mode_fly_to_drive | 1 |
| joined_scores | {'Driver 11': 8, 'Pilot 24': 1} |
| max_points | 8 |
| min_separation_m | None |
| avg_separation_m | None |
| max_speed_mph | 6.0 |
| avg_speed_mph | 0.3 |
| distance_m | 41.0 |
| collisions_total | 0 |
| max_impact_mph | 0.0 |
| over_limit_samples | 0 |
| max_over_limit_mph | 0.0 |
| fps_avg_headless | 2.3 |
| leave_tested | True |
| leave_observed | True |

## Players

| Player | Name | Ride | Joined | Join ms | Max mph | Avg mph | Distance m | Collisions | Max impact mph | Score pts |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Driver 11 | drive | True | 5739 | 6.0 | 0.6 | 41.0 | 0 | 0.0 | 8 |
| 2 | Pilot 24 | fly | True | 8693 | 0.0 | 0.0 | 0.0 | 0 | 0.0 | 1 |

## Input segments

| Player | Action | Keys | ms | Speed mph | Heading change | Collisions |
|---|---|---|---|---|---|---|
| P1 | wait | none | 457 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 2610 | 0 -> 0 | +0.0 | 0 |
| P1 | accelerate | w | 1600 | 0 -> 0 | +0.0 | 0 |
| P1 | arm-turret | s+t | 473 | 0 -> 0 | +0.0 | 0 |
| P1 | brake | s | 1000 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1493 | 0 -> -6 | +0.0 | 0 |
| P1 | coast | none | 1664 | -6 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1853 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 3500 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1688 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 452 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 2600 | 0 -> 0 | +0.0 | 0 |
| P1 | accelerate | w | 1600 | 0 -> 0 | +0.0 | 0 |
| P1 | arm-turret | s+t | 450 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 457 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 2610 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1600 | 0 -> 0 | +0.0 | 0 |
| P2 | fire | Space | 473 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1000 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1493 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1664 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1853 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 3500 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1688 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 452 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 2600 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1600 | 0 -> 0 | +0.0 | 0 |
| P2 | fire | Space | 450 | 0 -> 0 | +0.0 | 0 |

## Timeline

| t s | Player | Action | Speed | Bearing | Collision | FPS |
|---|---|---|---|---|---|---|
| 0.60 | P1 | ready | 0 mph | 359.1 |  |  |
| 1.21 | P2 | ready | 0 mph | 359.1 |  |  |
| 11.69 | P1 | coast | 1 mph R | 359.1 |  | 2.4 |
| 12.35 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 12.98 | P1 | coast | 6 mph R | 359.1 |  | 2.3 |
| 13.57 | P2 | hover | 0 mph | 359.1 |  | 2.5 |
| 14.59 | P1 | coast | 0 mph | 359.1 |  | 2.5 |
| 15.23 | P2 | hover | 0 mph | 359.1 |  | 2.4 |
| 15.87 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 16.54 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 17.72 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 18.39 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 19.08 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 19.74 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 20.79 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 21.45 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 22.54 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 23.18 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 23.83 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 24.45 | P2 | hover | 0 mph | 359.1 |  | 2.4 |
| 25.51 | P1 | coast | 0 mph | 359.1 |  | 2.4 |
| 26.14 | P2 | hover | 0 mph | 359.1 |  | 2.4 |
| 26.78 | P1 | coast | 0 mph | 359.1 |  | 2.4 |
| 27.39 | P2 | hover | 0 mph | 359.1 |  | 2.4 |

## Room, HUD and controls observed

### Player 1 (Driver 11)

- Status: Room connected · driving · 120 mph top speed Leave room
- HUD: 0 mph 45 mph limit Less info Hold W to go ↑ ⛳ Gate 1/5 · 73 m · lap 0 street level 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 11 5 pts · lap 0 2. 🚁 Pilot 24 🚁 70 m up · 1 pts
- Hit feed: You → Phoenix, Pilot 24 → Phoenix, You → Pilot 24, Phoenix → you

### Player 2 (Pilot 24)

- Status: Room connected · flying · 180 mph top speed Leave room
- HUD: 0 mph Less info 🚁 70 m up 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 11 5 pts · lap 0 2. 🚁 Pilot 24 🚁 70 m up · 1 pts
- Hit feed: Driver 11 → Phoenix, You → Phoenix, You → Driver 11, Driver 11 → you, Phoenix → Driver 11

- Controls: Controls✕ Close⌨ Keyboard🎮 Controller Click a binding, then press the key you want. Escape cancels — and no key is bound to two actions, so the one that had it is swapped rather than silenced. AcceleratePedal down — also climbs while flyingWBrake / reverseBrake, then reverse once stopped — descends while flyingSSteer leftTurn the wheel leftASteer rightTurn the wheel rightDFirePaintballs — the roof turret, or the Gatling in flightSpaceJumpHop the car off the roadJTurret modeManual, nearest car, or the street’s foeTLook leftTurn the camera left in free lookQLook rightTurn the camera right in free lookELook upTip the camera toward the horizonRLook downTip the camera back to the roadFClimb / raise viewClimb while flying, or lift the camera over the street↑Descend / lower viewDescend while flying, or bring the camera back down↓ Page shortcuts: Esc closes the round result, and Shift+R puts a moved result back and unpins it. Map size How far either side of the street is in the map. Online the room takes the change at once and pulls every car inside it. 1 mi2 mi3 mi5 mi10 mi20 mi ↻ Reset keyboard to defaults

## Findings

- **warn** `drive-mp-slow-start` http://192.168.1.238:8780/drive: the room took 31101 ms for every player to join

## Recommendations

Model recommendations skipped (--no-model).
