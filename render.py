"""HTML rendering shared by every command: Jinja2 templates -> Playwright Chromium -> PNG."""

from __future__ import annotations

import base64
import time
from asyncio import Lock, Semaphore
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final, Literal
from uuid import uuid4

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from playwright.async_api import (
    Browser,
    BrowserContext,
    Playwright,
    Route,
    async_playwright,
)
from playwright.async_api import Error as PlaywrightError

_ROOT: Final = Path(__file__).resolve().parent
TEMPLATE_DIR: Final = _ROOT / "templates"
RESOURCE_DIR: Final = _ROOT / "resource"

DEVICE_SCALE_FACTOR: Final = 2
FOOTER_TEXT: Final = "Designed by 开发猫"
# Every chrome around the table (page padding + card padding + borders), in CSS px.
PAGE_CHROME_WIDTH: Final = 92
MIN_PAGE_WIDTH: Final = 640

# Pages are served from a fake origin so fonts load same-origin without file:// CORS issues,
# and any other request (remote images, trackers in user text, ...) is aborted.
_ORIGIN: Final = "http://vrpspdouchong.render"
_FONT_FILES: Final = frozenset(path.name for path in RESOURCE_DIR.glob("*.ttf"))
_RENDER_TIMEOUT_MS: Final = 30_000
_MAX_CONCURRENT_PAGES: Final = 2

Align = Literal["left", "center", "right"]

_env = Environment(
    loader=FileSystemLoader(TEMPLATE_DIR),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
    trim_blocks=True,
    lstrip_blocks=True,
)


class RenderError(RuntimeError):
    """Chromium could not produce an image."""


def timestamp_format(timestamp: int, format_str: str) -> str:
    return time.strftime(format_str, time.localtime(timestamp))


def now_text() -> str:
    return timestamp_format(int(time.time()), "%Y-%m-%d %H:%M:%S")


# ------------------------------------------------------------------ view models
@dataclass(frozen=True, slots=True)
class Column:
    label: str
    width: int
    align: Align = "right"
    # Extra CSS class shared by the header and every cell of this column.
    kind: str = ""


@dataclass(frozen=True, slots=True)
class Cell:
    text: str
    # Semantic tone mapped to CSS: live / idle / up / down / strong / muted.
    tone: str = ""


@dataclass(frozen=True, slots=True)
class Stat:
    label: str
    value: str
    tone: str = ""


@dataclass(frozen=True, slots=True)
class StatGroup:
    """One overview tile; several stats make a breakdown tile."""

    title: str
    stats: tuple[Stat, ...]
    primary: bool = False


@dataclass(frozen=True, slots=True)
class TablePage:
    title: str
    columns: tuple[Column, ...]
    rows: Sequence[Sequence[Cell]]
    total_row: tuple[str, ...] | None = None
    tag: str = ""
    meta: tuple[str, ...] = ()
    overview: tuple[StatGroup, ...] = ()
    # Show a rank badge in front of the first cell (ranking boards only).
    ranked: bool = False
    empty_text: str = "（无记录）"
    rendered_at: str = field(default_factory=now_text)

    def __post_init__(self) -> None:
        width = len(self.columns)
        if any(len(row) != width for row in self.rows):
            raise ValueError(f"{self.title}: 行单元格数量与列数不一致")
        if self.total_row is not None and len(self.total_row) != width:
            raise ValueError(f"{self.title}: 合计行单元格数量与列数不一致")

    @property
    def headers(self) -> tuple[str, ...]:
        return tuple(column.label for column in self.columns)

    @property
    def table_width(self) -> int:
        return sum(column.width for column in self.columns)

    @property
    def width(self) -> int:
        return max(MIN_PAGE_WIDTH, self.table_width + PAGE_CHROME_WIDTH)


def cells(*values: str) -> list[Cell]:
    return [Cell(value) for value in values]


