"""Functional scenarios that exercise every page's controls in the live app.

Each scenario takes real actions in the QA profile, checks the visible result
and the backend store, and leaves the box as it found it.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .qa_agent import (
    QaCheck,
    QaScenario,
    _dom_click,
    _goto,
    _ipc,
    _new_page,
    _profile_id,
    _profile_snapshot,
    _scenario,
    _shot,
    _text,
    _wait_for,
    snapshot_delta,
)

AUDIO_STATE_JS = """() => [...document.querySelectorAll('audio')].map(a => ({
  paused: a.paused, t: a.currentTime, dur: (isFinite(a.duration) ? a.duration : 0),
  err: a.error ? a.error.code : null, src: (a.currentSrc || a.src || '').slice(0, 60)
})).filter(a => !a.paused || a.t > 0 || a.err)"""


def _safe_click(locator, timeout: int = 4000) -> bool:
    """Click a control; fall back to a DOM click when an overlay covers it."""
    if locator.count() == 0:
        return False
    try:
        locator.first.click(timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return _dom_click(locator)


def _watch(page) -> list[str]:
    """Uncaught page errors only; failed network requests are tracked per scenario."""
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(f"pageerror: {str(exc)[:160]}"))
    return errors


def _switch_profile(page, name: str) -> bool:
    chip = page.locator(".pp-chip")
    chip.wait_for(timeout=8_000)
    chip.click(timeout=8_000)
    row = page.locator(".pp-panel .pp-row").filter(has_text=name).first
    row.wait_for(timeout=8_000)
    row.click(timeout=8_000)
    return bool(_wait_for(lambda: name in (page.locator(".pp-chip").text_content() or ""), 6.0))


def _scenario_tv_guide(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "tv-guide-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/iptv", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        page.get_by_role("button", name="Show or hide filters").first.click(timeout=10_000)
        page.wait_for_timeout(700)
        broadcast = page.get_by_role("button", name="📡 Broadcast")
        if broadcast.count():
            _dom_click(broadcast)
            page.wait_for_timeout(900)
        if page.locator("#filters").count() and page.locator("#filters").first.is_visible():
            page.get_by_role("button", name="Show or hide filters").first.click(timeout=8_000)
            page.wait_for_timeout(700)
        cells = page.locator('[aria-label^="Channel "]')
        listed = _wait_for(lambda: cells.count() > 0, 12.0)
        checks.append(QaCheck("broadcast channels are listed", bool(listed), f"{cells.count()} cell(s)"))
        if listed:
            label = cells.first.get_attribute("aria-label") or ""
            channel = label[len("Channel "):]
            cells.first.click(timeout=10_000)
            dialog = page.get_by_role("dialog").filter(has_text=channel).first
            opened = _wait_for(lambda: dialog.count() > 0 and dialog.is_visible(), 8.0)
            checks.append(QaCheck("channel opens its info dialog", bool(opened), channel))
            if opened:
                body = dialog.inner_text(timeout=2000)
                checks.append(
                    QaCheck("info dialog names the channel", channel.casefold() in body.casefold(), body[:120].replace("\n", " "))
                )
                shot = _shot(page, shot_dir, name)
            page.keyboard.press("Escape")
            closed = _wait_for(
                lambda: page.get_by_role("dialog").filter(has_text=channel).count() == 0, 6.0
            )
            checks.append(QaCheck("Escape closes the channel dialog", bool(closed)))
        page.get_by_role("button", name="Show or hide filters").first.click(timeout=8_000)
        page.wait_for_timeout(500)
        _dom_click(page.get_by_role("button", name="Scheduled Recordings", exact=True))
        modal = page.get_by_role("dialog").filter(has_text="Scheduled Recordings").first
        modal.wait_for(timeout=10_000)
        checks.append(QaCheck("Scheduled Recordings dialog opens", modal.is_visible()))
        close = page.get_by_role("button", name="Close scheduled recordings modal")
        if close.count():
            close.first.click(timeout=5000)
        gone = _wait_for(
            lambda: page.get_by_role("dialog").filter(has_text="Scheduled Recordings").count() == 0, 6.0
        )
        checks.append(QaCheck("Scheduled Recordings dialog closes", bool(gone)))
        _dom_click(page.get_by_role("button", name="View Series Recordings", exact=True))
        smodal = page.get_by_role("dialog").filter(has_text="Series Recordings").first
        smodal.wait_for(timeout=10_000)
        checks.append(QaCheck("Series Recordings dialog opens", smodal.is_visible()))
        sclose = page.get_by_role("button", name="Close series recordings modal")
        if sclose.count():
            sclose.first.click(timeout=5000)
        sgone = _wait_for(
            lambda: page.get_by_role("dialog").filter(has_text="Series Recordings").count() == 0, 6.0
        )
        checks.append(QaCheck("Series Recordings dialog closes", bool(sgone)))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_recordings_filters(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "recordings-library-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/iptv/recordings", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3000))
        tiles = page.locator(".show-tile")
        _wait_for(lambda: tiles.count() > 0, 15.0)
        total_tiles = tiles.count()
        checks.append(QaCheck("library lists show tiles", total_tiles > 0, f"{total_tiles} tile(s)"))
        kind = page.get_by_label("Filter recordings by type")
        kind.wait_for(timeout=8000)
        options = kind.locator("option").all_text_contents()
        checks.append(
            QaCheck("type filter lists kinds", len(options) > 1, ", ".join(o.strip() for o in options[:4]))
        )
        if len(options) > 1:
            kind.select_option(index=2)
            page.wait_for_timeout(1000)
            count_text = _text(page.locator(".lib-filters__count"))
            filtered_tiles = tiles.count()
            clear_btn = page.locator(".lib-filters__clear")
            cleared_enabled = clear_btn.count() > 0 and not clear_btn.first.is_disabled()
            checks.append(
                QaCheck(
                    "type filter narrows the library",
                    bool(count_text) and " of " in count_text and cleared_enabled,
                    f"{count_text}; tiles={filtered_tiles}",
                )
            )
            genre = page.get_by_label("Filter recordings by genre")
            genre_options = genre.locator("option").all_text_contents()
            if len(genre_options) > 1:
                genre.select_option(index=1)
                page.wait_for_timeout(900)
                both_text = _text(page.locator(".lib-filters__count"))
                checks.append(
                    QaCheck(
                        "genre filter combines with type filter",
                        bool(both_text) and both_text != count_text,
                        f"{count_text} -> {both_text}",
                    )
                )
            if clear_btn.count() and not clear_btn.first.is_disabled():
                clear_btn.first.click(timeout=8000)
                page.wait_for_timeout(700)
                restored = _wait_for(
                    lambda: tiles.count() == total_tiles and page.locator(".lib-filters__count").count() == 0,
                    6.0,
                )
                checks.append(
                    QaCheck("Clear filters restores the full library", bool(restored), f"tiles={tiles.count()}")
                )
        view = page.locator(".lib-filters__view")
        if view.count():
            before_text = view.first.inner_text(timeout=2000).strip()
            view.first.click(timeout=8000)
            page.wait_for_timeout(1200)
            captures = page.locator(".capture-tile")
            face_label = ""
            if captures.count():
                face_label = captures.first.locator(".capture-tile__face").first.get_attribute("aria-label") or ""
            checks.append(
                QaCheck(
                    "Every recording view lists capture tiles",
                    captures.count() > 0 and face_label.startswith("Play "),
                    f"{captures.count()} tile(s); first={face_label or 'none'}",
                )
            )
            view.first.click(timeout=8000)
            page.wait_for_timeout(900)
            back = _wait_for(
                lambda: page.locator(".show-tile").count() > 0 and page.locator(".capture-tile").count() == 0,
                8.0,
            )
            checks.append(QaCheck("Group by show restores show tiles", bool(back), f"button was {before_text!r}"))
        search = page.locator("#transcript-search-input")
        if search.count():
            search.fill("weather")
            page.wait_for_timeout(500)
            found = _wait_for(
                lambda: page.locator(".transcript-hit").count() > 0
                or "No transcript matches" in _text(page.locator(".transcript-search-panel")),
                15.0,
                interval_s=0.5,
            )
            hits = page.locator(".transcript-hit").count()
            empty = "No transcript matches" in _text(page.locator(".transcript-search-panel"))
            checks.append(
                QaCheck(
                    "radio transcript search answers",
                    bool(found) and (hits > 0 or empty),
                    f"{hits} hit(s)" if hits else ("no matches message" if empty else "no answer"),
                )
            )
            search.fill("")
            page.wait_for_timeout(600)
            cleared = _wait_for(lambda: page.locator(".transcript-hit").count() == 0, 6.0)
            checks.append(QaCheck("clearing transcript search removes hits", bool(cleared)))
        resumed = page.locator(".resumed-filter__btn")
        if resumed.count():
            if resumed.first.get_attribute("aria-pressed") != "true":
                resumed.first.click(timeout=8000)
                page.wait_for_timeout(900)
                on = resumed.first.get_attribute("aria-pressed") == "true"
                checks.append(QaCheck("Resumed filter narrows to interrupted captures", on, _text(resumed)))
                resumed.first.click(timeout=8000)
                page.wait_for_timeout(800)
                off = resumed.first.get_attribute("aria-pressed") != "true"
                checks.append(QaCheck("Resumed filter turns off again", off, _text(resumed)))
        shot = _shot(page, shot_dir, name)
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_upcoming_controls(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "upcoming-guide-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/upcoming", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3500))
        tiles = page.locator(".up-tile")
        _wait_for(lambda: tiles.count() > 0, 15.0)
        initial_count = _text(page.locator(".up-count"))
        checks.append(QaCheck("guide lists coming up titles", tiles.count() > 0, f"{tiles.count()} tile(s); {initial_count}"))
        pressed = page.evaluate(
            "() => [...document.querySelectorAll('.up-chip')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.innerText.trim())"
        )
        initial_kind = pressed[0] if pressed else "Everything"
        target = "Movies" if initial_kind != "Movies" else "Series"
        page.locator(".up-chip", has_text=target).first.click(timeout=8000)
        page.wait_for_timeout(1200)
        now_pressed = page.evaluate(
            "() => [...document.querySelectorAll('.up-chip')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.innerText.trim())"
        )
        checks.append(QaCheck(f"type filter {target} applies", now_pressed == [target], ", ".join(now_pressed)))
        refreshed = _wait_for(lambda: " of " in _text(page.locator(".up-count")), 10.0)
        checks.append(QaCheck("type filter finishes loading", bool(refreshed), _text(page.locator(".up-count"))))
        shot = _shot(page, shot_dir, name)
        page.locator(".up-chip", has_text=initial_kind).first.click(timeout=8000)
        page.wait_for_timeout(1000)
        restored = _wait_for(
            lambda: target not in page.evaluate(
                "() => [...document.querySelectorAll('.up-chip')].filter(b => b.getAttribute('aria-pressed') === 'true').map(b => b.innerText.trim())"
            ),
            6.0,
        )
        checks.append(QaCheck("type filter returns to the first choice", bool(restored), initial_kind))
        first_title = ""
        if page.locator(".up-tile h2").count():
            first_title = (page.locator(".up-tile h2").first.text_content() or "").strip()
        search = page.locator(".up-search input")
        if search.count() and first_title:
            search.fill(first_title)
            page.wait_for_timeout(900)
            count_text = _text(page.locator(".up-count"))
            shown = page.locator(".up-tile h2").all_text_contents()
            exact = [t.strip() for t in shown if t.strip() == first_title]
            checks.append(
                QaCheck(
                    "title search narrows the grid",
                    len(exact) >= 1 and page.locator(".up-tile").count() <= 3,
                    f"{first_title!r} -> {count_text}",
                )
            )
            clear = page.locator(".up-clear")
            if clear.count():
                clear.first.click(timeout=8000)
                page.wait_for_timeout(900)
                checks.append(
                    QaCheck("Clear filters restores the grid", tiles.count() > 1, _text(page.locator(".up-count")))
                )
        details = page.locator(".up-tile details").first
        if details.count():
            before_open = page.locator(".up-tile details[open]").count()
            details.locator("summary").click(timeout=8000)
            page.wait_for_timeout(700)
            opened = page.locator(".up-tile details[open]").count() > before_open and details.locator("li").count() > 0
            checks.append(
                QaCheck("airings list opens under a tile", opened, f"{details.locator('li').count()} airing(s)")
            )
        refresh = page.locator(".up-refresh")
        if refresh.count():
            refresh.first.click(timeout=8000)
            back = _wait_for(
                lambda: "Refresh" in (page.locator(".up-refresh").inner_text() or "")
                and not page.locator(".up-refresh").first.is_disabled(),
                12.0,
            )
            checks.append(QaCheck("Refresh reloads the guide", bool(back), _text(page.locator(".up-count"))))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_media_player(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "media-player-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    state_js = """() => { const v = document.querySelector('video'); if (!v) return null;
      return {paused: v.paused, t: v.currentTime, ready: v.readyState,
              dur: (isFinite(v.duration) ? v.duration : 0), err: v.error ? v.error.code : null}; }"""
    try:
        _goto(page, f"{base_url}/media", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 4000))
        text = page.evaluate("() => ((document.querySelector('main') || document.body).innerText || '')")
        for section in ("TV Recordings", "Radio Recordings", "Podcasts", "Articles"):
            checks.append(QaCheck(f"media page shows the {section} section", section in text))
        checks.append(
            QaCheck(
                "embedded radio library and RSS reader are mounted",
                page.locator(".rr-page").count() > 0 and page.locator(".feeds-sidebar").count() > 0,
                f"rr={page.locator('.rr-page').count()} reader={page.locator('.feeds-sidebar').count()}",
            )
        )
        play = page.locator('button[aria-label^="Play "]')
        listed = _wait_for(lambda: play.count() > 0, 12.0)
        labels = [play.nth(i).get_attribute("aria-label") or "" for i in range(play.count())] if listed else []
        checks.append(QaCheck("a recording play button is listed", bool(listed), labels[0] if labels else ""))
        if listed:
            state = None
            skipped: list[str] = []
            chosen = ""
            # A capture still being written (an in-flight recording, or a cut
            # segment waiting to be resumed) has no finished MP4 header yet, so
            # its Play button fails with a media error. Try the next listed
            # recordings and name the ones that could not start.
            for index in range(min(play.count(), 5)):
                button = play.nth(index)
                chosen = button.get_attribute("aria-label") or ""
                button.scroll_into_view_if_needed()
                button.click(timeout=10_000)

                def _outcome():
                    current = page.evaluate(state_js)
                    if current and not current["paused"] and current["ready"] >= 2 and current["t"] > 0:
                        return ("playing", current)
                    if current and current.get("err"):
                        return ("error", current)
                    return None

                outcome = _wait_for(_outcome, 15.0, interval_s=0.4)
                if outcome and outcome[0] == "playing":
                    state = outcome[1]
                    break
                info = outcome[1] if outcome else (page.evaluate(state_js) or {})
                skipped.append(f"{chosen}: err={info.get('err')}")
                page.keyboard.press("Escape")
                _wait_for(lambda: page.evaluate("document.querySelectorAll('video').length") == 0, 6.0)
                page.wait_for_timeout(300)
                if not outcome:
                    break
            if state:
                extra = f" (skipped {len(skipped)} unfinished capture(s): {'; '.join(skipped)})" if skipped else ""
                checks.append(
                    QaCheck(
                        "media player plays the recording",
                        True,
                        f"t={state['t']:.1f}s ready={state['ready']} — {chosen}{extra}",
                    )
                )
                page.wait_for_timeout(1500)
                later = page.evaluate(state_js) or {}
                advanced = float(later.get("t") or 0) - float(state["t"])
                checks.append(QaCheck("media player position advances", advanced >= 0.5, f"+{advanced:.1f}s"))
                checks.append(QaCheck("media player has no media error", not later.get("err"), str(later.get("err"))))
                shot = _shot(page, shot_dir, name)
            else:
                checks.append(
                    QaCheck(
                        "media player plays the recording",
                        False,
                        f"{chosen}: {'; '.join(skipped) or page.evaluate(state_js)}",
                    )
                )
            page.keyboard.press("Escape")
            closed = _wait_for(lambda: page.evaluate("document.querySelectorAll('video').length") == 0, 6.0)
            checks.append(QaCheck("Escape closes the media player", bool(closed)))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_music_library(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "music-library-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/music", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3500))
        cards = page.locator(".ml-artist-card")
        _wait_for(lambda: cards.count() > 0, 12.0)
        sub = _text(page.locator(".ml-sub"))
        checks.append(QaCheck("music library lists songs and artists", cards.count() > 0 and "song" in sub, sub))
        search = page.locator(".ml-search")
        if search.count():
            search.fill("Aaron")
            page.wait_for_timeout(900)
            names = [n.strip() for n in page.locator(".ml-artist-card__name").all_text_contents()]
            checks.append(
                QaCheck(
                    "artist search filters the list",
                    bool(names) and all("aaron" in n.casefold() for n in names),
                    f"{len(names)} artist(s): {', '.join(names[:3])}",
                )
            )
            search.fill("")
            page.wait_for_timeout(700)
        cards.first.click(timeout=10_000)
        page.wait_for_timeout(1200)
        play = page.locator(".ml-play").first
        listed = _wait_for(lambda: play.count() > 0, 8.0)
        label = play.get_attribute("aria-label") if listed else ""
        checks.append(QaCheck("artist page lists a playable song", bool(listed), label or ""))
        if listed:
            play.click(timeout=10_000)
            playing = _wait_for(
                lambda: (lambda s: s if s and not s[0]["paused"] and s[0]["t"] > 0 else None)(
                    page.evaluate(AUDIO_STATE_JS)
                ),
                15.0,
                interval_s=0.5,
            )
            if playing:
                first = _text(page.locator(".ml-now h3")) or label
                page.wait_for_timeout(1500)
                later = page.evaluate(AUDIO_STATE_JS) or []
                advanced = False
                if later:
                    advanced = float(later[0].get("t") or 0) - float(playing[0]["t"]) >= 0.4
                checks.append(
                    QaCheck(
                        "music player plays the song",
                        page.locator(".ml-now").count() > 0 and advanced,
                        f"{first} — t={playing[0]['t']:.1f}s -> {later[0]['t'] if later else 0:.1f}s",
                    )
                )
                checks.append(
                    QaCheck("song has the what-is-this-about button", page.locator(".ml-now .ml-song-about__btn").count() > 0)
                )
                shot = _shot(page, shot_dir, name)
            else:
                checks.append(QaCheck("music player plays the song", False, str(page.evaluate(AUDIO_STATE_JS))))
            close = page.locator('button[aria-label="Close the player"]')
            if close.count():
                close.first.click(timeout=8000)
                gone = _wait_for(lambda: page.locator(".ml-now").count() == 0, 6.0)
                checks.append(QaCheck("Close player stops the music player", bool(gone)))
        back = page.locator(".ml-back").first
        if back.count():
            back.click(timeout=8000)
            page.wait_for_timeout(900)
            checks.append(QaCheck("back button returns to all artists", page.locator(".ml-artist-card").count() > 0))
        playlists = page.locator(".ml-tab", has_text="Playlists")
        if playlists.count():
            playlists.first.click(timeout=8000)
            page.wait_for_timeout(700)
            checks.append(
                QaCheck(
                    "Playlists tab shows the playlist panel",
                    page.locator(".ml-newpl, .ml-playlists").count() > 0,
                    _text(page.locator(".ml-h2") or page.locator(".ml-newpl")),
                )
            )
            page.locator(".ml-tab", has_text="Artists").first.click(timeout=8000)
            page.wait_for_timeout(600)
            checks.append(QaCheck("Artists tab returns to the library", page.locator(".ml-artist-card").count() > 0))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_podcast_episodes(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "podcast-episodes"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    bad: list[str] = []
    page = _new_page(context)
    errors = _watch(page)
    page.on("response", lambda r: bad.append(f"{r.status} {r.url[:90]}") if r.status >= 400 else None)
    episode_title = ""
    podcast_title = ""
    episodes = 0
    try:
        # The first load can stall while the box refreshes its podcast catalogue,
        # so try again before giving up.
        loaded = False
        for attempt in range(3):
            try:
                _goto(page, f"{base_url}/podcasts", wait_until="commit", timeout=30_000)
                page.locator(".pb-pagemode:visible").first.wait_for(timeout=20_000)
                loaded = True
                break
            except Exception:  # noqa: BLE001
                page.wait_for_timeout(1000)
                page.reload(wait_until="commit", timeout=30_000)
        if not loaded:
            state = page.evaluate(
                "() => ({ready: document.readyState, body: (document.body.innerText || '').length})"
            )
            raise RuntimeError(f"podcast page did not render after 3 tries: {state}")
        page.wait_for_timeout(max(settle_ms, 2500))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 3000))
        cards = page.locator(".pb-card[role=button]")
        listed = _wait_for(lambda: cards.count() > 0, 12.0)
        checks.append(QaCheck("podcast catalogue lists shows", bool(listed), f"{cards.count()} card(s)"))
        for index in range(min(cards.count(), 3)):
            label = cards.nth(index).get_attribute("aria-label") or ""
            podcast_title = label.replace("Open podcast ", "")
            cards.nth(index).click(timeout=10_000)
            # The panel says "No episodes found" until the feed fetch answers, so
            # wait for the episode rows themselves, not for the empty message.
            _wait_for(
                lambda: page.locator(".pb-episode").count() > 0,
                15.0,
                interval_s=0.5,
            )
            episodes = page.locator(".pb-episode").count()
            close = page.locator('[aria-label="Close episodes"]')
            if episodes > 0:
                play = page.locator(".pb-episode__play").first
                episode_title = play.get_attribute("aria-label") or ""
                if episode_title.startswith("Play "):
                    episode_title = episode_title[len("Play "):]
                shot = _shot(page, shot_dir, name)
                break
            if close.count():
                close.first.click(timeout=5000)
                page.wait_for_timeout(400)
        checks.append(
            QaCheck(
                "a podcast episode list loads",
                episodes > 0,
                f"{podcast_title}: {episodes} episode(s)" if episodes else "no episodes in the first three podcasts",
            )
        )
        if episodes > 0:
            play = page.locator(".pb-episode__play").first
            play.click(timeout=10_000)
            bar = page.locator("app-podcast-now-playing .pnp-bar")
            appeared = _wait_for(lambda: bar.count() > 0 and bar.first.is_visible(), 10.0, interval_s=0.4)
            checks.append(QaCheck("episode press opens the podcast player", bool(appeared), episode_title[:70]))
            if appeared:
                shown = _text(page.locator(".pnp-title"))
                same = bool(shown) and (
                    episode_title[:30].casefold() in shown.casefold() or shown[:30].casefold() in episode_title.casefold()
                )
                checks.append(QaCheck("player names the episode", same, shown[:70]))
                page.wait_for_timeout(500)
                first_t = _text(page.locator(".pnp-time").first)
                # A large episode can buffer for a few seconds before the clock moves.
                advanced = _wait_for(
                    lambda: (lambda t: t if t not in ("", "0:00", first_t) else None)(
                        _text(page.locator(".pnp-time").first)
                    ),
                    12.0,
                    interval_s=0.5,
                )
                second_t = _text(page.locator(".pnp-time").first)
                has_pause = page.locator('.pnp-bar [aria-label="Pause"]').count() > 0
                checks.append(
                    QaCheck(
                        "episode audio starts playing",
                        has_pause and advanced,
                        f"time {first_t} -> {second_t}",
                    )
                )
                if not advanced:
                    notes.append(
                        f"The podcast player opened for {podcast_title!r} but the clock stayed at {second_t or '0:00'}; "
                        f"the browser saw: {'; '.join(bad[-2:]) or 'no failed response'}."
                    )
                close_episodes = page.locator('[aria-label="Close episodes"]')
                if close_episodes.count() and close_episodes.first.is_visible():
                    _safe_click(close_episodes)
                    page.wait_for_timeout(500)
                pause = page.locator('.pnp-bar [aria-label="Pause"]')
                if pause.count():
                    _safe_click(pause)
                    page.wait_for_timeout(500)
                    paused_ok = page.locator('.pnp-bar [aria-label="Play"]').count() > 0
                    checks.append(QaCheck("pause button pauses the episode", paused_ok))
                close_player = page.locator('[aria-label="Close player"]')
                if close_player.count():
                    _safe_click(close_player)
                    gone = _wait_for(lambda: page.locator("app-podcast-now-playing .pnp-bar").count() == 0, 6.0)
                    checks.append(QaCheck("Close player closes the podcast player", bool(gone)))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "podcast subscriptions unchanged",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("podcast subscriptions unchanged", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_rss_reader(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "rss-reader-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    baseline_feeds = {
        str(row.get("feed_url"))
        for row in (_ipc(base_url, "feeds_list", {"profileId": profile_id}) or [])
        if isinstance(row, dict)
    }
    created: list[str] = []
    bad: list[str] = []
    title = ""
    page = _new_page(context)
    errors = _watch(page)
    page.on("response", lambda r: bad.append(f"{r.status} {r.url[:90]}") if r.status >= 400 else None)
    try:
        _goto(page, f"{base_url}/feeds", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        search = page.get_by_label("Search feeds")
        if search.count():
            search.fill("NASA")
            page.wait_for_timeout(1500)
        sub = page.locator('main button[aria-label^="Subscribe to "]').first
        if not sub.count() and search.count():
            search.fill("")
            page.wait_for_timeout(1500)
            sub = page.locator('main button[aria-label^="Subscribe to "]').first
        listed = _wait_for(lambda: sub.count() > 0, 10.0)
        title = (sub.get_attribute("aria-label") or "")[len("Subscribe to "):] if listed else ""
        checks.append(QaCheck("an RSS feed to read is listed", bool(listed), title))
        if listed:
            sub.click(timeout=10_000)

            def _added():
                rows = _ipc(base_url, "feeds_list", {"profileId": profile_id}) or []
                return next(
                    (r for r in rows if isinstance(r, dict) and str(r.get("feed_url")) not in baseline_feeds),
                    None,
                )

            row = _wait_for(_added, 12.0)
            if isinstance(row, dict):
                created.append(str(row.get("feed_url")))
                title = str(row.get("title") or title)
            checks.append(QaCheck("RSS subscription is stored", isinstance(row, dict), title))
            page.get_by_role("button", name="My Feeds").first.click(timeout=10_000)
            page.wait_for_timeout(2500)
            feed_row = page.locator(".feeds-sidebar .feed-row").first
            in_sidebar = _wait_for(lambda: feed_row.count() > 0, 8.0)
            checks.append(QaCheck("feed appears in the reader sidebar", bool(in_sidebar), title))
            if in_sidebar:
                feed_row.click(timeout=10_000)
                ready = _wait_for(
                    lambda: page.locator(".article-card").count() > 0
                    or page.locator(".articles-pane .list-message").count() > 0
                    or page.locator(".articles-pane .list-error").count() > 0,
                    15.0,
                    interval_s=0.5,
                )
                pane_title = _text(page.locator(".articles-pane .channel-name"))
                cards = page.locator(".article-card")
                if cards.count() > 0:
                    toggle = page.locator(".article-card__toggle").first
                    toggle_label = toggle.get_attribute("aria-label") or ""
                    checks.append(QaCheck("feed selection loads articles", bool(ready) and bool(pane_title), f"{pane_title}: {cards.count()} article(s)"))
                    toggle.click(timeout=8000)
                    page.wait_for_timeout(1000)
                    expanded = page.locator(".article-card.expanded").count() > 0
                    body_len = page.evaluate(
                        "() => (document.querySelector('.article-card__full .article-card__body')?.innerText || '').length"
                    )
                    checks.append(
                        QaCheck("article opens in place", expanded and body_len > 20, f"{toggle_label[:60]} — body {body_len} chars")
                    )
                    shot = _shot(page, shot_dir, name)
                else:
                    msg = _text(page.locator(".articles-pane .list-message"))
                    notes.append(
                        f"The feed {title!r} loaded its header but showed no articles ({msg or 'empty pane'}); "
                        f"the browser saw: {'; '.join(bad[-2:]) or 'no failed response'}."
                    )
                    checks.append(QaCheck("feed selection loads the reader pane", bool(ready) and bool(pane_title), pane_title or "no title"))
            page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
            page.wait_for_timeout(2000)
            search = page.get_by_label("Search feeds")
            if search.count():
                search.fill("NASA")
                page.wait_for_timeout(1500)
            unsub = page.locator(f'main button[aria-label="Unsubscribe from {title}"]')
            if unsub.count():
                unsub.first.click(timeout=10_000)
                feed_url = created[0] if created else ""
                removed = _wait_for(
                    lambda: not any(
                        isinstance(r, dict) and str(r.get("feed_url")) == feed_url
                        for r in (_ipc(base_url, "feeds_list", {"profileId": profile_id}) or [])
                    ),
                    10.0,
                )
                checks.append(QaCheck("Unsubscribe removes the RSS feed", bool(removed), title))
            else:
                checks.append(QaCheck("Unsubscribe removes the RSS feed", False, "Unsubscribe button not found"))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            for feed_url in created:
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
            checks.append(QaCheck("RSS reader cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_radio_playback(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "radio-playback-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    profile_id = _profile_id(profile)
    baseline = _profile_snapshot(base_url, profile_id)
    station: dict[str, Any] | None = None
    tried: list[dict[str, Any]] = []
    ids_before: set[str] = set()
    page = _new_page(context)
    errors = _watch(page)

    def _stop_radio_relays() -> None:
        # Playing a station makes the box relay it (a timeshift and an STT
        # capture). The page's Stop button ends the browser audio; make sure
        # the relay processes are gone before the run checks the box.
        try:
            health = _ipc(base_url, "media_health", timeout=15) or {}
        except Exception:  # noqa: BLE001
            return
        rows = (health.get("sessions") if isinstance(health, dict) else None) or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            sid = str(row.get("id") or "")
            kind = str(row.get("kind") or "")
            if sid and sid not in ids_before and kind.startswith("radio"):
                try:
                    _ipc(base_url, "media_stop", {"id": sid}, timeout=60)
                except Exception:  # noqa: BLE001
                    pass

    try:
        # Snapshot the box's live sessions before the page starts a relay; the
        # read goes first, while no page load is competing for the server.
        try:
            health = _ipc(base_url, "media_health", timeout=15) or {}
            for row in (health.get("sessions") if isinstance(health, dict) else None) or []:
                if isinstance(row, dict) and row.get("id"):
                    ids_before.add(str(row.get("id")))
        except Exception:  # noqa: BLE001
            pass
        _goto(page, f"{base_url}/radio", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        sub_buttons = page.locator('button[aria-label^="Subscribe to "]')
        listed = _wait_for(lambda: sub_buttons.count() > 0, 12.0)
        first_name = (sub_buttons.first.get_attribute("aria-label") or "")[len("Subscribe to "):] if listed else ""
        checks.append(QaCheck("a radio station to play is listed", bool(listed), first_name))
        if not listed:
            raise RuntimeError("no station listed")
        candidates: list[str] = []
        for index in range(min(sub_buttons.count(), 5)):
            candidate = (sub_buttons.nth(index).get_attribute("aria-label") or "")[len("Subscribe to "):]
            if candidate and candidate not in candidates:
                candidates.append(candidate)
        search = page.locator(".rb-search")
        if search.count():
            search.fill(first_name[:6])
            page.wait_for_timeout(900)
            checks.append(QaCheck("station search accepts text", search.input_value() != "", first_name[:6]))
            search.fill("")
            page.wait_for_timeout(1200)
        filters = page.locator('.rb-ctrl-btn[title="Filters"]')
        if filters.count():
            filters.first.click(timeout=8000)
            page.wait_for_timeout(600)
            close = page.locator("button.rb-drawer-close")
            shown = close.count() > 0 and close.first.is_visible()
            checks.append(QaCheck("radio filters panel opens", shown))
            if shown:
                close.first.click(timeout=8000)
                page.wait_for_timeout(700)
                gone = page.locator(".rb-filters-backdrop").count() == 0
                checks.append(QaCheck("radio filters panel closes", gone))
        # Radio-browser lists dead streams: try the first few stations until one
        # really plays, and put the failed ones out of the profile again.
        station_name = ""
        playing = None
        in_lineup = False
        recording_ready = False
        record_title = "not shown"
        errors_seen: list[str] = []
        for candidate in candidates:
            sub = page.locator(f'button[aria-label="Subscribe to {candidate}"]')
            if sub.count() == 0:
                continue
            sub.first.click(timeout=10_000)
            station_name = candidate

            def _sub_row(name: str = candidate):
                rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
                return next((s for s in rows if isinstance(s, dict) and s.get("name") == name), None)

            row = _wait_for(_sub_row, 10.0)
            if not isinstance(row, dict):
                errors_seen.append(f"{candidate}: subscription was not stored")
                page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
                page.wait_for_timeout(1500)
                continue
            held = {
                "url": row.get("url"),
                "name": row.get("name"),
                "uuid": row.get("stationUuid") or row.get("station_uuid"),
            }
            tried.append(held)
            station = held
            page.get_by_role("button", name="My Lineup").first.click(timeout=10_000)
            page.wait_for_timeout(1800)
            play = page.locator(f'[role="button"][aria-label="Play {candidate}"]')
            in_lineup = _wait_for(lambda: play.count() > 0, 8.0)
            if not in_lineup:
                errors_seen.append(f"{candidate}: not listed in My Lineup")
                page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
                page.wait_for_timeout(2000)
                unsub = page.locator(f'button[aria-label="Unsubscribe from {candidate}"]')
                if unsub.count():
                    unsub.first.click(timeout=10_000)
                    _wait_for(lambda: _sub_row() is None, 10.0)
                station = None
                continue
            play.first.click(timeout=10_000)
            record_btn = page.locator("button.rb-mode-btn", has_text="Record")
            recording_ready = bool(
                _wait_for(
                    lambda: record_btn.count() > 0 and record_btn.first.is_visible() and record_btn.first.is_enabled(),
                    8.0,
                    interval_s=0.4,
                )
            )
            record_title = (record_btn.first.get_attribute("title") or "") if record_btn.count() else "not shown"

            def _audio_outcome():
                state = page.evaluate(AUDIO_STATE_JS) or []
                if not state:
                    return None
                head = state[0]
                if not head.get("paused") and float(head.get("t") or 0) > 0:
                    return ("playing", head)
                if head.get("err"):
                    return ("error", head)
                return None

            outcome = _wait_for(_audio_outcome, 25.0, interval_s=0.5)
            if outcome and outcome[0] == "playing":
                playing = outcome[1]
                break
            errors_seen.append(f"{candidate}: {outcome[1] if outcome else page.evaluate(AUDIO_STATE_JS)}")
            stop = page.locator('button:has-text("Stop")')
            if stop.count():
                _dom_click(stop.first)
                page.wait_for_timeout(800)
            page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
            page.wait_for_timeout(2000)
            unsub = page.locator(f'button[aria-label="Unsubscribe from {candidate}"]')
            if unsub.count():
                unsub.first.click(timeout=10_000)
                _wait_for(lambda: _sub_row() is None, 10.0)
            station = None
            page.wait_for_timeout(800)
        checks.append(QaCheck("station subscription is stored", bool(tried), station_name))
        checks.append(QaCheck("subscribed station appears in My Lineup", bool(in_lineup), station_name))
        checks.append(QaCheck("Record button is shown while a station plays", recording_ready, record_title))
        if playing:
            page.wait_for_timeout(1500)
            later = page.evaluate(AUDIO_STATE_JS) or []
            advanced = bool(later) and float(later[0].get("t") or 0) - float(playing["t"]) >= 0.4
            checks.append(
                QaCheck(
                    "live radio audio plays",
                    advanced and playing.get("err") is None,
                    f"{station_name}: t={playing['t']:.1f}s -> {later[0]['t'] if later else 0:.1f}s "
                    f"src={playing.get('src', '')[:40]}",
                )
            )
            shot = _shot(page, shot_dir, name)
        else:
            checks.append(
                QaCheck(
                    "live radio audio plays",
                    False,
                    f"no station played ({'; '.join(errors_seen) or 'no stream'})",
                )
            )
        stop = page.locator('button:has-text("Stop")')
        if stop.count():
            _dom_click(stop.first)
            stopped = _wait_for(
                lambda: not page.evaluate(
                    "() => [...document.querySelectorAll('audio')].some(a => !a.paused && a.currentTime > 0)"
                ),
                8.0,
            )
            checks.append(QaCheck("Stop button stops the station", bool(stopped)))
        _stop_radio_relays()
        page.get_by_role("button", name="Browse & Subscribe").first.click(timeout=10_000)
        page.wait_for_timeout(2000)
        unsub = page.locator(f'button[aria-label="Unsubscribe from {station_name}"]')
        if unsub.count():
            unsub.first.click(timeout=10_000)
            removed = _wait_for(
                lambda: not any(
                    isinstance(s, dict) and s.get("name") == station_name
                    for s in (_ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or [])
                ),
                10.0,
            )
            checks.append(QaCheck("Unsubscribe removes the station", bool(removed), station_name))
        elif any(
            isinstance(s, dict) and s.get("name") == station_name
            for s in (_ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or [])
        ):
            checks.append(QaCheck("Unsubscribe removes the station", False, "Unsubscribe button not found"))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            _stop_radio_relays()
            for held in tried:
                rows = _ipc(base_url, "radio_subscriptions_list", {"profileId": profile_id}) or []
                if any(isinstance(s, dict) and s.get("name") == held["name"] for s in rows):
                    _ipc(
                        base_url,
                        "radio_subscription_remove",
                        {"stationUuid": held["uuid"], "profileId": profile_id},
                    )
                favs = _ipc(base_url, "favorites_list", {"kind": "radio", "profileId": profile_id}) or []
                if any(isinstance(f, dict) and f.get("station_id") == held["uuid"] for f in favs):
                    _ipc(
                        base_url,
                        "favorite_set",
                        {
                            "kind": "radio",
                            "stationId": held["uuid"],
                            "name": held["name"],
                            "on": False,
                            "profileId": profile_id,
                        },
                    )
            after = _profile_snapshot(base_url, profile_id)
            checks.append(
                QaCheck(
                    "radio state restored to baseline",
                    after == baseline,
                    f"changed={','.join(snapshot_delta(baseline, after)) or 'none'}",
                )
            )
        except Exception as exc:  # noqa: BLE001
            checks.append(QaCheck("radio playback cleanup completed", False, f"{type(exc).__name__}: {exc}"))
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_about_tabs(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "about-tabs"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/about", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        tabs = page.locator(".about-tab-btn")
        _wait_for(lambda: tabs.count() >= 3, 8.0)
        names = [t.strip() for t in tabs.all_text_contents()]
        checks.append(QaCheck("about page lists its tabs", len(names) >= 3, ", ".join(names)))
        for index in range(tabs.count()):
            tabs.nth(index).click(timeout=8000)
            page.wait_for_timeout(1000)
            state = page.evaluate(
                "() => ({selected: [...document.querySelectorAll('.about-tab-btn')].filter(b => b.getAttribute('aria-selected') === 'true').map(b => b.innerText.trim()), panels: [...document.querySelectorAll('.about-tab-panel')].filter(p => p.offsetParent !== null).map(p => ({label: p.getAttribute('aria-label'), len: (p.innerText || '').length}))})"
            )
            panel = state["panels"][0] if state["panels"] else None
            ok = bool(panel) and panel["len"] > 80 and len(state["selected"]) == 1
            checks.append(
                QaCheck(
                    f"tab {names[index]!r} shows its panel",
                    ok,
                    f"panel={panel['label'] if panel else 'none'} chars={panel['len'] if panel else 0}",
                )
            )
        tabs.nth(0).click(timeout=8000)
        page.wait_for_timeout(700)
        checks.append(QaCheck("About tab returns to the first panel", "How This Project Works" in (page.locator("main").inner_text() or "")))
        shot = _shot(page, shot_dir, name)
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_header_controls(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "header-menus"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/about", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2000))
        theme_before = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
        more = page.locator('button[aria-label="More"]').first
        more.click(timeout=8000)
        menu = page.locator('.gh-menu[role="menu"]')
        menu.wait_for(timeout=8000)
        items = page.locator(".gh-menu [role=menuitem]").all_text_contents()
        joined = " | ".join(i.strip() for i in items)
        checks.append(
            QaCheck(
                "More menu lists every extra destination",
                len(items) >= 10 and "3D world view" in joined and "Phone remote" in joined,
                f"{len(items)} items",
            )
        )
        toggle = page.locator(".gh-menu [role=menuitem]", has_text="theme").first
        toggle_label = (toggle.inner_text() or "").strip()
        toggle.click(timeout=8000)
        page.wait_for_timeout(700)
        theme_after = page.evaluate("() => document.documentElement.getAttribute('data-theme')")
        checks.append(QaCheck("theme toggle changes the theme", theme_after != theme_before, f"{theme_before} -> {theme_after} ({toggle_label})"))
        more.click(timeout=8000)
        menu.wait_for(timeout=8000)
        page.locator(".gh-menu [role=menuitem]", has_text="theme").first.click(timeout=8000)
        page.wait_for_timeout(700)
        restored = page.evaluate("() => document.documentElement.getAttribute('data-theme')") == theme_before
        checks.append(QaCheck("theme toggle restores the first theme", restored, str(theme_before)))
        bell = page.locator('button[aria-label="Recording notifications"]').first
        bell.click(timeout=8000)
        feed = page.get_by_role("dialog", name="Recording activity feed")
        feed.wait_for(timeout=8000)
        checks.append(
            QaCheck(
                "recording bell opens the activity feed",
                feed.is_visible() and "recording activity" in (feed.inner_text() or "").casefold(),
            )
        )
        events = feed.locator(".gh-popover__seg-btn", has_text="Events")
        if events.count():
            events.first.click(timeout=5000)
            page.wait_for_timeout(500)
            on = page.locator(".gh-popover__seg-btn.on").last.inner_text().strip()
            checks.append(QaCheck("activity feed filter switches to Events", on == "Events", on))
        bell.click(timeout=8000)
        gone = _wait_for(lambda: page.locator('[role="dialog"][aria-label="Recording activity feed"]').count() == 0, 5.0)
        checks.append(QaCheck("bell button closes the activity feed", bool(gone)))
        voice = page.locator('button[aria-label="Voice command"]')
        if voice.count():
            voice.first.click(timeout=8000)
            dialog = page.get_by_role("dialog", name="Voice command")
            opened = _wait_for(lambda: dialog.count() > 0 and dialog.is_visible(), 5.0)
            checks.append(QaCheck("Voice command opens the command dialog", bool(opened)))
            if opened:
                focused = page.evaluate("() => document.activeElement && document.activeElement.id")
                checks.append(QaCheck("voice dialog focuses its text field", focused == "tv-voice-input", str(focused)))
                page.locator("#tv-voice-input").fill("about")
                cancel = dialog.get_by_role("button", name="Cancel")
                cancel.click(timeout=5000)
                closed = _wait_for(lambda: page.get_by_role("dialog", name="Voice command").count() == 0, 5.0)
                checks.append(QaCheck("Cancel closes the voice dialog", bool(closed)))
            shot = _shot(page, shot_dir, name)
        else:
            notes.append("The kiosk bar with the Voice command button was not shown in this browser.")
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_world_controls(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "world-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/world", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 5000))
        checks.append(
            QaCheck(
                "map canvas loads",
                page.locator(".maplibregl-map, .maplibregl-canvas").count() > 0,
                f"maps={page.locator('.maplibregl-map').count()}",
            )
        )
        for label in ("Zoom in", "Zoom out"):
            btn = page.locator(f'button[aria-label="{label}"]')
            checks.append(QaCheck(f"{label} control exists", btn.count() > 0))
        zoom = page.locator('button[aria-label="Zoom in"]')
        if zoom.count():
            zoom.first.click(timeout=8000)
            page.wait_for_timeout(1200)
            checks.append(QaCheck("Zoom in presses without an error", not errors, "; ".join(errors[:2])))
        for word in ("Labels", "Terrain", "Satellite"):
            btn = page.locator("button.world-btn", has_text=word)
            if not btn.count():
                checks.append(QaCheck(f"{word} toggle exists", False, "button not found"))
                continue
            before = (btn.first.inner_text() or "").strip()
            btn.first.click(timeout=8000)
            page.wait_for_timeout(900)
            after = (btn.first.inner_text() or "").strip()
            checks.append(QaCheck(f"{word} toggle changes its state", before != after, f"{before} -> {after}"))
            btn.first.click(timeout=8000)
            page.wait_for_timeout(700)
            back = (btn.first.inner_text() or "").strip()
            checks.append(QaCheck(f"{word} toggle restores its state", back == before, f"{back}"))
        checks.append(
            QaCheck(
                "coordinate inputs and Go button are present",
                page.locator("button", has_text="Go").count() > 0 and page.locator("main input").count() >= 2,
                f"inputs={page.locator('main input').count()}",
            )
        )
        shot = _shot(page, shot_dir, name)
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_entities(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "entities-page"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    profile_name = str((profile or {}).get("name") or "")
    switched = False
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/entities", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3000))
        checks.append(QaCheck("entities page renders", "Entities" in (page.locator("main").inner_text() or "")))
        search = page.get_by_label("Search entities")
        checks.append(QaCheck("entity search field is shown", search.count() > 0))
        names = page.locator("ul.list-group button.btn-link")
        count = names.count()
        if count == 0:
            switched = _switch_profile(page, "Default")
            if switched:
                _goto(page, f"{base_url}/entities", wait_until="domcontentloaded", timeout=30_000)
                page.wait_for_timeout(max(settle_ms, 3000))
                names = page.locator("ul.list-group button.btn-link")
                count = names.count()
                notes.append("The QA profile had no entities, so the read-only entity index of the Default profile was opened through the profile picker.")
            else:
                notes.append("The QA profile had no entities and the Default profile could not be selected.")
        checks.append(QaCheck("entity index lists entities", count > 0, f"{count} entity(ies)"))
        search = page.get_by_label("Search entities")
        if count > 0 and search.count():
            first_name = (names.first.text_content() or "").strip()
            term = first_name.split()[0]
            search.fill(term)
            page.wait_for_timeout(1200)
            filtered = names.count()
            checks.append(QaCheck("entity search filters the index", 0 < filtered <= count, f"{term!r}: {filtered} of {count}"))
            detail_button = page.locator("ul.list-group button.btn-link").first
            detail_button.click(timeout=8000)
            page.wait_for_timeout(1200)
            shown_name = _text(page.locator(".entities-page h2"))
            back = page.locator("button", has_text="All entities")
            checks.append(
                QaCheck(
                    "entity opens its detail view",
                    bool(shown_name) and back.count() > 0,
                    shown_name[:60],
                )
            )
            shot = _shot(page, shot_dir, name)
            if back.count():
                back.first.click(timeout=8000)
                page.wait_for_timeout(900)
                checks.append(QaCheck("back button returns to the entity list", page.get_by_label("Search entities").count() > 0))
        elif search.count():
            search.fill("test")
            page.wait_for_timeout(800)
            checks.append(QaCheck("entity search accepts text", search.input_value() == "test"))
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if switched and profile_name:
                _switch_profile(page, profile_name)
        except Exception:  # noqa: BLE001
            pass
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_pose_demo(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "pose-demo-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/pose-demo", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        checks.append(QaCheck("pose demo renders its controls", page.locator(".controls button").count() > 0))
        for label in ("Mirror:", "Skeleton:", "Coach Mode:"):
            btn = page.locator("button", has_text=label).first
            if not btn.count():
                checks.append(QaCheck(f"{label} toggle exists", False, "button not found"))
                continue
            before = (btn.inner_text() or "").strip()
            btn.click(timeout=8000)
            page.wait_for_timeout(400)
            after = (btn.inner_text() or "").strip()
            checks.append(QaCheck(f"{label} toggle changes its state", before != after, f"{before} -> {after}"))
            btn.click(timeout=8000)
            page.wait_for_timeout(400)
            checks.append(QaCheck(f"{label} toggle restores its state", (btn.inner_text() or "").strip() == before))
        chips = page.locator("button.mode-chip")
        if chips.count() >= 2:
            pressed = page.evaluate(
                "() => [...document.querySelectorAll('.mode-chip')].filter(c => c.getAttribute('aria-pressed') === 'true').map(c => c.innerText.trim())"
            )
            original = pressed[0] if pressed else "Boxing"
            target = "Dance" if original != "Dance" else "Yoga"
            page.locator("button.mode-chip", has_text=target).first.click(timeout=8000)
            page.wait_for_timeout(400)
            now = page.evaluate(
                "() => [...document.querySelectorAll('.mode-chip')].filter(c => c.getAttribute('aria-pressed') === 'true').map(c => c.innerText.trim())"
            )
            discipline = _text(page.locator(".coach-discipline"))
            checks.append(
                QaCheck(
                    "coach discipline chip switches mode",
                    now == [target] and target.casefold() in discipline.casefold(),
                    f"{original} -> {target}; {discipline}",
                )
            )
            page.locator("button.mode-chip", has_text=original).first.click(timeout=8000)
            page.wait_for_timeout(400)
        table = page.locator("button", has_text="Landmark Table")
        if table.count():
            before = (table.first.inner_text() or "").strip()
            _dom_click(table)
            page.wait_for_timeout(500)
            after = (table.first.inner_text() or "").strip()
            checks.append(
                QaCheck(
                    "landmark table toggles",
                    before != after and (page.locator("table.landmark-table").count() > 0) == ("Hide" in after),
                    f"{before} -> {after}",
                )
            )
            _dom_click(table)
            page.wait_for_timeout(400)
            checks.append(QaCheck("landmark table toggles back", table.first.inner_text().strip() == before))
        clear = page.locator("button", has_text="Clear Log")
        if clear.count():
            clear.first.click(timeout=8000)
            page.wait_for_timeout(400)
            checks.append(QaCheck("Clear Log empties the log", page.locator(".log-entry").count() == 0))
        shot = _shot(page, shot_dir, name)
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot)


def _scenario_drive_landing(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "drive-landing-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = [
        "The 3D drive itself is covered by the play-drive command and the drive end-to-end specs; this check covers the landing controls."
    ]
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/drive", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3000))
        chips = page.locator("button.drive-chip")
        listed = _wait_for(lambda: chips.count() > 2, 8.0)
        checks.append(QaCheck("city chips are listed", bool(listed), f"{chips.count()} city(ies)"))
        if listed:
            pressed = page.evaluate(
                "() => [...document.querySelectorAll('.drive-chip')].filter(c => c.getAttribute('aria-pressed') === 'true').map(c => c.innerText.trim())"
            )
            original = pressed[0] if pressed else ""
            target = "Tempe" if original != "Tempe" else "Phoenix"
            chip = page.locator("button.drive-chip", has_text=target).first
            if chip.count():
                chip.click(timeout=8000)
                page.wait_for_timeout(500)
                now = page.evaluate(
                    "() => [...document.querySelectorAll('.drive-chip')].filter(c => c.getAttribute('aria-pressed') === 'true').map(c => c.innerText.trim())"
                )
                checks.append(QaCheck("city chip changes the chosen city", now == [target], f"{original} -> {target}"))
                if original:
                    back = page.locator("button.drive-chip", has_text=original).first
                    if back.count():
                        back.click(timeout=8000)
                        page.wait_for_timeout(400)
                        restored = page.evaluate(
                            "() => [...document.querySelectorAll('.drive-chip')].filter(c => c.getAttribute('aria-pressed') === 'true').map(c => c.innerText.trim())"
                        )
                        checks.append(QaCheck("city chip restores the first city", restored == [original], str(restored)))
        controls = page.locator("button", has_text="Controls & keys").first
        _dom_click(controls)
        sheet = page.locator(".drive-controls:visible")
        opened = _wait_for(lambda: sheet.count() > 0, 6.0)
        in_dom = page.locator(".drive-controls").count() > 0
        sheet_text = _text(page.locator(".drive-controls")) if in_dom else ""
        checks.append(
            QaCheck(
                "Controls & keys sheet opens",
                bool(opened) and "controls" in sheet_text.casefold(),
                "sheet is in the DOM but its stage panel is hidden on the landing page"
                if in_dom and not opened
                else sheet_text[:80],
            )
        )
        page.keyboard.press("Escape")
        closed = _wait_for(lambda: page.locator(".drive-controls:visible").count() == 0, 6.0)
        checks.append(QaCheck("Escape closes the controls sheet", bool(closed)))
        solo = page.locator("button", has_text="Drive solo").first
        checks.append(QaCheck("Drive solo button is enabled", solo.count() > 0 and not solo.is_disabled()))
        shot = _shot(page, shot_dir, name)
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_gaming_youtube(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "gaming-and-youtube"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = [
        "YouTube search and Follow spend the box's daily Data API quota, so this check only opens the tabs and checks the controls.",
        "The Twitch search was not submitted because it calls the Twitch API.",
    ]
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/gaming", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3500))
        game = page.locator('[aria-label^="Steam news and Twitch channels for"]').first
        listed = _wait_for(lambda: game.count() > 0, 12.0)
        checks.append(QaCheck("Steam library lists games", bool(listed), f"{page.locator('[aria-label^=\"Steam news and Twitch channels for\"]').count()} game(s)"))
        if listed:
            label = game.get_attribute("aria-label") or ""
            game.click(timeout=10_000)
            detail = page.locator(".steam-lib__open")
            opened = _wait_for(lambda: detail.count() > 0 and detail.first.is_visible(), 8.0)
            checks.append(
                QaCheck(
                    "game opens its news and channels panel",
                    bool(opened) and "STEAM NEWS" in (detail.first.inner_text() or "").upper(),
                    label.replace("Steam news and Twitch channels for ", ""),
                )
            )
            shot = _shot(page, shot_dir, name)
            close = page.locator('[aria-label="Close the game details"]')
            if close.count():
                close.first.click(timeout=8000)
                gone = _wait_for(lambda: page.locator(".steam-lib__open").count() == 0, 6.0)
                checks.append(QaCheck("game panel closes", bool(gone)))
        twitch = page.get_by_label("Channel or game to search Twitch for")
        checks.append(QaCheck("Twitch search field is shown", twitch.count() > 0))
        if twitch.count():
            twitch.fill("starcraft")
            checks.append(QaCheck("Twitch search field accepts text", twitch.input_value() == "starcraft"))
        checks.append(QaCheck("AI question box is mounted", page.locator("app-ai-ask").count() > 0))
        _goto(page, f"{base_url}/youtube", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3000))
        tabs = page.locator(".yt-tab")
        checks.append(QaCheck("YouTube lists Following and Browse tabs", tabs.count() >= 2))
        browse = page.locator("#yt-tab-browse")
        if browse.count():
            browse.click(timeout=8000)
            page.wait_for_timeout(1200)
            selected = page.locator('.yt-tab[aria-selected="true"]').inner_text().strip()
            checks.append(QaCheck("Browse & subscribe tab opens", selected == "Browse & subscribe", selected))
            following = page.locator("#yt-tab-following")
            if following.count():
                following.click(timeout=8000)
                page.wait_for_timeout(1200)
                selected = page.locator('.yt-tab[aria-selected="true"]').inner_text().strip()
                checks.append(QaCheck("Following tab opens", selected == "Following", selected))
        checks.append(
            QaCheck(
                "channel follow input and button are shown",
                page.locator('input[name="yt-follow-query"]').count() > 0 and page.locator("#yt-follow").count() > 0,
            )
        )
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_cars_grocery(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "cars-and-grocery"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = [
        "The car Search button was not pressed: each search spends one Auto.dev API call.",
        "Grocery writes were not tried: the page is read-only until a Kroger client pair is saved.",
    ]
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/cars", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3500))
        cars_text = page.locator("main").inner_text() or ""
        checks.append(QaCheck("Car shopper renders", "Car shopper" in cars_text))
        checks.append(
            QaCheck(
                "car search cost is stated",
                "API call" in cars_text,
                "Each search is one API call" if "API call" in cars_text else cars_text[:80].replace("\n", " "),
            )
        )
        selects = page.locator("main select")
        counts = page.evaluate("() => [...document.querySelectorAll('main select')].map(s => s.options.length)")
        checks.append(
            QaCheck(
                "make and model dropdowns are populated",
                len(counts) >= 2 and max(counts) > 10,
                f"{len(counts)} select(s), largest {max(counts) if counts else 0} options",
            )
        )
        checks.append(
            QaCheck(
                "Search and Watch this search buttons exist",
                page.locator("main button", has_text="Search").count() > 0
                and page.locator("main button", has_text="Watch this search").count() > 0,
            )
        )
        key_row = page.evaluate("() => { const t = document.querySelector('main').innerText || ''; return t.includes('Key configured') ? 'configured' : t.includes('Key') ? 'not configured' : 'unknown'; }")
        checks.append(QaCheck("car API key state is shown", key_row != "unknown", key_row))
        shot = _shot(page, shot_dir, name)
        _goto(page, f"{base_url}/grocery", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 3500))
        grocery_text = page.locator("main").inner_text() or ""
        checks.append(QaCheck("Grocery renders", "Grocery" in grocery_text))
        setup = "Connect a Kroger app" in grocery_text
        inputs = page.locator("main input").count()
        save = page.locator("main button", has_text="Save the pair").count() > 0
        if setup:
            checks.append(
                QaCheck("Grocery shows the Kroger setup form", inputs >= 2 and save, f"{inputs} input(s), save={save}")
            )
            notes.append("Grocery is not connected on this box; the setup form is shown instead of the shelf.")
        else:
            checks.append(
                QaCheck("Grocery shelf or setup state is drawn", bool(grocery_text.strip()) and (inputs > 0 or page.locator("main button").count() > 0))
            )
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_redirects(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "route-redirects"
    checks: list[QaCheck] = []
    error: str | None = None
    page = _new_page(context)
    try:
        for route, expected in (("/settings/flags", "/about"), ("/twitch", "/gaming")):
            _goto(page, f"{base_url}{route}", wait_until="domcontentloaded", timeout=30_000)
            landed = _wait_for(lambda: page.evaluate("() => location.pathname") == expected, 10.0)
            page.wait_for_timeout(1200)
            checks.append(
                QaCheck(
                    f"{route} redirects to {expected}",
                    bool(landed) and page.evaluate("() => location.pathname") == expected,
                    page.evaluate("() => location.pathname"),
                )
            )
        page.wait_for_timeout(1000)
        checks.append(QaCheck("redirected pages render without the no-shell notice", page.locator(".no-shell").count() == 0))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, None)


REMOTE_KEYS: tuple[tuple[str, str, str], ...] = (
    ("Up", "up", "ArrowUp"),
    ("Left", "left", "ArrowLeft"),
    ("OK", "enter", "Enter"),
    ("Right", "right", "ArrowRight"),
    ("Down", "down", "ArrowDown"),
    ("Back", "back", "Escape"),
    ("Home", "home", "Home"),
    ("Play / Pause", "play_pause", "MediaPlayPause"),
    ("Stop", "stop", "MediaStop"),
    ("Guide", "guide", "F3"),
    ("CC", "captions", "F2"),
    ("Volume down", "volume_down", "AudioVolumeDown"),
    ("Volume up", "volume_up", "AudioVolumeUp"),
    ("Mute", "mute", "AudioVolumeMute"),
)


def _scenario_remote(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "remote-page-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = [
        "The remote_key IPC call was answered by the test instead of the box, so the check proves the page wiring and sends no keys to the live screen."
    ]
    sent: list[dict[str, Any]] = []
    page = _new_page(context)

    def _intercept(route):
        try:
            sent.append(json.loads(route.request.post_data or "{}"))
        except Exception:  # noqa: BLE001
            sent.append({})
        route.fulfill(status=200, content_type="application/json", body="null")

    page.route("**/__lan/ipc/remote_key", _intercept)
    try:
        _goto(page, f"{base_url}/remote", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 2500))
        checks.append(QaCheck("remote page renders its D-pad", page.locator(".remote-pad .remote-btn").count() == 5))
        for button_name, action, code in REMOTE_KEYS:
            button = page.get_by_role("button", name=button_name, exact=True)
            if not button.count():
                checks.append(QaCheck(f"{button_name} button exists", False, "button not found"))
                continue
            button.first.click(timeout=8000)
            page.wait_for_timeout(300)
            status = _text(page.locator(".remote-status").last)
            got = sent[-1].get("action") if sent else None
            checks.append(
                QaCheck(
                    f"{button_name} sends {action}",
                    got == action and code in status,
                    f"action={got} status={status[:60]}",
                )
            )
            if not checks[-1].ok:
                break
        checks.append(QaCheck("every key press reached the backend once", len(sent) == len(REMOTE_KEYS), f"{len(sent)} of {len(REMOTE_KEYS)}"))
        link = page.locator('a.remote-map')
        checks.append(
            QaCheck(
                "map shortcut points at the traffic panel",
                link.count() > 0 and "/world?az511=1" in (link.first.get_attribute("href") or ""),
                (link.first.get_attribute("href") or "") if link.count() else "link not found",
            )
        )
        apps = page.locator(".remote-app")
        checks.append(QaCheck("Start on the box lists apps", apps.count() > 0, f"{apps.count()} app(s)"))
        shot = _shot(page, shot_dir, name)
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            page.unroute("**/__lan/ipc/remote_key", _intercept)
        except Exception:  # noqa: BLE001
            pass
        page.close()
    return _scenario(name, checks, error, shot, notes)


def _scenario_home_dashboard(context, base_url: str, shot_dir: Path | None, settle_ms: int, profile, box_ssh) -> QaScenario:
    name = "home-dashboard-controls"
    checks: list[QaCheck] = []
    error: str | None = None
    shot: str | None = None
    notes: list[str] = []
    page = _new_page(context)
    errors = _watch(page)
    try:
        _goto(page, f"{base_url}/about", wait_until="domcontentloaded", timeout=30_000)
        # Let the kiosk route memory write /about before it is cleared, or the
        # boot after the next navigation restores /about over the dashboard.
        page.wait_for_timeout(1500)
        page.evaluate("() => localStorage.removeItem('thedorey.lastRoute')")
        _goto(page, f"{base_url}/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(1500)
        if page.evaluate("() => location.pathname") not in ("/", "/index.html"):
            page.evaluate("() => localStorage.removeItem('thedorey.lastRoute')")
            _goto(page, f"{base_url}/", wait_until="domcontentloaded", timeout=30_000)
        page.wait_for_timeout(max(settle_ms, 5000))
        checks.append(QaCheck("home dashboard shows Overview", "Overview" in (page.locator("main").inner_text() or "")))
        kpis = page.locator(".kpi")
        checks.append(QaCheck("KPI cards are shown", kpis.count() > 0, f"{kpis.count()} card(s)"))
        charts = page.locator(".chart-card")
        checks.append(QaCheck("chart cards are drawn", charts.count() >= 5, f"{charts.count()} chart(s)"))
        refresh = page.locator(".dash-refresh")
        if refresh.count():
            refresh.first.click(timeout=8000)
            back = _wait_for(
                lambda: "Refresh" in (page.locator(".dash-refresh").inner_text() or "")
                and not page.locator(".dash-refresh").first.is_disabled(),
                15.0,
            )
            age = _text(page.locator(".dash-age"))
            checks.append(QaCheck("Refresh reloads the dashboard", bool(back), age or _text(refresh)))
        claim_buttons = page.locator(".claim-list .claim")
        if claim_buttons.count():
            target = claim_buttons.last
            before_pressed = page.evaluate(
                "() => [...document.querySelectorAll('.claim-list .claim')].map(c => c.getAttribute('aria-pressed'))"
            )
            target.click(timeout=8000)
            page.wait_for_timeout(900)
            after_pressed = page.evaluate(
                "() => [...document.querySelectorAll('.claim-list .claim')].map(c => c.getAttribute('aria-pressed'))"
            )
            detail = page.locator(".claim-detail")
            checks.append(
                QaCheck(
                    "claim verdict button opens its detail",
                    after_pressed != before_pressed and detail.count() > 0,
                    f"{before_pressed} -> {after_pressed}",
                )
            )
            target.click(timeout=8000)
            page.wait_for_timeout(700)
            checks.append(QaCheck("claim verdict button closes its detail", page.locator(".claim-detail").count() == 0))
        else:
            text = page.locator("main").inner_text() or ""
            empty_claim = "No claims checked yet" in text or "Claims checked" not in text
            checks.append(QaCheck("claims card states its empty state", empty_claim))
            notes.append("The QA profile had no checked claims, so the claim detail toggle was not exercised.")
        shot = _shot(page, shot_dir, name)
        if kpis.count():
            before_url = page.evaluate("() => location.pathname")
            kpis.first.click(timeout=8000)
            moved = _wait_for(lambda: page.evaluate("() => location.pathname") != before_url, 8.0)
            checks.append(
                QaCheck(
                    "KPI card opens its page",
                    bool(moved),
                    page.evaluate("() => location.pathname"),
                )
            )
        checks.append(QaCheck("no uncaught page errors", not errors, "; ".join(errors[:2])))
    except Exception as exc:  # noqa: BLE001
        error = f"{type(exc).__name__}: {exc}"
    finally:
        page.close()
    return _scenario(name, checks, error, shot, notes)


EXTRA_SCENARIOS = (
    ("home-dashboard-controls", _scenario_home_dashboard),
    ("tv-guide-controls", _scenario_tv_guide),
    ("recordings-library-controls", _scenario_recordings_filters),
    ("upcoming-guide-controls", _scenario_upcoming_controls),
    ("media-player-controls", _scenario_media_player),
    ("music-library-controls", _scenario_music_library),
    ("podcast-episodes", _scenario_podcast_episodes),
    ("rss-reader-controls", _scenario_rss_reader),
    ("radio-playback-controls", _scenario_radio_playback),
    ("about-tabs", _scenario_about_tabs),
    ("header-menus", _scenario_header_controls),
    ("world-controls", _scenario_world_controls),
    ("entities-page", _scenario_entities),
    ("pose-demo-controls", _scenario_pose_demo),
    ("drive-landing-controls", _scenario_drive_landing),
    ("gaming-and-youtube", _scenario_gaming_youtube),
    ("cars-and-grocery", _scenario_cars_grocery),
    ("route-redirects", _scenario_redirects),
    ("remote-page-controls", _scenario_remote),
)
