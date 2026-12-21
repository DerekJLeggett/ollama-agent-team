from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.drive_agent import (
    DriveReport,
    DriveSample,
    DriveSegment,
    angle_delta,
    compare_drive_reports,
    findings_from_report,
    parse_speed_mph,
    recommend_drive,
    report_to_dict,
    report_to_markdown,
    summarize_samples,
)
from agentic_dev_team.explore import Finding


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "1. Add a minimap."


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
    )
    data.update(overrides)
    return DriveSample(**data)


def _report(**overrides) -> DriveReport:
    samples = [
        _sample(t_ms=0, speed_mph=0.0, bearing=0.0),
        _sample(t_ms=1000, action="accelerate", speed_mph=20.0, bearing=0.0, lat=33.44858, altitude_m=2.0),
        _sample(t_ms=2000, action="steer-left", speed_mph=30.0, bearing=30.0, lat=33.44876, altitude_m=4.0, slip_deg=5.0, over_limit_mph=5.0, action_note="Paintball fired"),
        _sample(t_ms=3000, action="brake", speed_mph=10.0, bearing=30.0, lat=33.4489, altitude_m=4.0, collision="building", impact_mph=18.0),
    ]
    segments = [
        DriveSegment("accelerate", "w", 3000, 0.0, 47.0, 0.0, 0.0, 12.0, 0),
        DriveSegment("steer-left", "w+a", 1100, 47.0, 40.0, 25.0, 12.0, 12.0, 0),
        DriveSegment("steer-right", "w+d", 2200, 40.0, 38.0, -20.0, 12.0, 12.0, 0),
        DriveSegment("brake", "s", 1500, 38.0, 5.0, 0.0, 12.0, 12.0, 0),
    ]
    data = dict(
        start_url="http://box:8780/drive",
        city="Phoenix",
        mode="drive",
        requested_seconds=30.0,
        played_seconds=9.0,
        started=True,
        start_ms=2500,
        samples=samples,
        segments=segments,
        metrics=summarize_samples(samples, segments),
        hud_text="0 mph | 5 mi map | Phoenix",
        controls_text="Accelerate W | Brake S | Steer A/D",
    )
    data.update(overrides)
    if "findings" not in overrides:
        data["findings"] = []
    return DriveReport(**data)


def test_parse_speed_mph_reads_forward_and_reverse() -> None:
    assert parse_speed_mph("47 mph") == 47.0
    assert parse_speed_mph("0 mph") == 0.0
    assert parse_speed_mph("12 mph R") == -12.0
    assert parse_speed_mph("no speed here") == 0.0


def test_angle_delta_wraps_across_north() -> None:
    assert angle_delta(350.0, 10.0) == 20.0
    assert angle_delta(10.0, 350.0) == -20.0
    assert angle_delta(None, 10.0) == 0.0


def test_summarize_samples_builds_gameplay_metrics() -> None:
    report = _report()

    metrics = report.metrics

    assert metrics["max_speed_mph"] == 30.0
    assert metrics["avg_speed_mph"] == 15.0
    assert metrics["distance_m"] > 0
    assert metrics["heading_change_deg"] == 30.0
    assert metrics["altitude_gain_m"] == 4.0
    assert metrics["max_slip_deg"] == 5.0
    assert metrics["collision_samples"] == 1
    assert metrics["collision_kinds"] == ["building"]
    assert metrics["over_limit_samples"] == 1
    assert metrics["max_over_limit_mph"] == 5.0
    assert metrics["max_impact_mph"] == 18.0
    assert metrics["action_notes"] == ["Paintball fired"]
    assert metrics["fps_avg_headless"] == 10.0
    assert metrics["segments"] == 4


def test_findings_flag_start_failures_and_input_problems() -> None:
    failed_start = _report(started=False, error="start button missing")
    assert [(f.kind, f.severity) for f in findings_from_report(failed_start)] == [
        ("drive-start-failed", "error")
    ]

    no_movement = _report(
        segments=[
            DriveSegment("accelerate", "w", 3000, 0.0, 0.0, 0.0),
            DriveSegment("steer-left", "w+a", 1100, 0.0, 0.0, 0.0),
            DriveSegment("steer-right", "w+d", 2200, 0.0, 0.0, 0.0),
        ],
        metrics={"max_speed_mph": 0.0, "distance_m": 0.0},
    )
    kinds = {f.kind for f in findings_from_report(no_movement)}
    assert {"drive-no-movement", "drive-steering-no-effect"} <= kinds


