from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import re
from pathlib import Path
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from .config import AppConfig
from .llm import ModelRouter

MAX_TEXT_SAMPLE = 300
MAX_ERROR_TEXT = 300
MAX_LINKS = 80

SKIP_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".pdf", ".zip", ".gz", ".mp3", ".mp4", ".m3u8", ".ts", ".m4a",
    ".css", ".js", ".map", ".woff", ".woff2", ".ttf",
    ".json", ".xml", ".csv", ".txt", ".webmanifest", ".wasm",
}
UNSAFE_WORDS = ("logout", "signout", "sign-out", "delete", "remove", "reset", "drop")
# Controls that only change what is shown, never what the box does.
SAFE_CLICK_SELECTOR = '[role="tab"], summary, [aria-expanded], button, [role="button"]'
# A button whose label names a side effect (a recording, a save, a setting
# change, a sign-out) is never pressed: this box is a live TV server. The list
# follows `DESTRUCTIVE` in `frontend/e2e/explore/crawl.mjs`, plus words that
# would tune, play or subscribe something.
UNSAFE_CLICK_PATTERN = re.compile(
    r"\b(?:delete|remove|clear|reset|erase|purge|uninstall|record|sweep|refresh|"
    r"rescan|scan|install|restart|stop|start|update|save|unstar|unsubscribe|"
    r"sign out|log out|log in|sign in|turn off|turn on|power|reboot|shutdown|"
    r"transcribe|organize|repair|cancel|tune|subscribe|follow|star|play|watch|"
    r"download|capture|edit|rename|add|create|upload|send|submit|apply|enable|"
    r"disable|pair|forget|logout|signout)\b",
    re.IGNORECASE,
)
# Internal LAN endpoints (proxy, IPC) are not app screens.
SKIP_PATH_PREFIXES = ("/__lan/",)

MEASURE_JS = """
() => {
  const links = Array.from(document.querySelectorAll('a[href]'))
    .map((a) => a.href)
    .slice(0, 200);
  const buttons = Array.from(
    document.querySelectorAll('button, [role="button"], input[type="button"], input[type="submit"]')
  );
  const unnamed = buttons.filter((b) => {
    // Use textContent: hidden controls have text but innerText is empty.
    const text = (b.textContent || b.value || '').trim();
    const labelledby = (b.getAttribute('aria-labelledby') || '')
      .split(/\\s+/)
      .filter(Boolean)
      .map((id) => {
        const el = document.getElementById(id);
        return el ? (el.textContent || '').trim() : '';
      })
      .join(' ')
      .trim();
    return !text && !labelledby && !b.getAttribute('aria-label') && !b.getAttribute('title');
  }).length;
  const images = Array.from(document.images || []);
  const noAlt = images.filter((img) => !img.hasAttribute('alt')).length;
  const text = (document.body && document.body.innerText ? document.body.innerText : '').trim();
  return {
    links,
    buttons: buttons.length,
    unnamedButtons: unnamed,
    images: images.length,
    imagesWithoutAlt: noAlt,
    overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
    scrollHeight: document.documentElement.scrollHeight,
    viewportWidth: window.innerWidth,
    viewportHeight: window.innerHeight,
    textSample: text.slice(0, 400),
    title: document.title || '',
  };
}
"""

CONTENT_BOX_JS = """
(selector) => {
  const el = document.querySelector(selector);
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return {
    x: Math.round(r.left),
    y: Math.round(r.top),
    width: Math.round(r.width),
    height: Math.round(r.height),
    right: Math.round(r.right),
    bottom: Math.round(r.bottom),
  };
}
"""


@dataclass(slots=True)
class ClickReport:
    label: str
    control: str
    url_after: str
    url_changed: bool
    text_changed: bool
    errors: list[str] = field(default_factory=list)
    failed_requests: list[str] = field(default_factory=list)
    failure: str | None = None


@dataclass(slots=True)
class PageReport:
    url: str
    final_url: str
    status: int | None
    title: str
    load_ms: int
    console_errors: list[str]
    page_errors: list[str]
    failed_requests: list[str]
    links_found: int
    buttons: int
    unnamed_buttons: int
    images: int
    images_without_alt: int
    overflow_x: bool
    text_sample: str
    screenshot: str | None = None
    clicks: list[ClickReport] = field(default_factory=list)
    scroll_height: int = 0
    viewport_width: int = 0
    viewport_height: int = 0
    content_selector: str | None = None
    content_box: dict[str, int] | None = None


