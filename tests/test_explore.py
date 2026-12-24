from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.explore import (
    MEASURE_JS,
    SAFE_CLICK_SELECTOR,
    UNSAFE_CLICK_PATTERN,
    ClickReport,
    ExploreReport,
    PageReport,
    compare_reports,
    findings_from_pages,
    merge_reports,
    normalize_url,
    parse_viewport,
    recommend_explore,
    request_failure_text,
    report_to_dict,
    report_to_markdown,
    should_visit,
    same_origin,
)


def _page(**overrides) -> PageReport:
    data = dict(
        url="http://box:8780/home",
        final_url="http://box:8780/home",
        status=200,
        title="Home",
        load_ms=500,
        console_errors=[],
        page_errors=[],
        failed_requests=[],
        links_found=3,
        buttons=4,
        unnamed_buttons=0,
        images=2,
        images_without_alt=0,
        overflow_x=False,
        text_sample="Welcome to the home dashboard with enough text to pass.",
    )
    data.update(overrides)
    return PageReport(**data)


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "1. Fix the console error."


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


def test_normalize_url_strips_fragment_and_trailing_slash() -> None:
    assert normalize_url("HTTP://Box:8780/radio/#top") == "http://box:8780/radio"
    assert normalize_url("http://box:8780/") == "http://box:8780/"


def test_should_visit_only_safe_same_origin_pages() -> None:
    start = "http://box:8780/"
    assert same_origin(start, "http://box:8780/radio")
    assert should_visit("http://box:8780/radio", start)
    assert not should_visit("https://example.com/page", start)
    assert not should_visit("http://box:8780/api/x.json", start)
    assert not should_visit("http://box:8780/__lan/proxy?url=https%3A%2F%2Fexample.com%2F", start)
    assert not should_visit("http://box:8780/__lan/ipc/adsb_stop", start)
    assert not should_visit("http://box:8780/logout", start)
    assert not should_visit("http://box:8780/recordings/delete/3", start)
    assert not should_visit("javascript:void(0)", start)


def test_findings_from_pages_reports_errors_and_warnings() -> None:
    clean = _page()
    broken = _page(
        url="http://box:8780/broken",
        status=500,
        title="",
        load_ms=4000,
        console_errors=["boom"],
        page_errors=["TypeError: x is undefined"],
        failed_requests=["HTTP 404 http://box:8780/missing.js"],
        unnamed_buttons=2,
        images_without_alt=3,
        overflow_x=True,
        text_sample="",
    )

    findings = findings_from_pages([clean, broken])
    kinds = [(f.severity, f.kind) for f in findings]

    assert ("error", "http-status") in kinds
    assert ("error", "console-error") in kinds
    assert ("error", "page-error") in kinds
    assert ("warn", "failed-request") in kinds
    assert ("warn", "slow-load") in kinds
    assert ("warn", "a11y-button-name") in kinds
    assert ("warn", "a11y-image-alt") in kinds
    assert ("warn", "layout-overflow-x") in kinds
    assert ("warn", "missing-title") in kinds
    assert ("warn", "thin-content") in kinds
    assert all(f.url == "http://box:8780/broken" for f in findings)


def test_recommend_explore_sends_facts_to_explorer_role() -> None:
    report = ExploreReport(
        start_url="http://box:8780/",
        pages=[_page(console_errors=["boom"])],
        findings=findings_from_pages([_page(console_errors=["boom"])]),
    )
    router = FakeRouter()

    answer = recommend_explore(_config(), report, router=router)

    assert answer == "1. Fix the console error."
    role, prompt = router.calls[0]
    assert role == "explorer"
    assert "Role: explorer" in prompt
    assert "console-error" in prompt
    assert "at most 5 items" in prompt
    assert "Do not invent pages, errors or numbers" in prompt


def test_report_to_markdown_and_dict_include_pages_and_advice() -> None:
    page = _page(overflow_x=True)
    report = ExploreReport(
        start_url="http://box:8780/",
        pages=[page],
        findings=findings_from_pages([page]),
        skipped_links=2,
    )

    markdown = report_to_markdown(report, "1. Fix overflow.")
    payload = report_to_dict(report, "1. Fix overflow.")

    assert "| http://box:8780/home | 200 | Home |" in markdown
    assert "layout-overflow-x" in markdown
    assert "## Recommendations" in markdown
    assert payload["pages"][0]["url"] == "http://box:8780/home"
    assert payload["findings"][0]["kind"] == "layout-overflow-x"
    assert payload["skipped_links"] == 2
    assert payload["recommendations"] == "1. Fix overflow."


