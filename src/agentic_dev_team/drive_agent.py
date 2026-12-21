"""Play the TheDorey Street drive game in headless Chromium and review it.

The agent opens /drive, picks a city and starts a solo drive, then holds real
keyboard controls through a repeatable play script. It samples the HUD (speed,
heading, altitude, slip, collisions) and the browser frame rate while playing,
records input-by-input results, and asks the explorer model for improvement
ideas about playability, fun, mechanics, graphics and immersion.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import re
import time
from typing import Any

from .config import AppConfig
from .explore import Finding, normalize_url, request_failure_text
from .llm import ModelRouter

MAX_HUD_TEXT = 700
MAX_CONTROLS_TEXT = 1400
SAMPLE_STEP_MS = 250
SCREENSHOT_NAMES = ("drive-01-start.png", "drive-02-mid.png", "drive-03-end.png")

# Default keys from the game (controls.util.ts): W/S pedals, A/D steer,
# J jump, Space fire. Steering only turns the car while it is moving, so steer
# segments hold the throttle as well.
PlaySegment = tuple[str, tuple[str, ...], int]
DEFAULT_PLAY_SCRIPT: tuple[PlaySegment, ...] = (
    ("accelerate", ("w",), 3000),
    ("raise-view", ("ArrowUp",), 600),
    ("steer-left", ("w", "a"), 1100),
    ("steer-right", ("w", "d"), 2200),
    ("brake", ("s",), 1500),
    ("coast", (), 500),
    ("accelerate", ("w",), 2500),
    ("cruise", ("w",), 2000),
    ("jump", ("j",), 250),
    ("fire", ("Space",), 250),
    ("steer-left", ("w", "a"), 1100),
            ("lower-view", ("ArrowDown",), 500),
)

# Room play for driving players. The room lets paint cross modes when the arc
# reaches the target's height, so the car drives ahead, stops, and fires while a
# low plane moves in and out of its reach.
MULTIPLAYER_PLAY_SCRIPT: tuple[PlaySegment, ...] = (
    ("wait", (), 450),
    ("wait", (), 2600),
    # A page frame at ~3 fps adds up to a frame to each hold, so 1.6 s of
    # throttle and 1.45 s of brake stop the car 13-31 m from the start: inside
    # the ball's 38 m reach and high enough that the arc to a 12 m plane can
    # be solved. The turret is armed while the car brakes, so it has swung and
    # fired within a second of the plane's ball, before the Phoenix can wreck
    # it.
    ("accelerate", ("w",), 1600),
    ("arm-turret", ("s", "t"), 450),
    ("brake", ("s",), 1000),
    ("coast", (), 450),
    ("coast", (), 1600),
    ("coast", (), 300),
    ("coast", (), 3500),
    ("coast", (), 1500),
)

# Room play for flying players, aligned in time with MULTIPLAYER_PLAY_SCRIPT.
# ArrowDown descends from 70 m to the 12 m floor and the plane hovers at the
# start. The car drives 20-35 m ahead and stops. The plane paints the car ahead
# of it with a short burst, then the car turns its roof turret on the radar and
# paints the plane behind it. Both rides stay inside the ball's 38 m reach.
MULTIPLAYER_FLY_SCRIPT: tuple[PlaySegment, ...] = (
    ("descend", ("ArrowDown",), 450),
    ("descend", ("ArrowDown",), 2600),
    ("hover", (), 1600),
    # A page frame at ~3 fps is ~330 ms, so 450 ms covers at least one frame
    # and at most two balls: enough to score, short of wrecking the car before
    # the turret it has just armed takes its turn. Firing as the car brakes
    # lands the ball before the Phoenix's first pass.
    ("fire", ("Space",), 450),
    ("hover", (), 1000),
    ("hover", (), 450),
    ("hover", (), 1600),
    ("hover", (), 300),
    ("hover", (), 3500),
    ("hover", (), 1500),
)

DRIVE_SAMPLE_JS = """
() => {
  const hud = document.querySelector('#drive-hud');
  if (!hud) return null;
  const text = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.textContent || '').trim().replace(/\\s+/g, ' ') : '';
  };
  const num = (value) => (value === undefined || value === null || value === '' ? null : Number(value));
  const collisionEl = hud.querySelector('.drive-hud__collision');
  const d = hud.dataset;
  return {
    speed_text: text('.drive-hud__speed'),
    mileage: text('.drive-hud__mileage'),
    limit: text('.drive-hud__limit'),
    altitude_text: text('.drive-hud__altitude') || text('.drive-hud__flight'),
    slip_text: text('.drive-hud__slip'),
    collision: collisionEl ? (collisionEl.getAttribute('data-collision') || 'yes') : null,
    collision_text: text('.drive-hud__collision'),
    lat: num(d.lat),
    lon: num(d.lon),
    bearing: num(d.bearing),
    altitude: num(d.altitude),
    slip: num(d.slip),
    imagery: d.imagery || '',
    pattern: d.pattern || '',
    camera: d.camera || '',
    over_limit_mph: num(d.overLimit),
    impact_mph: num(d.impactMph),
    action_note: text('.drive-hud__action'),
    hud_text: (hud.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 700),
    model_perf: globalThis.__driveModelPerf || null,
  };
}
"""

FRAMES_START_JS = """
() => {
  if (window.__driveAgentFrames) return true;
  window.__driveAgentFrames = 0;
  const tick = () => {
    window.__driveAgentFrames += 1;
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
  return true;
}
"""

FRAMES_READ_JS = """
() => ({ frames: window.__driveAgentFrames || 0, t: performance.now() })
"""

MULTIPLAYER_SAMPLE_JS = """
() => {
  const hud = document.querySelector('#drive-hud');
  if (!hud) return null;
  const text = (sel) => {
    const el = document.querySelector(sel);
    return el ? (el.textContent || '').trim().replace(/\\s+/g, ' ') : '';
  };
  const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
  const num = (value) => (value === undefined || value === null || value === '' ? null : Number(value));
  const collisionEl = hud.querySelector('.drive-hud__collision');
  const d = hud.dataset;
  const state = document.querySelector('.drive-multiplayer-state');
  const board = document.querySelector('.drive-scoreboard');
  const names = [...document.querySelectorAll('.drive-scoreboard__name')]
    .map((el) => clean(el.textContent))
    .filter(Boolean);
  const selfName = clean(document.querySelector('.drive-scoreboard__self .drive-scoreboard__name')?.textContent || '');
  const liveFeed = [...document.querySelectorAll('.drive-scoreboard__feed li')].map((el) => clean(el.textContent));
  const seenFeed = Array.isArray(globalThis.__driveAgentFeed) ? globalThis.__driveAgentFeed : [];
  const feed = [...new Set([...seenFeed, ...liveFeed])];
  const rows = [...document.querySelectorAll('.drive-scoreboard > div')].map((row) => ({
    name: clean(row.querySelector('.drive-scoreboard__name')?.textContent || ''),
    player: row.getAttribute('data-player') || '',
    mode: row.getAttribute('data-mode') || '',
    score: num(row.getAttribute('data-score')),
    health: num(row.getAttribute('data-health')),
  }));
  return {
    speed_text: text('.drive-hud__speed'),
    mileage: text('.drive-hud__mileage'),
    limit: text('.drive-hud__limit'),
    altitude_text: text('.drive-hud__altitude') || text('.drive-hud__flight'),
    slip_text: text('.drive-hud__slip'),
    collision: collisionEl ? (collisionEl.getAttribute('data-collision') || 'yes') : null,
    collision_text: text('.drive-hud__collision'),
    lat: num(d.lat),
    lon: num(d.lon),
    bearing: num(d.bearing),
    altitude: num(d.altitude),
    slip: num(d.slip),
    imagery: d.imagery || '',
    pattern: d.pattern || '',
    camera: d.camera || '',
    over_limit_mph: num(d.overLimit),
    impact_mph: num(d.impactMph),
    action_note: text('.drive-hud__action'),
    status_text: state ? clean(state.innerText) : '',
    scoreboard_text: board ? clean(board.innerText).slice(0, 700) : '',
    scoreboard_names: names,
    scoreboard_rows: rows,
    self_name: selfName,
    paint_feed: feed,
    hud_text: (hud.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 700),
    model_perf: globalThis.__driveModelPerf || null,
  };
}
"""

# The room's paint feed scrolls: hits scored between two idle samples can be
# gone from the DOM before the agent reads it. A page-side poll keeps every row
# it sees, without a page evaluate blocking the render loop during play.
MULTIPLAYER_FEED_RECORDER_JS = """
() => {
  if (globalThis.__driveAgentFeed) return true;
  const seen = [];
  globalThis.__driveAgentFeed = seen;
  const clean = (value) => String(value || '').replace(/\\s+/g, ' ').trim();
  const collect = () => {
    for (const el of document.querySelectorAll('.drive-scoreboard__feed li')) {
      const row = clean(el.textContent);
      if (row && !seen.includes(row)) seen.push(row);
    }
    if (seen.length > 40) seen.splice(0, seen.length - 40);
  };
  setInterval(collect, 250);
  collect();
  return true;
}
"""

@dataclass(slots=True)
class DriveSample:
    t_ms: int
    action: str
    speed_mph: float
    speed_text: str = ""
    bearing: float | None = None
    altitude_m: float | None = None
    slip_deg: float | None = None
    collision: str | None = None
    lat: float | None = None
    lon: float | None = None
    fps: float | None = None
    over_limit_mph: float | None = None
    impact_mph: float | None = None
    action_note: str = ""
    self_name: str = ""
    scoreboard_names: list[str] = field(default_factory=list)
    scoreboard_rows: list[dict[str, Any]] = field(default_factory=list)
    paint_feed: list[str] = field(default_factory=list)
    status_text: str = ""
    hud_text: str = ""


@dataclass(slots=True)
class DriveSegment:
    label: str
    keys: str
    duration_ms: int
    start_speed_mph: float
    end_speed_mph: float
    bearing_change_deg: float
    start_altitude_m: float | None = None
    end_altitude_m: float | None = None
    collisions: int = 0


@dataclass(slots=True)
class DriveReport:
    start_url: str
    city: str
    mode: str
    requested_seconds: float
    played_seconds: float = 0.0
    started: bool = False
    start_ms: int = 0
    error: str | None = None
    controls_text: str = ""
    hud_text: str = ""
    samples: list[DriveSample] = field(default_factory=list)
    segments: list[DriveSegment] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    screenshots: list[dict[str, str]] = field(default_factory=list)


def _clip(text: str, max_chars: int) -> str:
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[:max_chars].rstrip() + "..."


def parse_speed_mph(text: str) -> float:
    """Read '47 mph' as 47 and '6 mph R' as -6 (reverse)."""
    match = re.search(r"(\d+(?:\.\d+)?)\s*mph", str(text or ""), re.IGNORECASE)
    if not match:
        return 0.0
    value = float(match.group(1))
    if re.search(r"\bmph\s*R\b", str(text or ""), re.IGNORECASE):
        return -value
    return value


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def angle_delta(before: float | None, after: float | None) -> float:
    """Signed change between two compass bearings, wrapped to -180..180."""
    if before is None or after is None:
        return 0.0
    delta = (after - before + 180.0) % 360.0 - 180.0
    return delta


def summarize_samples(
    samples: list[DriveSample], segments: list[DriveSegment]
) -> dict[str, Any]:
    """Turn a play session into reviewable metrics."""
    speeds = [abs(s.speed_mph) for s in samples] or [0.0]
    moving = [value for value in speeds if value > 1.0]
    meters = 0.0
    heading = 0.0
    previous: DriveSample | None = None
    for sample in samples:
        if previous is not None:
            if (
                sample.lat is not None
                and sample.lon is not None
                and previous.lat is not None
                and previous.lon is not None
            ):
                meters += distance_m(previous.lat, previous.lon, sample.lat, sample.lon)
            heading += abs(angle_delta(previous.bearing, sample.bearing))
        previous = sample
    altitudes = [s.altitude_m for s in samples if s.altitude_m is not None]
    slips = [abs(s.slip_deg) for s in samples if s.slip_deg is not None]
    fps_values = [s.fps for s in samples if s.fps is not None]
    collisions = [s.collision for s in samples if s.collision]
    over_limits = [s.over_limit_mph for s in samples if s.over_limit_mph]
    impacts = [s.impact_mph for s in samples if s.impact_mph]
    action_notes = sorted({s.action_note for s in samples if s.action_note})
    return {
        "samples": len(samples),
        "duration_s": round((samples[-1].t_ms / 1000.0) if samples else 0.0, 1),
        "max_speed_mph": round(max(speeds), 1),
        "avg_speed_mph": round(sum(speeds) / len(speeds), 1),
        "moving_fraction": round(len(moving) / len(speeds), 2),
        "distance_m": round(meters, 1),
        "heading_change_deg": round(heading, 1),
        "altitude_min_m": round(min(altitudes), 1) if altitudes else None,
        "altitude_max_m": round(max(altitudes), 1) if altitudes else None,
        "altitude_gain_m": round(max(altitudes) - min(altitudes), 1) if altitudes else None,
        "max_slip_deg": round(max(slips), 1) if slips else None,
        "collision_samples": len(collisions),
        "collision_kinds": sorted({str(kind) for kind in collisions}),
        "over_limit_samples": len(over_limits),
        "max_over_limit_mph": round(max(over_limits), 1) if over_limits else 0.0,
        "max_impact_mph": round(max(impacts), 1) if impacts else 0.0,
        "action_notes": action_notes,
        "segments": len(segments),
        "fps_avg_headless": round(sum(fps_values) / len(fps_values), 1) if fps_values else None,
    }


def findings_from_report(report: DriveReport) -> list[Finding]:
    """Rule findings from one play session."""
    findings: list[Finding] = []
    url = report.start_url
    for text in report.console_errors[:5]:
        findings.append(Finding("error", "drive-console-error", url, _clip(text, 300)))
    for text in report.page_errors[:5]:
        findings.append(Finding("error", "drive-page-error", url, _clip(text, 300)))
    for text in report.failed_requests[:5]:
        findings.append(Finding("warn", "drive-failed-request", url, _clip(text, 300)))
    if not report.started:
        findings.append(
            Finding("error", "drive-start-failed", url, report.error or "the drive never started")
        )
        return findings
    if report.start_ms > 15000:
        findings.append(
            Finding(
                "warn",
                "drive-slow-start",
                url,
                f"the drive took {report.start_ms} ms to show the HUD",
            )
        )
    metrics = report.metrics
    if metrics.get("max_speed_mph", 0.0) < 5.0:
        findings.append(
            Finding(
                "warn",
                "drive-no-movement",
                url,
                f"holding W did not move the car (max {metrics.get('max_speed_mph', 0)} mph, "
                f"{metrics.get('distance_m', 0)} m)",
            )
        )
    steers = [s for s in report.segments if s.label.startswith("steer-")]
    if steers and all(abs(s.bearing_change_deg) < 2.0 for s in steers):
        findings.append(
            Finding(
                "warn",
                "drive-steering-no-effect",
                url,
                "holding A/D with the throttle did not change the heading",
            )
        )
    brakes = [s for s in report.segments if s.label == "brake" and s.start_speed_mph > 15.0]
    if brakes and all(
        s.end_speed_mph >= s.start_speed_mph - 2.0 and s.collisions == 0 for s in brakes
    ):
        findings.append(
            Finding(
                "warn",
                "drive-braking-no-effect",
                url,
                f"holding S did not slow the car ({brakes[0].start_speed_mph:.0f} -> "
                f"{brakes[0].end_speed_mph:.0f} mph)",
            )
        )
    return findings


def _facts_text(report: DriveReport, max_chars: int = 9000) -> str:
    metrics = report.metrics
    lines: list[str] = [
        f"Game: TheDorey Street drive, URL {report.start_url}",
        f"Run: city {report.city}, mode solo-{report.mode}, planned {report.requested_seconds:.0f} s, "
        f"played {report.played_seconds:.1f} s",
        f"Started: {report.started}" + (f" in {report.start_ms} ms" if report.started else f" ({report.error})"),
        "",
        "Metrics:",
        json.dumps(metrics, ensure_ascii=False),
        "",
        "Findings:",
    ]
    if report.findings:
        for finding in report.findings[:30]:
            lines.append(
                f"- [{finding.severity}] {finding.kind}: {finding.message}"
            )
    else:
        lines.append("- none")
    lines.extend(["", "Input segments (keys, duration, speed before -> after, heading change, collisions):"])
    for seg in report.segments:
        lines.append(
            f"- {seg.label} [{seg.keys}] {seg.duration_ms} ms: "
            f"{seg.start_speed_mph:.0f} -> {seg.end_speed_mph:.0f} mph, "
            f"heading {seg.bearing_change_deg:+.1f} deg, "
            f"altitude {seg.start_altitude_m} -> {seg.end_altitude_m} m, "
            f"collisions {seg.collisions}"
        )
    lines.extend(
        [
            "",
            "HUD text while driving:",
            report.hud_text or "(none captured)",
            "",
            "Controls sheet shown on the page:",
            report.controls_text or "(not found)",
            "",
            "Notes for the reviewer:",
            "- The browser is headless Chromium using software rendering (SwiftShader), so the "
            "frame rate below is not a GPU performance measurement. Do not judge graphics "
            "performance from it, and do not propose micro-optimisations from it.",
            "- One scripted player held W/A/D/S, J (jump) and Space (fire) using the default key "
            "bindings. Nobody played with a gamepad, touch, a second person, or a headset.",
            "- The HUD facts above show what the game already tells the player and what it does not.",
        ]
    )
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n... (truncated)"
    return text


def recommend_drive(
    config: AppConfig,
    report: DriveReport,
    *,
    router: ModelRouter | None = None,
) -> str:
    """Ask the model for game improvement ideas from one play session."""
    facts = _facts_text(report)
    prompt = (
        "Role: explorer\n"
        "You are a game-playing tester and a player of a 3D city driving game called\n"
        "'Street drive' (TheDorey.com). A headless Chromium browser opened the game,\n"
        "picked a city, started a solo drive, held the real keyboard controls, and\n"
        "sampled the HUD and frame rate. Read the play facts and recommend how to make\n"
        "the game better for a player.\n\n"
        "Rules:\n"
        "- Focus on playability, fun factor, game mechanics, graphics, interactive\n"
        "  immersion, controls discoverability, and HUD/feedback.\n"
        "- Base every point on the facts below. Do not invent errors, numbers, or\n"
        "  features. The facts list the controls and HUD that exist; do not propose\n"
        "  something that already exists as if it were missing, you may suggest how to\n"
        "  improve it.\n"
        "- Do not treat the headless software-renderer frame rate as real GPU speed.\n"
        "- Give at most 8 items, most impactful first. For each item give:\n"
        "  Problem or opportunity (with the fact it rests on), Recommendation\n"
        "  (specific and buildable), Area (playability, fun, mechanics, graphics,\n"
        "  immersion, controls, HUD, accessibility, or performance), and Priority\n"
        "  (high, medium, or low).\n"
        "- Do not ask for secrets, deploy access, or changes to the test runner.\n\n"
        f"Facts:\n{facts}\n"
    )
    model_router = router or ModelRouter(config)
    return model_router.invoke(
        role="explorer",
        prompt=prompt,
        retries=1,
        request_timeout=180,
    )


def _timeline_samples(samples: list[DriveSample], limit: int = 40) -> list[DriveSample]:
    if len(samples) <= limit:
        return samples
    step = (len(samples) - 1) / (limit - 1)
    picked: list[DriveSample] = []
    seen: set[int] = set()
    for index in range(limit):
        source = round(index * step)
        if source not in seen:
            seen.add(source)
            picked.append(samples[source])
    return picked


def report_to_markdown(report: DriveReport, recommendations: str) -> str:
    metrics = report.metrics
    lines = [
        "# Drive game play report",
        "",
        f"- URL: {report.start_url}",
        f"- City: {report.city} ({report.mode})",
        f"- Played: {report.played_seconds:.1f} s of {report.requested_seconds:.0f} s",
        f"- Started: {report.started}"
        + (f" in {report.start_ms} ms" if report.started else f" ({report.error})"),
        f"- Findings: {len(report.findings)} "
        f"({sum(1 for f in report.findings if f.severity == 'error')} error, "
        f"{sum(1 for f in report.findings if f.severity == 'warn')} warn)",
        "",
        "## Gameplay metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    for key, value in metrics.items():
        lines.append(f"| {key} | {value} |")
    lines.extend(["", "## Input segments", ""])
    if report.segments:
        lines.extend(
            [
                "| Action | Keys | ms | Speed mph | Heading change | Altitude m | Collisions |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for seg in report.segments:
            lines.append(
                f"| {seg.label} | {seg.keys} | {seg.duration_ms} | "
                f"{seg.start_speed_mph:.0f} -> {seg.end_speed_mph:.0f} | "
                f"{seg.bearing_change_deg:+.1f} | {seg.start_altitude_m} -> {seg.end_altitude_m} | "
                f"{seg.collisions} |"
            )
    else:
        lines.append("- none")
    lines.extend(["", "## Timeline", ""])
    timeline = _timeline_samples(report.samples)
    if timeline:
        lines.extend(
            [
                "| t s | Action | Speed | Bearing | Altitude m | Collision | FPS |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for sample in timeline:
            lines.append(
                f"| {sample.t_ms / 1000:.2f} | {sample.action} | {sample.speed_text or sample.speed_mph} | "
                f"{sample.bearing} | {sample.altitude_m} | {sample.collision or ''} | "
                f"{sample.fps if sample.fps is not None else ''} |"
            )
    else:
        lines.append("- none")
    lines.extend(["", "## HUD and controls observed", ""])
    lines.append("- HUD: " + (report.hud_text or "(none captured)"))
    lines.append("- Controls: " + (report.controls_text or "(not found)"))
    lines.extend(["", "## Findings", ""])
    if report.findings:
        for finding in report.findings:
            lines.append(f"- **{finding.severity}** `{finding.kind}` {finding.url}: {finding.message}")
    else:
        lines.append("- none")
    if report.screenshots:
        lines.extend(["", "## Screenshots", ""])
        for shot in report.screenshots:
            name = Path(shot.get("path", "")).name
            lines.append(f"### {shot.get('label', name)}")
            lines.append("")
            lines.append(f"![{shot.get('label', name)}](screens/{name})")
            lines.append("")
    lines.extend(["", "## Recommendations", "", recommendations or "- none", ""])
    return "\n".join(lines)


def report_to_dict(report: DriveReport, recommendations: str) -> dict[str, Any]:
    return {
        "report": asdict(report),
        "recommendations": recommendations,
    }


def _finding_key(item: dict[str, Any]) -> tuple[str, str]:
    kind = str(item.get("kind", ""))
    # The start time changes every run; compare slow-start by kind only.
    message = "" if kind == "drive-slow-start" else str(item.get("message", ""))
    return (kind, message)


def compare_drive_reports(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Diff two drive play reports: findings, and changed numeric metrics."""
    old_report = old.get("report", old) if isinstance(old, dict) else {}
    new_report = new.get("report", new) if isinstance(new, dict) else {}
    old_findings = [item for item in old_report.get("findings", []) if isinstance(item, dict)]
    new_findings = [item for item in new_report.get("findings", []) if isinstance(item, dict)]
    old_keys = {_finding_key(item) for item in old_findings}
    new_keys = {_finding_key(item) for item in new_findings}
    appeared = [item for item in new_findings if _finding_key(item) not in old_keys]
    fixed = [item for item in old_findings if _finding_key(item) not in new_keys]
    old_metrics = old_report.get("metrics", {}) if isinstance(old_report.get("metrics"), dict) else {}
    new_metrics = new_report.get("metrics", {}) if isinstance(new_report.get("metrics"), dict) else {}
    deltas: list[dict[str, Any]] = []
    for key in sorted(set(old_metrics) & set(new_metrics)):
        before, after = old_metrics[key], new_metrics[key]
        if (
            isinstance(before, (int, float))
            and isinstance(after, (int, float))
            and not isinstance(before, bool)
            and not isinstance(after, bool)
            and key not in {"samples", "duration_s", "segments"}
        ):
            delta = round(after - before, 2)
            if delta != 0:
                deltas.append({"metric": key, "old": before, "new": after, "delta": delta})
    return {
        "new_findings": appeared,
        "fixed_findings": fixed,
        "metrics": deltas,
        "new_error_count": sum(1 for item in appeared if item.get("severity") == "error"),
    }


def play_drive(
    start_url: str,
    *,
    city: str = "Phoenix",
    mode: str = "drive",
    seconds: float = 45.0,
    viewport: tuple[int, int] = (1280, 720),
    start_timeout_ms: int = 60_000,
    settle_ms: int = 1000,
    screenshot_dir: Path | str | None = None,
    script: tuple[PlaySegment, ...] = DEFAULT_PLAY_SCRIPT,
) -> DriveReport:
    """Open the drive page, start a solo game, play with keys, and measure it."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "Playwright is not installed. Run: pip install playwright && playwright install chromium"
        ) from exc

    url = normalize_url(start_url)
    report = DriveReport(start_url=url, city=city, mode=mode, requested_seconds=float(seconds))
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    shots = Path(screenshot_dir) if screenshot_dir else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    shot_labels = dict(zip(("start", "mid", "end"), SCREENSHOT_NAMES))

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        try:
            page = context.new_page()
            page.on(
                "console",
                lambda message: console_errors.append(_clip(message.text, 300))
                if message.type == "error"
                else None,
            )
            page.on("pageerror", lambda error: page_errors.append(_clip(str(error), 300)))
            page.on(
                "response",
                lambda response: failed_requests.append(f"HTTP {response.status} {response.url}")
                if response.status >= 400
                else None,
            )

            def on_request_failed(request: Any) -> None:
                text = request_failure_text(request.method, request.url, request.failure)
                if text:
                    failed_requests.append(text)

            page.on("requestfailed", on_request_failed)

            def take_shot(label: str) -> None:
                if not shots:
                    return
                name = shot_labels.get(label, f"drive-{label}.png")
                target = shots / name
                try:
                    page.screenshot(path=str(target), full_page=False)
                except PlaywrightError:
                    return
                if not any(item.get("label") == label for item in report.screenshots):
                    report.screenshots.append(
                        {"label": label, "name": name, "path": str(target)}
                    )

            try:
                page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except PlaywrightTimeoutError:
                report.error = "page did not finish loading in 30000 ms"
                page_errors.append(report.error)
            except PlaywrightError as exc:
                report.error = _clip(str(exc), 300)
                page_errors.append(report.error)
            page.wait_for_timeout(1500)

            # Best effort: read the controls sheet (controls discoverability).
            if not report.error:
                try:
                    opener = page.locator("#drive-controls-open")
                    if opener.count() and opener.first.is_visible():
                        opener.first.dispatch_event("click")
                        page.wait_for_timeout(300)
                        sheet = page.locator("#drive-controls-sheet")
                        if sheet.count():
                            report.controls_text = _clip(sheet.first.inner_text(), MAX_CONTROLS_TEXT)
                        page.keyboard.press("Escape")
                        page.wait_for_timeout(250)
                except PlaywrightError:
                    pass

            def hud_ready() -> bool:
                try:
                    return (
                        page.locator("#drive-hud").count() > 0
                        and page.locator(".drive-page--immersive").count() > 0
                    )
                except PlaywrightError:
                    return False

            click_started = time.monotonic()
            if not report.error and not hud_ready():
                chips = page.locator(".drive-chip")
                if chips.count():
                    chosen = page.locator(".drive-chip").filter(has_text=city)
                    chip = chosen.first if chosen.count() else chips.first
                    try:
                        chip.dispatch_event("click")
                        page.wait_for_timeout(250)
                    except PlaywrightError:
                        pass
                selector = (
                    "#drive-start-solo-fly" if mode == "fly" else "#drive-start-solo-drive"
                )
                button = page.locator(selector)
                button_deadline = time.monotonic() + start_timeout_ms / 1000.0
                clicked = False
                while time.monotonic() < button_deadline:
                    try:
                        if button.count() and button.first.is_visible():
                            if not button.first.is_disabled():
                                button.first.dispatch_event("click")
                                clicked = True
                                break
                    except PlaywrightError:
                        pass
                    page.wait_for_timeout(250)
                if not clicked:
                    report.error = f"start button '{selector}' was not available on the landing page"
                else:
                    while time.monotonic() < button_deadline and not hud_ready():
                        page.wait_for_timeout(250)
                    if not hud_ready():
                        report.error = f"the drive HUD did not appear within {start_timeout_ms} ms"
                    else:
                        report.started = True
                        report.start_ms = int((time.monotonic() - click_started) * 1000)
            elif not report.error and hud_ready():
                report.started = True
                report.start_ms = int((time.monotonic() - click_started) * 1000)

            if report.started:
                page.wait_for_timeout(settle_ms)
                try:
                    page.evaluate(FRAMES_START_JS)
                except PlaywrightError:
                    pass
                clock = {"last_t": None, "last_frames": 0}

                def take_sample(action: str, t_start: float) -> DriveSample:
                    data: dict[str, Any] = {}
                    try:
                        data = page.evaluate(DRIVE_SAMPLE_JS) or {}
                    except PlaywrightError:
                        data = {}
                    fps: float | None = None
                    try:
                        frames = page.evaluate(FRAMES_READ_JS) or {}
                        now_t = float(frames.get("t", 0.0))
                        now_frames = int(frames.get("frames", 0))
                        if clock["last_t"] is not None:
                            elapsed_s = (now_t - clock["last_t"]) / 1000.0
                            if elapsed_s > 0.05:
                                fps = round((now_frames - clock["last_frames"]) / elapsed_s, 1)
                        clock["last_t"] = now_t
                        clock["last_frames"] = now_frames
                    except PlaywrightError:
                        pass
                    speed_text = str(data.get("speed_text", "") or "")
                    sample = DriveSample(
                        t_ms=int((time.monotonic() - t_start) * 1000),
                        action=action,
                        speed_mph=parse_speed_mph(speed_text),
                        speed_text=speed_text,
                        bearing=data.get("bearing"),
                        altitude_m=data.get("altitude"),
                        slip_deg=data.get("slip"),
                        collision=data.get("collision"),
                        lat=data.get("lat"),
                        lon=data.get("lon"),
                        fps=fps,
                        over_limit_mph=data.get("over_limit_mph"),
                        impact_mph=data.get("impact_mph"),
                        action_note=str(data.get("action_note", "") or ""),
                        hud_text=str(data.get("hud_text", "") or ""),
                    )
                    report.samples.append(sample)
                    return report.samples[-1]

                t_start = time.monotonic()
                first = take_sample("ready", t_start)
                report.hud_text = first.hud_text
                take_shot("start")
                mid_done = False
                pressed: set[str] = set()
                try:
                    while time.monotonic() - t_start < seconds:
                        for label, keys, hold_ms in script:
                            remaining_ms = seconds * 1000.0 - (
                                time.monotonic() - t_start
                            ) * 1000.0
                            if remaining_ms <= 0:
                                break
                            hold = int(min(hold_ms, remaining_ms))
                            if hold <= 0:
                                break
                            pre = report.samples[-1]
                            segment_samples: list[DriveSample] = []
                            for key in keys:
                                page.keyboard.down(key)
                                pressed.add(key)
                            segment_started = time.monotonic()
                            while True:
                                elapsed_ms = (time.monotonic() - segment_started) * 1000.0
                                if elapsed_ms >= hold:
                                    break
                                wait = min(SAMPLE_STEP_MS, hold - elapsed_ms)
                                page.wait_for_timeout(wait)
                                segment_samples.append(take_sample(label, t_start))
                                played_now = time.monotonic() - t_start
                                if not mid_done and played_now >= seconds / 2.0:
                                    take_shot("mid")
                                    mid_done = True
                            spent = int((time.monotonic() - segment_started) * 1000.0)
                            for key in keys:
                                page.keyboard.up(key)
                                pressed.discard(key)
                            last = segment_samples[-1] if segment_samples else report.samples[-1]
                            report.segments.append(
                                DriveSegment(
                                    label=label,
                                    keys="+".join(keys) if keys else "none",
                                    duration_ms=spent,
                                    start_speed_mph=pre.speed_mph,
                                    end_speed_mph=last.speed_mph,
                                    bearing_change_deg=round(
                                        angle_delta(pre.bearing, last.bearing), 1
                                    ),
                                    start_altitude_m=pre.altitude_m,
                                    end_altitude_m=last.altitude_m,
                                    collisions=sum(
                                        1 for s in segment_samples if s.collision
                                    ),
                                )
                            )
                finally:
                    for key in list(pressed):
                        try:
                            page.keyboard.up(key)
                        except PlaywrightError:
                            pass
                report.played_seconds = round(time.monotonic() - t_start, 1)
                take_shot("end")
                if report.samples:
                    report.hud_text = report.samples[-1].hud_text or report.hud_text
                report.metrics = summarize_samples(report.samples, report.segments)
            else:
                report.metrics = summarize_samples([], [])
        finally:
            context.close()
            browser.close()

    report.console_errors = console_errors[:5]
    report.page_errors = page_errors[:5]
    report.failed_requests = failed_requests[:5]
    report.findings = findings_from_report(report)
    return report
