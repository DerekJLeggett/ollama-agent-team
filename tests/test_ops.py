from pathlib import Path

from agentic_dev_team.config import AppConfig, OllamaSettings, OpsSettings, WorkflowSettings, load_config
from agentic_dev_team.ops import http_check, ops_ok, ops_report, run_ops, unit_checks


def _config(ops: OpsSettings) -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(base_url="http://localhost:11434", models={}),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            test_commands=[],
            smoke_commands=[],
            deploy_commands=[],
        ),
        ops=ops,
    )


def test_http_check_passes_only_on_the_expected_status() -> None:
    ok = http_check("web", "http://example/", fetch=lambda url: (200, "HTTP 200"))
    wrong = http_check("web", "http://example/", expect_status=204, fetch=lambda url: (200, "HTTP 200"))

    def broken(url: str) -> tuple[int, str]:
        raise OSError("connection refused")

    failed = http_check("web", "http://example/", fetch=broken)

    assert ok.ok is True
    assert ok.detail == "HTTP 200"
    assert wrong.ok is False
    assert "expected HTTP 204" in wrong.detail
    assert failed.ok is False
    assert "connection refused" in failed.detail


def test_unit_checks_parse_systemctl_show_in_one_ssh_call() -> None:
    commands: list[str] = []

    def run(command: str) -> tuple[int, str]:
        commands.append(command)
        return 0, (
            "Id=thedorey-headless.service\nActiveState=active\n"
            "Id=thedorey-kiosk.service\nActiveState=inactive\n"
        )

    checks = unit_checks("minime", ["thedorey-headless", "thedorey-kiosk"], run=run)

    assert len(commands) == 1
    assert commands[0].startswith("ssh -o BatchMode=yes minime ")
    assert "systemctl --user show" in commands[0]
    assert [(check.name, check.ok) for check in checks] == [
        ("thedorey-headless", True),
        ("thedorey-kiosk", False),
    ]
    assert checks[1].detail == "systemd state: inactive"


def test_unit_checks_report_an_ssh_failure_for_every_unit() -> None:
    def run(command: str) -> tuple[int, str]:
        return 255, "ssh: connect to host minime port 22: Connection refused"

    checks = unit_checks("minime", ["a", "b"], run=run)

    assert [check.ok for check in checks] == [False, False]
    assert all("Connection refused" in check.detail for check in checks)


def test_unit_checks_use_the_user_manager_and_the_system_manager_by_scope() -> None:
    commands: list[str] = []

    def run(command: str) -> tuple[int, str]:
        commands.append(command)
        if "systemctl --user" in command:
            return 0, "Id=thedorey-headless.service\nActiveState=active\n"
        return 0, "Id=thedorey-kiosk.service\nActiveState=active\n"

    checks = unit_checks(
        "minime",
        [
            {"name": "thedorey-headless", "scope": "user"},
            {"name": "thedorey-kiosk", "scope": "system"},
        ],
        run=run,
    )

    assert len(commands) == 2
    assert "systemctl --user show" in commands[0]
    assert "systemctl show --property" in commands[1]
    assert all(check.ok for check in checks)
    assert "(system)" in checks[1].target


def test_run_ops_combines_http_and_unit_checks() -> None:
    config = _config(
        OpsSettings(
            ssh_host="minime",
            units=["thedorey-headless"],
            http_checks=[{"name": "web", "url": "http://example/", "expect_status": 200}],
        )
    )
    calls: list[str] = []

    def run(command: str) -> tuple[int, str]:
        calls.append(command)
        return 0, "Id=thedorey-headless.service\nActiveState=active\n"

    checks = run_ops(config, fetch=lambda url: (200, "HTTP 200"), run=run)

    assert [check.name for check in checks] == ["web", "thedorey-headless"]
    assert ops_ok(checks) is True
    assert len(calls) == 1
    # An explicit host overrides the config; an empty one skips the unit checks.
    assert len(run_ops(config, ssh_host="", fetch=lambda url: (200, "HTTP 200"), run=run)) == 1
    assert "ok" in ops_report(checks)


def test_ops_ok_needs_at_least_one_check_and_all_must_pass() -> None:
    assert ops_ok([]) is False
    assert "No ops checks" in ops_report([])


def test_load_config_reads_the_ops_section(tmp_path: Path) -> None:
    path = tmp_path / "defaults.yaml"
    path.write_text(
        "ollama:\n  base_url: http://localhost:11434\n"
        "workflow:\n  max_iterations: 1\n"
        "ops:\n  ssh_host: minime\n  units: [a, b]\n"
        "  http_checks:\n    - name: web\n      url: http://example/\n      expect_status: 204\n",
        encoding="utf-8",
    )

    settings = load_config(path)

    assert settings.ops.ssh_host == "minime"
    assert settings.ops.units == [
        {"name": "a", "scope": "user"},
        {"name": "b", "scope": "user"},
    ]
    assert settings.ops.http_checks == [
        {"name": "web", "url": "http://example/", "expect_status": 204}
    ]
