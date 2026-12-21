from agentic_dev_team.drive_model_player import (
    DecisionRecord,
    ModelPlayerReport,
    ModelRoomReport,
    build_state_facts,
    build_system_prompt,
    choose_target,
    findings_from_model_report,
    input_from_keys,
    launch_pitch_deg,
    model_report_to_dict,
    model_report_to_markdown,
    parse_decision,
    specs_from_options,
)

START_LAT = 33.4484
START_LON = -112.0738
# 0.0001 degrees of latitude is about 11.1 m.
NORTH_20_M = START_LAT + 20.0 / 111_320.0


def _players():
    return [
        {
            "id": "p1",
            "name": "Model Driver 1",
            "mode": "drive",
            "lat": START_LAT,
            "lon": START_LON,
            "altitude": 0.0,
            "bearing": 0.0,
            "speedMph": 0.0,
            "health": 100,
            "score": 0,
            "connected": True,
        },
        {
            "id": "p2",
            "name": "Script Pilot 2",
            "mode": "fly",
            "lat": NORTH_20_M,
            "lon": START_LON,
            "altitude": 12.0,
            "bearing": 0.0,
            "speedMph": 0.0,
            "health": 100,
            "score": 0,
            "connected": True,
        },
        {
            "id": "p3",
            "name": "Model Driver 3",
            "mode": "drive",
            "lat": START_LAT,
            "lon": START_LON,
            "altitude": 0.0,
            "bearing": 0.0,
            "speedMph": 0.0,
            "health": 100,
            "score": 0,
            "connected": True,
        },
        {
            "id": "phoenix",
            "name": "Phoenix",
            "mode": "fly",
            "lat": NORTH_20_M,
            "lon": START_LON,
            "altitude": 7.0,
            "bearing": 0.0,
            "speedMph": 0.0,
            "health": 100,
            "score": 0,
            "connected": True,
            "bot": True,
        },
    ]


def _snapshot(players=None):
    return {"kind": "snapshot", "tick": 10, "players": players or _players()}


def test_parse_decision_reads_keys_and_ms() -> None:
    assert parse_decision("w 1600") == (("w",), 1600)
    assert parse_decision("s+t 450") == (("s", "t"), 450)
    assert parse_decision("`Space 450`") == (("Space",), 450)
    assert parse_decision("none 1000") == ((), 1000)
    assert parse_decision("ArrowDown 2600") == (("ArrowDown",), 2600)


def test_parse_decision_clamps_and_rejects() -> None:
    assert parse_decision("w 50", min_hold_ms=150, max_hold_ms=3000) == (("w",), 150)
    assert parse_decision("w 9000", min_hold_ms=150, max_hold_ms=3000) == (("w",), 3000)
    assert parse_decision("press the throttle") is None
    assert parse_decision("w 0") is None
    assert parse_decision("x 500") is None
    assert parse_decision("") is None
    # At most two keys are kept.
    assert parse_decision("w+a+d 500") == (("w", "a"), 500)


def test_input_from_keys_sets_room_fields() -> None:
    body = input_from_keys(("w", "a"), 123.456, auto=True)
    assert body["throttle"] is True
    assert body["steering"] == -1.0
    assert body["aim"] == 123.5
    assert body["auto"] is True
    assert body["fire"] is False
    plane = input_from_keys(("Space", "ArrowDown"), None, auto=False)
    assert plane["fire"] is True
    assert plane["lower"] is True
    assert plane["auto"] is False
    assert plane["aim"] is None


def test_launch_pitch_matches_room_reach() -> None:
    # A car's ball can arc up to a plane at 12 m that is 20 m away.
    assert launch_pitch_deg(20.0, 12.0 + 1.0 - 1.15) is not None
    # A plane's ball cannot reach a car 20 m away from 70 m up (pitch over 45).
    assert launch_pitch_deg(20.0, 1.0 - (70.0 + 1.15)) is None
    # A target at the same spot has no reachable arc.
    assert launch_pitch_deg(0.0, 0.0) is None


def test_choose_target_prefers_the_other_ride_and_skips_bots() -> None:
    target = choose_target(_snapshot(), "p1", "drive")
    assert target is not None
    assert target["id"] == "p2"  # the plane 20 m away, not the car at 0 m
    target = choose_target(_snapshot(), "p2", "fly")
    assert target is not None
    assert target["id"] == "p1"


def test_build_state_facts_reports_reach_and_hit() -> None:
    facts = build_state_facts(_snapshot(), "p1", turret_radar=True, last_action="w 1600 ms")
    assert facts is not None
    assert facts.target_name == "Script Pilot 2"
    assert facts.target_mode == "fly"
    assert facts.distance_m == 20.0
    assert facts.in_reach is True
    assert facts.can_hit is True
    text = facts.to_text()
    assert text == (
        "distance_to_target_m=20.0 speed_mph=0 altitude_m=0.0 "
        "target_altitude_m=12.0 can_hit=yes"
    )


