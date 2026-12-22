"""Ops health checks for the running services the agent team works with.

The checks are configured under `ops` in the config file: HTTP endpoints that
must answer a given status, and systemd user units on an SSH host that must be
`active`. Each check gives a pass/fail result with a short detail; `ops_ok`
says whether every check passed. The default runners are injectable so tests
need neither a network nor SSH.
"""

from __future__ import annotations

from dataclasses import dataclass
import shlex
import subprocess
import time
from typing import Callable, Sequence
from urllib import error as urlerror
from urllib import request as urlrequest

from .config import AppConfig

DEFAULT_HTTP_TIMEOUT_S = 10.0
DEFAULT_COMMAND_TIMEOUT_S = 30.0

# `systemctl is-active` state words. Anything else (for example "activating")
# is not healthy enough to call active here.
OK_UNIT_STATE = "active"


@dataclass(slots=True)
class OpsCheck:
    name: str
    kind: str  # http or unit
    target: str
    ok: bool
    detail: str
    ms: int = 0


HttpFetch = Callable[[str], tuple[int, str]]
CommandRunner = Callable[[str], tuple[int, str]]


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _default_fetch(url: str) -> tuple[int, str]:
    """GET a URL and return (status code, detail). Raises on a connection error."""
    request = urlrequest.Request(url, headers={"User-Agent": "ollama-agent-team"})
    try:
        with urlrequest.urlopen(request, timeout=DEFAULT_HTTP_TIMEOUT_S) as response:
            status = int(getattr(response, "status", 200))
            return status, f"HTTP {status}"
    except urlerror.HTTPError as exc:
        return int(exc.code), f"HTTP {exc.code}"


def _default_run(command: str) -> tuple[int, str]:
    try:
        done = subprocess.run(
            command,
            shell=True,
            text=True,
            capture_output=True,
            check=False,
            timeout=DEFAULT_COMMAND_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {DEFAULT_COMMAND_TIMEOUT_S:.0f} s"
    except OSError as exc:
        return 127, str(exc)
    output = "\n".join(part for part in (done.stdout, done.stderr) if part).strip()
    return done.returncode, output


def http_check(
    name: str,
    url: str,
    *,
    expect_status: int = 200,
    fetch: HttpFetch | None = None,
) -> OpsCheck:
    """One endpoint check: pass when the status is the expected one."""
    started = time.monotonic()
    try:
        status, detail = (fetch or _default_fetch)(url)
    except Exception as exc:  # noqa: BLE001 - any failure is a failed check
        return OpsCheck(name, "http", url, False, f"request failed: {exc}", _elapsed_ms(started))
    ok = int(status) == int(expect_status)
    if not ok:
        detail = f"{detail or f'HTTP {status}'} (expected HTTP {expect_status})"
    return OpsCheck(name, "http", url, ok, detail, _elapsed_ms(started))


def _parse_unit_states(output: str) -> dict[str, str]:
    """Parse `systemctl show --property=Id,ActiveState` output into unit -> state."""
    states: dict[str, str] = {}
    unit = ""
    for raw in output.splitlines():
        key, sep, value = raw.strip().partition("=")
        if not sep:
            continue
        if key == "Id":
            unit = value.strip().removesuffix(".service")
        elif key == "ActiveState" and unit:
            states[unit] = value.strip()
    return states


def _unit_specs(units: Sequence[dict[str, str] | str]) -> list[tuple[str, str]]:
    """Normalise units to (name, scope) pairs; a bare string is a user unit."""
    specs: list[tuple[str, str]] = []
    for item in units:
        if isinstance(item, str):
            name, scope = item.strip(), "user"
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("unit") or "").strip()
            scope = str(item.get("scope") or "user").strip().lower()
        else:
            continue
        if name:
            specs.append((name, "system" if scope == "system" else "user"))
    return specs


def unit_checks(
    host: str,
    units: Sequence[dict[str, str] | str],
    *,
    run: CommandRunner | None = None,
) -> list[OpsCheck]:
    """Check systemd units on an SSH host, one ssh call per scope (user, system)."""
    specs = _unit_specs(units)
    if not specs:
        return []
    runner = run or _default_run
    checks: list[OpsCheck] = []
    for scope in ("user", "system"):
        names = [name for name, item_scope in specs if item_scope == scope]
        if not names:
            continue
        quoted = " ".join(shlex.quote(name) for name in names)
        prefix = "systemctl --user" if scope == "user" else "systemctl"
        command = f"{prefix} show --property=Id,ActiveState {quoted}"
        started = time.monotonic()
        try:
            code, output = runner(
                f"ssh -o BatchMode=yes {shlex.quote(host)} {shlex.quote(command)}"
            )
        except Exception as exc:  # noqa: BLE001 - any failure is a failed check
            ms = _elapsed_ms(started)
            checks.extend(
                OpsCheck(name, "unit", f"{host}:{name} ({scope})", False, f"ssh failed: {exc}", ms)
                for name in names
            )
            continue
        ms = _elapsed_ms(started)
        states = _parse_unit_states(output)
        for name in names:
            state = states.get(name)
            if state is None:
                detail = output or f"ssh exited {code} with no answer"
                checks.append(
                    OpsCheck(name, "unit", f"{host}:{name} ({scope})", False, detail, ms)
                )
            else:
                checks.append(
                    OpsCheck(
                        name,
                        "unit",
                        f"{host}:{name} ({scope})",
                        state == OK_UNIT_STATE,
                        f"systemd state: {state}",
                        ms,
                    )
                )
    return checks


def run_ops(
    config: AppConfig,
    *,
    ssh_host: str | None = None,
    fetch: HttpFetch | None = None,
    run: CommandRunner | None = None,
) -> list[OpsCheck]:
    """Run every configured ops check: HTTP first, then the SSH units."""
    ops = config.ops
    checks = [
        http_check(
            str(row.get("name") or row["url"]),
            str(row["url"]),
            expect_status=int(row.get("expect_status", 200)),
            fetch=fetch,
        )
        for row in ops.http_checks
        if row.get("url")
    ]
    host = (ssh_host if ssh_host is not None else ops.ssh_host).strip()
    if host and ops.units:
        checks.extend(unit_checks(host, ops.units, run=run))
    return checks


def ops_ok(checks: Sequence[OpsCheck]) -> bool:
    """Every check passed, and there was at least one check."""
    return bool(checks) and all(check.ok for check in checks)


def ops_report(checks: Sequence[OpsCheck]) -> str:
    """One line per check, for a terminal or a log."""
    if not checks:
        return "No ops checks are configured. Add http_checks or units under `ops` in the config."
    lines = []
    for check in checks:
        mark = "ok" if check.ok else "FAIL"
        lines.append(f"[{mark}] {check.name} ({check.kind} {check.target}): {check.detail} [{check.ms} ms]")
    return "\n".join(lines)


__all__ = [
    "OpsCheck",
    "http_check",
    "ops_ok",
    "ops_report",
    "run_ops",
    "unit_checks",
]