def test_findings_from_clicks_report_errors() -> None:
    page = _page(
        clicks=[
            ClickReport(
                label="Schedule",
                control="button",
                url_after="http://box:8780/home",
                url_changed=False,
                text_changed=True,
                errors=["TypeError: tab failed"],
                failed_requests=["HTTP 500 http://box:8780/api/schedule"],
            )
        ]
    )

    findings = findings_from_pages([page])
    kinds = [(f.severity, f.kind) for f in findings]

    assert ("error", "click-error") in kinds
    assert ("warn", "click-failed-request") in kinds
    assert any("after clicking 'Schedule'" in f.message for f in findings)


def test_parse_viewport_reads_and_rejects_sizes() -> None:
    assert parse_viewport("1280x720") == (1280, 720)
    assert parse_viewport("1920X1080") == (1920, 1080)
    for bad in ("1280", "1280*720", "100x100", "axb"):
        try:
            parse_viewport(bad)
        except ValueError:
            continue
        raise AssertionError(f"Expected ValueError for {bad}")


def test_findings_report_scrolling_and_content_box_problems() -> None:
    scrolling = _page(
        url="http://box:8780/long",
        scroll_height=1200,
        viewport_width=1280,
        viewport_height=720,
    )
    fits = _page(scroll_height=720, viewport_width=1280, viewport_height=720)
    overflowing = _page(
        url="http://box:8780/feeds",
        scroll_height=948,
        viewport_width=1280,
        viewport_height=720,
        content_selector=".rss-reader",
        content_box={"x": 47, "y": 215, "width": 1186, "height": 630, "right": 1233, "bottom": 845},
    )
    tiny = _page(
        url="http://box:8780/small",
        content_selector=".panel",
        scroll_height=720,
        viewport_width=1280,
        viewport_height=720,
        content_box={"x": 10, "y": 80, "width": 400, "height": 300, "right": 410, "bottom": 380},
    )
    missing = _page(
        url="http://box:8780/none",
        content_selector=".gone",
        scroll_height=720,
        viewport_width=1280,
        viewport_height=720,
        content_box=None,
    )

    findings = findings_from_pages([scrolling, fits, overflowing, tiny, missing])
    kinds = {(f.kind, f.url) for f in findings}

    assert ("layout-scrolls-y", "http://box:8780/long") in kinds
    assert ("content-overflow", "http://box:8780/feeds") in kinds
    assert ("content-underuse", "http://box:8780/small") in kinds
    assert ("content-missing", "http://box:8780/none") in kinds
    assert not any(f.kind == "layout-scrolls-y" and f.url == "http://box:8780/small" for f in findings)
    overflow_message = next(f.message for f in findings if f.kind == "content-overflow")
    assert "1186x630" in overflow_message
    assert "125 px below the bottom edge" in overflow_message
    assert "right edge" not in overflow_message


def test_merge_reports_keeps_each_viewport_and_tags_findings() -> None:
    desktop = _page(
        overflow_x=True,
        viewport_width=1280,
        viewport_height=720,
    )
    phone = _page(
        url="http://box:8780/home",
        overflow_x=True,
        unnamed_buttons=1,
        viewport_width=390,
        viewport_height=844,
    )
    first = ExploreReport(
        start_url="http://box:8780/",
        pages=[desktop],
        findings=findings_from_pages([desktop]),
        skipped_links=1,
    )
    second = ExploreReport(
        start_url="http://box:8780/",
        pages=[phone],
        findings=findings_from_pages([phone]),
        skipped_links=2,
    )

    merged = merge_reports([first, second])

    assert len(merged.pages) == 2
    assert merged.skipped_links == 3
    overflow = [f for f in merged.findings if f.kind == "layout-overflow-x"]
    assert any("1280 px viewport (at 1280x720)" in f.message for f in overflow)
    assert any("390 px viewport (at 390x844)" in f.message for f in overflow)
    named = [f for f in merged.findings if f.kind == "a11y-button-name"]
    assert named and named[0].message.endswith("(at 390x844)")
    assert len(merged.findings) == len(first.findings) + len(second.findings)

    single = merge_reports([first])
    assert single.findings[0].message == first.findings[0].message