@dataclass(slots=True)
class Finding:
    severity: str
    kind: str
    url: str
    message: str


@dataclass(slots=True)
class ExploreReport:
    start_url: str
    pages: list[PageReport]
    findings: list[Finding]
    skipped_links: int = 0


def parse_viewport(text: str) -> tuple[int, int]:
    parts = text.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Viewport must look like 1280x720 (got '{text}')")
    width, height = int(parts[0]), int(parts[1])
    if width < 200 or height < 200:
        raise ValueError(f"Viewport is too small: {text}")
    return width, height


def normalize_url(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def same_origin(first: str, second: str) -> bool:
    a = urlsplit(first)
    b = urlsplit(second)
    return (a.scheme.lower(), a.netloc.lower()) == (b.scheme.lower(), b.netloc.lower())


def should_visit(url: str, start_url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"}:
        return False
    if not same_origin(url, start_url):
        return False
    path = parts.path.lower()
    if path.startswith(SKIP_PATH_PREFIXES):
        return False
    if any(path.endswith(suffix) for suffix in SKIP_SUFFIXES):
        return False
    if any(word in path or word in parts.query.lower() for word in UNSAFE_WORDS):
        return False
    return True


def request_failure_text(method: str, url: str, failure: str | None) -> str | None:
    """Text for a failed browser request. Aborted requests are normal cancels."""
    if failure and "ERR_ABORTED" in failure.upper():
        return None
    return f"{method} {url} :: {_clip(failure or 'failed')}"


def _clip(text: str, max_chars: int = MAX_ERROR_TEXT) -> str:
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[:max_chars].rstrip() + "..."


def findings_from_pages(pages: list[PageReport]) -> list[Finding]:
    findings: list[Finding] = []
    for page in pages:
        for text in page.console_errors[:5]:
            findings.append(Finding("error", "console-error", page.url, _clip(text)))
        for text in page.page_errors[:5]:
            findings.append(Finding("error", "page-error", page.url, _clip(text)))
        for text in page.failed_requests[:5]:
            findings.append(Finding("warn", "failed-request", page.url, _clip(text)))
        if page.status is not None and page.status >= 400:
            findings.append(Finding("error", "http-status", page.url, f"HTTP {page.status}"))
        if page.load_ms > 3000:
            findings.append(Finding("warn", "slow-load", page.url, f"load took {page.load_ms} ms"))
        if page.unnamed_buttons > 0:
            findings.append(
                Finding(
                    "warn",
                    "a11y-button-name",
                    page.url,
                    f"{page.unnamed_buttons} button(s) have no visible name, aria-label or title",
                )
            )
        if page.images_without_alt > 0:
            findings.append(
                Finding(
                    "warn",
                    "a11y-image-alt",
                    page.url,
                    f"{page.images_without_alt} image(s) have no alt text",
                )
            )
        if page.overflow_x:
            message = (
                f"page scrolls sideways at the {page.viewport_width} px viewport"
                if page.viewport_width
                else "page scrolls sideways at this viewport"
            )
            findings.append(Finding("warn", "layout-overflow-x", page.url, message))
        if not page.title.strip():
            findings.append(Finding("warn", "missing-title", page.url, "page has no title"))
        if len(page.text_sample.strip()) < 20:
            findings.append(
                Finding("warn", "thin-content", page.url, "page has almost no visible text")
            )
        if page.scroll_height and page.viewport_height and page.scroll_height > page.viewport_height + 16:
            findings.append(
                Finding(
                    "warn",
                    "layout-scrolls-y",
                    page.url,
                    f"page is {page.scroll_height} px tall in a {page.viewport_height} px viewport; "
                    "content below the fold needs scrolling",
                )
            )
        if page.content_selector:
            box = page.content_box
            if not box:
                findings.append(
                    Finding(
                        "warn",
                        "content-missing",
                        page.url,
                        f"content selector '{page.content_selector}' matched no element"
                        + (
                            f" in a {page.viewport_width}x{page.viewport_height} viewport"
                            if page.viewport_width and page.viewport_height
                            else ""
                        ),
                    )
                )
            else:
                vw = page.viewport_width or 0
                vh = page.viewport_height or 0
                width = int(box.get("width", 0))
                height = int(box.get("height", 0))
                right = int(box.get("right", box.get("x", 0)))
                bottom = int(box.get("bottom", box.get("y", 0)))
                if vw and vh:
                    edges: list[str] = []
                    if right > vw + 2:
                        edges.append(f"{right - vw} px past the right edge")
                    if bottom > vh + 2:
                        edges.append(f"{bottom - vh} px below the bottom edge")
                    if edges:
                        findings.append(
                            Finding(
                                "warn",
                                "content-overflow",
                                page.url,
                                f"content '{page.content_selector}' is {width}x{height} at "
                                f"({box.get('x', 0)},{box.get('y', 0)}) in a {vw}x{vh} viewport; "
                                f"it extends {' and '.join(edges)}",
                            )
                        )
                    coverage = (width * height) / (vw * vh)
                    if coverage < 0.5:
                        findings.append(
                            Finding(
                                "warn",
                                "content-underuse",
                                page.url,
                                f"content '{page.content_selector}' covers {coverage:.0%} "
                                f"of the {vw}x{vh} viewport",
                            )
                        )
        for click in page.clicks:
            if click.failure:
                findings.append(
                    Finding(
                        "warn",
                        "click-failed",
                        page.url,
                        f"after clicking '{click.label}': {_clip(click.failure)}",
                    )
                )
            for error in click.errors[:3]:
                findings.append(
                    Finding(
                        "error",
                        "click-error",
                        page.url,
                        f"after clicking '{click.label}': {_clip(error)}",
                    )
                )
            for request in click.failed_requests[:3]:
                findings.append(
                    Finding(
                        "warn",
                        "click-failed-request",
                        page.url,
                        f"after clicking '{click.label}': {_clip(request)}",
                    )
                )
    return findings


def _click_safe_controls(
    page: Any,
    max_clicks: int,
    settle_ms: int,
    console_errors: list[str],
    page_errors: list[str],
    failed_requests: list[str],
) -> list[ClickReport]:
    """Click tabs and expandable controls once each. Stop if the page navigates."""
    results: list[ClickReport] = []
    seen_labels: set[str] = set()
    controls = page.locator(SAFE_CLICK_SELECTOR)
    try:
        total = controls.count()
    except Exception:  # noqa: BLE001
        return results
    for index in range(total):
        if len(results) >= max_clicks:
            break
        item = controls.nth(index)
        try:
            if not item.is_visible():
                continue
            label = (
                item.get_attribute("aria-label")
                or item.inner_text()
                or item.get_attribute("title")
                or ""
            ).strip()
            tag = item.evaluate("el => el.tagName.toLowerCase()")
            haspopup = (item.get_attribute("aria-haspopup") or "").strip().lower()
        except Exception:  # noqa: BLE001
            continue
        # Dialog and menu triggers can open modals; leave them alone.
        if haspopup and haspopup != "false":
            continue
        clean_label = _clip(label, 60) or "(no label)"
        lowered = clean_label.lower()
        if (
            any(word in lowered for word in UNSAFE_WORDS)
            or UNSAFE_CLICK_PATTERN.search(clean_label)
            or lowered.startswith("unlabeled")
        ):
            continue
        if clean_label in seen_labels:
            continue
        seen_labels.add(clean_label)

        before_console = len(console_errors)
        before_page_errors = len(page_errors)
        before_failed = len(failed_requests)
        try:
            before = page.evaluate(MEASURE_JS) or {}
            before_url = page.url
            item.click(timeout=3000)
            page.wait_for_timeout(settle_ms)
            after = page.evaluate(MEASURE_JS) or {}
            after_url = page.url
        except Exception as exc:  # noqa: BLE001
            results.append(
                ClickReport(
                    label=clean_label,
                    control=str(tag),
                    url_after=page.url,
                    url_changed=False,
                    text_changed=False,
                    failure=_clip(f"click failed: {exc}", 160),
                )
            )
            continue

        new_errors = [
            *console_errors[before_console:],
            *page_errors[before_page_errors:],
        ][:5]
        new_failed = failed_requests[before_failed:][:5]
        url_changed = normalize_url(str(after_url)) != normalize_url(str(before_url))
        text_changed = (
            str(after.get("textSample", "")) != str(before.get("textSample", ""))
            or int(after.get("buttons", 0) or 0) != int(before.get("buttons", 0) or 0)
        )
        results.append(
            ClickReport(
                label=clean_label,
                control=str(tag),
                url_after=normalize_url(str(after_url)),
                url_changed=url_changed,
                text_changed=text_changed,
                errors=new_errors,
                failed_requests=new_failed,
            )
        )
        if url_changed:
            break
    return results


def explore_site(
    start_url: str,
    *,
    max_pages: int = 12,
    max_depth: int = 2,
    settle_ms: int = 1000,
    timeout_ms: int = 15000,
    viewport: tuple[int, int] = (1280, 720),
    screenshot_dir: Path | str | None = None,
    click_controls: bool = False,
    clicks_per_page: int = 3,
    content_selector: str | None = None,
    screenshot_prefix: str = "page",
) -> ExploreReport:
    """Open the start URL and follow same-origin links. Never clicks buttons."""
    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise RuntimeError(
            "Playwright is not installed. Run: pip install playwright && playwright install chromium"
        ) from exc

    start = normalize_url(start_url)
    queue: list[tuple[str, int]] = [(start, 0)]
    seen: set[str] = {start}
    pages: list[PageReport] = []
    skipped_links = 0
    shots = Path(screenshot_dir) if screenshot_dir else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]})
        try:
            while queue and len(pages) < max_pages:
                url, depth = queue.pop(0)
                page = context.new_page()
                console_errors: list[str] = []
                page_errors: list[str] = []
                failed_requests: list[str] = []

                page.on(
                    "console",
                    lambda message: console_errors.append(_clip(message.text))
                    if message.type == "error"
                    else None,
                )
                page.on("pageerror", lambda error: page_errors.append(_clip(error)))
                page.on(
                    "response",
                    lambda response: failed_requests.append(
                        f"HTTP {response.status} {response.url}"
                    )
                    if response.status >= 400
                    else None,
                )
                def on_request_failed(request: Any) -> None:
                    text = request_failure_text(
                        request.method, request.url, request.failure
                    )
                    if text:
                        failed_requests.append(text)

                page.on("requestfailed", on_request_failed)

                status: int | None = None
                metrics: dict[str, Any] = {}
                error_text = ""
                started = time.monotonic()
                try:
                    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                    status = response.status if response is not None else None
                    page.wait_for_timeout(settle_ms)
                    metrics = page.evaluate(MEASURE_JS) or {}
                except PlaywrightTimeoutError:
                    error_text = f"page did not finish loading in {timeout_ms} ms"
                    page_errors.append(error_text)
                except PlaywrightError as exc:
                    error_text = _clip(str(exc))
                    page_errors.append(error_text)
                load_ms = int((time.monotonic() - started) * 1000)

                shot_path: str | None = None
                if shots and not error_text:
                    try:
                        target = shots / f"{screenshot_prefix}-{len(pages) + 1:02d}.png"
                        page.screenshot(path=str(target), full_page=False)
                        shot_path = str(target)
                    except PlaywrightError:
                        shot_path = None

                links = metrics.get("links") if isinstance(metrics.get("links"), list) else []
                page_links = [str(link) for link in links if isinstance(link, str)]
                content_box: dict[str, int] | None = None
                if content_selector and not error_text:
                    try:
                        box = page.evaluate(CONTENT_BOX_JS, content_selector)
                        if isinstance(box, dict):
                            content_box = {str(k): int(v) for k, v in box.items()}
                    except Exception:  # noqa: BLE001
                        content_box = None
                clicks: list[ClickReport] = []
                if click_controls and not error_text:
                    clicks = _click_safe_controls(
                        page,
                        clicks_per_page,
                        settle_ms,
                        console_errors,
                        page_errors,
                        failed_requests,
                    )
                report = PageReport(
                    url=url,
                    final_url=normalize_url(page.url),
                    status=status,
                    title=str(metrics.get("title", "") or ""),
                    load_ms=load_ms,
                    console_errors=console_errors[:5],
                    page_errors=page_errors[:5],
                    failed_requests=failed_requests[:5],
                    links_found=len(page_links),
                    buttons=int(metrics.get("buttons", 0) or 0),
                    unnamed_buttons=int(metrics.get("unnamedButtons", 0) or 0),
                    images=int(metrics.get("images", 0) or 0),
                    images_without_alt=int(metrics.get("imagesWithoutAlt", 0) or 0),
                    overflow_x=bool(metrics.get("overflowX", False)),
                    text_sample=_clip(str(metrics.get("textSample", "") or ""), MAX_TEXT_SAMPLE),
                    screenshot=shot_path,
                    clicks=clicks,
                    scroll_height=int(metrics.get("scrollHeight", 0) or 0),
                    viewport_width=int(metrics.get("viewportWidth", 0) or 0),
                    viewport_height=int(metrics.get("viewportHeight", 0) or 0),
                    content_selector=content_selector,
                    content_box=content_box,
                )
                pages.append(report)
                page.close()

                if depth < max_depth:
                    for link in page_links[:MAX_LINKS]:
                        candidate = normalize_url(link)
                        if candidate in seen:
                            continue
                        if not should_visit(candidate, start):
                            skipped_links += 1
                            continue
                        seen.add(candidate)
                        if len(seen) <= max_pages * 3:
                            queue.append((candidate, depth + 1))
        finally:
            context.close()
            browser.close()

    return ExploreReport(
        start_url=start,
        pages=pages,
        findings=findings_from_pages(pages),
        skipped_links=skipped_links,
    )


