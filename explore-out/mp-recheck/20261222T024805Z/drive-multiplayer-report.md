# Drive multiplayer play report

- URL: http://192.168.1.238:8780/drive
- City: Phoenix · room free-for-all · players: 2
- Played: 35.2 s of 35 s
- Started: True in 30971 ms
- Findings: 3 (0 error, 3 warn)
- Leave test: tested=True, observed=True in 871 ms (observer scoreboard 2 -> 2)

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
| paint_feed_samples | 24 |
| paint_feed_rows_max | 1 |
| paint_feed_unique | ['Phoenix → Driver 23', 'Phoenix → you'] |
| cross_mode_hit_samples | 0 |
| cross_mode_hits_unique | 0 |
| cross_mode_hits | [] |
| cross_mode_drive_to_fly | 0 |
| cross_mode_fly_to_drive | 0 |
| joined_scores | {'Driver 23': 0, 'Pilot 07': 0} |
| max_points | 0 |
| min_separation_m | None |
| avg_separation_m | None |
| max_speed_mph | 10.0 |
| avg_speed_mph | 0.5 |
| distance_m | 70.2 |
| collisions_total | 0 |
| max_impact_mph | 0.0 |
| over_limit_samples | 0 |
| max_over_limit_mph | 0.0 |
| fps_avg_headless | 2.2 |
| leave_tested | True |
| leave_observed | True |

## Players

| Player | Name | Ride | Joined | Join ms | Max mph | Avg mph | Distance m | Collisions | Max impact mph | Score pts |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Driver 23 | drive | True | 2923 | 10.0 | 1.0 | 70.2 | 0 | 0.0 | 0 |
| 2 | Pilot 07 | fly | True | 7479 | 0.0 | 0.0 | 0.0 | 0 | 0.0 | 0 |

## Input segments

| Player | Action | Keys | ms | Speed mph | Heading change | Collisions |
|---|---|---|---|---|---|---|
| P1 | wait | none | 451 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 2600 | 0 -> 0 | +0.0 | 0 |
| P1 | accelerate | w | 1602 | 0 -> 0 | +0.0 | 0 |
| P1 | arm-turret | s+t | 450 | 0 -> 0 | +0.0 | 0 |
| P1 | brake | s | 1000 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1580 | 0 -> -10 | +0.0 | 0 |
| P1 | coast | none | 1796 | -10 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1785 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 3550 | 0 -> 0 | +0.0 | 0 |
| P1 | coast | none | 1819 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 450 | 0 -> 0 | +0.0 | 0 |
| P1 | wait | none | 2600 | 0 -> 0 | +0.0 | 0 |
| P1 | accelerate | w | 1601 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 451 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 2600 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1602 | 0 -> 0 | +0.0 | 0 |
| P2 | fire | Space | 450 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1000 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1580 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1796 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1785 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 3550 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1819 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 450 | 0 -> 0 | +0.0 | 0 |
| P2 | descend | ArrowDown | 2600 | 0 -> 0 | +0.0 | 0 |
| P2 | hover | none | 1601 | 0 -> 0 | +0.0 | 0 |

## Timeline

| t s | Player | Action | Speed | Bearing | Collision | FPS |
|---|---|---|---|---|---|---|
| 0.64 | P1 | ready | 0 mph | 359.1 |  |  |
| 1.29 | P2 | ready | 0 mph | 359.1 |  |  |
| 12.47 | P1 | coast | 2 mph R | 359.1 |  | 2.4 |
| 13.14 | P2 | hover | 0 mph | 359.1 |  | 2.4 |
| 13.82 | P1 | coast | 10 mph R | 359.1 |  | 2.2 |
| 14.49 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 15.62 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 16.28 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 16.98 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 17.65 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 18.75 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 19.43 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 20.11 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 20.77 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 21.89 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 22.55 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 23.66 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 24.32 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 24.99 | P1 | coast | 0 mph | 359.1 |  | 2.3 |
| 25.64 | P2 | hover | 0 mph | 359.1 |  | 2.3 |
| 26.78 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 27.46 | P2 | hover | 0 mph | 359.1 |  | 2.2 |
| 28.14 | P1 | coast | 0 mph | 359.1 |  | 2.2 |
| 28.80 | P2 | hover | 0 mph | 359.1 |  | 2.3 |

## Room, HUD and controls observed

### Player 1 (Driver 23)

- Status: Room connected · driving · 120 mph top speed Leave room
- HUD: 0 mph 45 mph limit Less info Hold W to go ↑ ⛳ Gate 1/5 · 55 m · lap 0 street level 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 23 0 pts · lap 0 2. 🚁 Pilot 07 🚁 12 m up · 0 pts
- Hit feed: Phoenix → you

### Player 2 (Pilot 07)

- Status: Room connected · flying · 180 mph top speed Leave room
- HUD: 0 mph Less info 🚁 12 m up 5 mi map ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390
- Scoreboard: Free for all · 2 players 1. 👑 Driver 23 0 pts · lap 0 2. 🚁 Pilot 07 🚁 12 m up · 0 pts
- Hit feed: Phoenix → Driver 23

- Controls: Controls✕ Close⌨ Keyboard🎮 Controller Click a binding, then press the key you want. Escape cancels — and no key is bound to two actions, so the one that had it is swapped rather than silenced. AcceleratePedal down — also climbs while flyingWBrake / reverseBrake, then reverse once stopped — descends while flyingSSteer leftTurn the wheel leftASteer rightTurn the wheel rightDFirePaintballs — the roof turret, or the Gatling in flightSpaceJumpHop the car off the roadJTurret modeManual, nearest car, or the street’s foeTLook leftTurn the camera left in free lookQLook rightTurn the camera right in free lookELook upTip the camera toward the horizonRLook downTip the camera back to the roadFClimb / raise viewClimb while flying, or lift the camera over the street↑Descend / lower viewDescend while flying, or bring the camera back down↓ Page shortcuts: Esc closes the round result, and Shift+R puts a moved result back and unpins it. Map size How far either side of the street is in the map. Online the room takes the change at once and pulls every car inside it. 1 mi2 mi3 mi5 mi10 mi20 mi ↻ Reset keyboard to defaults

## Findings

- **warn** `drive-mp-slow-start` http://192.168.1.238:8780/drive: the room took 30971 ms for every player to join
- **warn** `drive-mp-no-cross-mode-hits` http://192.168.1.238:8780/drive: flying and driving players did not paint each other in this session
- **warn** `drive-mp-no-points` http://192.168.1.238:8780/drive: no player scored a point in the mixed room

## Recommendations

Model recommendations skipped (--no-model).
