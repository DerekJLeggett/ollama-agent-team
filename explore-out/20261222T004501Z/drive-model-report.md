# Drive model player report

- Room: ws://192.168.1.238:8782
- Model: qwen3.5:4b
- Played: 25.9 s of 25 s
- Started: True
- Findings: 3 (0 error, 3 warn)

## Scores

| Player | Score |
|---|---|
| Script Pilot 2 | 0 |
| Model Driver 1 | 0 |
| Phoenix | 0 |

## Players

| # | Name | Ride | Controller | Joined | Score | Decisions | Fallbacks | Avg reply ms | Distance m |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Model Driver 1 | drive | model | True | 0 | 3 | 3 | 8009 | 0.0 |
| 2 | Script Pilot 2 | fly | script | True | 0 | 19 | 0 | None | 0.0 |

## Hits

- none

## Decisions

### Player 1: Model Driver 1 (drive, model)

| t s | Source | Keys | Hold ms | Reply ms | Speed mph | Distance m | Altitude m | Can hit | Model reply |
|---|---|---|---|---|---|---|---|---|---|
| 0.14 | fallback | none | 450 | 8014 | 0 -> 0 | 0.0 -> 0.0 | 0 -> 0 | False | timed out |
| 8.64 | fallback | none | 450 | 8004 | 0 -> 0 | 0.0 -> 0.0 | 0 -> 0 | False | timed out |
| 17.14 | fallback | none | 450 | 8010 | 0 |  | 0 | False | timed out |

### Player 2: Script Pilot 2 (fly, script)

| t s | Source | Keys | Hold ms | Reply ms | Speed mph | Distance m | Altitude m | Can hit | Model reply |
|---|---|---|---|---|---|---|---|---|---|
| 0.00 | script | ArrowDown | 450 | 0 | 0 -> 0 | 78.7 -> 0.0 | 70 -> 59 | False | matched the script |
| 0.49 | script | ArrowDown | 2600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 59 -> 12 | False | matched the script |
| 3.14 | script | none | 1600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 4.78 | script | Space | 450 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 5.29 | script | none | 1000 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 6.33 | script | none | 450 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 6.84 | script | none | 1600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 8.48 | script | none | 300 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 8.83 | script | none | 3500 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 12.38 | script | none | 1500 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 13.93 | script | ArrowDown | 450 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 14.44 | script | ArrowDown | 2600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 17.09 | script | none | 1600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 18.73 | script | Space | 450 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 19.23 | script | none | 1000 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 20.28 | script | none | 450 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 20.79 | script | none | 1600 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 22.44 | script | none | 300 | 0 | 0 -> 0 | 0.0 -> 0.0 | 12 -> 12 | False | matched the script |
| 22.78 | script | none | 2216 | 0 | 0 |  | 12 | False | matched the script |

## Findings

- **warn** `drive-model-fallback` ws://192.168.1.238:8782: player 1 (Model Driver 1) used the safe wait on 3 of 3 decisions
- **warn** `drive-model-no-cross-mode-hits` ws://192.168.1.238:8782: no hit painted a Pilot and a Driver against each other
- **warn** `drive-model-no-points` ws://192.168.1.238:8782: nobody scored a point in the room
