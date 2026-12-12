from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

from ..render import Cell, Column, Stat, StatGroup, TablePage, render_table, signed_tone

PRIMARY_TABLE_HEADERS: Final = (
    "主播名称", "总计", "粉丝数", "直播状态", "直播时间", "时薪", "有效天",
    "盲盒数", "盲盒盈亏", "礼物", "SC", "上舰",
)
_GUARD_COLUMNS: Final = (("guard_1", "舰长"), ("guard_2", "提督"), ("guard_3", "总督"))
_SECONDARY_FIXED_HEADERS: Final = ("粉丝团", "月付费数")
_TOP_HEADERS: Final = ("top1", "top5", "top10", "top1%")
_TOP_FIELDS: Final = ("top1", "top5", "top10", "top1_percent")
_DANMAKU_COUNT_HEADERS: Final = ("弹幕总数", "表情包数")
_DANMAKU_ROLE_HEADERS: Final = ("普通弹幕", "舰长弹幕", "提督弹幕", "总督弹幕")
_DANMAKU_ROLE_FIELDS: Final = ("normal", "captain", "admiral", "governor")
_DANMAKU_FIELDS: Final = ("total", "emoticon", *_DANMAKU_ROLE_FIELDS)
_ARCHIVE_NOTE: Final = "数据为每月1号开始统计，月底归档。"

# CSS px width, alignment and cell style for every header used by the three boards.
_COLUMN_SPECS: Final[dict[str, Column]] = {
    "主播名称": Column("主播名称", 200, "left", "name"),
    "总计": Column("总计", 110, kind="total"),
    "粉丝数": Column("粉丝数", 80),
    "直播状态": Column("直播状态", 92, "center"),
    "直播时间": Column("直播时间", 92),
    "时薪": Column("时薪", 90),
    "有效天": Column("有效天", 66),
    "盲盒数": Column("盲盒数", 70),
    "盲盒盈亏": Column("盲盒盈亏", 88),
    "礼物": Column("礼物", 104),
    "SC": Column("SC", 96),
    "上舰": Column("上舰", 104),
    "舰长": Column("舰长", 66),
    "提督": Column("提督", 66),
    "总督": Column("总督", 66),
    "粉丝团": Column("粉丝团", 76),
    "月付费数": Column("月付费数", 86),
    "弹幕总数": Column("弹幕总数", 90),
    "表情包数": Column("表情包数", 86),
    **{header: Column(header, 86) for header in _DANMAKU_ROLE_HEADERS},
    **{header: Column(header, 76) for header in _TOP_HEADERS},
}


def _columns(headers: tuple[str, ...]) -> tuple[Column, ...]:
    return tuple(_COLUMN_SPECS[header] for header in headers)


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _duration_to_seconds(hms: Any) -> int:
    try:
        parts = str(hms).split(":")
        if len(parts) != 3:
            return 0
        hours, minutes, seconds = map(int, parts)
        return max(0, hours * 3600 + minutes * 60 + seconds)
    except (TypeError, ValueError):
        return 0


def _seconds_to_duration(total_seconds: int) -> str:
    seconds = max(0, int(total_seconds))
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    remainder = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{remainder:02d}"


def format_duration(hms: Any) -> str:
    seconds = _duration_to_seconds(hms)
    if seconds == 0 and str(hms) not in {"00:00:00", "0:00:00"}:
        return str(hms)
    return f"{seconds / 3600:.1f}小时"


def format_fans(attention: int) -> str:
    return f"{attention / 10000:.1f}万" if attention >= 10000 else str(attention)


def format_count(value: Any) -> str:
    if value is None:
        return "-"
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return "-"


def format_hourly_rate(total: Any, live_duration: Any) -> str:
    duration_seconds = _duration_to_seconds(live_duration)
    if duration_seconds <= 0:
        return "0.00"
    return f"{_to_float(total) / (duration_seconds / 3600):.2f}"


def build_primary_headers(*, show_live_status: bool = True) -> tuple[str, ...]:
    if show_live_status:
        return PRIMARY_TABLE_HEADERS
    return PRIMARY_TABLE_HEADERS[:3] + PRIMARY_TABLE_HEADERS[4:]


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _whale_dependency(row: dict[str, Any]) -> dict[str, Any]:
    return _mapping(row.get("whale_dependency"))


def _danmaku(row: dict[str, Any]) -> dict[str, Any]:
    return _mapping(row.get("danmaku"))


def has_whale_dependency_data(data_list: list[dict[str, Any]]) -> bool:
    return any(_whale_dependency(row).get("status") in {"live", "archived", "partial"} for row in data_list)


def has_danmaku_data(data_list: list[dict[str, Any]]) -> bool:
    for row in data_list:
        danmaku = _danmaku(row)
        dependency = _mapping(danmaku.get("dependency"))
        if any(danmaku.get(field) is not None for field in _DANMAKU_FIELDS):
            return True
        if any(dependency.get(field) is not None for field in _TOP_FIELDS):
            return True
    return False


