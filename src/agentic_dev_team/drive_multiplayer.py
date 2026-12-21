"""Play the TheDorey Street drive game as several players in one room.

The agent opens two or more separate headless browser contexts on /drive. The
first page starts a solo drive to build the street, then joins the room; the
other pages join from the landing page. All pages then hold the real keyboard
controls at the same time while the agent samples each HUD, the scoreboard, the
paintball hit feed and the room state. At the end one player leaves the room
and the agent checks whether the remaining scoreboard drops them.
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
from .drive_agent import (
    FRAMES_READ_JS,
    FRAMES_START_JS,
    MAX_CONTROLS_TEXT,
    MULTIPLAYER_FEED_RECORDER_JS,
    MULTIPLAYER_FLY_SCRIPT,
    MULTIPLAYER_PLAY_SCRIPT,
    MULTIPLAYER_SAMPLE_JS,
    SAMPLE_STEP_MS,
    DriveSample,
    DriveSegment,
    PlaySegment,
    _clip,
    _timeline_samples,
    angle_delta,
    distance_m,
    parse_speed_mph,
    summarize_samples,
)
from .explore import Finding, normalize_url, request_failure_text
from .llm import ModelRouter


@dataclass(slots=True)
class MultiplayerPlayerReport:
    index: int
    name: str = ""
    mode: str = "drive"
    joined: bool = False
    join_ms: int = 0
    error: str | None = None
    status_text: str = ""
    hud_text: str = ""
    scoreboard_text: str = ""
    paint_feed: list[str] = field(default_factory=list)
    samples: list[DriveSample] = field(default_factory=list)
    segments: list[DriveSegment] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MultiplayerReport:
    start_url: str
    city: str
    player_count: int
    requested_seconds: float
    modes: list[str] = field(default_factory=list)
    played_seconds: float = 0.0
    started: bool = False
    start_ms: int = 0
    error: str | None = None
    controls_text: str = ""
    players: list[MultiplayerPlayerReport] = field(default_factory=list)
    leave_tested: bool = False
    leave_observed: bool | None = None
    leave_ms: int | None = None
    leave_detail: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    screenshots: list[dict[str, str]] = field(default_factory=list)


def player_name_from_row(text: str) -> str:
    """Read a clean callsign from a scoreboard row like '1. \\U0001f451 Driver 10'."""
    row = " ".join(str(text or "").split())
    row = re.sub(r"^\d+\.\s*", "", row)
    row = row.replace("\U0001f451", " ").replace("\U0001f681", " ")
    row = re.sub(r"\bbot\b", " ", row)
    return " ".join(row.split())


def _scoreboard_people(sample: DriveSample) -> list[str]:
    return sorted(
        {
            name
            for name in (player_name_from_row(row) for row in sample.scoreboard_names)
            if name
        }
    )


def _name_mode(name: str) -> str:
    """Read the ride from an anonymous callsign: Pilot flies, Driver drives."""
    clean = player_name_from_row(name)
    if clean.lower().startswith("pilot"):
        return "fly"
    if clean.lower().startswith("driver"):
        return "drive"
    return ""


def _cross_mode_hits(player: MultiplayerPlayerReport) -> list[str]:
    """Hit feed rows where a Pilot and a Driver painted each other."""
    rows: list[str] = []
    for sample in player.samples:
        self_name = player_name_from_row(sample.self_name or player.name)
        for row in sample.paint_feed:
            if "\u2192" not in row:
                continue
            shooter, victim = (part.strip() for part in row.split("\u2192", 1))
            shooter = self_name if shooter.lower() == "you" else player_name_from_row(shooter)
            victim = self_name if victim.lower() == "you" else player_name_from_row(victim)
            shooter_mode = _name_mode(shooter)
            victim_mode = _name_mode(victim)
            if shooter_mode and victim_mode and shooter_mode != victim_mode:
                rows.append(f"{shooter} \u2192 {victim}")
    return rows


def _scores_from_samples(
    players: list[MultiplayerPlayerReport],
) -> tuple[dict[str, int], dict[str, str]]:
    """Highest score and ride each scoreboard row showed during the session."""
    scores: dict[str, int] = {}
    modes: dict[str, str] = {}
    for player in players:
        for sample in player.samples:
            for row in sample.scoreboard_rows:
                name = player_name_from_row(str(row.get("player") or row.get("name") or ""))
                if not name:
                    continue
                mode = str(row.get("mode") or "")
                if mode:
                    modes.setdefault(name, mode)
                score = row.get("score")
                if score is not None:
                    try:
                        value = int(score)
                    except (TypeError, ValueError):
                        continue
                    if value > scores.get(name, 0):
                        scores[name] = value
    return scores, modes


def summarize_multiplayer(
    players: list[MultiplayerPlayerReport],
    *,
    leave_tested: bool = False,
    leave_observed: bool | None = None,
) -> dict[str, Any]:
    """Turn a room session into reviewable aggregate metrics."""
    joined = [p for p in players if p.joined]
    all_samples = [s for p in players for s in p.samples]
    fps_values = [s.fps for s in all_samples if s.fps is not None]
    scoreboard_counts: list[int] = []
    others_seen: list[int] = []
    feed_rows: list[int] = []
    feed_unique: set[str] = set()
    fired = False
    for player in players:
        if any(seg.label == "fire" for seg in player.segments):
            fired = True
        for sample in player.samples:
            people = _scoreboard_people(sample)
            if people:
                scoreboard_counts.append(len(people))
                self_name = player_name_from_row(sample.self_name or player.name)
                others = [name for name in people if name != self_name]
                others_seen.append(len(others))
            if sample.paint_feed:
                feed_rows.append(len(sample.paint_feed))
                feed_unique.update(sample.paint_feed)
    separations: list[float] = []
    if len(players) >= 2 and players[0].samples and players[1].samples:
        first, second = players[0], players[1]
        for sample in second.samples:
            # Samples are taken one page after the other, so match by nearest
            # sample time rather than requiring an exact millisecond.
            other = min(first.samples, key=lambda s: abs(s.t_ms - sample.t_ms))
            if (
                abs(other.t_ms - sample.t_ms) <= 500
                and None not in (sample.lat, sample.lon, other.lat, other.lon)
            ):
                separations.append(
                    distance_m(
                        float(other.lat), float(other.lon), float(sample.lat), float(sample.lon)
                    )
                )
    speeds = [abs(s.speed_mph) for s in all_samples] or [0.0]
    mode_counts = {"drive": 0, "fly": 0}
    for player in joined or players:
        mode = player.mode if player.mode in mode_counts else "drive"
        mode_counts[mode] += 1
    cross_rows = 0
    cross_feed: set[str] = set()
    for player in players:
        hits = _cross_mode_hits(player)
        cross_rows += len(hits)
        cross_feed.update(hits)
    drive_to_fly: set[str] = set()
    fly_to_drive: set[str] = set()
    for hit in cross_feed:
        shooter, victim = (part.strip() for part in hit.split("\u2192", 1))
        if _name_mode(shooter) == "drive" and _name_mode(victim) == "fly":
            drive_to_fly.add(hit)
        elif _name_mode(shooter) == "fly" and _name_mode(victim) == "drive":
            fly_to_drive.add(hit)
    scores, row_modes = _scores_from_samples(players)
    joined_names = [player_name_from_row(p.name) for p in joined if p.name]
    joined_scores = {name: scores.get(name, 0) for name in joined_names if name}
    scoreboard_modes = {"drive": 0, "fly": 0}
    for name in joined_names:
        mode = row_modes.get(name, "")
        if mode in scoreboard_modes:
            scoreboard_modes[mode] += 1
    return {
        "players": len(players),
        "players_joined": len(joined),
        "modes": mode_counts,
        "scoreboard_modes": scoreboard_modes,
        "scoreboard_max_players": max(scoreboard_counts) if scoreboard_counts else 0,
        "others_seen_min": min(others_seen) if others_seen else 0,
        "others_seen_max": max(others_seen) if others_seen else 0,
        "paint_fired": fired,
        "paint_feed_samples": len(feed_rows),
        "paint_feed_rows_max": max(feed_rows) if feed_rows else 0,
        "paint_feed_unique": sorted(feed_unique)[:10],
        "cross_mode_hit_samples": cross_rows,
        "cross_mode_hits_unique": len(cross_feed),
        "cross_mode_hits": sorted(cross_feed)[:10],
        "cross_mode_drive_to_fly": len(drive_to_fly),
        "cross_mode_fly_to_drive": len(fly_to_drive),
        "joined_scores": joined_scores,
        "max_points": max(scores.values()) if scores else 0,
        "min_separation_m": round(min(separations), 1) if separations else None,
        "avg_separation_m": round(sum(separations) / len(separations), 1) if separations else None,
        "max_speed_mph": round(
            max([p.metrics.get("max_speed_mph", 0.0) for p in players] or [0.0]), 1
        ),
        "avg_speed_mph": round(sum(speeds) / len(speeds), 1),
        "distance_m": round(sum(p.metrics.get("distance_m", 0.0) for p in players), 1),
        "collisions_total": sum(p.metrics.get("collision_samples", 0) for p in players),
        "max_impact_mph": round(
            max([p.metrics.get("max_impact_mph", 0.0) for p in players] or [0.0]), 1
        ),
        "over_limit_samples": sum(p.metrics.get("over_limit_samples", 0) for p in players),
        "max_over_limit_mph": round(
            max([p.metrics.get("max_over_limit_mph", 0.0) for p in players] or [0.0]), 1
        ),
        "fps_avg_headless": round(sum(fps_values) / len(fps_values), 1) if fps_values else None,
        "leave_tested": leave_tested,
        "leave_observed": leave_observed,
    }


def findings_from_multiplayer_report(report: MultiplayerReport) -> list[Finding]:
    """Rule findings for a multiplayer room session."""
    findings: list[Finding] = []
    url = report.start_url
    for text in report.console_errors[:5]:
        findings.append(Finding("error", "drive-mp-console-error", url, _clip(text, 300)))
    for text in report.page_errors[:5]:
        findings.append(Finding("error", "drive-mp-page-error", url, _clip(text, 300)))
    for text in report.failed_requests[:5]:
        findings.append(Finding("warn", "drive-mp-failed-request", url, _clip(text, 300)))
    if not report.started:
        findings.append(
            Finding("error", "drive-mp-start-failed", url, report.error or "the room never started")
        )
        return findings
    if report.start_ms > 30000:
        findings.append(
            Finding(
                "warn",
                "drive-mp-slow-start",
                url,
                f"the room took {report.start_ms} ms for every player to join",
            )
        )
    joined = [p for p in report.players if p.joined]
    for player in report.players:
        if not player.joined:
            findings.append(
                Finding(
                    "error",
                    "drive-mp-join-failed",
                    url,
                    f"player {player.index + 1} did not join: "
                    f"{player.error or player.status_text or 'no reason'}",
                )
            )
    metrics = report.metrics
    if joined and metrics.get("scoreboard_max_players", 0) < len(joined):
        findings.append(
            Finding(
                "warn",
                "drive-mp-players-missing",
                url,
                f"the scoreboard showed at most {metrics.get('scoreboard_max_players', 0)} of "
                f"{len(joined)} joined players",
            )
        )
    if len(joined) >= 2 and metrics.get("others_seen_min", 0) < 1:
        findings.append(
            Finding(
                "warn",
                "drive-mp-peer-not-seen",
                url,
                "at least one player never saw another player in the scoreboard",
            )
        )
    modes = metrics.get("modes") or {}
    if modes.get("drive", 0) and modes.get("fly", 0):
        if metrics.get("cross_mode_hits_unique", 0) == 0:
            findings.append(
                Finding(
                    "warn",
                    "drive-mp-no-cross-mode-hits",
                    url,
                    "flying and driving players did not paint each other in this session",
                )
            )
        elif (
            metrics.get("cross_mode_drive_to_fly", 0) == 0
            or metrics.get("cross_mode_fly_to_drive", 0) == 0
        ):
            missing = (
                "cars never painted the plane"
                if metrics.get("cross_mode_drive_to_fly", 0) == 0
                else "the plane never painted a car"
            )
            findings.append(
                Finding(
                    "warn",
                    "drive-mp-one-way-paint",
                    url,
                    f"only one direction scored: {missing}",
                )
            )
        joined_scores = metrics.get("joined_scores") or {}
        if joined_scores and not any(value > 0 for value in joined_scores.values()):
            findings.append(
                Finding(
                    "warn",
                    "drive-mp-no-points",
                    url,
                    "no player scored a point in the mixed room",
                )
            )
    for player in joined:
        name = player_name_from_row(player.name)
        row_mode = ""
        for sample in player.samples:
            for row in sample.scoreboard_rows:
                row_name = player_name_from_row(
                    str(row.get("player") or row.get("name") or "")
                )
                if row_name == name and row.get("mode"):
                    row_mode = str(row.get("mode"))
        if row_mode and row_mode != player.mode:
            findings.append(
                Finding(
                    "warn",
                    "drive-mp-mode-mismatch",
                    url,
                    f"player {player.index + 1} joined as {player.mode} "
                    f"but the scoreboard shows {row_mode}",
                )
            )
    for player in joined:
        if (
            player.metrics.get("max_speed_mph", 0.0) < 5.0
            and player.metrics.get("distance_m", 0.0) < 5.0
        ):
            if player.mode == "fly" and any("Space" in seg.keys for seg in player.segments):
                # A hovering plane that fires is not stuck: it is flying low on
                # purpose to paint a car inside the ball's reach.
                continue
            findings.append(
                Finding(
                    "warn",
                    "drive-mp-no-movement",
                    url,
                    f"player {player.index + 1} did not move (max "
                    f"{player.metrics.get('max_speed_mph', 0)} mph, "
                    f"{player.metrics.get('distance_m', 0)} m)",
                )
            )
    if report.leave_tested and report.leave_observed is False:
        findings.append(
            Finding(
                "warn",
                "drive-mp-leave-not-reflected",
                url,
                "the remaining scoreboard did not drop a player after one player left the room",
            )
        )
    return findings


def _multiplayer_facts_text(report: MultiplayerReport, max_chars: int = 10000) -> str:
    metrics = report.metrics
    lines: list[str] = [
        f"Game: TheDorey Street drive, URL {report.start_url}",
        f"Run: city {report.city}, mode multiplayer free-for-all room, players {report.player_count}, "
        f"rides {json.dumps(report.metrics.get('modes', {}))}, "
        f"planned {report.requested_seconds:.0f} s, played {report.played_seconds:.1f} s",
        f"Started: {report.started}"
        + (f" in {report.start_ms} ms" if report.started else f" ({report.error})"),
        f"Leave test: tested={report.leave_tested}, observed={report.leave_observed}"
        + (f" in {report.leave_ms} ms" if report.leave_ms is not None else "")
        + (f" ({report.leave_detail})" if report.leave_detail else ""),
        "",
        "Room metrics:",
        json.dumps(metrics, ensure_ascii=False),
        "",
        "Players:",
    ]
    for player in report.players:
        state = "joined" if player.joined else f"not joined ({player.error or player.status_text})"
        score = (report.metrics.get("joined_scores") or {}).get(
            player_name_from_row(player.name), 0
        )
        lines.append(
            f"- Player {player.index + 1} ({player.name or 'unknown'}, "
            f"{'flying' if player.mode == 'fly' else 'driving'}): {state} in "
            f"{player.join_ms} ms, max {player.metrics.get('max_speed_mph', 0)} mph, avg "
            f"{player.metrics.get('avg_speed_mph', 0)} mph, {player.metrics.get('distance_m', 0)} m, "
            f"collisions {player.metrics.get('collision_samples', 0)}, "
            f"max impact {player.metrics.get('max_impact_mph', 0)} mph, "
            f"score {score} pts, "
            f"action notes {player.metrics.get('action_notes', [])}"
        )
        if player.scoreboard_text:
            lines.append(f"  scoreboard: {player.scoreboard_text}")
        if player.paint_feed:
            lines.append(f"  hit feed: {player.paint_feed[:8]}")
        lines.append(f"  HUD: {player.hud_text or '(none captured)'}")
    lines.extend(
        ["", "Input segments (keys, duration, speed before -> after, heading change, collisions):"]
    )
    for player in report.players:
        for seg in player.segments:
            lines.append(
                f"- P{player.index + 1} {seg.label} [{seg.keys}] {seg.duration_ms} ms: "
                f"{seg.start_speed_mph:.0f} -> {seg.end_speed_mph:.0f} mph, "
                f"heading {seg.bearing_change_deg:+.1f} deg, collisions {seg.collisions}"
            )
    lines.extend(["", "Findings:"])
    if report.findings:
        for finding in report.findings[:30]:
            lines.append(f"- [{finding.severity}] {finding.kind}: {finding.message}")
    else:
        lines.append("- none")
    lines.extend(
        [
            "",
            "Controls sheet shown on the page:",
            report.controls_text or "(not found)",
            "",
            "Notes for the reviewer:",
            "- The browsers are headless Chromium using software rendering (SwiftShader), so the "
            "frame rate above is not a GPU performance measurement. Do not judge graphics "
            "performance from it.",
            "- Each player is its own headless browser context on one LAN room, driven by the "
            "same scripted keyboard controls. Nobody played by hand, with a gamepad, touch, voice "
            "or a headset, and bots/police were not tested beyond what the room spawned.",
            "- Some players drove cars and some flew planes in the same room. Paint crosses "
            "modes when the ball's arc can reach the target's height: a plane must come down "
            "low to paint a car, and a driver can paint a plane that low. A plane at cruising "
            "height cannot be painted from the road.",
            "- Paintball hits appear in the scoreboard hit feed; each hit pays 1 point for any "
            "ride, and scores and health bars are in the scoreboard text captured above.",
        ]
    )
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n... (truncated)"
    return text


def recommend_drive_multiplayer(
    config: AppConfig,
    report: MultiplayerReport,
    *,
    router: ModelRouter | None = None,
) -> str:
    """Ask the model for multiplayer improvement ideas from a room session."""
    facts = _multiplayer_facts_text(report)
    prompt = (
        "Role: explorer\n"
        "You are a game-playing tester and a player of a 3D city driving game called\n"
        "'Street drive' (TheDorey.com). Two or more headless Chromium pages joined the\n"
        "same free-for-all multiplayer room as a mix of cars and planes, fired\n"
        "paintballs at each other, and sampled the HUD, scoreboard, hit feed and frame\n"
        "rate. Read the play facts and recommend how to make the MULTIPLAYER room\n"
        "better for players.\n\n"
        "Rules:\n"
        "- Focus on multiplayer playability, fun, fairness, feedback, room discovery,\n"
        "  controls, HUD/scoreboard, mixed car/plane fights, and network/room experience.\n"
        "- Base every point on the facts below. Do not invent errors, numbers, or\n"
        "  features. The facts list the HUD, controls and room state that exist; do not\n"
        "  propose something that already exists as if it were missing, you may suggest\n"
        "  how to improve it.\n"
        "- Do not treat the headless software-renderer frame rate as real GPU speed.\n"
        "- Give at most 8 items, most impactful first. For each item give:\n"
        "  Problem or opportunity (with the fact it rests on), Recommendation\n"
        "  (specific and buildable), Area, and Priority (high, medium, or low).\n"
        "- Do not ask for secrets, deploy access, or changes to the test runner.\n\n"
        f"Facts:\n{facts}\n"
    )
    model_router = router or ModelRouter(config)
    return model_router.invoke(role="explorer", prompt=prompt, retries=1, request_timeout=180)


def multiplayer_report_to_markdown(report: MultiplayerReport, recommendations: str) -> str:
    lines = [
        "# Drive multiplayer play report",
        "",
        f"- URL: {report.start_url}",
        f"- City: {report.city} · room free-for-all · players: {report.player_count}",
        f"- Played: {report.played_seconds:.1f} s of {report.requested_seconds:.0f} s",
        f"- Started: {report.started}"
        + (f" in {report.start_ms} ms" if report.started else f" ({report.error})"),
        f"- Findings: {len(report.findings)} "
        f"({sum(1 for f in report.findings if f.severity == 'error')} error, "
        f"{sum(1 for f in report.findings if f.severity == 'warn')} warn)",
        f"- Leave test: tested={report.leave_tested}, observed={report.leave_observed}"
        + (f" in {report.leave_ms} ms" if report.leave_ms is not None else "")
        + (f" ({report.leave_detail})" if report.leave_detail else ""),
        "",
        "## Room metrics",
        "",
        "| Metric | Value |",
        "|---|---|",
    ]
    for key, value in report.metrics.items():
        lines.append(f"| {key} | {value} |")
    lines.extend(
        [
            "",
            "## Players",
            "",
            "| Player | Name | Ride | Joined | Join ms | Max mph | Avg mph | Distance m | Collisions | Max impact mph | Score pts |",
            "|---|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    joined_scores = report.metrics.get("joined_scores") or {}
    for player in report.players:
        score = joined_scores.get(player_name_from_row(player.name), 0)
        lines.append(
            f"| {player.index + 1} | {player.name or '?'} | "
            f"{'fly' if player.mode == 'fly' else 'drive'} | {player.joined} | "
            f"{player.join_ms} | "
            f"{player.metrics.get('max_speed_mph', 0)} | {player.metrics.get('avg_speed_mph', 0)} | "
            f"{player.metrics.get('distance_m', 0)} | "
            f"{player.metrics.get('collision_samples', 0)} | "
            f"{player.metrics.get('max_impact_mph', 0)} | {score} |"
        )
    lines.extend(["", "## Input segments", ""])
    any_segments = False
    for player in report.players:
        if not player.segments:
            continue
        if not any_segments:
            lines.extend(
                [
                    "| Player | Action | Keys | ms | Speed mph | Heading change | Collisions |",
                    "|---|---|---|---|---|---|---|",
                ]
            )
            any_segments = True
        for seg in player.segments:
            lines.append(
                f"| P{player.index + 1} | {seg.label} | {seg.keys} | {seg.duration_ms} | "
                f"{seg.start_speed_mph:.0f} -> {seg.end_speed_mph:.0f} | "
                f"{seg.bearing_change_deg:+.1f} | {seg.collisions} |"
            )
    if not any_segments:
        lines.append("- none")
    lines.extend(["", "## Timeline", ""])
    timeline_rows: list[tuple[int, int, DriveSample]] = []
    for player in report.players:
        for sample in _timeline_samples(player.samples, limit=30):
            timeline_rows.append((sample.t_ms, player.index + 1, sample))
    timeline_rows.sort(key=lambda item: (item[0], item[1]))
    if timeline_rows:
        lines.extend(
            [
                "| t s | Player | Action | Speed | Bearing | Collision | FPS |",
                "|---|---|---|---|---|---|---|",
            ]
        )
        for t_ms, index, sample in timeline_rows[:80]:
            lines.append(
                f"| {t_ms / 1000:.2f} | P{index} | {sample.action} | "
                f"{sample.speed_text or sample.speed_mph} | {sample.bearing} | "
                f"{sample.collision or ''} | {sample.fps if sample.fps is not None else ''} |"
            )
    else:
        lines.append("- none")
    lines.extend(["", "## Room, HUD and controls observed", ""])
    for player in report.players:
        lines.append(f"### Player {player.index + 1} ({player.name or 'unknown'})")
        lines.append("")
        lines.append("- Status: " + (player.status_text or "(no room status captured)"))
        lines.append("- HUD: " + (player.hud_text or "(none captured)"))
        lines.append("- Scoreboard: " + (player.scoreboard_text or "(none captured)"))
        lines.append(
            "- Hit feed: " + (", ".join(player.paint_feed) if player.paint_feed else "(none)")
        )
        lines.append("")
    lines.append("- Controls: " + (report.controls_text or "(not found)"))
    lines.extend(["", "## Findings", ""])
    if report.findings:
        for finding in report.findings:
            lines.append(
                f"- **{finding.severity}** `{finding.kind}` {finding.url}: {finding.message}"
            )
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


def multiplayer_report_to_dict(report: MultiplayerReport, recommendations: str) -> dict[str, Any]:
    return {
        "report": asdict(report),
        "recommendations": recommendations,
    }


def _screenshot_names(players: int) -> dict[tuple[int, str], str]:
    names: dict[tuple[int, str], str] = {}
    for index in range(players):
        names[(index, "start")] = f"drive-mp-p{index + 1}-01-start.png"
        names[(index, "mid")] = f"drive-mp-p{index + 1}-02-mid.png"
        names[(index, "end")] = f"drive-mp-p{index + 1}-03-end.png"
    return names


def play_drive_multiplayer(
    start_url: str,
    *,
    city: str = "Phoenix",
    player_count: int = 2,
    seconds: float = 45.0,
    viewport: tuple[int, int] = (1280, 720),
    start_timeout_ms: int = 60_000,
    settle_ms: int = 1000,
    screenshot_dir: Path | str | None = None,
    script: tuple[PlaySegment, ...] = MULTIPLAYER_PLAY_SCRIPT,
    fly_script: tuple[PlaySegment, ...] = MULTIPLAYER_FLY_SCRIPT,
    modes: list[str] | None = None,
    leave_check: bool = True,
) -> MultiplayerReport:
    """Join a room with several browser contexts, play together, and measure it.

    By default the rides alternate: player 1 drives, player 2 flies, player 3
    drives, and so on. Pass ``modes`` (``drive``/``fly``) to choose them.
    """
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "Playwright is not installed. Run: pip install playwright && playwright install chromium"
        ) from exc

    player_count = max(2, int(player_count))
    url = normalize_url(start_url)
    chosen: list[str] = []
    for raw_mode in modes or []:
        word = str(raw_mode).strip().lower()
        if word:
            chosen.append("fly" if word in ("fly", "flying", "plane") else "drive")
    if not chosen:
        chosen = ["drive" if index % 2 == 0 else "fly" for index in range(player_count)]
    while len(chosen) < player_count:
        chosen.append("drive" if len(chosen) % 2 == 0 else "fly")
    chosen = chosen[:player_count]
    report = MultiplayerReport(
        start_url=url,
        city=city,
        player_count=player_count,
        requested_seconds=float(seconds),
        modes=chosen,
    )
    report.players = [
        MultiplayerPlayerReport(index=index, mode=chosen[index])
        for index in range(player_count)
    ]
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    shots = Path(screenshot_dir) if screenshot_dir else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    shot_names = _screenshot_names(player_count)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        contexts = []
        pages = []
        started_clock = time.monotonic()

        def wire(page: Any, label: str) -> None:
            page.on(
                "console",
                lambda message: console_errors.append(f"{label}: {_clip(message.text, 260)}")
                if message.type == "error"
                else None,
            )
            page.on(
                "pageerror",
                lambda error: page_errors.append(f"{label}: {_clip(str(error), 260)}"),
            )
            page.on(
                "response",
                lambda response: failed_requests.append(
                    f"{label}: HTTP {response.status} {response.url}"
                )
                if response.status >= 400
                else None,
            )

            def on_request_failed(request: Any) -> None:
                text = request_failure_text(request.method, request.url, request.failure)
                if text:
                    failed_requests.append(f"{label}: {text}")

            page.on("requestfailed", on_request_failed)

        try:
            for index in range(player_count):
                context = browser.new_context(
                    viewport={"width": viewport[0], "height": viewport[1]}
                )
                contexts.append(context)
                page = context.new_page()
                pages.append(page)
                wire(page, f"P{index + 1}")

            def hud_ready(page: Any) -> bool:
                try:
                    return (
                        page.locator("#drive-hud").count() > 0
                        and page.locator(".drive-page--immersive").count() > 0
                    )
                except PlaywrightError:
                    return False

            def pick_city(page: Any) -> None:
                chips = page.locator(".drive-chip")
                if chips.count():
                    chosen = page.locator(".drive-chip").filter(has_text=city)
                    chip = chosen.first if chosen.count() else chips.first
                    try:
                        chip.dispatch_event("click")
                        page.wait_for_timeout(250)
                    except PlaywrightError:
                        pass

            def room_connected(page: Any) -> bool:
                try:
                    state = page.locator(".drive-multiplayer-state")
                    return state.count() > 0 and "Room connected" in state.first.inner_text()
                except PlaywrightError:
                    return False

            def install_feed(page: Any) -> None:
                try:
                    page.evaluate(MULTIPLAYER_FEED_RECORDER_JS)
                except PlaywrightError:
                    pass

            def wait_join_click(page: Any, deadline: float, mode: str) -> bool:
                try:
                    selector = "#drive-join-fly" if mode == "fly" else "#drive-join-drive"
                    mode_button = page.locator(selector)
                    if mode_button.count() and mode_button.first.is_visible():
                        if mode_button.first.get_attribute("aria-pressed") != "true":
                            mode_button.first.dispatch_event("click")
                            page.wait_for_timeout(150)
                except PlaywrightError:
                    pass
                button = page.locator(".drive-multiplayer-join .drive-btn--go").first
                while time.monotonic() < deadline:
                    try:
                        if button.count() and button.is_visible() and not button.is_disabled():
                            button.dispatch_event("click")
                            return True
                    except PlaywrightError:
                        pass
                    page.wait_for_timeout(250)
                return False

            # Every later page loads while player 1 builds the street: at ~3 fps
            # on a headless box, loading them one after another after the room
            # exists pushes a 4-player join past any start timeout.
            preloaded = [False] * player_count
            for index in range(1, player_count):
                page = pages[index]
                player = report.players[index]
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                    preloaded[index] = True
                except PlaywrightTimeoutError:
                    player.error = "page did not finish loading in 30000 ms"
                except PlaywrightError as exc:
                    player.error = _clip(str(exc), 300)

            # Player 1 builds the street and then joins the room; the rest join
            # the room that already has a route.
            first_page = pages[0]
            first_player = report.players[0]
            deadline = started_clock + start_timeout_ms / 1000.0
            try:
                first_page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            except PlaywrightTimeoutError:
                first_player.error = "page did not finish loading in 30000 ms"
            except PlaywrightError as exc:
                first_player.error = _clip(str(exc), 300)
            first_page.wait_for_timeout(1500)
            if not first_player.error:
                try:
                    opener = first_page.locator("#drive-controls-open")
                    if opener.count() and opener.first.is_visible():
                        opener.first.dispatch_event("click")
                        first_page.wait_for_timeout(300)
                        sheet = first_page.locator("#drive-controls-sheet")
                        if sheet.count():
                            report.controls_text = _clip(
                                sheet.first.inner_text(), MAX_CONTROLS_TEXT
                            )
                        first_page.keyboard.press("Escape")
                        first_page.wait_for_timeout(250)
                except PlaywrightError:
                    pass
                pick_city(first_page)
                solo_selector = (
                    "#drive-start-solo-fly"
                    if first_player.mode == "fly"
                    else "#drive-start-solo-drive"
                )
                solo_button = first_page.locator(solo_selector)
                clicked_solo = False
                while time.monotonic() < deadline:
                    try:
                        if solo_button.count() and solo_button.first.is_visible():
                            if not solo_button.first.is_disabled():
                                solo_button.first.dispatch_event("click")
                                clicked_solo = True
                                break
                    except PlaywrightError:
                        pass
                    first_page.wait_for_timeout(250)
                if not clicked_solo:
                    first_player.error = f"start button '{solo_selector}' was not available"
                else:
                    while time.monotonic() < deadline and not hud_ready(first_page):
                        first_page.wait_for_timeout(250)
                    if not hud_ready(first_page):
                        first_player.error = "the solo HUD did not appear before joining the room"

            if not first_player.error:
                if wait_join_click(first_page, deadline, first_player.mode):
                    join_clicked_at = time.monotonic()
                    while time.monotonic() < deadline and not room_connected(first_page):
                        first_page.wait_for_timeout(250)
                    if room_connected(first_page):
                        first_player.joined = True
                        first_player.join_ms = int((time.monotonic() - join_clicked_at) * 1000)
                        install_feed(first_page)
                    else:
                        first_player.error = "the room did not reach 'Room connected'"
                else:
                    first_player.error = "join button was not available on the page"

            for index in range(1, player_count):
                page = pages[index]
                player = report.players[index]
                if not preloaded[index]:
                    player.error = None
                    try:
                        page.goto(url, wait_until="domcontentloaded", timeout=30_000)
                        preloaded[index] = True
                    except PlaywrightTimeoutError:
                        player.error = "page did not finish loading in 30000 ms"
                    except PlaywrightError as exc:
                        player.error = _clip(str(exc), 300)
                page.wait_for_timeout(600 if preloaded[index] else 1800)
                if player.error:
                    continue
                pick_city(page)
                melee_selector = (
                    "#drive-start-melee-fly"
                    if player.mode == "fly"
                    else "#drive-start-melee-drive"
                )
                melee = page.locator(melee_selector)
                clicked = False
                while time.monotonic() < deadline:
                    try:
                        if (
                            melee.count()
                            and melee.first.is_visible()
                            and not melee.first.is_disabled()
                        ):
                            melee.first.dispatch_event("click")
                            clicked = True
                            break
                    except PlaywrightError:
                        pass
                    page.wait_for_timeout(250)
                if clicked:
                    join_clicked_at = time.monotonic()
                    while time.monotonic() < deadline and not (
                        room_connected(page) and hud_ready(page)
                    ):
                        page.wait_for_timeout(250)
                    if room_connected(page) and hud_ready(page):
                        player.joined = True
                        player.join_ms = int((time.monotonic() - join_clicked_at) * 1000)
                        install_feed(page)
                    else:
                        player.error = "the room did not reach 'Room connected' with the HUD"
                else:
                    player.error = (
                        f"join button '{melee_selector}' was not available on the landing page"
                    )

            joined_players = [p for p in report.players if p.joined]
            report.started = len(joined_players) == player_count
            if not report.started:
                reasons = [
                    f"P{p.index + 1}: {p.error}"
                    for p in report.players
                    if not p.joined and p.error
                ]
                report.error = "; ".join(reasons) or "not every player joined the room"
            else:
                report.start_ms = int((time.monotonic() - started_clock) * 1000)

            if report.started:
                # Let the room settle and wait for every scoreboard to list the
                # players who joined.
                for page in pages:
                    try:
                        page.bring_to_front()
                        page.wait_for_timeout(settle_ms)
                    except PlaywrightError:
                        pass
                for page in pages:
                    try:
                        page.bring_to_front()
                        page.evaluate(FRAMES_START_JS)
                    except PlaywrightError:
                        pass
                sync_deadline = time.monotonic() + 10.0
                while time.monotonic() < sync_deadline:
                    counts = []
                    for page in pages:
                        try:
                            data = page.evaluate(MULTIPLAYER_SAMPLE_JS) or {}
                            counts.append(len(data.get("scoreboard_names") or []))
                        except PlaywrightError:
                            counts.append(0)
                    if len(counts) == player_count and all(c >= player_count for c in counts):
                        break
                    try:
                        pages[0].wait_for_timeout(250)
                    except PlaywrightError:
                        break

                clock: dict[int, dict[str, Any]] = {
                    index: {"last_t": None, "last_frames": 0} for index in range(player_count)
                }

                def take_shot(actor_index: int, phase: str) -> None:
                    if not shots:
                        return
                    name = shot_names.get(
                        (actor_index, phase), f"drive-mp-p{actor_index + 1}-{phase}.png"
                    )
                    target = shots / name
                    try:
                        pages[actor_index].bring_to_front()
                        pages[actor_index].screenshot(path=str(target), full_page=False)
                    except PlaywrightError:
                        return
                    label = f"Player {actor_index + 1} {phase}"
                    if not any(item.get("label") == label for item in report.screenshots):
                        report.screenshots.append({"label": label, "name": name, "path": str(target)})

                def take_sample(actor_index: int, action: str, t_start: float) -> DriveSample:
                    page = pages[actor_index]
                    player = report.players[actor_index]
                    data: dict[str, Any] = {}
                    try:
                        data = page.evaluate(MULTIPLAYER_SAMPLE_JS) or {}
                    except PlaywrightError:
                        data = {}
                    fps: float | None = None
                    try:
                        frames = page.evaluate(FRAMES_READ_JS) or {}
                        now_t = float(frames.get("t", 0.0))
                        now_frames = int(frames.get("frames", 0))
                        seen = clock[actor_index]
                        if seen["last_t"] is not None:
                            elapsed_s = (now_t - seen["last_t"]) / 1000.0
                            if elapsed_s > 0.05:
                                fps = round((now_frames - seen["last_frames"]) / elapsed_s, 1)
                        seen["last_t"] = now_t
                        seen["last_frames"] = now_frames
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
                        self_name=str(data.get("self_name", "") or ""),
                        scoreboard_names=[str(n) for n in (data.get("scoreboard_names") or [])],
                        scoreboard_rows=[
                            dict(row)
                            for row in (data.get("scoreboard_rows") or [])
                            if isinstance(row, dict)
                        ],
                        paint_feed=[str(n) for n in (data.get("paint_feed") or [])],
                        status_text=str(data.get("status_text", "") or ""),
                        hud_text=str(data.get("hud_text", "") or ""),
                    )
                    player.samples.append(sample)
                    if sample.self_name and not player.name:
                        player.name = player_name_from_row(sample.self_name)
                    for key in ("status_text", "hud_text", "scoreboard_text"):
                        value = data.get(key)
                        if value:
                            setattr(player, key, str(value))
                    if sample.paint_feed:
                        player.paint_feed = sample.paint_feed[:10]
                    return player.samples[-1]

                t_start = time.monotonic()
                for index in range(player_count):
                    take_sample(index, "ready", t_start)
                for index in range(player_count):
                    take_shot(index, "start")
                for player in report.players:
                    player.hud_text = player.samples[0].hud_text or player.hud_text
                mid_done = False
                pressed: dict[int, set[str]] = {index: set() for index in range(player_count)}
                aligned_fly = (
                    fly_script if fly_script and len(fly_script) == len(script) else script
                )
                try:
                    while time.monotonic() - t_start < seconds:
                        for step_index, (label, keys, hold_ms) in enumerate(script):
                            step_labels = [
                                aligned_fly[step_index][0]
                                if report.players[actor].mode == "fly"
                                else label
                                for actor in range(player_count)
                            ]
                            step_keys = [
                                aligned_fly[step_index][1]
                                if report.players[actor].mode == "fly"
                                else keys
                                for actor in range(player_count)
                            ]
                            remaining_ms = (
                                seconds * 1000.0 - (time.monotonic() - t_start) * 1000.0
                            )
                            if remaining_ms <= 0:
                                break
                            hold = int(min(hold_ms, remaining_ms))
                            if hold <= 0:
                                break
                            pre = [player.samples[-1] for player in report.players]
                            segment_samples: list[list[DriveSample]] = [
                                [] for _ in range(player_count)
                            ]
                            for index in range(player_count):
                                if not report.players[index].joined:
                                    continue
                                for key in step_keys[index]:
                                    try:
                                        pages[index].keyboard.down(key)
                                        pressed[index].add(key)
                                    except PlaywrightError:
                                        pass
                            idle_step = all(
                                not step_keys[actor]
                                for actor in range(player_count)
                                if report.players[actor].joined
                            )
                            segment_started = time.monotonic()
                            while True:
                                elapsed_ms = (time.monotonic() - segment_started) * 1000.0
                                if elapsed_ms >= hold:
                                    break
                                wait = min(SAMPLE_STEP_MS, hold - elapsed_ms)
                                # Sleep on this side of the wire: page timers and
                                # page evaluates block the render loop, and a
                                # blocked render loop sends key changes late.
                                time.sleep(wait / 1000.0)
                                if not idle_step:
                                    # Do not sample while a key is held: action
                                    # steps keep their timing, and the idle steps
                                    # that follow take the samples.
                                    continue
                                if (time.monotonic() - segment_started) * 1000.0 >= hold:
                                    break
                                for index in range(player_count):
                                    if not report.players[index].joined:
                                        continue
                                    segment_samples[index].append(
                                        take_sample(index, step_labels[index], t_start)
                                    )
                                played_now = time.monotonic() - t_start
                                if not mid_done and played_now >= seconds / 2.0:
                                    for shot_index in range(player_count):
                                        take_shot(shot_index, "mid")
                                    mid_done = True
                            spent = int((time.monotonic() - segment_started) * 1000.0)
                            for index in range(player_count):
                                for key in list(pressed[index]):
                                    try:
                                        pages[index].keyboard.up(key)
                                        pressed[index].discard(key)
                                    except PlaywrightError:
                                        pass
                            # One sample right after the keys are released on an
                            # IDLE step only: a page evaluate blocks the render
                            # loop, and the room keeps applying the last held
                            # input until the next frame sends the key-up, so
                            # sampling an ACTION step would stretch the hold and
                            # the car would drive past its stop point.
                            if idle_step:
                                for index in range(player_count):
                                    if not report.players[index].joined:
                                        continue
                                    segment_samples[index].append(
                                        take_sample(index, step_labels[index], t_start)
                                    )
                            for index in range(player_count):
                                player = report.players[index]
                                if not player.joined:
                                    continue
                                last = (
                                    segment_samples[index][-1]
                                    if segment_samples[index]
                                    else player.samples[-1]
                                )
                                first = pre[index]
                                player.segments.append(
                                    DriveSegment(
                                        label=step_labels[index],
                                        keys=(
                                            "+".join(step_keys[index])
                                            if step_keys[index]
                                            else "none"
                                        ),
                                        duration_ms=spent,
                                        start_speed_mph=first.speed_mph,
                                        end_speed_mph=last.speed_mph,
                                        bearing_change_deg=round(
                                            angle_delta(first.bearing, last.bearing), 1
                                        ),
                                        start_altitude_m=first.altitude_m,
                                        end_altitude_m=last.altitude_m,
                                        collisions=sum(
                                            1 for s in segment_samples[index] if s.collision
                                        ),
                                    )
                                )
                finally:
                    for index in range(player_count):
                        for key in list(pressed[index]):
                            try:
                                pages[index].keyboard.up(key)
                            except PlaywrightError:
                                pass
                report.played_seconds = round(time.monotonic() - t_start, 1)
                for index in range(player_count):
                    take_shot(index, "end")
                for player in report.players:
                    if player.samples:
                        player.hud_text = player.samples[-1].hud_text or player.hud_text
                    player.metrics = summarize_samples(player.samples, player.segments)

                if leave_check and len(joined_players) >= 2:
                    leaver = joined_players[-1]
                    observer = joined_players[0]
                    leaver_page = pages[leaver.index]
                    observer_page = pages[observer.index]

                    def observer_count() -> int:
                        try:
                            data = observer_page.evaluate(MULTIPLAYER_SAMPLE_JS) or {}
                            return len(
                                {
                                    player_name_from_row(name)
                                    for name in (data.get("scoreboard_names") or [])
                                    if player_name_from_row(name)
                                }
                            )
                        except PlaywrightError:
                            return 0

                    before_count = observer_count()
                    leave_button = leaver_page.locator(
                        ".drive-multiplayer-state .drive-btn--quiet"
                    )
                    report.leave_tested = True
                    if leave_button.count():
                        try:
                            leave_button.first.dispatch_event("click")
                            leave_started = time.monotonic()
                            observed = False
                            while time.monotonic() - leave_started < 8.0:
                                try:
                                    observer_page.wait_for_timeout(250)
                                except PlaywrightError:
                                    break
                                if observer_count() < before_count or not room_connected(leaver_page):
                                    observed = True
                                    break
                            report.leave_observed = observed
                            report.leave_ms = int((time.monotonic() - leave_started) * 1000)
                            report.leave_detail = (
                                f"observer scoreboard {before_count} -> {observer_count()}"
                            )
                        except PlaywrightError as exc:
                            report.leave_observed = False
                            report.leave_detail = f"leave click failed: {_clip(str(exc), 120)}"
                    else:
                        report.leave_detail = "leave button not found"

                report.metrics = summarize_multiplayer(
                    report.players,
                    leave_tested=report.leave_tested,
                    leave_observed=report.leave_observed,
                )
            else:
                report.metrics = summarize_multiplayer(report.players)
        finally:
            for context in contexts:
                try:
                    context.close()
                except PlaywrightError:
                    pass
            try:
                browser.close()
            except PlaywrightError:
                pass

    report.console_errors = console_errors[:5]
    report.page_errors = page_errors[:5]
    report.failed_requests = failed_requests[:5]
    report.findings = findings_from_multiplayer_report(report)
    return report