def test_build_state_facts_marks_high_plane_out_of_reach() -> None:
    players = _players()
    players[1]["altitude"] = 70.0
    facts = build_state_facts(_snapshot(players), "p1")
    assert facts is not None
    assert facts.in_reach is True
    assert facts.can_hit is False
    assert "can_hit=no" in facts.to_text()


def test_state_line_without_target() -> None:
    snapshot = _snapshot([_players()[0]])
    facts = build_state_facts(snapshot, "p1")
    assert facts is not None
    assert facts.target_name == ""
    assert facts.to_text() == "target=none speed_mph=0 altitude_m=0.0"


def test_system_prompt_has_keys_and_rules() -> None:
    drive = build_system_prompt("drive")
    assert "You drive a car" in drive
    assert "Rule 1: if distance_to_target_m < 12 and speed_mph <= 5, reply 'w 1400'." in drive
    assert "Rule 2: if distance_to_target_m < 12 and speed_mph > 5, reply 's 1000'." in drive
    assert "Rule 5:" in drive and "'s 1000'" in drive
    assert "Reply with the line of the matching rule only." in drive
    fly = build_system_prompt("fly")
    assert "You fly a plane" in fly
    assert "Rule 1: if altitude_m > 15, reply 'ArrowDown 2600'." in fly
    assert (
        "Rule 3: if altitude_m <= 15 and distance_to_target_m <= 8 and can_hit=no, reply 'w 1200'."
        in fly
    )
    assert (
        "Rule 4: if altitude_m <= 15 and distance_to_target_m <= 38 and can_hit=yes, reply 'Space 450'."
        in fly
    )


def test_specs_from_options_defaults_and_overrides() -> None:
    specs = specs_from_options(4)
    assert [(spec.mode, spec.controller) for spec in specs] == [
        ("drive", "model"),
        ("fly", "model"),
        ("drive", "model"),
        ("fly", "model"),
    ]
    assert specs[0].name == "Model Driver 1"
    assert specs[1].name == "Model Pilot 2"
    chosen = specs_from_options(
        2,
        modes=["fly", "drive"],
        controllers=["script", "model"],
        names=["Alpha", "Bravo"],
    )
    assert [(s.name, s.mode, s.controller) for s in chosen] == [
        ("Alpha", "fly", "script"),
        ("Bravo", "drive", "model"),
    ]


def test_report_findings_and_markdown() -> None:
    room = ModelRoomReport(
        room_url="ws://room",
        requested_seconds=20.0,
        played_seconds=19.5,
        started=True,
        model="qwen3.5:4b",
        scores={"Model Driver 1": 0, "Script Pilot 2": 0},
    )
    driver = ModelPlayerReport(
        index=0,
        name="Model Driver 1",
        mode="drive",
        controller="model",
        joined=True,
        scores={"Model Driver 1": 0, "Script Pilot 2": 0},
        decisions=[
            DecisionRecord(
                t_ms=1200,
                keys="w",
                hold_ms=1400,
                source="fallback",
                reply="press the throttle",
                error="invalid reply: 'press the throttle'",
                speed_mph_before=0.0,
                speed_mph_after=28.0,
                distance_m_before=0.0,
                distance_m_after=8.8,
                altitude_m_before=0.0,
                altitude_m_after=0.0,
                can_hit_before=False,
                state_text="YOUR RIDE: car (drive)",
            )
        ],
        metrics={"decisions": 1, "fallback_count": 1, "avg_latency_ms": 900},
    )
    pilot = ModelPlayerReport(
        index=1,
        name="Script Pilot 2",
        mode="fly",
        controller="script",
        joined=True,
        metrics={"decisions": 1, "fallback_count": 0},
    )
    room.players = [driver, pilot]
    room.findings = findings_from_model_report(room)
    kinds = {finding.kind for finding in room.findings}
    assert "drive-model-fallback" in kinds
    assert "drive-model-no-cross-mode-hits" in kinds
    assert "drive-model-no-points" in kinds
    markdown = model_report_to_markdown(room)
    assert "# Drive model player report" in markdown
    assert "| Model Driver 1 | 0 |" in markdown
    assert "| 1.20 | fallback | w | 1400 |" in markdown
    data = model_report_to_dict(room)
    assert data["metrics"] == room.metrics
    assert data["players"][0]["decisions"][0]["keys"] == "w"


def test_unjoined_player_is_an_error() -> None:
    room = ModelRoomReport(room_url="ws://room", requested_seconds=5.0, started=False)
    room.players = [
        ModelPlayerReport(
            index=0,
            name="Model Driver 1",
            mode="drive",
            controller="model",
            joined=False,
            error="connection refused",
        )
    ]
    room.findings = findings_from_model_report(room)
    assert [f.kind for f in room.findings] == ["drive-model-not-joined"]
    assert room.findings[0].severity == "error"
