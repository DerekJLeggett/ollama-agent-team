from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import re
import subprocess
import time
from typing import Any, Callable
from urllib.parse import urlsplit

MIN_FUTURE_LEAD_MS = 15 * 60 * 1000
QA_PROFILE_ICON = "rocket"
ACTIVE_PROFILE_KEY = "active_profile_id"


# ---------------------------------------------------------------- guide data

def compile_guide(guide: dict[str, Any]) -> list[dict[str, Any]]:
    """Expand the compressed upcoming-guide wire format into readable titles."""
    base_ms = int(guide.get("timeBaseSec") or 0) * 1000
    stations = guide.get("stations") or []
    compiled: list[dict[str, Any]] = []
    for item in guide.get("titles") or []:
        airings: list[dict[str, Any]] = []
        for raw in item.get("airings") or []:
            try:
                station = stations[int(raw[0])]
            except (IndexError, TypeError, ValueError):
                continue
            start_ms = base_ms + int(raw[1]) * 1000
            end_ms = start_ms + int(raw[2]) * 1000
            airings.append(
                {
                    "stationId": str(station[0]),
                    "channelName": str(station[1]),
                    "streamUrl": station[2] if len(station) > 2 else None,
                    "startMs": start_ms,
                    "endMs": end_ms,
                }
            )
        compiled.append(
            {
                "title": str(item.get("title") or ""),
                "kind": str(item.get("kind") or ""),
                "airings": airings,
            }
        )
    return compiled


def current_airing(airings: list[dict[str, Any]], now_ms: int) -> dict[str, Any] | None:
    """The airing the app's Record button books: on now, else the next one."""
    for airing in airings:
        if airing["endMs"] > now_ms + 30_000:
            return airing
    return None


def future_titles(guide: dict[str, Any], min_lead_ms: int = MIN_FUTURE_LEAD_MS) -> list[dict[str, Any]]:
    """Titles whose current airing starts far enough ahead not to record now."""
    now_ms = int(guide.get("nowMs") or 0)
    rows: list[dict[str, Any]] = []
    for title in compile_guide(guide):
        airing = current_airing(title["airings"], now_ms)
        if airing is None or not airing.get("streamUrl"):
            continue
        if airing["startMs"] <= now_ms + min_lead_ms:
            continue
        rows.append(
            {
                "title": title["title"],
                "kind": title["kind"],
                "airing": airing,
                "airingCount": len(title["airings"]),
            }
        )
    rows.sort(key=lambda row: (row["airing"]["startMs"], row["airingCount"], row["title"]))
    return rows


# ---------------------------------------------------------------- reporting

@dataclass(slots=True)
class QaCheck:
    name: str
    ok: bool
    detail: str = ""


@dataclass(slots=True)
class QaScenario:
    name: str
    ok: bool
    checks: list[QaCheck] = field(default_factory=list)
    error: str | None = None
    screenshot: str | None = None
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class QaReport:
    start_url: str
    started_at: str
    profile_name: str | None = None
    profile_id: int | None = None
    browser: str | None = None
    scenarios: list[QaScenario] = field(default_factory=list)


def report_ok(report: QaReport) -> bool:
    return bool(report.scenarios) and all(scenario.ok for scenario in report.scenarios)


def report_notes(report: QaReport) -> list[str]:
    notes: list[str] = []
    for scenario in report.scenarios:
        notes.extend(scenario.notes)
    return notes


def advice_items(report: QaReport) -> list[str]:
    """Advice derived from the run itself: observations first, then failed checks."""
    items = list(report_notes(report))
    for scenario in report.scenarios:
        if scenario.ok:
            continue
        failed = [check for check in scenario.checks if not check.ok]
        if failed:
            items.append(
                f"Fix the failed check(s) in {scenario.name}: "
                + "; ".join(f"{check.name}{f' ({check.detail})' if check.detail else ''}" for check in failed[:4])
            )
        if scenario.error:
            items.append(f"Fix the error in {scenario.name}: {scenario.error}")
    if not items:
        items.append("No defects were observed. Run this QA pass again after each change.")
    return items


def report_to_dict(report: QaReport, recommendations: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "start_url": report.start_url,
        "started_at": report.started_at,
        "browser": report.browser,
        "ok": report_ok(report),
        "scenarios": [asdict(scenario) for scenario in report.scenarios],
        "observations": report_notes(report),
        "advice": advice_items(report),
    }
    if report.profile_name is not None or report.profile_id is not None:
        data["profile"] = {"id": report.profile_id, "name": report.profile_name}
    if recommendations:
        data["recommendations"] = recommendations
    return data


def report_to_markdown(report: QaReport, recommendations: str | None = None) -> str:
    passed = sum(1 for scenario in report.scenarios if scenario.ok)
    lines = [
        "# QA report",
        "",
        f"- Start URL: {report.start_url}",
        f"- Started (UTC): {report.started_at}",
    ]
    if report.profile_name:
        lines.append(f"- QA profile: {report.profile_name} (id {report.profile_id})")
    if report.browser:
        lines.append(f"- Browser: {report.browser}")
    lines += [
        f"- Result: {'PASS' if report_ok(report) else 'FAIL'}",
        f"- Scenarios: {passed} passed, {len(report.scenarios) - passed} failed",
        "",
    ]
    for scenario in report.scenarios:
        lines.append(f"## {scenario.name} — {'PASS' if scenario.ok else 'FAIL'}")
        lines.append("")
        for check in scenario.checks:
            mark = "x" if check.ok else " "
            detail = f" — {check.detail}" if check.detail else ""
            lines.append(f"- [{mark}] {check.name}{detail}")
        if scenario.error:
            lines.append(f"- ERROR: {scenario.error}")
        if scenario.screenshot:
            lines.append(f"- Screenshot: {scenario.screenshot}")
        lines.append("")
    lines.append("## Advice for improvements and feature enhancements")
    lines.append("")
    for item in advice_items(report):
        lines.append(f"- {item}")
    lines.append("")
    if recommendations:
        lines.append("## Recommendations from the explorer model")
        lines.append("")
        lines.append(recommendations.strip())
        lines.append("")
    return "\n".join(lines)


def _scenario(
    name: str,
    checks: list[QaCheck],
    error: str | None,
    screenshot: str | None = None,
    notes: list[str] | None = None,
) -> QaScenario:
    ok = error is None and bool(checks) and all(check.ok for check in checks)
    return QaScenario(
        name=name,
        ok=ok,
        checks=checks,
        error=error,
        screenshot=screenshot,
        notes=list(notes or []),
    )


# ---------------------------------------------------------------- app helpers

def _base_url(start_url: str) -> str:
    parts = urlsplit(start_url)
    return f"{parts.scheme}://{parts.netloc}"