def merge_reports(reports: list[ExploreReport]) -> ExploreReport:
    """Merge crawl results from several viewports into one report."""
    if not reports:
        raise ValueError("No reports to merge")
    pages: list[PageReport] = []
    findings: list[Finding] = []
    skipped = 0
    multiple = len(reports) > 1
    for report in reports:
        pages.extend(report.pages)
        skipped += report.skipped_links
        label = ""
        if report.pages:
            first = report.pages[0]
            if first.viewport_width and first.viewport_height:
                label = f"{first.viewport_width}x{first.viewport_height}"
        for finding in report.findings:
            message = finding.message
            if multiple and label:
                message = f"{message} (at {label})"
            findings.append(Finding(finding.severity, finding.kind, finding.url, message))
    return ExploreReport(
        start_url=reports[0].start_url,
        pages=pages,
        findings=findings,
        skipped_links=skipped,
    )


def _facts_text(report: ExploreReport, max_chars: int = 24000) -> str:
    lines: list[str] = [
        f"Start URL: {report.start_url}",
        f"Pages visited: {len(report.pages)}",
        "",
        "Findings:",
    ]
    if report.findings:
        for finding in report.findings[:60]:
            lines.append(
                f"- [{finding.severity}] {finding.kind} {finding.url}: {finding.message}"
            )
    else:
        lines.append("- none")
    lines.append("")
    lines.append("Pages:")
    for page in report.pages:
        lines.append(
            json.dumps(
                {
                    "url": page.url,
                    "status": page.status,
                    "title": page.title,
                    "load_ms": page.load_ms,
                    "buttons": page.buttons,
                    "unnamed_buttons": page.unnamed_buttons,
                    "images_without_alt": page.images_without_alt,
                    "overflow_x": page.overflow_x,
                    "scroll_height": page.scroll_height,
                    "viewport_width": page.viewport_width,
                    "viewport_height": page.viewport_height,
                    "content_selector": page.content_selector,
                    "content_box": page.content_box,
                    "text": page.text_sample[:160],
                    "clicks": [
                        {
                            "label": click.label,
                            "control": click.control,
                            "url_changed": click.url_changed,
                            "text_changed": click.text_changed,
                            "errors": click.errors,
                            "failure": click.failure,
                        }
                        for click in page.clicks
                    ],
                },
                ensure_ascii=False,
            )
        )
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n... (truncated)"
    return text