def test_markdown_shows_viewport_column() -> None:
    page = _page(viewport_width=1280, viewport_height=720)
    report = ExploreReport(start_url="http://box:8780/", pages=[page], findings=[])

    markdown = report_to_markdown(report, "advice")

    assert "| Viewport |" in markdown
    assert "| 1280x720 |" in markdown


def test_request_failure_text_skips_aborted_requests() -> None:
    assert request_failure_text("GET", "http://box/tile.png", "net::ERR_ABORTED") is None
    assert request_failure_text("GET", "http://box/tile.png", None) == "GET http://box/tile.png :: failed"
    assert (
        request_failure_text("GET", "http://box/x", "net::ERR_CONNECTION_REFUSED")
        == "GET http://box/x :: net::ERR_CONNECTION_REFUSED"
    )


def test_measure_js_names_hidden_controls_by_text_content() -> None:
    assert "textContent" in MEASURE_JS
    assert "aria-labelledby" in MEASURE_JS


def test_click_timeout_is_a_warning_not_an_app_error() -> None:
    page = _page(
        clicks=[
            ClickReport(
                label="Switch profile",
                control="button",
                url_after="http://box:8780/home",
                url_changed=False,
                text_changed=False,
                failure="click failed: Timeout 3000ms exceeded",
            )
        ]
    )

    findings = findings_from_pages([page])

    assert [(f.severity, f.kind) for f in findings] == [("warn", "click-failed")]
    assert "after clicking 'Switch profile'" in findings[0].message


def test_safe_clicks_include_buttons_but_never_side_effect_labels() -> None:
    assert "button" in SAFE_CLICK_SELECTOR
    assert '[role="button"]' in SAFE_CLICK_SELECTOR
    for label in ("Show all languages", "Connection & Storage", "Starred", "Recordings", "TV Tuner Admin"):
        assert UNSAFE_CLICK_PATTERN.search(label) is None, label
    for label in ("Record series", "Delete recording", "Start scan", "Sign out", "Play", "Star", "Save changes"):
        assert UNSAFE_CLICK_PATTERN.search(label) is not None, label


def test_markdown_includes_screenshots_when_present() -> None:
    page = _page(screenshot="/tmp/out/20261221/screens/page-01.png")
    report = ExploreReport(start_url="http://box:8780/", pages=[page], findings=[])

    markdown = report_to_markdown(report, "advice")

    assert "## Screenshots" in markdown
    assert "![Home](screens/page-01.png)" in markdown


def test_compare_reports_lists_new_and_fixed_findings_and_pages() -> None:
    old = {
        "pages": [{"url": "http://box:8780/home"}, {"url": "http://box:8780/old"}],
        "findings": [
            {"severity": "error", "kind": "http-status", "url": "http://box:8780/a", "message": "HTTP 500"},
            {"severity": "warn", "kind": "slow-load", "url": "http://box:8780/home", "message": "load took 4000 ms"},
            {"severity": "error", "kind": "page-error", "url": "http://box:8780/old", "message": "not visited again"},
        ],
    }
    new = {
        "pages": [{"url": "http://box:8780/home"}, {"url": "http://box:8780/new"}],
        "findings": [
            {"severity": "warn", "kind": "slow-load", "url": "http://box:8780/home", "message": "load took 3500 ms"},
            {"severity": "error", "kind": "http-status", "url": "http://box:8780/a", "message": "HTTP 500"},
            {"severity": "error", "kind": "console-error", "url": "http://box:8780/new", "message": "boom"},
        ],
    }

    diff = compare_reports(old, new)

    assert [item["kind"] for item in diff["new_findings"]] == ["console-error"]
    assert diff["fixed_findings"] == []
    assert diff["new_pages"] == ["http://box:8780/new"]
    assert diff["gone_pages"] == ["http://box:8780/old"]
    assert diff["new_error_count"] == 1
