from agentic_dev_team.qa_agent import (
    QaCheck,
    QaReport,
    QaScenario,
    advice_items,
    compile_guide,
    current_airing,
    future_titles,
    report_ok,
    report_to_dict,
    report_to_markdown,
    scenario_names,
    snapshot_delta,
)


def _guide():
    # now = 1000s; base = 900s. Title A is on now (starts -100s, 4h long);
    # Title B starts in 20 min; Title C starts in 10 min (too soon); Title D
    # has no stream.
    return {
        "nowMs": 1000 * 1000,
        "timeBaseSec": 900,
        "stations": [
            ["ST1", "Channel One", "atsc://rf=1"],
            ["ST2", "Channel Two", None],
        ],
        "titles": [
            {"title": "On Now", "kind": "series", "airings": [[0, -100, 14400]]},
            {"title": "Later", "kind": "movie", "airings": [[0, 1200, 3600], [1, 3600, 3600]]},
            {"title": "Soon", "kind": "series", "airings": [[0, 600, 3600]]},
            {"title": "No Stream", "kind": "series", "airings": [[1, 3600, 3600]]},
        ],
    }


def test_compile_guide_expands_airings_to_absolute_ms():
    titles = compile_guide(_guide())
    later = next(title for title in titles if title["title"] == "Later")
    assert later["airings"][0] == {
        "stationId": "ST1",
        "channelName": "Channel One",
        "streamUrl": "atsc://rf=1",
        "startMs": 2100 * 1000,
        "endMs": 5700 * 1000,
    }


def test_current_airing_picks_on_now_then_next():
    titles = compile_guide(_guide())
    now_ms = 1000 * 1000
    on_now = next(title for title in titles if title["title"] == "On Now")
    later = next(title for title in titles if title["title"] == "Later")
    assert current_airing(on_now["airings"], now_ms)["stationId"] == "ST1"
    picked = current_airing(later["airings"], now_ms)
    assert picked["stationId"] == "ST1"
    assert picked["startMs"] == 2100 * 1000
    assert current_airing([], now_ms) is None
    # an airing that ends within 30s is not "current"
    assert current_airing([{"startMs": 0, "endMs": now_ms + 20_000}], now_ms) is None


def test_future_titles_skip_on_now_soon_and_unrecordable_airings():
    rows = future_titles(_guide(), min_lead_ms=15 * 60 * 1000)
    assert [row["title"] for row in rows] == ["Later"]
    row = rows[0]
    assert row["airing"]["stationId"] == "ST1"
    assert row["airingCount"] == 2


def test_report_helpers_cover_checks_errors_and_verdict():
    report = QaReport(start_url="http://box:8780", started_at="2026-01-01T00:00:00Z")
    report.scenarios.append(
        QaScenario(
            name="favorite-station",
            ok=True,
            checks=[QaCheck("subscribe", True, "Anon.FM"), QaCheck("restored", True)],
            screenshot="favorite-station.png",
        )
    )
    assert report_ok(report) is True
    report.browser = "chromium headed"
    data = report_to_dict(report)
    assert data["ok"] is True
    assert data["browser"] == "chromium headed"
    assert "- Browser: chromium headed" in report_to_markdown(report)
    assert data["scenarios"][0]["checks"][0] == {"name": "subscribe", "ok": True, "detail": "Anon.FM"}
    md = report_to_markdown(report)
    assert "## favorite-station — PASS" in md
    assert "- [x] subscribe — Anon.FM" in md
    assert "- Result: PASS" in md

    report.scenarios.append(
        QaScenario(name="watch-show", ok=False, checks=[QaCheck("video plays", False, "paused")], error="boom")
    )
    assert report_ok(report) is False
    md = report_to_markdown(report)
    assert "## watch-show — FAIL" in md
    assert "- [ ] video plays — paused" in md
    assert "- ERROR: boom" in md
    assert report_to_dict(report)["ok"] is False
    assert report_ok(QaReport(start_url="x", started_at="y")) is False


def test_scenario_names_are_stable():
    assert scenario_names() == [
        "qa-profile",
        "favorite-tv",
        "favorite-station",
        "favorite-podcast",
        "favorite-rss",
        "watch-show",
        "schedule-and-cancel-recording",
        "schedule-and-delete-series",
        "record-radio-broadcast",
        "tour-every-area",
        "services-ipc",
        "home-dashboard-controls",
        "tv-guide-controls",
        "recordings-library-controls",
        "upcoming-guide-controls",
        "media-player-controls",
        "music-library-controls",
        "podcast-episodes",
        "rss-reader-controls",
        "radio-playback-controls",
        "about-tabs",
        "header-menus",
        "world-controls",
        "entities-page",
        "pose-demo-controls",
        "drive-landing-controls",
        "gaming-and-youtube",
        "cars-and-grocery",
        "route-redirects",
        "remote-page-controls",
    ]


def test_snapshot_delta_reports_changed_sections_only():
    before = {"favorites:iptv": ["a"], "podcasts": [], "feeds": ["f1"]}
    same = {"favorites:iptv": ["a"], "podcasts": [], "feeds": ["f1"]}
    after = {"favorites:iptv": ["a", "b"], "podcasts": [], "feeds": []}
    assert snapshot_delta(before, same) == []
    assert snapshot_delta(before, after) == ["favorites:iptv", "feeds"]


def test_advice_items_carry_notes_and_failed_checks():
    report = QaReport(start_url="http://box:8780", started_at="2026-01-01T00:00:00Z")
    report.scenarios.append(
        QaScenario(
            name="record-radio-broadcast",
            ok=False,
            checks=[QaCheck("recording exists", False, "no row")],
            notes=["Radio Record button is hidden on plain HTTP."],
        )
    )
    items = advice_items(report)
    assert "Radio Record button is hidden on plain HTTP." in items
    assert any("record-radio-broadcast" in item and "recording exists" in item for item in items)
    assert len(advice_items(QaReport(start_url="x", started_at="y"))) == 1