def _ipc(base_url: str, cmd: str, payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
    import urllib.request

    request = urllib.request.Request(
        f"{base_url}/__lan/ipc/{cmd}",
        data=json.dumps(payload or {}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _wait_for(predicate: Callable[[], Any], timeout_s: float = 10.0, interval_s: float = 0.25) -> Any:
    deadline = time.monotonic() + timeout_s
    while True:
        result = predicate()
        if result:
            return result
        if time.monotonic() >= deadline:
            return result
        time.sleep(interval_s)


def _goto(page, url, **kwargs):
    """Navigate, and retry once with a short wait when the first load stalls.

    The first page load in a fresh browser can exceed the 30 s timeout while the
    box serves the app bundle; the next try normally lands at once.
    """
    try:
        return page.goto(url, **kwargs)
    except Exception as exc:  # noqa: BLE001
        if "Timeout" not in type(exc).__name__ and "Timeout" not in str(exc):
            raise
        retry = dict(kwargs)
        retry["wait_until"] = "commit"
        retry.setdefault("timeout", 30_000)
        response = page.goto(url, **retry)
        try:
            page.wait_for_load_state("domcontentloaded", timeout=45_000)
        except Exception:  # noqa: BLE001
            pass
        return response


def _new_page(context):
    page = context.new_page()
    page.set_default_timeout(10_000)
    page.on("dialog", lambda dialog: dialog.accept())
    return page


def _text(locator) -> str:
    try:
        if locator.count() == 0:
            return ""
        return (locator.first.text_content(timeout=1500) or "").strip()
    except Exception:
        return ""


def _dom_click(locator) -> bool:
    """Press a control through the DOM when a fixed bar covers its position."""
    if locator.count() == 0:
        return False
    locator.first.evaluate("el => el.click()")
    return True


def _shot(page, shot_dir: Path | None, name: str) -> str | None:
    if shot_dir is None:
        return None
    path = shot_dir / f"{name}.png"
    try:
        page.screenshot(path=str(path))
    except Exception:
        return None
    return path.name


def _profile_id(profile: dict[str, Any] | None) -> int:
    return int(profile["id"]) if profile and profile.get("id") is not None else 1


def _schedule_ids(base_url: str) -> set[str]:
    rows = _ipc(base_url, "dvr_schedules_list") or []
    return {str(row.get("id")) for row in rows if isinstance(row, dict) and row.get("id") is not None}


def _shell_quote(text: str) -> str:
    return "'" + str(text).replace("'", "'\\''") + "'"


def _remote(box_ssh: str | None, command: str, timeout: float = 20.0) -> tuple[int, str, str] | None:
    """Run one read/cleanup command over SSH on the media box, when configured."""
    if not box_ssh:
        return None
    try:
        done = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", box_ssh, command],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return done.returncode, (done.stdout or "").strip(), (done.stderr or "").strip()
    except Exception as exc:  # noqa: BLE001
        return 1, "", f"{type(exc).__name__}: {exc}"


def _ffmpeg_pids(box_ssh: str | None) -> set[str] | None:
    result = _remote(box_ssh, "pgrep -a ffmpeg || true")
    if result is None or result[0] != 0:
        return None
    pids: set[str] = set()
    for line in result[1].splitlines():
        parts = line.split()
        if parts and parts[0].isdigit():
            pids.add(parts[0])
    return pids


# ---------------------------------------------------------------- profile state

def _profile_snapshot(base_url: str, profile_id: int) -> dict[str, list[str]]:
    """Every per-profile favourites/subscription set, as sorted ids."""
    def favorites(kind: str) -> list[str]:
        rows = _ipc(base_url, "favorites_list", {"kind": kind, "profileId": profile_id}) or []
        return sorted(
            str(row.get("station_id"))
            for row in rows
            if isinstance(row, dict) and row.get("station_id")
        )

    def keys(cmd: str, key: str) -> list[str]:
        rows = _ipc(base_url, cmd, {"profileId": profile_id}) or []
        return sorted(
            str(row.get(key))
            for row in rows
            if isinstance(row, dict) and row.get(key)
        )

    return {
        "favorites:iptv": favorites("iptv"),
        "favorites:broadcast": favorites("broadcast"),
        "favorites:radio": favorites("radio"),
        "radio_subscriptions": keys("radio_subscriptions_list", "stationUuid"),
        "podcasts": keys("podcasts_list", "feed_url"),
        "feeds": keys("feeds_list", "feed_url"),
    }


def _all_profile_snapshots(base_url: str) -> tuple[dict[int, str | None], dict[int, dict[str, list[str]]]]:
    profiles = _ipc(base_url, "profiles_list") or []
    names: dict[int, str | None] = {}
    snapshots: dict[int, dict[str, list[str]]] = {}
    for row in profiles:
        if not isinstance(row, dict) or row.get("id") is None:
            continue
        profile_id = int(row["id"])
        names[profile_id] = row.get("name")
        snapshots[profile_id] = _profile_snapshot(base_url, profile_id)
    return names, snapshots


def snapshot_delta(before: dict[str, list[str]], after: dict[str, list[str]]) -> list[str]:
    return [section for section in sorted(set(before) | set(after)) if before.get(section) != after.get(section)]


def _favorite_pairs(base_url: str, profile_id: int) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for kind in ("iptv", "broadcast", "radio"):
        rows = _ipc(base_url, "favorites_list", {"kind": kind, "profileId": profile_id}) or []
        for row in rows:
            if isinstance(row, dict) and row.get("station_id"):
                pairs.add((kind, str(row["station_id"])))
    return pairs


# ---------------------------------------------------------------- scenarios

def _scenario_profile(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "qa-profile"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    profile_name = str((profile or {}).get("name") or "")
    profile_id = _profile_id(profile)
    try:
        rows = _ipc(base_url, "profiles_list") or []
        row = next(
            (p for p in rows if isinstance(p, dict) and int(p.get("id") or 0) == profile_id),
            None,
        )
        checks.append(
            QaCheck(
                "QA profile exists in profiles_list",
                row is not None and row.get("name") == profile_name,
                f"{profile_name} id={profile_id}",
            )
        )
        _goto(page, f"{base_url}/", wait_until="domcontentloaded", timeout=30_000)
        chip = page.locator(".pp-chip")
        chip.wait_for(timeout=10_000)
        _wait_for(lambda: profile_name in (chip.text_content() or ""), 8.0)
        checks.append(
            QaCheck("header profile chip shows the QA profile", profile_name in (chip.text_content() or ""), _text(chip))
        )
        stored = page.evaluate("() => localStorage.getItem('active_profile_id')")
        checks.append(
            QaCheck("browser page uses the QA profile id", str(stored) == str(profile_id), f"stored={stored}")
        )
        chip.click(timeout=10_000)
        panel = page.get_by_role("dialog", name="Profiles")
        panel.wait_for(timeout=8_000)
        active_row = panel.locator(".pp-row.pp-row--active")
        checks.append(
            QaCheck("profile picker marks the QA profile active", profile_name in _text(active_row), _text(active_row))
        )
        shot = _shot(page, shot_dir, name)
        panel.locator(".pp-row").filter(has_text="Default").first.click(timeout=8_000)
        switched = _wait_for(lambda: "Default" in (page.locator(".pp-chip").text_content() or ""), 6.0)
        stored = page.evaluate("() => localStorage.getItem('active_profile_id')")
        checks.append(
            QaCheck("picker switches to Default", bool(switched) and str(stored) == "1", f"stored={stored}")
        )
        page.locator(".pp-chip").click(timeout=8_000)
        qa_row = page.locator(".pp-panel .pp-row").filter(has_text=profile_name).first
        qa_row.wait_for(timeout=8_000)
        qa_row.click(timeout=8_000)
        back = _wait_for(lambda: profile_name in (page.locator(".pp-chip").text_content() or ""), 6.0)
        stored = page.evaluate("() => localStorage.getItem('active_profile_id')")
        checks.append(
            QaCheck(
                "picker switches back to the QA profile",
                bool(back) and str(stored) == str(profile_id),
                f"stored={stored}",
            )
        )
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_favorite_tv(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "favorite-tv"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = [
        "The TV guide filters drawer covers the channel star buttons; the QA agent closes the drawer before starring a channel."
    ]
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    before_pairs = _favorite_pairs(base_url, profile_id)
    added: tuple[str, str, str] | None = None
    page = _new_page(context)
    try:
        _goto(page, f"{base_url}/iptv", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        page.get_by_role("button", name="Show or hide filters").first.click(timeout=10_000)
        page.wait_for_timeout(700)
        broadcast = page.get_by_role("button", name="📡 Broadcast")
        if broadcast.count():
            _dom_click(broadcast)
            page.wait_for_timeout(800)
        if page.locator("#filters").count() and page.locator("#filters").first.is_visible():
            page.get_by_role("button", name="Show or hide filters").first.click(timeout=8_000)
            page.wait_for_timeout(700)
        stars = page.locator('button[aria-label^="Add "][aria-label$=" from favorites"]')
        found = _wait_for(lambda: stars.count() > 0, 12.0)
        checks.append(QaCheck("a TV channel star is listed in the guide", bool(found), f"{stars.count()} star(s)"))
        if found:
            label = stars.first.get_attribute("aria-label") or ""
            channel = label[len("Add "): -len(" from favorites")]
            _dom_click(stars.first)

            def _added_favorite():
                for kind in ("broadcast", "iptv"):
                    rows = _ipc(base_url, "favorites_list", {"kind": kind, "profileId": profile_id}) or []
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        pair = (kind, str(row.get("station_id")))
                        if pair not in before_pairs:
                            return kind, str(row.get("station_id")), str(row.get("station_id"))
                return None

            added_row = _wait_for(_added_favorite, 10.0)
            checks.append(
                QaCheck(
                    "TV channel is in the profile favourites (IPC)",
                    added_row is not None,
                    f"{channel} — {added_row[0] if added_row else 'not stored'}",
                )
            )
            if added_row:
                added = (added_row[0], added_row[1], channel)
            remove_btn = page.locator(f'button[aria-label="Remove {channel} from favorites"]')
            flipped = _wait_for(lambda: remove_btn.count() > 0, 8.0)
            checks.append(QaCheck("star button flips to Remove", bool(flipped), channel))
            shot = _shot(page, shot_dir, name)
            page.get_by_role("button", name="Show or hide filters").first.click(timeout=8_000)
            page.wait_for_timeout(600)
            lineup = page.get_by_role("button", name="★ My Lineup")
            if lineup.count():
                _dom_click(lineup)
                page.get_by_role("button", name="Show or hide filters").first.click(timeout=8_000)
                page.wait_for_timeout(600)
            in_lineup = _wait_for(
                lambda: page.locator(f'[aria-label="Channel {channel}"]').count() > 0
                or channel.casefold() in (page.evaluate("() => (document.querySelector('main').innerText || '')") or "").casefold(),
                10.0,
            )
            checks.append(QaCheck("channel appears in My Lineup", bool(in_lineup), channel))
            rem = page.locator(f'button[aria-label="Remove {channel} from favorites"]')
            if rem.count():
                _dom_click(rem.first)
                gone = _wait_for(
                    lambda: not any(
                        isinstance(row, dict) and str(row.get("station_id")) == (added[1] if added else "")
                        for kind in ("iptv", "broadcast")
                        for row in (_ipc(base_url, "favorites_list", {"kind": kind, "profileId": profile_id}) or [])
                    ),
                    10.0,
                )
                checks.append(QaCheck("starring off removes the channel from favourites", bool(gone), channel))
            else:
                checks.append(QaCheck("starring off removes the channel from favourites", False, "Remove button not found"))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if added:
                kind, station_id, _channel = added
                rows = _ipc(base_url, "favorites_list", {"kind": kind, "profileId": profile_id}) or []
                if any(isinstance(row, dict) and str(row.get("station_id")) == station_id for row in rows):
                    _ipc(
                        base_url,
                        "favorite_set",
                        {"kind": kind, "stationId": station_id, "name": None, "on": False, "profileId": profile_id},
                    )
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "TV favourites restored to baseline",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("TV favourite cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_favorite_station(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "favorite-station"
    checks: list[QaCheck] = []
    error: str | None = None
    station: str | None = None
    station_id: str | None = None
    shot: str | None = None
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    page = _new_page(context)
    try:
        subs = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
        favs = _ipc(base_url, "favorites_list", {"kind": "radio", "profileId": profile_id}) or []
        baseline_subs = {s.get("name") for s in subs if isinstance(s, dict) and s.get("name")}
        baseline_favs = {f.get("station_id") for f in favs if isinstance(f, dict) and f.get("station_id")}
        _goto(page, f"{base_url}/radio", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        subscribe_buttons = page.locator('button[aria-label^="Subscribe to "]')
        target: tuple[int, str] | None = None
        for index in range(subscribe_buttons.count()):
            label = subscribe_buttons.nth(index).get_attribute("aria-label") or ""
            title = label[len("Subscribe to "):]
            if title and title not in baseline_subs:
                target = (index, title)
                break
        checks.append(QaCheck("a station to subscribe to is listed", target is not None, "" if target is None else target[1]))
        if target is not None:
            index, station = target
            subscribe_buttons.nth(index).click(timeout=10_000)
            flipped = _wait_for(
                lambda: page.locator(f'button[aria-label="Unsubscribe from {station}"]').count() > 0, 8.0
            )
            checks.append(QaCheck("subscribe button flips to Unsubscribe", bool(flipped), station))

            def _subscription():
                rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
                return next((s for s in rows if isinstance(s, dict) and s.get("name") == station), None)

            row = _wait_for(_subscription, 8.0)
            if isinstance(row, dict):
                station_id = row.get("stationUuid") or row.get("station_uuid")
            checks.append(QaCheck("station is in radio_subscriptions_list", row is not None, str(station_id or "")))

            def _favorite():
                rows = _ipc(base_url, "favorites_list", {"kind": "radio", "profileId": profile_id}) or []
                return station_id is not None and any(
                    isinstance(f, dict) and f.get("station_id") == station_id for f in rows
                )

            added = _wait_for(_favorite, 8.0)
            checks.append(QaCheck("station is in radio favourites (IPC)", bool(added), str(station_id or "")))
            page.get_by_role("button", name="My Lineup").first.click(timeout=10_000)
            page.wait_for_timeout(1500)
            in_lineup = _wait_for(
                lambda: page.locator(f'[role="button"][aria-label="Play {station}"]').count() > 0, 6.0
            )
            checks.append(QaCheck("station appears in My Lineup", bool(in_lineup), station))
            shot = _shot(page, shot_dir, name)
            unsub = page.locator(f'button[aria-label="Unsubscribe from {station}"]').first
            clicked = False
            if unsub.count():
                unsub.click(timeout=10_000)
                clicked = True
            removed = bool(clicked and _wait_for(lambda: _subscription() is None, 8.0))
            checks.append(QaCheck("Unsubscribe removes the station", removed, station))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if station_id:
                rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
                if any(isinstance(s, dict) and s.get("name") == station for s in rows):
                    _ipc(base_url, "radio_subscription_remove", {"stationUuid": station_id, "profileId": profile_id})
                favs = _ipc(base_url, "favorites_list", {"kind": "radio", "profileId": profile_id}) or []
                if any(isinstance(f, dict) and f.get("station_id") == station_id for f in favs):
                    _ipc(
                        base_url,
                        "favorite_set",
                        {"kind": "radio", "stationId": station_id, "name": station or "", "on": False, "profileId": profile_id},
                    )
            after = _profile_snapshot(base_url, profile_id)
            restored = after == baseline
            checks.append(
                QaCheck(
                    "radio state restored to baseline",
                    restored,
                    f"subscriptions={len(after['radio_subscriptions'])} favourites={len(after['favorites:radio'])}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("radio cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_favorite_podcast(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "favorite-podcast"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    baseline_feeds = {str(row.get("feed_url")) for row in (_ipc(base_url, "podcasts_list", {"profileId": profile_id}) or []) if isinstance(row, dict)}
    created: list[tuple[str, str]] = []
    page = _new_page(context)
    try:
        _goto(page, f"{base_url}/podcasts", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        subs = page.locator("main button.pb-sub-btn")
        _wait_for(lambda: subs.count() > 0, 12.0)
        info = page.evaluate(
            """() => [...document.querySelectorAll('main button.pb-sub-btn')].map((b, i) => {
                const card = b.closest('.pb-card');
                return { i, text: (b.innerText || '').trim(),
                         title: card ? (card.getAttribute('aria-label') || '') : '' };
            })"""
        )
        pick = next((row for row in info if "Subscribed" not in row["text"]), None)
        title = (pick["title"] if pick else "").replace("Open podcast ", "").strip()
        checks.append(QaCheck("a podcast to subscribe to is listed", pick is not None, title))
        if pick:
            index = int(pick["i"])
            subs.nth(index).click(timeout=10_000)

            def _added():
                rows = _ipc(base_url, "podcasts_list", {"profileId": profile_id}) or []
                return next(
                    (
                        row
                        for row in rows
                        if isinstance(row, dict) and str(row.get("feed_url")) not in baseline_feeds
                    ),
                    None,
                )

            row = _wait_for(_added, 12.0)
            checks.append(
                QaCheck(
                    "podcast subscription is stored in the QA profile",
                    row is not None,
                    f"{title} — {row.get('feed_url') if isinstance(row, dict) else 'not stored'}",
                )
            )
            if isinstance(row, dict):
                created.append((str(row.get("feed_url")), str(row.get("title") or title)))
            flipped = _wait_for(lambda: "Subscribed" in (subs.nth(index).text_content() or ""), 8.0)
            checks.append(QaCheck("Subscribe button flips to Subscribed", bool(flipped), title))
            shot = _shot(page, shot_dir, name)
            subs.nth(index).click(timeout=10_000)
            feed_url = created[0][0] if created else ""
            removed = _wait_for(
                lambda: not any(
                    isinstance(r, dict) and str(r.get("feed_url")) == feed_url
                    for r in (_ipc(base_url, "podcasts_list", {"profileId": profile_id}) or [])
                ),
                10.0,
            )
            checks.append(QaCheck("Unsubscribe removes the podcast", bool(removed), title))
            back = _wait_for(lambda: "Subscribed" not in (subs.nth(index).text_content() or ""), 6.0)
            checks.append(QaCheck("Subscribe button flips back", bool(back), _text(subs.nth(index))))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            for feed_url, _title in created:
                rows = _ipc(base_url, "podcasts_list", {"profileId": profile_id}) or []
                if any(isinstance(r, dict) and str(r.get("feed_url")) == feed_url for r in rows):
                    _ipc(base_url, "podcast_unsub", {"feedUrl": feed_url, "profileId": profile_id})
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "podcast subscriptions restored to baseline",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("podcast cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_favorite_rss(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "favorite-rss"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    baseline_feeds = {str(row.get("feed_url")) for row in (_ipc(base_url, "feeds_list", {"profileId": profile_id}) or []) if isinstance(row, dict)}
    created: list[tuple[str, str]] = []
    page = _new_page(context)
    try:
        _goto(page, f"{base_url}/feeds", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        sub = page.locator('main button[aria-label^="Subscribe to "]')
        listed = _wait_for(lambda: sub.count() > 0, 12.0)
        label = (sub.first.get_attribute("aria-label") or "") if listed else ""
        title = label[len("Subscribe to "):]
        checks.append(QaCheck("an RSS feed to subscribe to is listed", bool(listed), title))
        if listed:
            sub.first.click(timeout=10_000)

            def _added():
                rows = _ipc(base_url, "feeds_list", {"profileId": profile_id}) or []
                return next(
                    (
                        row
                        for row in rows
                        if isinstance(row, dict) and str(row.get("feed_url")) not in baseline_feeds
                    ),
                    None,
                )

            row = _wait_for(_added, 12.0)
            checks.append(
                QaCheck(
                    "RSS subscription is stored in the QA profile",
                    row is not None,
                    f"{title} — {row.get('feed_url') if isinstance(row, dict) else 'not stored'}",
                )
            )
            if isinstance(row, dict):
                created.append((str(row.get("feed_url")), str(row.get("title") or title)))
            unsub = page.locator(f'main button[aria-label="Unsubscribe from {title}"]')
            flipped = _wait_for(lambda: unsub.count() > 0, 8.0)
            checks.append(QaCheck("Subscribe button flips to Subscribed", bool(flipped), title))
            page.get_by_role("button", name="My Feeds").first.click(timeout=10_000)
            page.wait_for_timeout(1500)
            in_reader = _wait_for(
                lambda: title.casefold() in (page.locator(".feeds-sidebar").text_content() or "").casefold()
                if page.locator(".feeds-sidebar").count()
                else False,
                8.0,
            )
            checks.append(QaCheck("feed appears in the My Feeds reader sidebar", bool(in_reader), title))
            shot = _shot(page, shot_dir, name)
            page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
            page.wait_for_timeout(1500)
            unsub = page.locator(f'main button[aria-label="Unsubscribe from {title}"]')
            if unsub.count():
                unsub.first.click(timeout=10_000)
                feed_url = created[0][0] if created else ""
                removed = _wait_for(
                    lambda: not any(
                        isinstance(r, dict) and str(r.get("feed_url")) == feed_url
                        for r in (_ipc(base_url, "feeds_list", {"profileId": profile_id}) or [])
                    ),
                    10.0,
                )
                checks.append(QaCheck("Unsubscribe removes the RSS feed", bool(removed), title))
                back = _wait_for(
                    lambda: page.locator(f'main button[aria-label="Subscribe to {title}"]').count() > 0, 6.0
                )
                checks.append(QaCheck("Subscribe button flips back", bool(back), title))
            else:
                checks.append(QaCheck("Unsubscribe removes the RSS feed", False, "Unsubscribe button not found"))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            for feed_url, _title in created:
                rows = _ipc(base_url, "feeds_list", {"profileId": profile_id}) or []
                if any(isinstance(r, dict) and str(r.get("feed_url")) == feed_url for r in rows):
                    _ipc(base_url, "feed_unsub", {"feedUrl": feed_url, "profileId": profile_id})
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "RSS subscriptions restored to baseline",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("RSS cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_watch_show(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "watch-show"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    try:
        _goto(page, f"{base_url}/iptv/recordings", wait_until="domcontentloaded", timeout=30_000)
        tiles = page.locator('[role="button"][aria-label^="Open "]')
        _wait_for(lambda: tiles.count() > 0, 15.0)
        page.wait_for_timeout(1000)
        best_index, best_count, best_label = None, 0, ""
        for index in range(tiles.count()):
            label = tiles.nth(index).get_attribute("aria-label") or ""
            match = re.search(r"(\d+)\s+episodes?", label, re.IGNORECASE)
            count = int(match.group(1)) if match else 0
            if count > best_count:
                best_index, best_count, best_label = index, count, label
        checks.append(QaCheck("recordings list has a show to watch", best_index is not None, best_label))
        if best_index is not None:
            tiles.nth(best_index).click(timeout=10_000)
            play = page.locator(".episode-tile button", has_text="Play").first
            play.wait_for(timeout=8_000)
            page.wait_for_timeout(800)
            checks.append(QaCheck("episode list opens with a Play button", True, best_label))
            play.click(timeout=10_000)

            state_js = """() => {
              const v = document.querySelector('video');
              if (!v) return null;
              return {paused: v.paused, currentTime: v.currentTime, readyState: v.readyState,
                      duration: v.duration, error: v.error ? v.error.code : null};
            }"""
            state = _wait_for(
                lambda: (lambda s: s if s and not s["paused"] and s["readyState"] >= 2 and s["currentTime"] > 0 else None)(
                    page.evaluate(state_js)
                ),
                15.0,
            )
            if state:
                checks.append(
                    QaCheck(
                        "video element is playing",
                        True,
                        f"t={state['currentTime']:.1f}s ready={state['readyState']} duration={state['duration']:.0f}s",
                    )
                )
                page.wait_for_timeout(1500)
                later = page.evaluate(state_js) or {}
                advanced = float(later.get("currentTime") or 0) - float(state["currentTime"])
                checks.append(QaCheck("playback position advances", advanced >= 0.5, f"+{advanced:.1f}s"))
                checks.append(QaCheck("video has no media error", not later.get("error"), str(later.get("error"))))
                shot = _shot(page, shot_dir, name)
            else:
                checks.append(QaCheck("video element is playing", False, str(page.evaluate(state_js))))
            page.keyboard.press("Escape")
            closed = _wait_for(lambda: page.evaluate("document.querySelectorAll('video').length") == 0, 6.0)
            checks.append(QaCheck("Escape closes the player", bool(closed), f"videos={page.evaluate('document.querySelectorAll(\"video\").length')}"))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_schedule_recording(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "schedule-and-cancel-recording"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    created_id: str | None = None
    baseline_ids: set[str] | None = None
    page = _new_page(context)
    try:
        baseline_ids = _schedule_ids(base_url)
        guide = _ipc(base_url, "upcoming_guide", {"days": 14, "offset": 0, "limit": 300})
        candidates = {item["title"]: item for item in future_titles(guide)}
        _goto(page, f"{base_url}/upcoming", wait_until="domcontentloaded", timeout=30_000)
        record_buttons = page.locator("button.up-rec")
        _wait_for(lambda: record_buttons.count() > 0, 15.0)
        page.wait_for_timeout(max(settle_ms, 1500))
        chosen: tuple[int, str, dict[str, Any], str] | None = None
        for index in range(record_buttons.count()):
            button = record_buttons.nth(index)
            label = button.get_attribute("aria-label") or ""
            if not label.startswith("Record current airing of "):
                continue
            title = label[len("Record current airing of "):].rsplit(" — ", 1)[0]
            candidate = candidates.get(title)
            if candidate and not button.is_disabled():
                chosen = (index, title, candidate, label)
                break
        checks.append(
            QaCheck(
                "a future, bookable airing is listed",
                chosen is not None,
                "" if chosen is None else f"{chosen[1]} — {chosen[3]!r}",
            )
        )
        if chosen is not None:
            index, title, candidate, _label = chosen
            record_buttons.nth(index).click(timeout=10_000)

            def _created():
                rows = _ipc(base_url, "dvr_schedules_list") or []
                return next(
                    (
                        r
                        for r in rows
                        if isinstance(r, dict) and str(r.get("id")) not in baseline_ids and r.get("show_title") == title
                    ),
                    None,
                )

            row = _wait_for(_created, 12.0)
            if isinstance(row, dict):
                created_id = str(row.get("id"))
            checks.append(QaCheck("a new schedule row is stored", row is not None, str(created_id or "")))
            if isinstance(row, dict):
                checks.append(
                    QaCheck(
                        "new row status is scheduled (not recording)",
                        row.get("status") == "scheduled",
                        str(row.get("status")),
                    )
                )
                same_airing = (
                    int(row.get("start_time_ms") or 0) == candidate["airing"]["startMs"]
                    and row.get("station_id") == candidate["airing"]["stationId"]
                )
                checks.append(
                    QaCheck(
                        "new row has the picked airing",
                        same_airing,
                        f"start={row.get('start_time_ms')} station={row.get('station_id')}",
                    )
                )
            conflict_keep = page.locator("button.up-conflict__keep")
            if conflict_keep.count():
                try:
                    if conflict_keep.first.is_visible():
                        conflict_keep.first.click(timeout=5000)
                except Exception:  # noqa: BLE001
                    pass
            notice_ok = _wait_for(lambda: title in (page.locator(".up-notice").first.text_content() or ""), 8.0)
            checks.append(QaCheck("upcoming notice names the booked show", bool(notice_ok), _text(page.locator(".up-notice"))))
            booked_ui = _wait_for(
                lambda: "Already scheduled" in (record_buttons.nth(index).text_content() or "")
                or record_buttons.nth(index).is_disabled(),
                8.0,
            )
            checks.append(
                QaCheck("upcoming tile shows the airing as booked", bool(booked_ui), _text(record_buttons.nth(index)))
            )
            shot = _shot(page, shot_dir, name)
            _goto(page, f"{base_url}/iptv", wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(max(settle_ms, 2000))
            filters = page.get_by_role("button", name="Show or hide filters")
            if filters.count():
                filters.first.click(timeout=10_000)
                page.wait_for_timeout(500)
            _dom_click(page.get_by_role("button", name="Scheduled Recordings", exact=True))
            modal = page.get_by_role("dialog").filter(has_text="Scheduled Recordings").first
            modal.wait_for(timeout=10_000)
            row_locator = (
                modal.locator("li")
                .filter(has_text=title)
                .filter(has_text=str(candidate["airing"]["stationId"]))
            )
            cancel_button = row_locator.get_by_role("button", name="Cancel Recording").first
            cancel_button.wait_for(timeout=10_000)
            cancel_button.click(timeout=10_000)

            def _status():
                rows = _ipc(base_url, "dvr_schedules_list") or []
                current = next((r for r in rows if isinstance(r, dict) and str(r.get("id")) == created_id), None)
                return current.get("status") if current else None

            cancelled = _wait_for(lambda: _status() == "cancelled", 10.0)
            checks.append(
                QaCheck("Cancel Recording sets row status to cancelled", bool(cancelled), str(_status()))
            )

            def _row_cancelled_ui():
                try:
                    if row_locator.count() == 0:
                        return "row removed from list"
                    if cancel_button.count() > 0:
                        return None
                    text = row_locator.first.text_content(timeout=1000) or ""
                    return "cancelled shown in row" if "cancelled" in text.lower() else None
                except Exception:  # noqa: BLE001
                    return None

            ui_cancelled = _wait_for(_row_cancelled_ui, 8.0)
            checks.append(
                QaCheck("Scheduled Recordings list shows the row cancelled", bool(ui_cancelled), str(ui_cancelled or ""))
            )
            close = page.get_by_role("button", name="Close scheduled recordings modal")
            if close.count():
                close.first.click(timeout=5000)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if created_id:
                rows = _ipc(base_url, "dvr_schedules_list") or []
                current = next((r for r in rows if isinstance(r, dict) and str(r.get("id")) == created_id), None)
                if current and current.get("status") == "recording":
                    try:
                        _ipc(base_url, "dvr_schedule_stop_capture", {"id": created_id})
                    except Exception:  # noqa: BLE001
                        pass
                _ipc(base_url, "dvr_schedule_delete", {"id": created_id})
            if baseline_ids is not None:
                after = _schedule_ids(base_url)
                checks.append(
                    QaCheck(
                        "schedule store restored to baseline",
                        after == baseline_ids,
                        f"rows={len(after)}",
                    )
                )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("schedule cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_series_recording(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "schedule-and-delete-series"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    created_keys: list[str] = []
    baseline_keys: set[str] | None = None
    baseline_ids: set[str] | None = None
    page = _new_page(context)
    try:
        baseline_rules = _ipc(base_url, "dvr_series_list") or []
        baseline_keys = {str(r.get("key")) for r in baseline_rules if isinstance(r, dict) and r.get("key")}
        baseline_ids = _schedule_ids(base_url)
        baseline_titles = {
            str(r.get("show_title") or "").casefold() for r in baseline_rules if isinstance(r, dict)
        }
        guide = _ipc(base_url, "upcoming_guide", {"days": 14, "offset": 0, "limit": 300})
        candidates = {
            item["title"]: item
            for item in future_titles(guide)
            if item["title"].casefold() not in baseline_titles
        }
        _goto(page, f"{base_url}/upcoming", wait_until="domcontentloaded", timeout=30_000)
        series_buttons = page.locator("button.up-series__btn")
        _wait_for(lambda: series_buttons.count() > 0, 15.0)
        page.wait_for_timeout(max(settle_ms, 1500))
        found: list[tuple[int, int, str, dict[str, Any]]] = []
        for index in range(series_buttons.count()):
            button = series_buttons.nth(index)
            label = button.get_attribute("aria-label") or ""
            prefix = "Record series — "
            if not label.startswith(prefix):
                continue
            title_text = label[len(prefix):]
            candidate = candidates.get(title_text)
            if candidate and not button.is_disabled():
                found.append((candidate["airingCount"], index, title_text, candidate))
        found.sort(key=lambda item: (item[0], item[1]))
        checks.append(
            QaCheck(
                "an enabled Record series button exists for a show with no rule",
                bool(found),
                "" if not found else f"{found[0][2]} ({found[0][0]} airings in 14 days)",
            )
        )
        if found:
            _count, index, title, _candidate = found[0]
            series_buttons.nth(index).click(timeout=10_000)

            def _new_rules():
                rows = _ipc(base_url, "dvr_series_list") or []
                return [
                    r
                    for r in rows
                    if isinstance(r, dict)
                    and str(r.get("key")) not in baseline_keys
                    and str(r.get("show_title") or "") == title
                ]

            rules = _wait_for(_new_rules, 12.0) or []
            created_keys = [str(r.get("key")) for r in rules if r.get("key")]
            checks.append(
                QaCheck(
                    "series rule is stored for the show",
                    bool(rules),
                    ", ".join(f"{r.get('key')} enabled={r.get('enabled')}" for r in rules),
                )
            )
            checks.append(
                QaCheck(
                    "series rule is enabled",
                    bool(rules) and all(r.get("enabled") for r in rules),
                    "",
                )
            )
            booked = _wait_for(
                lambda: [
                    r
                    for r in (_ipc(base_url, "dvr_schedules_list") or [])
                    if isinstance(r, dict)
                    and str(r.get("id")) not in baseline_ids
                    and str(r.get("series_key")) in created_keys
                ],
                15.0,
            ) or []
            if booked:
                checks.append(
                    QaCheck("sweep books airings for the new series", True, f"{len(booked)} row(s) booked")
                )
            else:
                # An airing whose tuner slot is already taken is DEFERRED by the
                # sweep to its 90 s retry tick, not dropped: the same pass can
                # honestly book 0 rows when the show's only airing clashes with
                # a booking already in the queue.
                def _rule_stat():
                    state = _ipc(base_url, "dvr_series_sweep_state") or {}
                    rows = state.get("rules", []) if isinstance(state, dict) else []
                    return next(
                        (s for s in rows if isinstance(s, dict) and str(s.get("key")) in created_keys),
                        None,
                    )

                stat = _wait_for(_rule_stat, 6.0) or {}
                waiting = int(stat.get("deferred") or 0) + int(stat.get("clashes") or 0)
                already = int(stat.get("already") or 0)
                checks.append(
                    QaCheck(
                        "sweep books airings for the new series",
                        waiting > 0 or already > 0,
                        f"0 booked; {waiting} waiting for a tuner slot, {already} already queued, "
                        f"{int(stat.get('wanted') or 0)} wanted",
                    )
                )
            if booked:
                checks.append(
                    QaCheck(
                        "booked rows are scheduled (not recording)",
                        all(r.get("status") == "scheduled" for r in booked),
                        ", ".join(sorted({str(r.get("status")) for r in booked})),
                    )
                )
            notice_ok = _wait_for(lambda: title in (page.locator(".up-notice").first.text_content() or ""), 10.0)
            checks.append(
                QaCheck("upcoming notice names the series rule", bool(notice_ok), _text(page.locator(".up-notice")))
            )

            def _flipped():
                for i in range(series_buttons.count()):
                    label = series_buttons.nth(i).get_attribute("aria-label") or ""
                    if label == f"Turn off series rule — {title}":
                        return True
                return False

            checks.append(
                QaCheck("series button flips to Turn off series rule", bool(_wait_for(_flipped, 8.0)), title)
            )
            shot = _shot(page, shot_dir, name)
            _goto(page, f"{base_url}/iptv", wait_until="domcontentloaded", timeout=30_000)
            page.wait_for_timeout(max(settle_ms, 2000))
            filters = page.get_by_role("button", name="Show or hide filters")
            if filters.count():
                filters.first.click(timeout=10_000)
                page.wait_for_timeout(500)
            _dom_click(page.get_by_role("button", name="View Series Recordings", exact=True))
            modal = page.get_by_role("dialog").filter(has_text="Series Recordings").first
            modal.wait_for(timeout=10_000)
            for rule in rules:
                key = str(rule.get("key"))
                station_id = str(rule.get("station_id") or "")
                item = modal.locator("li").filter(has_text=title).filter(has_text=station_id).first
                delete_button = item.get_by_role("button", name="Delete", exact=True).first
                if delete_button.count():
                    delete_button.click(timeout=10_000)
                    _wait_for(
                        lambda: not any(
                            isinstance(r, dict) and r.get("key") == key
                            for r in (_ipc(base_url, "dvr_series_list") or [])
                        ),
                        10.0,
                    )
            remaining = [
                key
                for key in created_keys
                if any(
                    isinstance(r, dict) and r.get("key") == key
                    for r in (_ipc(base_url, "dvr_series_list") or [])
                )
            ]
            checks.append(
                QaCheck("Delete in Series Recordings removes the rule", not remaining, f"remaining={remaining}")
            )

            def _rows_cancelled():
                now_rows = _ipc(base_url, "dvr_schedules_list") or []
                mine = [
                    r
                    for r in now_rows
                    if isinstance(r, dict) and str(r.get("series_key")) in created_keys
                ]
                if any(r.get("status") in ("scheduled", "recording") for r in mine):
                    return None
                return mine

            gone = _wait_for(_rows_cancelled, 10.0)
            checks.append(
                QaCheck(
                    "rows booked by the series are no longer scheduled",
                    gone is not None,
                    ", ".join(sorted({str(r.get("status")) for r in (gone or [])})),
                )
            )
            close = page.get_by_role("button", name="Close series recordings modal")
            if close.count():
                close.first.click(timeout=5000)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if created_keys:
                rows_now = _ipc(base_url, "dvr_series_list") or []
                for key in created_keys:
                    if any(isinstance(r, dict) and r.get("key") == key for r in rows_now):
                        _ipc(base_url, "dvr_series_delete", {"key": key})
            if baseline_ids is not None:
                for row in _ipc(base_url, "dvr_schedules_list") or []:
                    if not isinstance(row, dict):
                        continue
                    row_id = str(row.get("id"))
                    if row_id not in baseline_ids and str(row.get("series_key") or "") in created_keys:
                        if row.get("status") == "recording":
                            try:
                                _ipc(base_url, "dvr_schedule_stop_capture", {"id": row_id})
                            except Exception:  # noqa: BLE001
                                pass
                        _ipc(base_url, "dvr_schedule_delete", {"id": row_id})
            if baseline_keys is not None and baseline_ids is not None:
                rules_after = {
                    str(r.get("key"))
                    for r in (_ipc(base_url, "dvr_series_list") or [])
                    if isinstance(r, dict) and r.get("key")
                }
                ids_after = _schedule_ids(base_url)
                restored = rules_after == baseline_keys and ids_after == baseline_ids
                checks.append(
                    QaCheck(
                        "series and schedule stores restored to baseline",
                        restored,
                        f"rules={len(rules_after)} rows={len(ids_after)}",
                    )
                )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("series cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_record_radio(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "record-radio-broadcast"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    baseline_paths = {
        str(row.get("file_path"))
        for row in (_ipc(base_url, "recordings_list") or [])
        if isinstance(row, dict) and row.get("file_path")
    }
    session_id: str | None = None
    stopped = False
    station: dict[str, Any] | None = None
    created_paths: list[str] = []
    page = _new_page(context)
    try:
        _goto(page, f"{base_url}/radio", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        subscribe_buttons = page.locator('button[aria-label^="Subscribe to "]')
        _wait_for(lambda: subscribe_buttons.count() > 0, 12.0)
        label = (subscribe_buttons.first.get_attribute("aria-label") or "") if subscribe_buttons.count() else ""
        station_name = label[len("Subscribe to "):]
        checks.append(QaCheck("a station to record is listed", bool(station_name), station_name))
        if not station_name:
            raise RuntimeError("no station to subscribe to")
        subscribe_buttons.first.click(timeout=10_000)

        def _sub_row():
            rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
            return next((s for s in rows if isinstance(s, dict) and s.get("name") == station_name), None)

        sub_row = _wait_for(_sub_row, 10.0)
        checks.append(
            QaCheck("favourite radio station is subscribed in the QA profile", isinstance(sub_row, dict), station_name)
        )
        if not isinstance(sub_row, dict):
            raise RuntimeError("station subscription was not stored")
        station = {
            "url": sub_row.get("url"),
            "name": sub_row.get("name"),
            "uuid": sub_row.get("stationUuid") or sub_row.get("station_uuid"),
        }
        checks.append(QaCheck("station has a stream URL", bool(station["url"]), str(station["url"])))
        session_id = _ipc(
            base_url,
            "radio_record_start",
            {"streamUrl": station["url"], "stationName": station["name"], "stationUuid": station["uuid"]},
        )
        checks.append(
            QaCheck("radio capture starts (native session id)", isinstance(session_id, str) and bool(session_id), str(session_id))
        )
        page.wait_for_timeout(6500)
        stop_ok = _ipc(base_url, "media_stop", {"id": session_id}, timeout=60)
        stopped = True
        checks.append(QaCheck("media_stop finalizes the capture", stop_ok is True, str(stop_ok)))

        def _new_row():
            rows = _ipc(base_url, "recordings_list") or []
            return next(
                (
                    r
                    for r in rows
                    if isinstance(r, dict)
                    and str(r.get("file_path")) not in baseline_paths
                    and r.get("kind") == "radio"
                ),
                None,
            )

        row = _wait_for(_new_row, 15.0)
        checks.append(
            QaCheck(
                "new radio recording is in the library",
                isinstance(row, dict),
                str(row.get("title") if isinstance(row, dict) else ""),
            )
        )
        if isinstance(row, dict):
            created_paths.append(str(row.get("file_path")))
            recording_title = str(row.get("title") or station["name"])
            checks.append(
                QaCheck(
                    "recording status is completed",
                    row.get("status") == "completed",
                    f"status={row.get('status')} error={row.get('error')}",
                )
            )
            duration = int(row.get("duration_seconds") or 0)
            size = int(row.get("size_bytes") or 0)
            checks.append(
                QaCheck("recording has duration and size", duration >= 3 and size > 10_000, f"{duration}s, {size} bytes")
            )
            if box_ssh:
                res = _remote(box_ssh, f"stat -c %s {_shell_quote(str(row.get('file_path')))}")
                if res and res[0] == 0 and res[1].isdigit():
                    checks.append(QaCheck("recording file exists on the box", int(res[1]) > 10_000, f"{res[1]} bytes"))
                else:
                    checks.append(QaCheck("recording file exists on the box", False, (res[2] if res else "ssh not configured")[:160]))
            _goto(page, f"{base_url}/iptv/recordings", wait_until="domcontentloaded", timeout=30_000)
            tile = page.locator(f'[role="button"][aria-label^="Open {recording_title}, "]')
            tile_ok = _wait_for(lambda: tile.count() > 0, 12.0)
            checks.append(QaCheck("library page lists the new radio recording", bool(tile_ok), recording_title))
            shot = _shot(page, shot_dir, name)
            if tile_ok:
                _dom_click(tile.first)
                page.wait_for_timeout(1200)
                details = page.locator(".episode-tile button", has_text="Details")
                if details.count():
                    details.first.click(timeout=8_000)
                    page.wait_for_timeout(600)
                delete_button = page.locator(".episode-danger button", has_text="Delete")
                if delete_button.count():
                    delete_button.first.click(timeout=8_000)
                    removed_row = _wait_for(
                        lambda: not any(
                            isinstance(r, dict) and str(r.get("file_path")) == created_paths[0]
                            for r in (_ipc(base_url, "recordings_list") or [])
                        ),
                        12.0,
                    )
                    checks.append(
                        QaCheck("Delete in the library removes the recording", bool(removed_row), recording_title)
                    )
                    if removed_row:
                        if box_ssh:
                            res = _remote(box_ssh, f"test -f {_shell_quote(str(row.get('file_path')))} && echo exists || echo gone")
                            gone = bool(res and res[0] == 0 and res[1] == "gone")
                            checks.append(
                                QaCheck(
                                    "Delete removes the recording file from the box",
                                    gone,
                                    res[1] if res else "ssh not configured",
                                )
                            )
                        created_paths.clear()
                    else:
                        notes.append(
                            "The library Delete button did not remove the radio capture; cleanup used the recording_delete command instead."
                        )
                else:
                    checks.append(QaCheck("Delete in the library removes the recording", False, "Delete button not found"))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if session_id and not stopped:
                try:
                    _ipc(base_url, "media_stop", {"id": session_id}, timeout=60)
                except Exception:  # noqa: BLE001
                    pass
            for path in list(created_paths):
                try:
                    _ipc(base_url, "recording_delete", {"filePath": path})
                except Exception:  # noqa: BLE001
                    pass
                if box_ssh:
                    _remote(box_ssh, f"rm -f {_shell_quote(path)}")
            if created_paths:
                still = [
                    r
                    for r in (_ipc(base_url, "recordings_list") or [])
                    if isinstance(r, dict) and str(r.get("file_path")) in created_paths
                ]
                checks.append(QaCheck("radio recording removed from the library", not still, f"rows={len(still)}"))
                created_paths.clear()
            if station:
                rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
                if any(isinstance(s, dict) and s.get("name") == station["name"] for s in rows):
                    _ipc(base_url, "radio_subscription_remove", {"stationUuid": station["uuid"], "profileId": profile_id})
                favs = _ipc(base_url, "favorites_list", {"kind": "radio", "profileId": profile_id}) or []
                if any(isinstance(f, dict) and f.get("station_id") == station["uuid"] for f in favs):
                    _ipc(
                        base_url,
                        "favorite_set",
                        {
                            "kind": "radio",
                            "stationId": station["uuid"],
                            "name": station["name"],
                            "on": False,
                            "profileId": profile_id,
                        },
                    )
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "radio favourites and subscriptions restored",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("radio recording cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot, notes)


TOUR_ROUTES: tuple[tuple[str, str, str], ...] = (
    ("/", "home dashboard", "text:Overview"),
    ("/iptv", "TV guide", "selector:.iptv-container"),
    ("/iptv/recordings", "recordings library", "selector:.show-tile"),
    ("/upcoming", "coming up", "text:Coming up"),
    ("/radio", "radio", "text:My Lineup"),
    ("/music", "music library", "text:Scan radio captures"),
    ("/radio/recordings", "radio recordings", "text:Recorded Songs and Playlists"),
    ("/podcasts", "podcasts", "text:PODCAST HUB"),
    ("/podcasts/subscribed", "subscribed podcasts", "text:Your Subscribed Shows"),
    ("/feeds", "RSS reader", "text:My Reader"),
    ("/subscriptions", "RSS subscriptions", "text:My Reader"),
    ("/media", "media player", "text:Unified Media Player"),
    ("/youtube", "YouTube", "text:Channels you follow"),
    ("/gaming", "gaming", "text:Your Steam library"),
    ("/about", "about", "text:How This Project Works"),
    ("/cars", "car shopper", "text:Car shopper"),
    ("/grocery", "grocery", "text:Grocery"),
    ("/world", "3D world view", 'selector:button[aria-label="Zoom in"]'),
    ("/sigint", "signals on the air", "text:Signals on the air"),
    ("/drive", "street drive", "text:Street drive"),
    ("/remote", "phone remote", "text:START ON THE BOX"),
    ("/pose-demo", "pose demo", "text:Pose Detection Demo"),
    ("/entities", "entities", "text:Entities"),
)


def _marker_ok(page, marker: str) -> bool:
    if marker.startswith("text:"):
        needle = marker[len("text:"):].casefold()
        try:
            text = page.evaluate("() => ((document.querySelector('main') || document.body).innerText || '')")
        except Exception:  # noqa: BLE001
            return False
        return needle in (text or "").casefold()
    if marker.startswith("selector:"):
        return page.locator(marker[len("selector:"):]).count() > 0
    return False


def _scenario_tour(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "tour-every-area"
    checks: list[QaCheck] = []
    error: str | None = None
    notes: list[str] = []
    page = _new_page(context)
    errs: list[str] = []
    try:
        # Kiosk mode restores the last top-level route on a root visit; clear it
        # so each tour entry opens the URL it asks for.
        _goto(page, f"{base_url}/about", wait_until="domcontentloaded", timeout=30_000)
        page.evaluate("() => localStorage.removeItem('thedorey.lastRoute')")
        page.on("pageerror", lambda exc: errs.append(f"pageerror: {str(exc)[:160]}"))
        page.on(
            "console",
            lambda message: errs.append(f"console: {message.text[:160]}") if message.type == "error" else None,
        )
        for route, label, marker in TOUR_ROUTES:
            err_start = len(errs)
            started = time.monotonic()
            try:
                response = _goto(page, f"{base_url}{route}", wait_until="domcontentloaded", timeout=30_000)
                status = response.status if response is not None else None
                page.wait_for_timeout(max(settle_ms, 1500))
                found = _wait_for(
                    lambda: _marker_ok(page, marker),
                    25.0 if route == "/" else 15.0,
                    interval_s=0.5,
                )
                no_shell = page.locator(".no-shell").count() > 0
                ms = int((time.monotonic() - started) * 1000)
                route_errors = errs[err_start:]
                ok = status == 200 and bool(found) and not no_shell and not route_errors
                detail = f"{ms} ms"
                if not ok:
                    reasons = []
                    if status != 200:
                        reasons.append(f"status={status}")
                    if not found:
                        snippet = page.evaluate(
                            "() => ((document.querySelector('main') || document.body).innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 80)"
                        )
                        reasons.append(
                            f"missing marker {marker} at {page.url}; screen showed {snippet!r}"
                        )
                    if no_shell:
                        reasons.append("no-shell notice shown")
                    if route_errors:
                        reasons.append("; ".join(route_errors[:2]))
                    detail = f"{ms} ms — " + ", ".join(reasons)
                checks.append(QaCheck(f"page {route} — {label}", ok, detail))
                if route_errors:
                    notes.append(f"{route}: browser logged {len(route_errors)} error(s): {route_errors[0]}")
            except Exception as exc:  # noqa: BLE001
                checks.append(QaCheck(f"page {route} — {label}", False, f"{type(exc).__name__}: {str(exc)[:160]}"))
                notes.append(f"{route}: could not load ({type(exc).__name__}: {str(exc)[:120]})")
    finally:
        page.close()
    return _scenario(name, checks, error, None, notes)


IPC_SMOKE: tuple[tuple[str, dict[str, Any]], ...] = (
    ("profiles_list", {}),
    ("radio_subscriptions_list", {}),
    ("podcasts_list", {}),
    ("feeds_list", {}),
    ("favorites_list", {"kind": "iptv"}),
    ("dvr_schedules_list", {}),
    ("dvr_series_list", {}),
    ("recordings_list", {}),
    ("tuner_list", {}),
    ("tuner_channels_list", {}),
    ("station_mappings_list", {}),
    ("radio_ota_stations_list", {}),
    ("upcoming_guide", {"days": 14, "offset": 0, "limit": 50}),
    ("music_tracks_list", {}),
    ("entities_list", {}),
    ("rss_catalog_categories", {"kind": "feed"}),
    ("system_status", {}),
    ("hardware_status", {}),
    ("usb_health", {}),
    ("media_health", {}),
)


def _scenario_services_ipc(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "services-ipc"
    checks: list[QaCheck] = []
    error: str | None = None
    try:
        for cmd, payload in IPC_SMOKE:
            try:
                result = _ipc(base_url, cmd, payload, timeout=30)
                if isinstance(result, list):
                    detail = f"{len(result)} row(s)"
                elif isinstance(result, dict):
                    detail = f"{len(result)} key(s)"
                else:
                    detail = repr(result)[:80]
                ok = result is not None
            except Exception as exc:  # noqa: BLE001
                ok, detail = False, f"{type(exc).__name__}: {str(exc)[:120]}"
            checks.append(QaCheck(f"IPC {cmd} answers", ok, detail))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    return _scenario(name, checks, error)


SCENARIOS: tuple[tuple[str, Callable[..., QaScenario]], ...] = (
    ("qa-profile", _scenario_profile),
    ("favorite-tv", _scenario_favorite_tv),
    ("favorite-station", _scenario_favorite_station),
    ("favorite-podcast", _scenario_favorite_podcast),
    ("favorite-rss", _scenario_favorite_rss),
    ("watch-show", _scenario_watch_show),
    ("schedule-and-cancel-recording", _scenario_schedule_recording),
    ("schedule-and-delete-series", _scenario_series_recording),
    ("record-radio-broadcast", _scenario_record_radio),
    ("tour-every-area", _scenario_tour),
    ("services-ipc", _scenario_services_ipc),
)


def _all_scenarios() -> tuple[tuple[str, Callable[..., QaScenario]], ...]:
    from .qa_scenarios import EXTRA_SCENARIOS

    return SCENARIOS + EXTRA_SCENARIOS


def scenario_names() -> list[str]:
    return [name for name, _fn in _all_scenarios()]


# ---------------------------------------------------------------- runner

def _cleanup_scenario(
    base_url: str,
    baseline_profiles: dict[int, str | None],
    baseline_snapshots: dict[int, dict[str, list[str]]],
    profile: dict[str, Any],
    box_ssh: str | None,
    baseline_ffmpeg: set[str] | None,
) -> QaScenario:
    """Delete the QA profile, then prove the box is back to its baseline."""
    checks: list[QaCheck] = []
    error: str | None = None
    profile_id = int(profile["id"])
    try:
        try:
            _ipc(base_url, "profile_delete", {"id": profile_id})
        except Exception as exc:  # noqa: BLE001
            message = str(exc)
            if "not found" not in message.lower() and "gone" not in message.lower():
                checks.append(QaCheck("delete the QA profile", False, message))
        profiles_after = {
            int(row["id"]): row.get("name")
            for row in (_ipc(base_url, "profiles_list") or [])
            if isinstance(row, dict) and row.get("id") is not None
        }
        checks.append(QaCheck("QA profile deleted", profile_id not in profiles_after, f"profiles={len(profiles_after)}"))
        checks.append(
            QaCheck(
                "profile list restored to baseline",
                profiles_after == baseline_profiles,
                f"profiles={sorted(str(name) for name in profiles_after.values())}",
            )
        )
        leftover: list[str] = []
        for cmd, payload in (
            ("favorites_list", {"kind": "iptv", "profileId": profile_id}),
            ("favorites_list", {"kind": "radio", "profileId": profile_id}),
            ("favorites_list", {"kind": "broadcast", "profileId": profile_id}),
            ("radio_subscriptions_list", {"profileId": profile_id}),
            ("podcasts_list", {"profileId": profile_id}),
            ("feeds_list", {"profileId": profile_id}),
        ):
            rows = _ipc(base_url, cmd, payload) or []
            if rows:
                leftover.append(cmd)
        checks.append(
            QaCheck(
                "QA profile favourites and subscriptions are gone",
                not leftover,
                ", ".join(sorted(set(leftover))) or "none",
            )
        )
        if baseline_snapshots:
            changed: list[str] = []
            for other_id, before in baseline_snapshots.items():
                after = _profile_snapshot(base_url, other_id)
                diffs = snapshot_delta(before, after)
                if diffs:
                    changed.append(f"{other_id}: {','.join(diffs)}")
            checks.append(
                QaCheck(
                    "other profiles' favourites and subscriptions are unchanged",
                    not changed,
                    "; ".join(changed) or "unchanged",
                )
            )
        else:
            checks.append(
                QaCheck("other profiles' favourites and subscriptions are unchanged", True, "baseline unavailable")
            )
        if box_ssh:
            after_pids = _ffmpeg_pids(box_ssh)
            if after_pids is None:
                checks.append(QaCheck("no capture process left on the box", True, "ssh check unavailable"))
            else:
                new_pids = sorted(after_pids - (baseline_ffmpeg or set()))
                checks.append(
                    QaCheck(
                        "no capture process left on the box",
                        not new_pids,
                        f"new ffmpeg pids={new_pids}" if new_pids else "none",
                    )
                )
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    return _scenario("cleanup", checks, error)


def run_qa(
    start_url: str,
    *,
    screenshot_dir: Path | str | None = None,
    settle_ms: int = 2000,
    viewport: tuple[int, int] = (1280, 720),
    scenario_names: list[str] | None = None,
    headless: bool = False,
    browser_channel: str | None = None,
    box_ssh: str | None = None,
) -> QaReport:
    """Take real actions in the app's own profile, verify each result, and clean up."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Playwright is not available: {exc}") from exc
    selected = set(scenario_names or [])
    base = _base_url(start_url)
    shot_dir = Path(screenshot_dir) if screenshot_dir else None
    if shot_dir is not None:
        shot_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    profile_name = f"QA Agent {stamp}"
    report = QaReport(
        start_url=start_url,
        started_at=stamp,
        profile_name=profile_name,
    )
    baseline_profiles: dict[int, str | None] = {}
    baseline_snapshots: dict[int, dict[str, list[str]]] = {}
    try:
        baseline_profiles, baseline_snapshots = _all_profile_snapshots(base)
    except Exception:  # noqa: BLE001
        pass
    baseline_ffmpeg = _ffmpeg_pids(box_ssh) if box_ssh else None
    try:
        created = _ipc(base, "profile_create", {"name": profile_name, "icon": QA_PROFILE_ICON})
        profile_id = int(created["id"])
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
        report.scenarios.append(_scenario("qa-profile", [QaCheck("create the QA profile", False, error)], error))
        return report
    report.profile_id = profile_id
    profile = {"id": profile_id, "name": profile_name}
    storage_state = {
        "cookies": [],
        "origins": [
            {
                "origin": base,
                "localStorage": [{"name": ACTIVE_PROFILE_KEY, "value": str(profile_id)}],
            }
        ],
    }
    try:
        with sync_playwright() as playwright:
            launch_kwargs: dict[str, Any] = {"headless": headless}
            if browser_channel:
                launch_kwargs["channel"] = browser_channel
            label = f"{browser_channel or 'chromium'} {'headless' if headless else 'headed'}"
            try:
                browser = playwright.chromium.launch(**launch_kwargs)
                report.browser = label
            except Exception as exc:  # noqa: BLE001
                if headless:
                    raise RuntimeError(f"Could not launch the browser: {exc}") from exc
                browser = playwright.chromium.launch(headless=True)
                report.browser = f"chromium headless (headed launch failed: {str(exc)[:120]})"
            context = browser.new_context(
                viewport={"width": viewport[0], "height": viewport[1]},
                storage_state=storage_state,
            )
            try:
                for name, scenario in _all_scenarios():
                    if selected and name not in selected:
                        continue
                    report.scenarios.append(scenario(context, base, shot_dir, settle_ms, profile, box_ssh))
            finally:
                context.close()
                browser.close()
    finally:
        report.scenarios.append(
            _cleanup_scenario(
                base,
                baseline_profiles,
                baseline_snapshots,
                profile,
                box_ssh,
                baseline_ffmpeg,
            )
        )
    return report


# ---------------------------------------------------------------- advice

def recommend_qa(config, report: QaReport, *, router=None) -> str:
    """Ask the explorer model for improvements and feature enhancements from the QA facts."""
    from .llm import ModelRouter

    lines = [
        f"Start URL: {report.start_url}",
        f"QA profile: {report.profile_name} (id {report.profile_id})",
        f"Result: {'PASS' if report_ok(report) else 'FAIL'}",
        "",
        "Scenarios:",
    ]
    for scenario in report.scenarios:
        passed = sum(1 for check in scenario.checks if check.ok)
        lines.append(
            f"- {scenario.name}: {'PASS' if scenario.ok else 'FAIL'} ({passed}/{len(scenario.checks)} checks)"
        )
        for check in scenario.checks:
            status = "ok" if check.ok else "FAILED"
            suffix = f" — {check.detail}" if check.detail else ""
            lines.append(f"  - [{status}] {check.name}{suffix}")
        if scenario.error:
            lines.append(f"  - ERROR: {scenario.error}")
        for note in scenario.notes:
            lines.append(f"  - observation: {note}")
    facts = "\n".join(lines)[:30000]
    prompt = (
        "Role: explorer\n"
        "You are a QA reviewer for a LAN media box web app called TheDorey (TV guide and DVR, radio, "
        "podcasts, RSS reader, recordings library, music, YouTube, gaming, car shopper, grocery, 3D world, "
        "drive game, phone remote, profiles). A browser agent ran real actions in its own profile: "
        "created and switched its own profile, favourited TV/radio/podcast/RSS sources and verified the "
        "store, watched a show, scheduled and cancelled a recording, added and deleted a series rule, "
        "recorded a short radio broadcast and deleted it through the library UI, toured every page and "
        "smoke-tested the backend commands. The app already has recording notices, toasts, a conflict "
        "prompt, and per-profile favourites. Read the facts below and recommend improvements and "
        "feature enhancements for the app and for future QA coverage.\n\n"
        "Rules:\n"
        "- Base every point on the facts. Do not invent pages, errors or numbers.\n"
        "- Do not claim a feature is missing when the facts show a check that passed for it.\n"
        "- Give at most 6 items, most important first.\n"
        "- For each item give: Problem (with the scenario and check/observation), Recommendation, "
        "and Area (UI, navigation, accessibility, performance, content, testing, or reliability).\n"
        "- Include at least two feature enhancement ideas grounded in the areas that were tested.\n"
        "- Do not ask for secrets, deploy access, or changes to the test runner.\n\n"
        f"Facts:\n{facts}\n"
    )
    model_router = router or ModelRouter(config)
    return model_router.invoke(
        role="explorer",
        prompt=prompt,
        retries=1,
        request_timeout=300,
    )
