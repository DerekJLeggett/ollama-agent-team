"""Play the Street drive room with model-driven players over the room websocket.

No browser is needed. Each player is a websocket client that joins the room,
reads the room snapshots (20 per second), asks the local Ollama model for the
next key hold, sends that input to the room, releases the keys after the hold,
and looks again. A script controller uses the same key holds as the browser
play script, so one room can hold a model player and a scripted player at the
same time.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
from urllib import request as urlrequest

from .config import AppConfig
from .drive_agent import (
    MULTIPLAYER_FLY_SCRIPT,
    MULTIPLAYER_PLAY_SCRIPT,
    PlaySegment,
    distance_m,
)
from .explore import Finding

DEFAULT_ROOM_URL = "ws://192.168.1.238:8782"

# Room rules that the agent needs to tell the model what is possible.
SHOT_RANGE_M = 38.0
SHOT_SPEED_MPS = 60.0
SHOT_GRAVITY_MPS2 = 9.81
MUZZLE_HEIGHT_M = 1.15
AIM_BODY_M = 1.0

DEFAULT_MIN_HOLD_MS = 150
DEFAULT_MAX_HOLD_MS = 3000
DEFAULT_DECISION_TIMEOUT_S = 8.0
MAX_KEYS_PER_REPLY = 2

# Key names match the browser scripts in drive_agent.py: w, s, a, d, j, t,
# Space, ArrowUp and ArrowDown. Each key sets room input fields.
KEY_FIELDS: dict[str, dict[str, Any]] = {
    "w": {"throttle": True},
    "s": {"brake": True},
    "a": {"steering": -1.0},
    "d": {"steering": 1.0},
    "ArrowUp": {"rise": True},
    "ArrowDown": {"lower": True},
    "Space": {"fire": True},
    "j": {"jump": True},
    "t": {},  # toggles the turret radar; the player loop applies it
}

_KEY_ALIASES: dict[str, str] = {
    "w": "w",
    "s": "s",
    "a": "a",
    "d": "d",
    "j": "j",
    "t": "t",
    "space": "Space",
    "fire": "Space",
    "shoot": "Space",
    "arrowup": "ArrowUp",
    "arrowdown": "ArrowDown",
    "up": "ArrowUp",
    "down": "ArrowDown",
    "rise": "ArrowUp",
    "lower": "ArrowDown",
    "climb": "ArrowUp",
    "descend": "ArrowDown",
    "none": "",
    "wait": "",
    "hold": "",
}

DECIDER = Callable[[str, str, float], tuple[str, int, str]]


@dataclass(slots=True)
class ModelPlayerSpec:
    """One player in the room: the local model or the fixed script."""

    name: str
    mode: str = "drive"
    controller: str = "model"


@dataclass(slots=True)
class DecisionRecord:
    t_ms: int
    keys: str
    hold_ms: int
    source: str  # model, script or fallback
    reply: str = ""
    latency_ms: int = 0
    error: str = ""
    speed_mph_before: float | None = None
    speed_mph_after: float | None = None
    distance_m_before: float | None = None
    distance_m_after: float | None = None
    altitude_m_before: float | None = None
    altitude_m_after: float | None = None
    can_hit_before: bool | None = None
    state_text: str = ""


@dataclass(slots=True)
class ModelPlayerReport:
    index: int
    name: str
    mode: str
    controller: str
    joined: bool = False
    join_ms: int = 0
    player_id: str = ""
    error: str | None = None
    decisions: list[DecisionRecord] = field(default_factory=list)
    splats: list[dict[str, Any]] = field(default_factory=list)
    scores: dict[str, int] = field(default_factory=dict)
    final_rows: list[dict[str, Any]] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ModelRoomReport:
    room_url: str
    requested_seconds: float
    model: str = ""
    warmup_ms: int = 0
    played_seconds: float = 0.0
    started: bool = False
    error: str | None = None
    players: list[ModelPlayerReport] = field(default_factory=list)
    hits: list[str] = field(default_factory=list)
    cross_mode_hits: list[str] = field(default_factory=list)
    scores: dict[str, int] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


def launch_pitch_deg(
    metres: float, rise_m: float, speed: float = SHOT_SPEED_MPS
) -> float | None:
    """The flatter launch angle that carries a ball to a point, or None.

    This copies the room's own rule in multiplayer.rs (`launch_pitch_deg`).
    """
    if not (metres > 0.5) or not math.isfinite(rise_m):
        return None
    v2 = speed * speed
    root = v2 * v2 - SHOT_GRAVITY_MPS2 * (
        SHOT_GRAVITY_MPS2 * metres * metres + 2.0 * rise_m * v2
    )
    if root < 0.0:
        return None
    pitch = math.degrees(math.atan2(v2 - math.sqrt(root), SHOT_GRAVITY_MPS2 * metres))
    return pitch if math.isfinite(pitch) and abs(pitch) <= 45.0 else None


def bearing_to(lat: float, lon: float, target_lat: float, target_lon: float) -> float:
    """Compass bearing in degrees (0 north, 90 east), the room's own formula."""
    from_lat = math.radians(lat)
    to_lat = math.radians(target_lat)
    d_lon = math.radians(target_lon - lon)
    east = math.sin(d_lon) * math.cos(to_lat)
    north = math.cos(from_lat) * math.sin(to_lat) - math.sin(from_lat) * math.cos(
        to_lat
    ) * math.cos(d_lon)
    return (math.degrees(math.atan2(east, north)) + 360.0) % 360.0


