# Street drive: play recommendations

Date: 2026-12-21. Written after two live sessions on the Phoenix free-for-all room
(`http://192.168.1.238:8780/drive`, room websocket `ws://192.168.1.238:8782`).

## Sessions

| # | How it played | Players | Length | Report |
|---|---|---|---|---|
| 1 | Browser, real key presses, screenshots | 2: 1 car, 1 plane | 30.8 s | `%TEMP%\thedorey-explore\play-runs\20261221T214051Z\drive-multiplayer-report.md` |
| 2 | Websocket, local model `qwen3.5:4b` chose each move | 4: 2 cars, 2 planes | 32.4 s | `%TEMP%\thedorey-explore\model-runs\20261221T215027Z\drive-model-report.md` |
| 3 | Same as 2, after the fly-rule fix | 4: 2 cars, 2 planes | 32.7 s | `%TEMP%\thedorey-explore\model-runs\20261221T220301Z\drive-model-report.md` |

What the sessions showed:

- **Browser session:** 2/2 joined, HUD ready in 22.9 s. The headless browser ran at
  3.1 fps, so the scripted car moved only 51 m (max 7 mph) and the plane did not
  move. No player scored. The Phoenix hit both idle players within the 30 s
  ("Phoenix → you", "Phoenix → Pilot 34", "Phoenix → Driver 36").
- **Model session:** 4/4 joined, 0 fallbacks, 0 findings. Scores: Model Driver 1
  **59**, Model Driver 2 **8**, Model Pilot 3 **0**, Model Pilot 4 **0**, Phoenix
  **0**. 43 hits in total. Model Driver 1 made 25 of them: 13 on the other car, 6
  on each pilot. The Phoenix made 15 hits (11 on Driver 1, 4 on Driver 2). Both
  pilots moved 0 m and fired 0 shots. Average model reply was 2.1–2.4 s (max
  3.4 s), against 0.86 s with 2 model players earlier.
- **Model session rerun (3):** scores Model Driver 1 **47**, Model Driver 2 **9**,
  Model Pilot 3 **2**, Model Pilot 4 **0**, Phoenix **0**. 23 hits (11 cross-ride).
  Pilot 3 moved 49.6 m, fired 3 shots and made 2 hits after the new fly rule.
  Pilot 4 moved 134.1 m, overshot its target to 102 m and never fired: the fly
  rules still have no steering rule.

## Recommendations

Most important first. Items 1 and 2 are applied in `dorey-htpc` now (local, not
committed, not deployed).

1. **Say "out of range" instead of "LOCK" when the ball cannot reach the target.**
   *Applied.* Evidence: the car's HUD said
   "LOCK — Pilot 34, plane, 6 o'clock, 17 degrees up, 40 metres" while the plane
   was 40 m flat and 12 m up: past the 38 m reach. A plane at its start height of
   70 m is out of reach from the road by design (`FLY_START_ALT_M`,
   `a_plane_at_cruising_height_is_out_of_reach_of_the_road` in
   `frontend/src-tauri/src/multiplayer.rs`).
   Change: `frontend/src/app/services/battle-assistant.util.ts` now has
   `paintballReach()` (the same arc as `multiplayer::launch_pitch_deg`, constants
   `SHOT_RANGE_M = 38`, `SHOT_SPEED_MPS = 60`, `SHOT_GRAVITY_MPS2 = 9.81`,
   `MUZZLE_HEIGHT_M = 1.15`, 45° limit), `AssistantContact.inReach`, and
   `lockLabel()`. `battle-voice.service.ts` shows `OUT OF RANGE — <line>` (tone
   `warn`) and speaks "Out of range." when the arc does not exist, else
   `LOCK — <line>`. The car's radar header shows `Radar · lock`,
   `Radar · out of range`, or `Radar · scan`, and the blips use the same reach
   rule (`drive.component.ts`, `drive.component.html`).
2. **Label the plane's height on the scoreboard.** *Applied.* Evidence: a scoreboard
   row read "🚁 12 m · 0 pts" (its altitude). At the same time the turret said
   "40 metres" and the world label said "17 m" for the same plane.
   Change: `flightHeight()` in `drive.component.ts` now returns `12 m up`, so the
   row reads "🚁 12 m up · 0 pts".