def recommend_explore(
    config: AppConfig,
    report: ExploreReport,
    *,
    router: ModelRouter | None = None,
) -> str:
    """Ask the explorer model for UI and functionality recommendations from the crawl facts."""
    facts = _facts_text(report)
    prompt = (
        "Role: explorer\n"
        "You are an exploratory GUI tester for a web app. A headless Chromium browser\n"
        "walked same-origin pages, measured the DOM, and recorded console errors, page errors,\n"
        "failed requests, timings, layout overflow and accessibility gaps. The browser did not\n"
        "click action buttons; when click results are listed, they came from tabs, summary/details,\n"
        "aria-expanded controls and safe buttons whose label has no side effects. Read the facts\n"
        "below and recommend improvements to the app.\n\n"
        "Rules:\n"
        "- Base every point on the facts. Do not invent pages, errors or numbers.\n"
        "- Give at most 5 items, most important first.\n"
        "- For each item give: Problem (with the page and finding), Recommendation,\n"
        "  and Area (UI, navigation, accessibility, performance, content, or reliability).\n"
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


def report_to_markdown(report: ExploreReport, recommendations: str) -> str:
    lines = [
        "# Exploratory browser report",
        "",
        f"- Start URL: {report.start_url}",
        f"- Pages visited: {len(report.pages)}",
        f"- Findings: {len(report.findings)} "
        f"({sum(1 for f in report.findings if f.severity == 'error')} error, "
        f"{sum(1 for f in report.findings if f.severity == 'warn')} warn)",
        "",
        "## Pages",
        "",
        "| URL | Status | Title | Load ms | Buttons | Unnamed buttons | Images no alt | Overflow X | Clicks | Page height | Viewport |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for page in report.pages:
        title = page.title.replace("|", "/")[:60]
        viewport = (
            f"{page.viewport_width}x{page.viewport_height}"
            if page.viewport_width and page.viewport_height
            else "-"
        )
        lines.append(
            f"| {page.url} | {page.status if page.status is not None else 'failed'} | {title} | "
            f"{page.load_ms} | {page.buttons} | {page.unnamed_buttons} | "
            f"{page.images_without_alt} | {page.overflow_x} | {len(page.clicks)} | "
            f"{page.scroll_height} | {viewport} |"
        )
    lines.extend(["", "## Findings", ""])
    if report.findings:
        for finding in report.findings:
            lines.append(
                f"- **{finding.severity}** `{finding.kind}` {finding.url}: {finding.message}"
            )
    else:
        lines.append("- none")
    shots = [page for page in report.pages if page.screenshot]
    if shots:
        lines.extend(["", "## Screenshots", ""])
        for page in shots:
            name = Path(page.screenshot or "").name
            label = (
                f" ({page.viewport_width}x{page.viewport_height})"
                if page.viewport_width and page.viewport_height
                else ""
            )
            lines.append(f"### {page.url}{label}")
            lines.append("")
            lines.append(f"![{page.title or page.url}](screens/{name})")
            lines.append("")
    lines.extend(["", "## Recommendations", "", recommendations or "- none", ""])
    return "\n".join(lines)


def report_to_dict(report: ExploreReport, recommendations: str) -> dict[str, Any]:
    return {
        "start_url": report.start_url,
        "pages": [asdict(page) for page in report.pages],
        "findings": [asdict(finding) for finding in report.findings],
        "skipped_links": report.skipped_links,
        "recommendations": recommendations,
    }


def _finding_key(item: dict[str, Any]) -> tuple[str, str, str]:
    kind = str(item.get("kind", ""))
    url = str(item.get("url", ""))
    # Load times change every run; compare slow-load by page only.
    message = "" if kind == "slow-load" else str(item.get("message", ""))
    return (kind, url, message)


def compare_reports(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    """Diff two report dicts: new findings, fixed findings, and page changes."""
    old_findings = [item for item in old.get("findings", []) if isinstance(item, dict)]
    new_findings = [item for item in new.get("findings", []) if isinstance(item, dict)]
    old_keys = {_finding_key(item) for item in old_findings}
    new_keys = {_finding_key(item) for item in new_findings}
    appeared = [item for item in new_findings if _finding_key(item) not in old_keys]

    old_pages = {
        str(page.get("url", "")) for page in old.get("pages", []) if isinstance(page, dict)
    }
    new_pages = {
        str(page.get("url", "")) for page in new.get("pages", []) if isinstance(page, dict)
    }
    # Only call a finding fixed when its page was visited again in the new run.
    fixed = [
        item
        for item in old_findings
        if _finding_key(item) not in new_keys and str(item.get("url", "")) in new_pages
    ]
    return {
        "new_findings": appeared,
        "fixed_findings": fixed,
        "new_pages": sorted(new_pages - old_pages),
        "gone_pages": sorted(old_pages - new_pages),
        "new_error_count": sum(1 for item in appeared if item.get("severity") == "error"),
    }