def format_concurrency(value: float | str | None) -> str:
    """Keep the integer display, distinguishing absent observations from zero."""
    if value is None:
        return "-"
    try:
        return str(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return "-"


def signed_tone(value: float) -> str:
    if value > 0:
        return "up"
    if value < 0:
        return "down"
    return ""


# ------------------------------------------------------------------ HTML building
def render_template(name: str, **context: object) -> str:
    return _env.get_template(name).render(footer_text=FOOTER_TEXT, **context)


def build_table_html(page: TablePage) -> str:
    return render_template("table.html", page=page, rendered_at=page.rendered_at)


@dataclass(frozen=True, slots=True)
class CardPage:
    """A narrow summary card made of titled stat grids."""

    title: str
    sections: tuple[StatGroup, ...]
    tag: str = ""
    meta: tuple[str, ...] = ()
    width: int = 560
    rendered_at: str = field(default_factory=now_text)


def build_card_html(card: CardPage) -> str:
    return render_template(
        "card.html",
        title=card.title,
        tag=card.tag,
        meta=card.meta,
        sections=card.sections,
        rendered_at=card.rendered_at,
    )


# ------------------------------------------------------------------ Chromium
class _Chromium:
    def __init__(self) -> None:
        self._lock = Lock()
        self._pages = Semaphore(_MAX_CONCURRENT_PAGES)
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._documents: dict[str, str] = {}

    async def _ensure_context(self) -> BrowserContext:
        async with self._lock:
            if self._context is not None and self._browser is not None and self._browser.is_connected():
                return self._context
            await self._close_unlocked()
            try:
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch()
                self._context = await self._browser.new_context(device_scale_factor=DEVICE_SCALE_FACTOR)
                await self._context.route("**/*", self._serve)
            except PlaywrightError as error:
                await self._close_unlocked()
                raise RenderError(
                    f"无法启动 Chromium，请在 Bot 环境执行 `playwright install chromium`：{error.message}"
                ) from error
            return self._context

    async def _serve(self, route: Route) -> None:
        url = route.request.url
        if url.startswith(f"{_ORIGIN}/fonts/"):
            name = url.removeprefix(f"{_ORIGIN}/fonts/")
            if name in _FONT_FILES:
                await route.fulfill(path=RESOURCE_DIR / name, content_type="font/ttf")
                return
        elif url.startswith(f"{_ORIGIN}/page/"):
            html = self._documents.get(url.removeprefix(f"{_ORIGIN}/page/"))
            if html is not None:
                await route.fulfill(body=html, content_type="text/html; charset=utf-8")
                return
        await route.abort()

    async def screenshot(self, html: str, *, width: int) -> bytes:
        context = await self._ensure_context()
        token = uuid4().hex
        async with self._pages:
            self._documents[token] = html
            page = None
            try:
                page = await context.new_page()
                page.set_default_timeout(_RENDER_TIMEOUT_MS)
                await page.set_viewport_size({"width": width, "height": 200})
                await page.goto(f"{_ORIGIN}/page/{token}", wait_until="load")
                await page.evaluate("document.fonts.ready.then(() => true)")
                return await page.screenshot(full_page=True, type="png", animations="disabled")
            except PlaywrightError as error:
                raise RenderError(f"页面截图失败：{error.message}") from error
            finally:
                self._documents.pop(token, None)
                if page is not None:
                    await page.close()

    async def _close_unlocked(self) -> None:
        context, browser, playwright = self._context, self._browser, self._playwright
        self._context = self._browser = self._playwright = None
        for closer in (
            context.close if context is not None else None,
            browser.close if browser is not None else None,
            playwright.stop if playwright is not None else None,
        ):
            if closer is None:
                continue
            try:
                await closer()
            except PlaywrightError:
                continue

    async def close(self) -> None:
        async with self._lock:
            await self._close_unlocked()


_chromium = _Chromium()


async def html_to_png(html: str, *, width: int) -> bytes:
    return await _chromium.screenshot(html, width=width)


async def html_to_base64(html: str, *, width: int) -> str:
    return base64.b64encode(await html_to_png(html, width=width)).decode("ascii")


async def render_table(page: TablePage) -> str:
    """Render one table page and return the PNG as base64."""
    return await html_to_base64(build_table_html(page), width=page.width)


async def render_card(card: CardPage) -> str:
    """Render one summary card and return the PNG as base64."""
    return await html_to_base64(build_card_html(card), width=card.width)


async def close_browser() -> None:
    await _chromium.close()