def parse_decision(
    reply: str,
    *,
    min_hold_ms: int = DEFAULT_MIN_HOLD_MS,
    max_hold_ms: int = DEFAULT_MAX_HOLD_MS,
) -> tuple[tuple[str, ...], int] | None:
    """Read 'keys ms' from a model reply; None when the reply is not valid.

    Accepts lines like 'w 1600', 's+t 450', 'Space 450', 'none 1000' and
    tolerates case, quotes and markdown marks around the line.
    """
    if not reply:
        return None
    for raw_line in str(reply).splitlines():
        line = raw_line.strip().strip("`*'_\" ").lower()
        if not line:
            continue
        match = re.match(
            r"^([a-z+,\s]+?)\s+(\d+)\s*(?:ms|msec|milliseconds?)?[.!]?$", line
        )
        if not match:
            continue
        tokens = re.split(r"[+,\s]+", match.group(1).strip())
        keys: list[str] = []
        bad = False
        for token in tokens:
            if not token:
                continue
            if token not in _KEY_ALIASES:
                bad = True
                break
            mapped = _KEY_ALIASES[token]
            if mapped and mapped not in keys:
                keys.append(mapped)
        if bad:
            continue
        hold = int(match.group(2))
        if hold <= 0:
            continue
        keys = keys[:MAX_KEYS_PER_REPLY]
        return tuple(keys), max(min_hold_ms, min(max_hold_ms, hold))
    return None


def input_from_keys(
    keys: tuple[str, ...], aim_deg: float | None, *, auto: bool
) -> dict[str, Any]:
    """Turn held key names into one room input message body (without seq)."""
    payload: dict[str, Any] = {
        "throttle": False,
        "brake": False,
        "steering": 0.0,
        "fire": False,
        "rise": False,
        "lower": False,
        "jump": False,
        "auto": bool(auto),
        "aim": None if aim_deg is None else round(float(aim_deg), 1),
    }
    for key in keys:
        payload.update(KEY_FIELDS.get(key, {}))
    return payload


def choose_target(
    snapshot: dict[str, Any], self_id: str, self_mode: str
) -> dict[str, Any] | None:
    """Pick the nearest connected person of the other ride, else the nearest.

    Room-owned rows (the Phoenix, bots) and the player itself are skipped.
    """
    me = next(
        (row for row in snapshot.get("players", []) if row.get("id") == self_id), None
    )
    if me is None:
        return None
    others = [
        row
        for row in snapshot.get("players", [])
        if row.get("id") != self_id
        and not row.get("bot")
        and row.get("connected", True)
    ]
    if not others:
        return None
    cross = [row for row in others if row.get("mode") != self_mode]
    pool = cross or others
    return min(
        pool,
        key=lambda row: distance_m(
            float(me.get("lat", 0.0)),
            float(me.get("lon", 0.0)),
            float(row.get("lat", 0.0)),
            float(row.get("lon", 0.0)),
        ),
    )


@dataclass(slots=True)
class StateFacts:
    """What the model sees before each decision, as plain text facts."""

    player_id: str
    name: str
    mode: str
    lat: float = 0.0
    lon: float = 0.0
    health: int = 0
    score: int = 0
    speed_mph: float = 0.0
    altitude_m: float = 0.0
    bearing: float = 0.0
    target_name: str = ""
    target_mode: str = ""
    target_health: int | None = None
    target_score: int | None = None
    target_altitude_m: float | None = None
    target_lat: float | None = None
    target_lon: float | None = None
    distance_m: float | None = None
    in_reach: bool = False
    can_hit: bool = False
    turret_radar: bool = False
    last_action: str = ""

    def to_text(self) -> str:
        """One line of key=value facts, the format the model follows best."""
        if not self.target_name:
            return (
                f"target=none speed_mph={self.speed_mph:.0f} "
                f"altitude_m={self.altitude_m:.1f}"
            )
        return (
            f"distance_to_target_m={self.distance_m:.1f} "
            f"speed_mph={self.speed_mph:.0f} "
            f"altitude_m={self.altitude_m:.1f} "
            f"target_altitude_m={(self.target_altitude_m or 0.0):.1f} "
            f"can_hit={'yes' if self.can_hit else 'no'}"
        )