def has_danmaku_role_data(data_list: list[dict[str, Any]]) -> bool:
    return any(
        any(_danmaku(row).get(field) is not None for field in _DANMAKU_ROLE_FIELDS)
        for row in data_list
    )


def _has_danmaku_activity(row: dict[str, Any]) -> bool:
    danmaku = _danmaku(row)
    if danmaku.get("total") is not None:
        return _to_int(danmaku["total"]) > 0
    # 历史月份可能缺少总数，但仍有可单独展示的表情包数量或弹幕前排占比。
    dependency = _mapping(danmaku.get("dependency"))
    return _to_int(danmaku.get("emoticon")) > 0 or any(_to_float(dependency.get(field)) > 0 for field in _TOP_FIELDS)


def _visible_guard_fields(data_list: list[dict[str, Any]]) -> tuple[str, ...]:
    return tuple(
        field
        for field, _header in _GUARD_COLUMNS
        if any(row.get(field) is not None for row in data_list)
    )


def format_dependency_ratio(value: Any) -> str:
    return "-" if value is None else f"{_to_float(value) * 100:.1f}%"


def format_danmaku_ratio(value: Any, total: Any) -> str:
    if value is None:
        return "-"
    total_count = _to_int(total)
    if total_count <= 0:
        return "-"
    return format_dependency_ratio(_to_int(value) / total_count)


def build_secondary_headers(
    data_list: list[dict[str, Any]],
    *,
    show_monthly_details: bool,
) -> tuple[str, ...]:
    guard_fields = _visible_guard_fields(data_list)
    headers = ["主播名称"]
    headers.extend(header for field, header in _GUARD_COLUMNS if field in guard_fields)
    headers.extend(_SECONDARY_FIXED_HEADERS)
    if not show_monthly_details:
        return tuple(headers)
    if has_whale_dependency_data(data_list):
        headers.extend(_TOP_HEADERS)
    return tuple(headers)