def test_findings_flag_stuck_brakes_and_browser_errors() -> None:
    stuck = _report(
        segments=[
            DriveSegment("accelerate", "w", 3000, 0.0, 40.0, 0.0),
            DriveSegment("brake", "s", 1500, 40.0, 40.0, 0.0, collisions=0),
        ],
        metrics={"max_speed_mph": 40.0, "distance_m": 50.0},
        console_errors=["boom"],
        page_errors=["TypeError: x"],
        failed_requests=["HTTP 404 http://box/tile"],
    )
    findings = findings_from_report(stuck)
    kinds = {f.kind for f in findings}
    assert {"drive-braking-no-effect", "drive-console-error", "drive-page-error", "drive-failed-request"} <= kinds
    assert any(f.kind == "drive-slow-start" for f in findings) is False


def test_findings_clean_session_has_no_findings() -> None:
    report = _report()
    assert findings_from_report(report) == []


def test_recommend_drive_sends_session_facts_to_explorer() -> None:
    report = _report(findings=[Finding("warn", "drive-slow-start", report_url(), "slow")])
    router = FakeRouter()

    answer = recommend_drive(_config(), report, router=router)

    assert answer == "1. Add a minimap."
    role, prompt = router.calls[0]
    assert role == "explorer"
    assert "Role: explorer" in prompt
    assert "fun factor" in prompt
    assert "playability" in prompt
    assert "at most 8 items" in prompt
    assert "city Phoenix" in prompt
    assert "software rendering" in prompt
    assert "drive-slow-start" in prompt
    assert "Accelerate W" in prompt


def report_url() -> str:
    return "http://box:8780/drive"


def test_drive_markdown_and_dict_include_session_and_advice() -> None:
    report = _report(
        findings=[Finding("warn", "drive-slow-start", report_url(), "slow start")],
        screenshots=[{"label": "start", "name": "drive-01-start.png", "path": "/tmp/out/screens/drive-01-start.png"}],
    )

    markdown = report_to_markdown(report, "1. Add a minimap.")
    payload = report_to_dict(report, "1. Add a minimap.")

    assert "# Drive game play report" in markdown
    assert "| max_speed_mph | 30.0 |" in markdown
    assert "| accelerate | w |" in markdown
    assert "drive-slow-start" in markdown
    assert "![start](screens/drive-01-start.png)" in markdown
    assert "## Recommendations" in markdown and "1. Add a minimap." in markdown
    assert payload["report"]["city"] == "Phoenix"
    assert payload["recommendations"] == "1. Add a minimap."


def test_compare_drive_reports_diffs_findings_and_metrics() -> None:
    old = report_to_dict(
        _report(
            metrics={"max_speed_mph": 30.0, "distance_m": 100.0},
            findings=[
                Finding("warn", "drive-no-movement", report_url(), "stuck"),
                Finding("warn", "drive-slow-start", report_url(), "took 20000 ms"),
            ],
        ),
        "",
    )
    new = report_to_dict(
        _report(
            metrics={"max_speed_mph": 45.0, "distance_m": 180.0},
            findings=[
                Finding("warn", "drive-slow-start", report_url(), "took 18000 ms"),
                Finding("error", "drive-console-error", report_url(), "boom"),
            ],
        ),
        "",
    )

    diff = compare_drive_reports(old, new)

    assert [item["kind"] for item in diff["new_findings"]] == ["drive-console-error"]
    assert [item["kind"] for item in diff["fixed_findings"]] == ["drive-no-movement"]
    assert diff["new_error_count"] == 1
    deltas = {item["metric"]: item["delta"] for item in diff["metrics"]}
    assert deltas["max_speed_mph"] == 15.0
    assert deltas["distance_m"] == 80.0