def build_state_facts(
    snapshot: dict[str, Any],
    self_id: str,
    *,
    turret_radar: bool = False,
    last_action: str = "",
) -> StateFacts | None:
    rows = snapshot.get("players", [])
    me = next((row for row in rows if row.get("id") == self_id), None)
    if me is None:
        return None
    facts = StateFacts(
        player_id=self_id,
        name=str(me.get("name", "")),
        mode=str(me.get("mode", "drive")),
        lat=float(me.get("lat", 0.0)),
        lon=float(me.get("lon", 0.0)),
        health=int(me.get("health", 0) or 0),
        score=int(me.get("score", 0) or 0),
        speed_mph=float(me.get("speedMph", 0.0) or 0.0),
        altitude_m=float(me.get("altitude", 0.0) or 0.0),
        bearing=float(me.get("bearing", 0.0) or 0.0),
        turret_radar=turret_radar,
        last_action=last_action,
    )
    target = choose_target(snapshot, self_id, facts.mode)
    if target is not None:
        target_alt = float(target.get("altitude", 0.0) or 0.0)
        distance = distance_m(
            facts.lat, facts.lon, float(target.get("lat", 0.0)), float(target.get("lon", 0.0))
        )
        rise = target_alt + AIM_BODY_M - (facts.altitude_m + MUZZLE_HEIGHT_M)
        facts.target_name = str(target.get("name", ""))
        facts.target_mode = str(target.get("mode", ""))
        facts.target_health = int(target.get("health", 0) or 0)
        facts.target_score = int(target.get("score", 0) or 0)
        facts.target_altitude_m = target_alt
        facts.target_lat = float(target.get("lat", 0.0))
        facts.target_lon = float(target.get("lon", 0.0))
        facts.distance_m = round(distance, 1)
        facts.in_reach = distance <= SHOT_RANGE_M
        facts.can_hit = facts.in_reach and launch_pitch_deg(distance, rise) is not None
    return facts


# The qwen3.5:4b explorer model follows 'Rule N: if <vars>, reply <line>' with a
# one-line key=value state far better than a table or prose (probe: car rules
# 7/7 twice, while table and prose prompts scored 2-3/6). Keep the state one
# line and the rules in this shape.
CAR_RULES = """You drive a car in a simple 3D game. Reply with one line only: keys to hold, then ms.
Keys: w throttle, s brake, a left, d right, j jump, Space fire, none wait.
The car's roof turret radar fires by itself when the target is inside 38 m.
Rule 1: if distance_to_target_m < 12 and speed_mph <= 5, reply 'w 1400'.
Rule 2: if distance_to_target_m < 12 and speed_mph > 5, reply 's 1000'.
Rule 3: if distance_to_target_m > 38 and speed_mph > 5, reply 's 1000'.
Rule 4: if distance_to_target_m > 38 and speed_mph <= 5, reply 'w 1600'.
Rule 5: if distance_to_target_m >= 12 and distance_to_target_m <= 38 and speed_mph > 5, reply 's 1000'.
Rule 6: if distance_to_target_m >= 12 and distance_to_target_m <= 38 and speed_mph <= 5, reply 'none 1200'.
Reply with the line of the matching rule only."""

FLY_RULES = """You fly a plane in a simple 3D game. Reply with one line only: keys to hold, then ms.
Keys: w forward, s slow, a left, d right, ArrowDown descend, ArrowUp climb, Space fire, none wait.
Rule 1: if altitude_m > 15, reply 'ArrowDown 2600'.
Rule 2: if altitude_m <= 15 and distance_to_target_m > 38, reply 'w 1200'.
Rule 3: if altitude_m <= 15 and distance_to_target_m <= 8 and can_hit=no, reply 'w 1200'.
Rule 4: if altitude_m <= 15 and distance_to_target_m <= 38 and can_hit=yes, reply 'Space 450'.
Rule 5: if altitude_m <= 15 and distance_to_target_m <= 38 and distance_to_target_m > 8 and can_hit=no, reply 'none 1000'.
Reply with the line of the matching rule only."""


def build_system_prompt(mode: str) -> str:
    """System prompt: key names, the game facts, and the rule list for the ride."""
    return FLY_RULES if mode == "fly" else CAR_RULES


