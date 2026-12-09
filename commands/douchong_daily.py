from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Final

import anyio
import httpx

from ..api_client import create_client
from ..api_client import get as api_get
from ..render import Cell, Column, Stat, StatGroup, TablePage, render_table

DAILY_HEADERS: Final = ("主播名称", "舰长", "SC", "礼物", "总计")
_DAILY_COLUMNS: Final = (
    Column("主播名称", 240, "left", "name"),
    Column("舰长", 110),
    Column("SC", 110),
    Column("礼物", 110),
    Column("总计", 120, kind="total"),
)
_DAY_RE: Final = re.compile(r"^(\d{4})(\d{2})(\d{2})$")


@dataclass(frozen=True, slots=True)
class DailyGiftRow:
    """One room's gift totals for one calendar day."""

    room_id: str
    anchor_name: str
    guard: float
    super_chat: float
    gift: float
    total: float


def normalize_day_arg(raw: str) -> str | None:
    """Return a valid YYYYMMDD argument, or None for a non-day argument."""
    text = raw.strip()
    match = _DAY_RE.fullmatch(text)
    if match is None:
        return None
    year, month, day = (int(part) for part in match.groups())
    if not 1 <= month <= 12:
        return None
    try:
        date(year, month, day)
    except ValueError:
        return None
    return text


def _to_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _room_id(room: Mapping[str, Any]) -> str:
    return str(room.get("room_id") or "").strip()


def _room_list(payload: Any) -> list[dict[str, Any]]:
    items = payload if isinstance(payload, list) else payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise TypeError("接口返回异常：/gift 不是房间列表")
    return [item for item in items if isinstance(item, dict) and _room_id(item)]


def _attention_items(payload: Any) -> list[dict[str, Any]]:
    items = payload.get("attention") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        return []
    return [item for item in items if isinstance(item, dict)]


def build_daily_row(
    room: Mapping[str, Any],
    payload: Any,
    day_code: str,
) -> DailyGiftRow | None:
    """Parse the attention response row matching ``day_code``."""
    record = next(
        (item for item in _attention_items(payload) if str(item.get("date") or "") == day_code),
        None,
    )
    room_id = _room_id(room)
    if record is None or not room_id:
        return None

    guard = _to_float(record.get("guard"))
    super_chat = _to_float(record.get("super_chat"))
    gift = _to_float(record.get("gift"))
    return DailyGiftRow(
        room_id=room_id,
        anchor_name=str(room.get("anchor_name") or room_id),
        guard=guard,
        super_chat=super_chat,
        gift=gift,
        total=guard + super_chat + gift,
    )


async def _fetch_daily_row(
    client: httpx.AsyncClient,
    api_base: str,
    room: dict[str, Any],
    day_code: str,
    limiter: anyio.CapacityLimiter,
) -> DailyGiftRow | None:
    async with limiter:
        response = await api_get(client, f"{api_base}/attention", params={"room_id": _room_id(room)})
    return build_daily_row(room, response.json(), day_code)


async def fetch_daily_data(
    client: httpx.AsyncClient,
    api_base: str,
    day_code: str,
) -> list[DailyGiftRow]:
    """Traverse /gift?light=1 and collect matching /attention records for one day."""
    response = await api_get(client, api_base, params={"light": 1})
    rooms = _room_list(response.json())
    rows: list[DailyGiftRow] = []
    limiter = anyio.CapacityLimiter(10)

    async def collect(room: dict[str, Any]) -> None:
        try:
            row = await _fetch_daily_row(client, api_base, room, day_code, limiter)
        except (httpx.HTTPError, ValueError):
            return
        if row is not None:
            rows.append(row)

    async with anyio.create_task_group() as task_group:
        for room in rooms:
            task_group.start_soon(collect, room)

    return sorted(rows, key=lambda row: row.total, reverse=True)


def build_daily_page(
    *,
    title: str,
    day_code: str,
    rows: Sequence[DailyGiftRow | None],
    query_source_text: str,
) -> TablePage:
    """Build the daily ranking using exactly the five requested columns."""
    valid_rows = sorted((row for row in rows if row is not None), key=lambda row: row.total, reverse=True)
    guard = sum(row.guard for row in valid_rows)
    super_chat = sum(row.super_chat for row in valid_rows)
    gift = sum(row.gift for row in valid_rows)
    total = guard + super_chat + gift
    day_display = f"{day_code[:4]}-{day_code[4:6]}-{day_code[6:]}"
    return TablePage(
        title=f"{title} {day_display}",
        tag="日榜",
        meta=(query_source_text,),
        overview=(
            StatGroup("总计", (Stat("", f"{total:.1f}"),), primary=True),
            StatGroup("收入构成", (
                Stat("舰长", f"{guard:.1f}"),
                Stat("SC", f"{super_chat:.1f}"),
                Stat("礼物", f"{gift:.1f}"),
            )),
        ),
        columns=_DAILY_COLUMNS,
        rows=[
            [
                Cell(row.anchor_name),
                Cell(f"{row.guard:.1f}"),
                Cell(f"{row.super_chat:.1f}"),
                Cell(f"{row.gift:.1f}"),
                Cell(f"{row.total:.1f}"),
            ]
            for row in valid_rows
        ],
        total_row=("合计", f"{guard:.1f}", f"{super_chat:.1f}", f"{gift:.1f}", f"{total:.1f}"),
        ranked=True,
    )


async def render_daily_table_image(
    *,
    title: str,
    day_code: str,
    rows: Sequence[DailyGiftRow | None],
    query_source_text: str,
) -> str:
    return await render_table(
        build_daily_page(title=title, day_code=day_code, rows=rows, query_source_text=query_source_text)
    )


async def build_daily_image(
    *,
    api_base: str,
    day_code: str,
    title: str,
    query_source_text: str,
    timeout: float,
) -> str | None:
    """Fetch and render one platform's daily ranking."""
    async with create_client(timeout=timeout) as client:
        rows = await fetch_daily_data(client, api_base, day_code)
    if not rows:
        return None
    return await render_daily_table_image(
        title=title,
        day_code=day_code,
        rows=rows,
        query_source_text=query_source_text,
    )


async def build_brawl_daily_image(
    *,
    vr_api_base: str,
    psp_api_base: str,
    day_code: str,
    title: str,
    query_source_text: str,
    timeout: float,
) -> str | None:
    """Fetch both platforms and render one combined daily ranking."""
    async with create_client(timeout=timeout) as client:
        vr_rows = await fetch_daily_data(client, vr_api_base, day_code)
        psp_rows = await fetch_daily_data(client, psp_api_base, day_code)
    rows = vr_rows + psp_rows
    if not rows:
        return None
    return await render_daily_table_image(
        title=title,
        day_code=day_code,
        rows=rows,
        query_source_text=query_source_text,
    )
