from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.drive_agent import DriveSample, DriveSegment
from agentic_dev_team.drive_multiplayer import (
    MultiplayerPlayerReport,
    MultiplayerReport,
    findings_from_multiplayer_report,
    multiplayer_report_to_dict,
    multiplayer_report_to_markdown,
    player_name_from_row,
    recommend_drive_multiplayer,
    summarize_multiplayer,
)
from agentic_dev_team.explore import Finding


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "1. Show a room code."


def _config() -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(
            base_url="http://localhost:11434",
            models={"explorer": "qwen3.5:4b"},
        ),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            test_commands=[],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )


def _sample(**overrides) -> DriveSample:
    data = dict(
        t_ms=0,
        action="ready",
        speed_mph=0.0,
        speed_text="0 mph",
        bearing=0.0,
        altitude_m=0.0,
        slip_deg=0.0,
        lat=33.4484,
        lon=-112.0738,
        fps=10.0,
        self_name="1. \U0001f451 Driver 10",
        scoreboard_names=["1. \U0001f451 Driver 10", "2. Driver 91"],
        paint_feed=[],
        status_text="Room connected \u00b7 driving \u00b7 120 mph top speed Leave room",
    )
    data.update(overrides)
    return DriveSample(**data)


def _player(index: int, **overrides) -> MultiplayerPlayerReport:
    data = dict(
        index=index,
        name=f"Driver {10 if index == 0 else 91}",
        joined=True,
        join_ms=900,
        status_text="Room connected \u00b7 driving \u00b7 120 mph top speed Leave room",
        hud_text="25 mph",
        scoreboard_text="Free for all \u00b7 2 players 1. Driver 10 0 pts 2. Driver 91 0 pts",
        samples=[
            _sample(t_ms=0, self_name="1. \U0001f451 Driver 10" if index == 0 else "2. Driver 91"),
            _sample(
                t_ms=1000,
                speed_mph=25.0,
                speed_text="25 mph",
                bearing=10.0,
                lat=33.4486 if index == 0 else 33.4487,
                lon=-112.0737,
                action="accelerate",
                self_name="1. \U0001f451 Driver 10" if index == 0 else "2. Driver 91",
                paint_feed=["Driver 10 \u2192 Driver 91"] if index == 1 else [],
            ),
        ],
        segments=[
            DriveSegment("accelerate", "w", 1000, 0.0, 25.0, 10.0, 0.0, 0.0, 0),
            DriveSegment("fire", "Space", 350, 25.0, 25.0, 0.0, 0.0, 0.0, 0),
        ],
        metrics={
            "max_speed_mph": 25.0,
            "avg_speed_mph": 12.5,
            "distance_m": 20.0 if index == 0 else 22.0,
            "collision_samples": 0,
            "max_impact_mph": 0.0,
            "over_limit_samples": 0,
            "max_over_limit_mph": 0.0,
            "action_notes": [],
        },
    )
    data.update(overrides)
    return MultiplayerPlayerReport(**data)


def _report(**overrides) -> MultiplayerReport:
    players = [_player(0), _player(1)]
    data = dict(
        start_url="http://box:8780/drive",
        city="Phoenix",
        player_count=2,
        requested_seconds=40.0,
        played_seconds=40.0,
        started=True,
        start_ms=5000,
        players=players,
        leave_tested=True,
        leave_observed=True,
        leave_ms=800,
        leave_detail="observer scoreboard 2 -> 1",
        metrics=summarize_multiplayer(players, leave_tested=True, leave_observed=True),
        findings=[],
    )
    data.update(overrides)
    return MultiplayerReport(**data)


def test_player_name_from_row_strips_index_and_badges() -> None:
    assert player_name_from_row("1. \U0001f451 Driver 10") == "Driver 10"
    assert player_name_from_row("2. bot Driver 91") == "Driver 91"
    assert player_name_from_row("  3. \U0001f681 Flyer  " ) == "Flyer"


def test_summarize_multiplayer_reads_room_state_and_separation() -> None:
    metrics = summarize_multiplayer(
        [_player(0), _player(1)], leave_tested=True, leave_observed=True
    )

    assert metrics["players"] == 2
    assert metrics["players_joined"] == 2
    assert metrics["scoreboard_max_players"] == 2
    assert metrics["others_seen_min"] == 1
    assert metrics["others_seen_max"] == 1
    assert metrics["paint_fired"] is True
    assert metrics["paint_feed_rows_max"] == 1
    assert metrics["paint_feed_unique"] == ["Driver 10 \u2192 Driver 91"]
    assert metrics["min_separation_m"] is not None and metrics["min_separation_m"] >= 0
    assert metrics["avg_separation_m"] is not None and metrics["avg_separation_m"] > 0
    assert metrics["distance_m"] == 42.0
    assert metrics["collisions_total"] == 0
    assert metrics["leave_observed"] is True


def test_multiplayer_findings_cover_join_visibility_movement_and_leave() -> None:
    report = _report(
        metrics={
            "scoreboard_max_players": 1,
            "others_seen_min": 0,
            "paint_fired": False,
        },
        leave_tested=True,
        leave_observed=False,
    )
    kinds = [finding.kind for finding in findings_from_multiplayer_report(report)]
    assert "drive-mp-players-missing" in kinds
    assert "drive-mp-peer-not-seen" in kinds
    assert "drive-mp-leave-not-reflected" in kinds

    stuck = _report(
        players=[_player(0), _player(1, joined=False, error="join button was not available")],
        metrics={"scoreboard_max_players": 1, "others_seen_min": 0, "paint_fired": False},
    )
    stuck_kinds = [finding.kind for finding in findings_from_multiplayer_report(stuck)]
    assert "drive-mp-join-failed" in stuck_kinds


def test_multiplayer_findings_for_clean_room_are_empty() -> None:
    report = _report()

    assert findings_from_multiplayer_report(report) == []


def test_multiplayer_prompt_includes_room_facts_and_rules() -> None:
    report = _report(
        findings=[Finding("warn", "drive-mp-no-movement", "http://box:8780/drive", "stuck")]
    )
    router = FakeRouter()

    answer = recommend_drive_multiplayer(_config(), report, router=router)

    assert answer.startswith("1.")
    role, prompt = router.calls[0]
    assert role == "explorer"
    assert "MULTIPLAYER" in prompt
    assert "multiplayer free-for-all room" in prompt
    assert "city Phoenix" in prompt
    assert "software rendering" in prompt
    assert "Driver 10" in prompt
    assert "drive-mp-no-movement" in prompt


def test_multiplayer_markdown_and_dict_include_players_and_advice() -> None:
    report = _report(
        screenshots=[
            {
                "label": "Player 1 start",
                "name": "drive-mp-p1-01-start.png",
                "path": "/tmp/out/screens/drive-mp-p1-01-start.png",
            }
        ]
    )

    markdown = multiplayer_report_to_markdown(report, "1. Show a room code.")
    payload = multiplayer_report_to_dict(report, "1. Show a room code.")

    assert "# Drive multiplayer play report" in markdown
    assert "| players_joined | 2 |" in markdown
    assert "| 1 | Driver 10 | True |" in markdown
    assert "| P1 | accelerate | w |" in markdown
    assert "Room connected" in markdown
    assert "![Player 1 start](screens/drive-mp-p1-01-start.png)" in markdown
    assert "## Recommendations" in markdown
    assert payload["report"]["players"][0]["joined"] is True
    assert payload["recommendations"] == "1. Show a room code."