def ask_ollama(
    ollama_url: str,
    model: str,
    system: str,
    user: str,
    timeout_s: float = DEFAULT_DECISION_TIMEOUT_S,
) -> tuple[str, int, str]:
    """One short Ollama chat call (thinking off). Returns (reply, ms, error)."""
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "options": {"num_predict": 30, "temperature": 0},
    }
    request = urlrequest.Request(
        ollama_url.rstrip("/") + "/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    started = time.monotonic()
    try:
        with urlrequest.urlopen(request, timeout=timeout_s) as response:
            data = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - any call failure is a fallback
        return "", int((time.monotonic() - started) * 1000), str(exc)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    content = ""
    if isinstance(data, dict):
        message = data.get("message")
        if isinstance(message, dict):
            content = str(message.get("content", "") or "")
        if not content:
            content = str(data.get("response", "") or "")
    return content.strip(), elapsed_ms, ""


def connect_player(
    room_url: str,
    name: str,
    mode: str,
    *,
    route: list[dict[str, float]] | None = None,
    join_timeout_s: float = 10.0,
) -> tuple[Any, str, dict[str, Any]]:
    """Open a room websocket, send join, wait for hello. Returns ws, id, world."""
    from websockets.sync.client import connect

    ws = connect(room_url, open_timeout=join_timeout_s, max_size=2**22)
    hello = {
        "kind": "join",
        "name": name,
        "route": route or [],
        "mode": mode,
    }
    ws.send(json.dumps(hello))
    deadline = time.monotonic() + join_timeout_s
    while time.monotonic() < deadline:
        try:
            raw = ws.recv(timeout=max(0.05, deadline - time.monotonic()))
        except TimeoutError:
            break
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if message.get("kind") == "hello":
            world = message.get("world")
            return ws, str(message.get("playerId", "")), world or {}
    try:
        ws.close()
    except Exception:  # noqa: BLE001
        pass
    raise RuntimeError("the room did not answer join with hello")


def drain_snapshot(ws: Any, wait_s: float = 0.06) -> dict[str, Any] | None:
    """Read queued room messages for wait_s and return the newest snapshot."""
    last: dict[str, Any] | None = None
    deadline = time.monotonic() + wait_s
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            break
        try:
            raw = ws.recv(timeout=min(left, 0.03))
        except TimeoutError:
            break
        except Exception:  # noqa: BLE001 - socket closed or bad frame
            break
        try:
            message = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if message.get("kind") == "snapshot":
            last = message
    return last


def _run_player(
    report: ModelPlayerReport,
    ws: Any,
    snapshot: dict[str, Any],
    *,
    seconds: float,
    start_barrier: threading.Barrier,
    decider: DECIDER,
    min_hold_ms: int,
    max_hold_ms: int,
    decision_timeout_s: float,
    script: tuple[PlaySegment, ...] | None,
) -> None:
    """Join has happened; wait for the shared start, then play in a loop."""
    player_id = report.player_id
    spec = ModelPlayerSpec(
        name=report.name,
        mode=report.mode,
        controller=report.controller,
    )
    system_prompt = build_system_prompt(spec.mode)
    steps = script if script is not None else (
        MULTIPLAYER_FLY_SCRIPT if spec.mode == "fly" else MULTIPLAYER_PLAY_SCRIPT
    )
    step_index = 0
    seq = 0
    # A car's roof turret radar is on by default, like the browser page. A
    # scripted car turns it on with its own 't' key, so it starts off.
    radar_on = spec.mode == "drive" and spec.controller == "model"
    names: dict[str, tuple[str, str]] = {}
    seen_splats: set[Any] = set()
    current = snapshot
    facts: StateFacts | None = None
    previous: DecisionRecord | None = None
    last_action = ""
    moved_m = 0.0
    last_position: tuple[float, float] | None = None
    t0 = time.monotonic()
    try:
        start_barrier.wait(timeout=40.0)
        t0 = time.monotonic()
        while True:
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            remaining_ms = seconds * 1000.0 - elapsed_ms
            if remaining_ms <= 0:
                break
            fresh = drain_snapshot(ws, 0.05)
            if fresh is not None:
                current = fresh
            for row in current.get("players", []):
                names[str(row.get("id", ""))] = (
                    str(row.get("name", "")),
                    str(row.get("mode", "")),
                )
            for splat in current.get("splats", []):
                splat_id = splat.get("id")
                if splat_id in seen_splats:
                    continue
                seen_splats.add(splat_id)
                shooter = str(splat.get("shooter", ""))
                victim = str(splat.get("victim", ""))
                report.splats.append(
                    {
                        "id": splat_id,
                        "shooter": names.get(shooter, (shooter, ""))[0],
                        "victim": names.get(victim, (victim, ""))[0],
                        "shooter_id": shooter,
                        "victim_id": victim,
                        "shooter_mode": names.get(shooter, (shooter, ""))[1],
                        "victim_mode": names.get(victim, (victim, ""))[1],
                        "own_shooter": shooter == player_id,
                        "own_victim": victim == player_id,
                    }
                )
            facts = build_state_facts(
                current,
                player_id,
                turret_radar=radar_on,
                last_action=last_action,
            )
            if facts is None:
                time.sleep(0.1)
                continue
            if last_position is not None:
                moved_m += distance_m(
                    last_position[0], last_position[1], facts.lat, facts.lon
                )
            last_position = (facts.lat, facts.lon)
            if previous is not None:
                previous.speed_mph_after = round(facts.speed_mph, 1)
                previous.distance_m_after = facts.distance_m
                previous.altitude_m_after = round(facts.altitude_m, 1)
            aim = (
                bearing_to(facts.lat, facts.lon, facts.target_lat, facts.target_lon)
                if facts.target_lat is not None and facts.target_lon is not None
                else facts.bearing
            )
            if spec.controller == "script":
                label, step_keys, step_hold = steps[step_index % len(steps)]
                step_index += 1
                keys = tuple(step_keys)
                hold = int(min(step_hold, remaining_ms))
                source = "script"
                reply = f"{label} {'+'.join(keys) if keys else 'none'} {step_hold}"
                latency_ms = 0
                error = ""
            elif not facts.target_name:
                # No other player in the room: wait without asking the model.
                keys = ()
                hold = int(min(1000, remaining_ms))
                source = "wait"
                reply = "no target"
                latency_ms = 0
                error = ""
            else:
                user_text = facts.to_text()
                reply, latency_ms, error = decider(
                    system_prompt, user_text, decision_timeout_s
                )
                parsed = None
                if not error:
                    parsed = parse_decision(
                        reply, min_hold_ms=min_hold_ms, max_hold_ms=max_hold_ms
                    )
                    if parsed is None:
                        error = f"invalid reply: {reply!r}"
                if parsed is None:
                    keys = ()
                    hold = int(min(450, remaining_ms))
                    source = "fallback"
                else:
                    keys, hold = parsed
                    source = "model"
                hold = int(min(hold, remaining_ms))
            if hold <= 0:
                break
            if "t" in keys:
                radar_on = not radar_on
            record = DecisionRecord(
                t_ms=int(elapsed_ms),
                keys="+".join(keys) if keys else "none",
                hold_ms=hold,
                source=source,
                reply=reply,
                latency_ms=latency_ms,
                error=error,
                speed_mph_before=round(facts.speed_mph, 1),
                distance_m_before=facts.distance_m,
                altitude_m_before=round(facts.altitude_m, 1),
                can_hit_before=facts.can_hit,
                state_text=facts.to_text(),
            )
            body = input_from_keys(keys, aim, auto=radar_on)
            seq += 1
            ws.send(json.dumps({"kind": "input", "seq": seq, **body}))
            time.sleep(hold / 1000.0)
            neutral = input_from_keys((), aim, auto=radar_on)
            seq += 1
            ws.send(json.dumps({"kind": "input", "seq": seq, **neutral}))
            report.decisions.append(record)
            previous = record
            last_action = f"{record.keys} {hold} ms"
        # One last look for scores and splats.
        final = drain_snapshot(ws, 0.2) or current
        for row in final.get("players", []):
            names[str(row.get("id", ""))] = (
                str(row.get("name", "")),
                str(row.get("mode", "")),
            )
        for splat in final.get("splats", []):
            splat_id = splat.get("id")
            if splat_id in seen_splats:
                continue
            seen_splats.add(splat_id)
            shooter = str(splat.get("shooter", ""))
            victim = str(splat.get("victim", ""))
            report.splats.append(
                {
                    "id": splat_id,
                    "shooter": names.get(shooter, (shooter, ""))[0],
                    "victim": names.get(victim, (victim, ""))[0],
                    "shooter_id": shooter,
                    "victim_id": victim,
                    "shooter_mode": names.get(shooter, (shooter, ""))[1],
                    "victim_mode": names.get(victim, (victim, ""))[1],
                    "own_shooter": shooter == player_id,
                    "own_victim": victim == player_id,
                }
            )
        report.final_rows = [
            {
                "id": str(row.get("id", "")),
                "name": str(row.get("name", "")),
                "mode": str(row.get("mode", "")),
                "score": int(row.get("score", 0) or 0),
                "health": int(row.get("health", 0) or 0),
                "bot": bool(row.get("bot")),
            }
            for row in final.get("players", [])
        ]
        report.scores = {
            row["name"]: row["score"]
            for row in report.final_rows
            if not row["bot"] and row["name"]
        }
    except threading.BrokenBarrierError:
        report.error = "another player did not join, so play did not start"
    except Exception as exc:  # noqa: BLE001 - report the failure, do not hang
        report.error = str(exc)
    finally:
        try:
            ws.send(json.dumps({"kind": "leave"}))
        except Exception:  # noqa: BLE001
            pass
        try:
            ws.close()
        except Exception:  # noqa: BLE001
            pass
    report.metrics = _summarize_player(report, moved_m)


def _summarize_player(report: ModelPlayerReport, moved_m: float) -> dict[str, Any]:
    decisions = report.decisions
    latencies = [
        d.latency_ms for d in decisions if d.source in {"model", "fallback"}
    ]
    speeds = [
        value
        for d in decisions
        for value in (d.speed_mph_before, d.speed_mph_after)
        if value is not None
    ]
    altitudes = [
        value
        for d in decisions
        for value in (d.altitude_m_before, d.altitude_m_after)
        if value is not None
    ]
    dealt = [row for row in report.splats if row.get("own_shooter")]
    taken = [row for row in report.splats if row.get("own_victim")]
    return {
        "decisions": len(decisions),
        "model_calls": sum(1 for d in decisions if d.source in {"model", "fallback"}),
        "fallback_count": sum(1 for d in decisions if d.source == "fallback"),
        "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
        "max_latency_ms": max(latencies) if latencies else None,
        "max_speed_mph": round(max(speeds), 1) if speeds else None,
        "min_altitude_m": round(min(altitudes), 1) if altitudes else None,
        "max_altitude_m": round(max(altitudes), 1) if altitudes else None,
        "distance_moved_m": round(moved_m, 1),
        "hits_dealt": [f"{row['victim']} ({row['victim_mode']})" for row in dealt],
        "hits_taken": [f"{row['shooter']} ({row['shooter_mode']})" for row in taken],
        "score": report.scores.get(report.name),
    }


def _merge_splats(players: list[ModelPlayerReport]) -> list[dict[str, Any]]:
    merged: dict[Any, dict[str, Any]] = {}
    for player in players:
        for row in player.splats:
            merged.setdefault(row.get("id"), row)
    return list(merged.values())


def findings_from_model_report(report: ModelRoomReport) -> list[Finding]:
    findings: list[Finding] = []
    for player in report.players:
        if not player.joined:
            findings.append(
                Finding(
                    "error",
                    "drive-model-not-joined",
                    report.room_url,
                    f"player {player.index + 1} ({player.name}) did not join: "
                    f"{player.error or 'no hello'}",
                )
            )
        elif player.error:
            findings.append(
                Finding(
                    "error",
                    "drive-model-player-error",
                    report.room_url,
                    f"player {player.index + 1} ({player.name}) stopped: {player.error}",
                )
            )
        fallbacks = player.metrics.get("fallback_count", 0)
        if player.controller == "model" and fallbacks:
            findings.append(
                Finding(
                    "warn",
                    "drive-model-fallback",
                    report.room_url,
                    f"player {player.index + 1} ({player.name}) used the safe wait "
                    f"on {fallbacks} of {player.metrics.get('decisions', 0)} decisions",
                )
            )
    if not report.started:
        return findings
    modes = {player.mode for player in report.players if player.joined}
    if len(modes) > 1 and not report.cross_mode_hits:
        findings.append(
            Finding(
                "warn",
                "drive-model-no-cross-mode-hits",
                report.room_url,
                "no hit painted a Pilot and a Driver against each other",
            )
        )
    if report.scores and all(score == 0 for score in report.scores.values()):
        findings.append(
            Finding(
                "warn",
                "drive-model-no-points",
                report.room_url,
                "nobody scored a point in the room",
            )
        )
    return findings


def play_model_room(
    room_url: str,
    players: list[ModelPlayerSpec],
    *,
    seconds: float = 30.0,
    model: str = "qwen3.5:4b",
    ollama_url: str = "http://localhost:11434",
    decider: DECIDER | None = None,
    min_hold_ms: int = DEFAULT_MIN_HOLD_MS,
    max_hold_ms: int = DEFAULT_MAX_HOLD_MS,
    decision_timeout_s: float = DEFAULT_DECISION_TIMEOUT_S,
    join_timeout_s: float = 10.0,
    scripts: dict[int, tuple[PlaySegment, ...]] | None = None,
) -> ModelRoomReport:
    """Join every player to the room over websockets and play them live.

    Model players ask Ollama for each key hold. Script players send the same
    holds as the browser play script. No browser is opened.
    """
    report = ModelRoomReport(
        room_url=room_url,
        requested_seconds=float(seconds),
        model=model,
        players=[
            ModelPlayerReport(
                index=index,
                name=spec.name,
                mode=spec.mode,
                controller=spec.controller,
            )
            for index, spec in enumerate(players)
        ],
    )
    use_decider: DECIDER = decider or (
        lambda system, user, timeout_s: ask_ollama(
            ollama_url, model, system, user, timeout_s
        )
    )
    if decider is None and any(spec.controller == "model" for spec in players):
        # The first call after a model switch loads the model and can take
        # longer than a decision timeout (about 12 s here). Load it once
        # before the game starts so a loaded model answers in about 1 s.
        _, warmup_ms, _ = ask_ollama(
            ollama_url,
            model,
            "Reply with one word only.",
            "Say ok.",
            timeout_s=max(120.0, decision_timeout_s),
        )
        report.warmup_ms = warmup_ms
    barrier = threading.Barrier(len(players) + 1)

    def run(index: int) -> None:
        spec = players[index]
        target = report.players[index]
        started = time.monotonic()
        try:
            ws, player_id, world = connect_player(
                room_url, spec.name, spec.mode, join_timeout_s=join_timeout_s
            )
        except Exception as exc:  # noqa: BLE001
            target.error = str(exc)
            try:
                barrier.abort()
            except Exception:  # noqa: BLE001
                pass
            return
        target.joined = True
        target.player_id = player_id
        target.join_ms = int((time.monotonic() - started) * 1000)
        _run_player(
            target,
            ws,
            world,
            seconds=seconds,
            start_barrier=barrier,
            decider=use_decider,
            min_hold_ms=min_hold_ms,
            max_hold_ms=max_hold_ms,
            decision_timeout_s=decision_timeout_s,
            script=(scripts or {}).get(index),
        )

    threads = [
        threading.Thread(target=run, args=(index,), daemon=True)
        for index in range(len(players))
    ]
    for thread in threads:
        thread.start()
    started = time.monotonic()
    try:
        barrier.wait(timeout=join_timeout_s + 30.0)
        report.started = all(player.joined for player in report.players)
        if not report.started:
            report.error = "not every player joined the room"
    except threading.BrokenBarrierError:
        report.started = False
        report.error = report.error or "not every player joined the room"
    for thread in threads:
        thread.join(timeout=seconds + join_timeout_s + 30.0)
    if report.started:
        report.played_seconds = round(time.monotonic() - started, 1)
    else:
        for player in report.players:
            if not player.joined and not player.error:
                player.error = "join timed out"
    report.scores = {}
    for player in report.players:
        for name, score in player.scores.items():
            report.scores[name] = max(score, report.scores.get(name, 0))
    splats = _merge_splats(report.players)
    report.hits = [f"{row['shooter']} \u2192 {row['victim']}" for row in splats]
    report.cross_mode_hits = [
        f"{row['shooter']} \u2192 {row['victim']}"
        for row in splats
        if row.get("shooter_mode")
        and row.get("victim_mode")
        and row.get("shooter_mode") != row.get("victim_mode")
    ]
    joined = [player for player in report.players if player.joined]
    decisions = [d for player in joined for d in player.decisions]
    model_decisions = [d for d in decisions if d.source in {"model", "fallback"}]
    report.metrics = {
        "warmup_ms": report.warmup_ms,
        "players_joined": len(joined),
        "players": len(players),
        "decisions": len(decisions),
        "model_decisions": len(model_decisions),
        "fallback_decisions": sum(1 for d in decisions if d.source == "fallback"),
        "avg_model_latency_ms": (
            round(sum(d.latency_ms for d in model_decisions) / len(model_decisions))
            if model_decisions
            else None
        ),
        "max_model_latency_ms": (
            max(d.latency_ms for d in model_decisions) if model_decisions else None
        ),
        "hits": len(report.hits),
        "cross_mode_hits": len(report.cross_mode_hits),
    }
    report.findings = findings_from_model_report(report)
    return report


def model_report_to_dict(report: ModelRoomReport) -> dict[str, Any]:
    return {
        "room_url": report.room_url,
        "requested_seconds": report.requested_seconds,
        "played_seconds": report.played_seconds,
        "model": report.model,
        "started": report.started,
        "error": report.error,
        "scores": report.scores,
        "hits": report.hits,
        "cross_mode_hits": report.cross_mode_hits,
        "metrics": report.metrics,
        "findings": [asdict(finding) for finding in report.findings],
        "players": [asdict(player) for player in report.players],
    }


def model_report_to_markdown(report: ModelRoomReport) -> str:
    errors = sum(1 for finding in report.findings if finding.severity == "error")
    warns = sum(1 for finding in report.findings if finding.severity == "warn")
    lines = [
        "# Drive model player report",
        "",
        f"- Room: {report.room_url}",
        f"- Model: {report.model}",
        f"- Played: {report.played_seconds:.1f} s of {report.requested_seconds:.0f} s",
        f"- Started: {report.started}" + (f" ({report.error})" if report.error else ""),
        f"- Findings: {len(report.findings)} ({errors} error, {warns} warn)",
        "",
        "## Scores",
        "",
    ]
    if report.scores:
        lines.extend(["| Player | Score |", "|---|---|"])
        for name, score in sorted(report.scores.items(), key=lambda item: -item[1]):
            lines.append(f"| {name} | {score} |")
    else:
        lines.append("- none")
    lines.extend(["", "## Players", ""])
    lines.extend(
        [
            "| # | Name | Ride | Controller | Joined | Score | Decisions | Fallbacks | Avg reply ms | Distance m |",
            "|---|---|---|---|---|---|---|---|---|---|",
        ]
    )
    for player in report.players:
        metrics = player.metrics
        lines.append(
            f"| {player.index + 1} | {player.name} | {player.mode} | {player.controller} | "
            f"{player.joined} | {player.scores.get(player.name, '')} | "
            f"{metrics.get('decisions', '')} | {metrics.get('fallback_count', '')} | "
            f"{metrics.get('avg_latency_ms', '')} | {metrics.get('distance_moved_m', '')} |"
        )
    lines.extend(["", "## Hits", ""])
    if report.hits:
        for row in report.hits:
            lines.append(f"- {row}")
        if report.cross_mode_hits:
            lines.append("")
            lines.append("Cross-ride hits: " + ", ".join(report.cross_mode_hits))
    else:
        lines.append("- none")
    lines.extend(["", "## Decisions", ""])
    for player in report.players:
        if not player.decisions:
            continue
        lines.extend(
            [
                f"### Player {player.index + 1}: {player.name} ({player.mode}, {player.controller})",
                "",
                "| t s | Source | Keys | Hold ms | Reply ms | Speed mph | Distance m | Altitude m | Can hit | Model reply |",
                "|---|---|---|---|---|---|---|---|---|---|",
            ]
        )
        for decision in player.decisions:
            speed = (
                f"{decision.speed_mph_before:.0f} -> {decision.speed_mph_after:.0f}"
                if decision.speed_mph_after is not None
                else f"{decision.speed_mph_before:.0f}"
                if decision.speed_mph_before is not None
                else ""
            )
            distance = (
                f"{decision.distance_m_before:.1f} -> {decision.distance_m_after:.1f}"
                if decision.distance_m_before is not None
                and decision.distance_m_after is not None
                else ""
            )
            altitude = (
                f"{decision.altitude_m_before:.0f} -> {decision.altitude_m_after:.0f}"
                if decision.altitude_m_after is not None
                else f"{decision.altitude_m_before:.0f}"
                if decision.altitude_m_before is not None
                else ""
            )
            reply = decision.error or decision.reply
            reply = (
                "matched the script"
                if decision.source == "script"
                else str(reply).replace("|", "/")
            )
            lines.append(
                f"| {decision.t_ms / 1000:.2f} | {decision.source} | {decision.keys} | "
                f"{decision.hold_ms} | {decision.latency_ms} | {speed} | {distance} | "
                f"{altitude} | {decision.can_hit_before} | {reply} |"
            )
        lines.append("")
    lines.extend(["## Findings", ""])
    if report.findings:
        for finding in report.findings:
            lines.append(
                f"- **{finding.severity}** `{finding.kind}` {finding.url}: {finding.message}"
            )
    else:
        lines.append("- none")
    lines.append("")
    return "\n".join(lines)


def specs_from_options(
    player_count: int,
    *,
    modes: list[str] | None = None,
    controllers: list[str] | None = None,
    names: list[str] | None = None,
) -> list[ModelPlayerSpec]:
    """Build one spec per player from the CLI list options."""
    specs: list[ModelPlayerSpec] = []
    for index in range(player_count):
        mode = (
            modes[index]
            if modes and index < len(modes) and modes[index] in {"drive", "fly"}
            else ("drive" if index % 2 == 0 else "fly")
        )
        controller = (
            controllers[index]
            if controllers and index < len(controllers) and controllers[index] == "script"
            else "model"
        )
        if names and index < len(names) and names[index].strip():
            name = names[index].strip()
        else:
            role = "Pilot" if mode == "fly" else "Driver"
            maker = "Script" if controller == "script" else "Model"
            name = f"{maker} {role} {index + 1}"
        specs.append(
            ModelPlayerSpec(
                name=name[:18],
                mode=mode,
                controller=controller,
            )
        )
    return specs


def play_from_config(
    config: AppConfig,
    room_url: str,
    players: list[ModelPlayerSpec],
    *,
    seconds: float = 30.0,
    model: str | None = None,
    ollama_url: str | None = None,
    **kwargs: Any,
) -> ModelRoomReport:
    """Use the configured explorer model and Ollama URL as defaults."""
    chosen_model = model or config.ollama.models.get("explorer") or "qwen3.5:4b"
    chosen_url = ollama_url or config.ollama.base_url
    return play_model_room(
        room_url,
        players,
        seconds=seconds,
        model=chosen_model,
        ollama_url=chosen_url,
        **kwargs,
    )


__all__ = [
    "DecisionRecord",
    "ModelPlayerReport",
    "ModelPlayerSpec",
    "ModelRoomReport",
    "StateFacts",
    "ask_ollama",
    "bearing_to",
    "build_state_facts",
    "build_system_prompt",
    "choose_target",
    "connect_player",
    "drain_snapshot",
    "findings_from_model_report",
    "input_from_keys",
    "launch_pitch_deg",
    "model_report_to_dict",
    "model_report_to_markdown",
    "parse_decision",
    "play_from_config",
    "play_model_room",
    "specs_from_options",
]