3. **Tell the plane when it is too close or too steep to hit.** *Applied.* In the
   first 4-player session both pilots hovered at 12 m right above a car (flat
   distance 0–2.6 m). `can_hit` was "no" in every decision: the arc needs more
   than 0.5 m and 45° or less, and 2.6 m flat at 12 m up is about 77°. The pilots
   never fired and were painted 6 times each.
   Change: `paintballReachText()` in `battle-assistant.util.ts` now says why no
   shot can land: `out of range` (past 38 m) or `too steep` (on top of the target,
   or higher than a 45° lob). The car's radar header shows `Radar · lock`,
   `Radar · out of range` or `Radar · too steep`. A plane has no turret lock, so
   its target row now names the nearest contact inside its 9° forward aim cone
   (`multiplayer::AIM_CONE_DEG`) as `Target · lock`, `Target · too steep` or
   `Target · out of range` (`drive.component.ts`, `drive.component.html`). The
   lock alert and the spoken line use the same reason (`TOO STEEP — …`).
   Not done: a short-range hit for a target just below the plane's nose.
4. **Start same-ride players apart, and give the second plane its own opening
   move.** *Model rule applied.* Two cars and two planes started at the same
   point. The model's fly rules (`FLY_RULES`, Rule 4 in `drive_model_player.py`)
   held `none 1000` when `can_hit=no`, so both planes stayed over the cars for the
   whole session. Now Rule 3 of `FLY_RULES` says: if altitude ≤ 15, distance ≤ 8
   and `can_hit=no`, hold `w 1200`; the old hold rule is Rule 5. In the rerun,
   Pilot 3 moved off, fired 3 shots and scored 2 points. Pilot 4 still missed:
   after it passed its target, the distance grew to 102 m and it kept flying
   straight `w 1200`, because the fly rules have no steering rule. Next step:
   give the state the target's bearing off the nose and add a "turn toward the
   target" rule. In the room, a small start offset for same-ride players would
   also stop a plane landing on top of its target.
5. **Keep mixed free-for-all scoring fair.** Driver 1 scored 59, with 25 hits: 13
   on the other car and 6 on each pilot. Both pilots scored 0. Most points came
   from the car's roof turret radar (`AUTO · CARS`), which locks the nearest car
   first and fires by itself. Suggest 2 points for cross-ride paint and 1 for
   same-ride paint (or a radar mode that picks the aimed ride), and show the
   ride split on the scoreboard.
6. **The Phoenix hits hard but earns 0 points.** The boss made 15 hits in 32 s
   (more than any player) on the two cars; both drivers still scored 59 and 8.
   In the idle browser session it painted both players within 30 s of joining.
   Suggest showing the Phoenix's hits or score, giving it a slower rhythm, and a
   short start shield for a player who has not moved yet.
7. **Drop a player who left at once.** `GRACE = 15 s` in `multiplayer.rs`: a player
   who leaves or disconnects stays on the other scoreboard and can still be
   painted for up to 15 s. An earlier hit feed still named "Model Driver 1" from
   the run before, and the leave test's observer scoreboard stayed at 2 players
   after the leave. Suggest a "left" mark at once, no scoring hits on a ghost,
   and removal from the board in about 2 s.
8. **Do not share one Ollama instance between four model players.** Average reply
   time rose from 0.86 s (2 players) to 2.1–2.4 s (4 players, max 3.4 s), so each
   player got only 8–9 decisions in 32 s. Use a second Ollama host, or stagger
   the calls.
9. **Declutter the play view.** From the screenshots: the site header and the
   bottom bar with 10 buttons stay visible during play; the weather shows twice
   (button and popup); the long AZ 511 alert covers the gate line; the
   scoreboard overlaps the minimap. Suggest a clean room layout with only speed,
   turret, health, scoreboard and minimap.
10. **Make joining faster.** The browser needed 22.9 s from opening the page to a
    playable HUD (join after load: 2.3 s and 5.3 s). A direct "Join room" link or
    a remembered city would help. This time is from a headless browser, so check
    it on a real GPU.

## Checks run

- `npx vitest run src/app/services/battle-assistant.spec.ts` in
  `dorey-htpc/frontend`: **14 passed** (includes the out-of-range and too-steep
  cases).
- `npx tsc -p tsconfig.app.json --noEmit`: passed.
- `npx ng build --configuration development`: passed.
- `.venv/Scripts/python.exe -m pytest -q tests/test_drive_model_player.py` in
  `ollama-agent-team`: **12 passed** (includes the new fly rules).
- `npx ng test --watch=false --include=src/app/services/battle-assistant.spec.ts`
  fails on an old error in `src/app/services/az511.util.spec.ts:605`
  (`Property 'source' does not exist on type 'LayerSpecification'`), a file this
  change did not touch.

## Limits

- The browser session ran headless at about 3 fps; its scripted player is weak
  and is not a full-speed human player. The websocket model player is the better
  play tester.
- No real GPU, sound, or more than four players were tested.
- The two `dorey-htpc` fixes are local only: no commit, no push, no deploy to
  `minime`.
