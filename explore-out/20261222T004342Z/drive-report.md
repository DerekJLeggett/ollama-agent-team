# Drive game play report

- URL: http://192.168.1.238:8780/drive
- City: Phoenix (drive)
- Played: 20.6 s of 20 s
- Started: True in 7117 ms
- Findings: 0 (0 error, 0 warn)

## Gameplay metrics

| Metric | Value |
|---|---|
| samples | 35 |
| duration_s | 20.4 |
| max_speed_mph | 80.0 |
| avg_speed_mph | 39.1 |
| moving_fraction | 0.97 |
| distance_m | 191.1 |
| heading_change_deg | 59.2 |
| altitude_min_m | 0 |
| altitude_max_m | 12 |
| altitude_gain_m | 12 |
| max_slip_deg | 14.2 |
| collision_samples | 0 |
| collision_kinds | [] |
| over_limit_samples | 10 |
| max_over_limit_mph | 35 |
| max_impact_mph | 0.0 |
| action_notes | ['Hop!', 'Paintball fired'] |
| segments | 11 |
| fps_avg_headless | 7.1 |

## Input segments

| Action | Keys | ms | Speed mph | Heading change | Altitude m | Collisions |
|---|---|---|---|---|---|---|
| accelerate | w | 3077 | 0 -> 48 | +0.0 | 0 -> 0 | 0 |
| raise-view | ArrowUp | 1019 | 48 -> 50 | +0.0 | 0 -> 9.6 | 0 |
| steer-left | w+a | 1431 | 50 -> 60 | -14.7 | 9.6 -> 12 | 0 |
| steer-right | w+d | 2415 | 60 -> 80 | +24.1 | 12 -> 12 | 0 |
| brake | s | 1742 | 80 -> 40 | +8.0 | 12 -> 12 | 0 |
| coast | none | 554 | 40 -> 32 | +0.0 | 12 -> 12 | 0 |
| accelerate | w | 2767 | 32 -> 14 | +0.0 | 12 -> 12 | 0 |
| cruise | w | 2220 | 14 -> 33 | +0.0 | 12 -> 12 | 0 |
| jump | j | 549 | 33 -> 35 | +0.0 | 12 -> 12 | 0 |
| fire | Space | 440 | 35 -> 35 | +0.0 | 12 -> 12 | 0 |
| steer-left | w+a | 1201 | 35 -> 35 | +0.0 | 12 -> 12 | 0 |

## Timeline

| t s | Action | Speed | Bearing | Altitude m | Collision | FPS |
|---|---|---|---|---|---|---|
| 0.23 | ready | 0 mph | 359.1 | 0 |  |  |
| 0.72 | accelerate | 5 mph | 359.1 | 0 |  | 12.1 |
| 1.09 | accelerate | 13 mph | 359.1 | 0 |  | 10.8 |
| 1.51 | accelerate | 19 mph | 359.1 | 0 |  | 12.0 |
| 1.92 | accelerate | 29 mph | 359.1 | 0 |  | 12.3 |
| 2.29 | accelerate | 36 mph | 359.1 | 0 |  | 13.2 |
| 2.77 | accelerate | 43 mph | 359.1 | 0 |  | 10.4 |
| 3.39 | accelerate | 48 mph | 359.1 | 0 |  | 6.6 |
| 4.31 | raise-view | 51 mph | 359.1 | 4.8 |  | 5.4 |
| 4.76 | raise-view | 50 mph | 359.1 | 9.6 |  | 4.5 |
| 5.51 | steer-left | 53 mph | 357 | 12 |  | 6.7 |
| 6.02 | steer-left | 58 mph | 349.6 | 12 |  | 5.9 |
| 6.47 | steer-left | 60 mph | 344.4 | 12 |  | 6.5 |
| 7.36 | steer-right | 64 mph | 338.2 | 12 |  | 6.8 |
| 7.95 | steer-right | 70 mph | 345.4 | 12 |  | 6.9 |
| 8.38 | steer-right | 75 mph | 354.9 | 12 |  | 6.8 |
| 8.82 | steer-right | 78 mph | 1.7 | 12 |  | 6.9 |
| 9.26 | steer-right | 80 mph | 8.5 | 12 |  | 6.8 |
| 10.14 | brake | 71 mph | 16.5 | 12 |  | 6.8 |
| 10.58 | brake | 61 mph | 16.5 | 12 |  | 6.9 |
| 11.03 | brake | 50 mph | 16.5 | 12 |  | 6.7 |
| 11.43 | brake | 40 mph | 16.5 | 12 |  | 7.4 |
| 12.12 | coast | 32 mph | 16.5 | 12 |  | 7.3 |
| 12.73 | accelerate | 2 mph | 16.5 | 12 |  | 6.5 |
| 13.20 | accelerate | 6 mph | 16.5 | 12 |  | 6.4 |
| 13.71 | accelerate | 11 mph | 16.5 | 12 |  | 5.9 |
| 15.03 | accelerate | 14 mph | 16.5 | 12 |  | 2.3 |
| 15.85 | cruise | 20 mph | 16.5 | 12 |  | 4.9 |
| 16.42 | cruise | 25 mph | 16.5 | 12 |  | 5.2 |
| 17.01 | cruise | 30 mph | 16.5 | 12 |  | 5.1 |
| 17.40 | cruise | 33 mph | 16.5 | 12 |  | 5.2 |
| 18.29 | jump | 35 mph | 16.5 | 12 |  | 5.6 |
| 18.89 | fire | 35 mph | 16.5 | 12 |  | 6.7 |
| 19.66 | steer-left | 35 mph | 16.5 | 12 |  | 6.6 |
| 20.38 | steer-left | 35 mph | 16.5 | 12 |  | 5.5 |

## HUD and controls observed

- HUD: 0.12 mi driven · free roaming 35 mph 45 mph limit Less info 🚗 4.6 m car · 9.2 m street 12 m up 5 mi map 🟠 busy traffic · 13 vehicles nearby AZ 511 · 177 incidents within 3 km · nearest on 1ST ST · 12 PM on a Monday ⚠ AZ 511 alert · Apache, Cochise, Coconino +12 more SR 89A closed between between approximately mileposts 387-390 Solo score 273 pts ⏱ 0:19.2 · best no best yet ×3 LANDING 60 places · 36 parkings · 12 restaurants · 6 banks 4 greens north · 33.4501° N, 112.0738° W North Central Avenue
- Controls: Controls✕ Close⌨ Keyboard🎮 Controller Click a binding, then press the key you want. Escape cancels — and no key is bound to two actions, so the one that had it is swapped rather than silenced. AcceleratePedal down — also climbs while flyingWBrake / reverseBrake, then reverse once stopped — descends while flyingSSteer leftTurn the wheel leftASteer rightTurn the wheel rightDFirePaintballs — the roof turret, or the Gatling in flightSpaceJumpHop the car off the roadJTurret modeManual, nearest car, or the street’s foeTLook leftTurn the camera left in free lookQLook rightTurn the camera right in free lookELook upTip the camera toward the horizonRLook downTip the camera back to the roadFClimb / raise viewClimb while flying, or lift the camera over the street↑Descend / lower viewDescend while flying, or bring the camera back down↓ Page shortcuts: Esc closes the round result, and Shift+R puts a moved result back and unpins it. Map size How far either side of the street is in the map. Online the room takes the change at once and pulls every car inside it. 1 mi2 mi3 mi5 mi10 mi20 mi ↻ Reset keyboard to defaults

## Findings

- none

## Recommendations

Model recommendations skipped (--no-model).