def _prepared_rows(data_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    prepared: list[dict[str, Any]] = []
    for source in data_list:
        row = dict(source)
        row["total"] = sum(_to_float(row.get(field)) for field in ("gift", "super_chat", "guard"))
        row["duration_fmt"] = format_duration(row.get("live_duration", "00:00:00"))
        row["fans_fmt"] = format_fans(_to_int(row.get("attention")))
        prepared.append(row)
    return sorted(prepared, key=lambda row: _to_float(row.get("total")), reverse=True)


@dataclass(frozen=True, slots=True)
class _PrimaryTotals:
    duration: str
    box_count: int
    box_profit: float
    gift: float
    super_chat: float
    guard: float

    @property
    def total(self) -> float:
        return self.gift + self.super_chat + self.guard


def _primary_totals(data_list: list[dict[str, Any]]) -> _PrimaryTotals:
    total_seconds = sum(_duration_to_seconds(row.get("live_duration", "00:00:00")) for row in data_list)
    return _PrimaryTotals(
        duration=_seconds_to_duration(total_seconds),
        box_count=sum(_to_int(row.get("blind_box_count")) for row in data_list),
        box_profit=sum(_to_float(row.get("blind_box_profit")) for row in data_list),
        gift=sum(_to_float(row.get("gift")) for row in data_list),
        super_chat=sum(_to_float(row.get("super_chat")) for row in data_list),
        guard=sum(_to_float(row.get("guard")) for row in data_list),
    )


def build_primary_total_row(
    data_list: list[dict[str, Any]],
    *,
    show_live_status: bool = True,
) -> tuple[str, ...]:
    totals = _primary_totals(data_list)
    cells = ["合计", f"{totals.total:.1f}", ""]
    if show_live_status:
        cells.append("")
    cells.extend([
        format_duration(totals.duration),
        format_hourly_rate(totals.total, totals.duration),
        "",
        str(totals.box_count),
        f"{totals.box_profit:.1f}",
        f"{totals.gift:.1f}",
        f"{totals.super_chat:.1f}",
        f"{totals.guard:.1f}",
    ])
    return tuple(cells)


def _primary_overview(data_list: list[dict[str, Any]]) -> tuple[StatGroup, ...]:
    totals = _primary_totals(data_list)
    return (
        StatGroup("总计", (Stat("", f"{totals.total:.1f}"),), primary=True),
        StatGroup("收入构成", (
            Stat("礼物", f"{totals.gift:.1f}"),
            Stat("SC", f"{totals.super_chat:.1f}"),
            Stat("上舰", f"{totals.guard:.1f}"),
        )),
        StatGroup("直播时间", (Stat("", format_duration(totals.duration)),)),
        StatGroup("时薪", (Stat("", format_hourly_rate(totals.total, totals.duration)),)),
    )


def _primary_rows(
    data_list: list[dict[str, Any]],
    *,
    show_live_status: bool,
) -> list[list[Cell]]:
    rows: list[list[Cell]] = []
    for row in data_list:
        is_live = _to_int(row.get("status")) == 1
        box_profit = _to_float(row.get("blind_box_profit"))
        cells = [
            Cell(str(row.get("anchor_name", ""))),
            Cell(f"{_to_float(row.get('total')):.1f}"),
            Cell(str(row.get("fans_fmt", "0"))),
        ]
        if show_live_status:
            cells.append(Cell("直播中", "live") if is_live else Cell("未开播", "idle"))
        cells.extend([
            Cell(str(row.get("duration_fmt", ""))),
            Cell(format_hourly_rate(row.get("total"), row.get("live_duration"))),
            Cell(str(row.get("effective_days", ""))),
            Cell(format_count(row.get("blind_box_count"))),
            Cell(f"{box_profit:.1f}", signed_tone(box_profit)),
            Cell(f"{_to_float(row.get('gift')):.1f}"),
            Cell(f"{_to_float(row.get('super_chat')):.1f}"),
            Cell(f"{_to_float(row.get('guard')):.1f}"),
        ])
        rows.append(cells)
    return rows


def _danmaku_cells(row: dict[str, Any], *, show_roles: bool) -> list[str]:
    danmaku = _danmaku(row)
    total = danmaku.get("total")
    role_fields = _DANMAKU_ROLE_FIELDS if show_roles else ()
    if _to_int(total, default=-1) == 0:
        return ["-"] * (len(_DANMAKU_COUNT_HEADERS) + len(role_fields) + len(_TOP_FIELDS))

    dependency = _mapping(danmaku.get("dependency"))
    return [
        format_count(total),
        format_count(danmaku.get("emoticon")),
        *(format_danmaku_ratio(danmaku.get(field), total) for field in role_fields),
        *(format_dependency_ratio(dependency.get(field)) for field in _TOP_FIELDS),
    ]


def _secondary_rows(
    data_list: list[dict[str, Any]],
    guard_fields: tuple[str, ...],
    *,
    show_whales: bool,
) -> list[list[Cell]]:
    rows: list[list[Cell]] = []
    for row in data_list:
        texts = [str(row.get("anchor_name", ""))]
        texts.extend(format_count(row.get(field)) for field in guard_fields)
        texts.extend((format_count(row.get("fans_count")), str(_to_int(row.get("payer_count")))))
        if show_whales:
            whale = _whale_dependency(row)
            texts.extend(format_dependency_ratio(whale.get(field)) for field in _TOP_FIELDS)
        rows.append([Cell(text) for text in texts])
    return rows


def build_table_pages(
    title: str,
    data_list: list[dict[str, Any]],
    period_display: str,
    query_source_text: str,
    *,
    show_monthly_details: bool,
    show_live_status: bool = True,
) -> list[TablePage]:
    """Build the 1-3 ranking boards (流水概览 / 用户结构 / 弹幕情况) without rendering."""
    prepared = _prepared_rows(data_list)
    meta = (query_source_text, f"统计周期：{period_display}", _ARCHIVE_NOTE)
    primary = TablePage(
        title=title,
        tag="流水概览",
        meta=meta,
        overview=_primary_overview(prepared),
        columns=_columns(build_primary_headers(show_live_status=show_live_status)),
        rows=_primary_rows(prepared, show_live_status=show_live_status),
        total_row=build_primary_total_row(prepared, show_live_status=show_live_status),
        ranked=True,
    )
    if not show_monthly_details:
        return [primary]

    show_whales = has_whale_dependency_data(prepared)
    if not show_whales and not has_danmaku_data(prepared):
        return [primary]

    guard_fields = _visible_guard_fields(prepared)
    secondary = TablePage(
        title=title,
        tag="用户结构",
        meta=meta,
        columns=_columns(build_secondary_headers(prepared, show_monthly_details=show_monthly_details)),
        rows=_secondary_rows(prepared, guard_fields, show_whales=show_whales),
        ranked=True,
    )
    if not any(_has_danmaku_activity(row) for row in prepared):
        return [primary, secondary]

    show_roles = has_danmaku_role_data(prepared)
    role_headers = _DANMAKU_ROLE_HEADERS if show_roles else ()
    danmaku = TablePage(
        title=title,
        tag="弹幕情况",
        meta=meta,
        columns=_columns(("主播名称", *_DANMAKU_COUNT_HEADERS, *role_headers, *_TOP_HEADERS)),
        rows=[
            [Cell(text) for text in (str(row.get("anchor_name", "")), *_danmaku_cells(row, show_roles=show_roles))]
            for row in prepared
        ],
        ranked=True,
    )
    return [primary, secondary, danmaku]


async def render_table_image(page: TablePage) -> str:
    return await render_table(page)


async def render_table_images(
    title: str,
    data_list: list[dict[str, Any]],
    period_display: str,
    query_source_text: str,
    *,
    show_monthly_details: bool,
    show_live_status: bool = True,
) -> list[str]:
    pages = build_table_pages(
        title,
        data_list,
        period_display,
        query_source_text,
        show_monthly_details=show_monthly_details,
        show_live_status=show_live_status,
    )
    return [await render_table_image(page) for page in pages]
