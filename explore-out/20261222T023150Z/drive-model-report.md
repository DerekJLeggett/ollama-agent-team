# Drive model player report

- Room: ws://192.168.1.238:8782
- Model: qwen3.5:4b
- Played: 27.5 s of 25 s
- Started: True
- Findings: 0 (0 error, 0 warn)

## Scores

| Player | Score |
|---|---|
| Model Driver 1 | 16 |
| Script Pilot 2 | 2 |
| Phoenix | 0 |

## Players

| # | Name | Ride | Controller | Joined | Score | Decisions | Fallbacks | Avg reply ms | Distance m |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Model Driver 1 | drive | model | True | 16 | 11 | 0 | 1147 | 48.4 |
| 2 | Script Pilot 2 | fly | script | True | 2 | 19 | 0 | None | 0.0 |

## Hits

- Model Driver 1 → Script Pilot 2
- Model Driver 1 → Script Pilot 2
- Model Driver 1 → Script Pilot 2
- Script Pilot 2 → Model Driver 1
- Model Driver 1 → Script Pilot 2
- Script Pilot 2 → Model Driver 1
- Model Driver 1 → Script Pilot 2
- Model Driver 1 → Script Pilot 2

Cross-ride hits: Model Driver 1 → Script Pilot 2, Model Driver 1 → Script Pilot 2, Model Driver 1 → Script Pilot 2, Script Pilot 2 → Model Driver 1, Model Driver 1 → Script Pilot 2, Script Pilot 2 → Model Driver 1, Model Driver 1 → Script Pilot 2, Model Driver 1 → Script Pilot 2

## Decisions

### Player 1: Model Driver 1 (drive, model)

| t s | Source | Keys | Hold ms | Reply ms | Speed mph | Distance m | Altitude m | Can hit | Model reply |
|---|---|---|---|---|---|---|---|---|---|
| 0.00 | model | w | 1400 | 1716 | 0 -> 28 | 0.0 -> 9.1 | 0 -> 0 | False | w 1400 |
| 3.17 | model | s | 1000 | 1458 | 28 -> 0 | 9.1 -> 26.8 | 0 -> 0 | False | s 1000 |
| 5.68 | model | none | 1200 | 1208 | 0 -> 0 | 26.8 -> 21.5 | 0 -> 0 | True | none 1200 |
| 8.14 | model | none | 1200 | 1041 | 0 -> 0 | 21.5 -> 26.8 | 0 -> 0 | False | none 1200 |
| 10.42 | model | none | 1200 | 1158 | 0 -> 0 | 26.8 -> 26.8 | 0 -> 0 | False | none 1200 |
| 12.84 | model | none | 1200 | 852 | 0 -> 0 | 26.8 -> 26.8 | 0 -> 0 | False | none 1200 |
| 14.94 | model | none | 1200 | 1263 | 0 -> 0 | 26.8 -> 26.8 | 0 -> 0 | False | none 1200 |
| 17.44 | model | none | 1200 | 959 | 0 -> 0 | 26.8 -> 9.3 | 0 -> 0 | True | none 1200 |
| 19.65 | model | w | 1400 | 908 | 0 -> 28 | 9.3 -> 19.9 | 0 -> 0 | False | w 1400 |
| 21.99 | model | s | 1000 | 931 | 28 -> 0 | 19.9 -> 32.7 | 0 -> 0 | False | s 1000 |
| 23.97 | model | none | 1032 | 1122 | 0 |  | 0 | False | none 1200 |

### Player 2: Script Pilot 2 (fly, script)

| t s | Source | Keys | Hold ms | Reply ms | Speed mph | Distance m | Altitude m | Can hit | Model reply |
|---|---|---|---|---|---|---|---|---|---|
| 0.00 | script | ArrowDown | 450 | 0 | 0 -> 0 | 14.2 -> 0.0 | 70 -> 59 | False | matched the script |
| 0.50 | script | ArrowDown | 2600 | 0 | 0 -> 0 | 0.0 -> 10.4 | 59 -> 12 | False | matched the script |
| 3.21 | script | none | 1600 | 0 | 0 -> 0 | 10.4 -> 26.5 | 12 -> 12 | False | matched the script |
| 4.87 | script | Space | 450 | 0 | 0 -> 0 | 26.5 -> 26.8 | 12 -> 12 | True | matched the script |
| 5.39 | script | none | 1000 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 12 | True | matched the script |
| 6.45 | script | none | 450 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 12 | True | matched the script |
| 6.95 | script | none | 1600 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 70 | True | matched the script |
| 8.59 | script | none | 300 | 0 | 0 -> 0 | 26.8 -> 26.8 | 70 -> 70 | False | matched the script |
| 8.93 | script | none | 3500 | 0 | 0 -> 0 | 26.8 -> 26.8 | 70 -> 70 | False | matched the script |
| 12.49 | script | none | 1500 | 0 | 0 -> 0 | 26.8 -> 26.8 | 70 -> 70 | False | matched the script |
| 14.03 | script | ArrowDown | 450 | 0 | 0 -> 0 | 26.8 -> 26.8 | 70 -> 59 | False | matched the script |
| 14.54 | script | ArrowDown | 2600 | 0 | 0 -> 0 | 26.8 -> 26.8 | 59 -> 12 | False | matched the script |
| 17.19 | script | none | 1600 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 12 | True | matched the script |
| 18.82 | script | Space | 450 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 12 | True | matched the script |
| 19.33 | script | none | 1000 | 0 | 0 -> 0 | 26.8 -> 26.8 | 12 -> 12 | True | matched the script |
| 20.39 | script | none | 450 | 0 | 0 -> 0 | 26.8 -> 27.2 | 12 -> 12 | True | matched the script |
| 20.88 | script | none | 1600 | 0 | 0 -> 0 | 27.2 -> 42.2 | 12 -> 12 | True | matched the script |
| 22.53 | script | none | 300 | 0 | 0 -> 0 | 42.2 -> 45.8 | 12 -> 12 | False | matched the script |
| 22.88 | script | none | 2118 | 0 | 0 |  | 12 | False | matched the script |

## Findings

- none
