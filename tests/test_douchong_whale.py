from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import anyio
import nonebot
import pytest

nonebot.init()

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_PACKAGE_NAME = "nonebot_plugin_vrpspdouchong"
_PACKAGE_SPEC = importlib.util.spec_from_file_location(
    _PACKAGE_NAME,
    _PACKAGE_ROOT / "__init__.py",
    submodule_search_locations=[str(_PACKAGE_ROOT)],
)
assert _PACKAGE_SPEC is not None and _PACKAGE_SPEC.loader is not None
_PACKAGE = importlib.util.module_from_spec(_PACKAGE_SPEC)
sys.modules[_PACKAGE_NAME] = _PACKAGE
_PACKAGE_SPEC.loader.exec_module(_PACKAGE)

douchong = importlib.import_module(f"{_PACKAGE_NAME}.commands.douchong")
_douchong_table = importlib.import_module(f"{_PACKAGE_NAME}.commands.douchong_table")
PRIMARY_TABLE_HEADERS = getattr(_douchong_table, "PRIMARY_TABLE_HEADERS")
build_primary_total_row = getattr(_douchong_table, "build_primary_total_row")
build_primary_headers = getattr(_douchong_table, "build_primary_headers")
build_secondary_headers = getattr(_douchong_table, "build_secondary_headers")
format_danmaku_ratio = getattr(_douchong_table, "format_danmaku_ratio")
format_dependency_ratio = _douchong_table.format_dependency_ratio
has_danmaku_role_data = getattr(_douchong_table, "has_danmaku_role_data")
has_danmaku_data = getattr(_douchong_table, "has_danmaku_data")
has_whale_dependency_data = getattr(_douchong_table, "has_whale_dependency_data")
render_table_images = getattr(_douchong_table, "render_table_images")
build_table_pages = getattr(_douchong_table, "build_table_pages")
PAGE_CHROME_WIDTH = importlib.import_module(f"{_PACKAGE_NAME}.render").PAGE_CHROME_WIDTH
MIN_PAGE_WIDTH = importlib.import_module(f"{_PACKAGE_NAME}.render").MIN_PAGE_WIDTH


def _texts(row) -> list[str]:
    return [cell.text for cell in row]


def _labels(pages) -> list[tuple[str, str]]:
    return [(page.title, page.tag) for page in pages]


def _row(
    whale_dependency: object,
    danmaku: object | None = None,
) -> dict[str, object]:
    return {
        "anchor_name": "主播A",
        "gift": 1,
        "guard": 2,
        "super_chat": 3,
        "live_duration": "01:00:00",
        "guard_1": 1,
        "guard_2": 2,
        "guard_3": 3,
        "whale_dependency": whale_dependency,
        "danmaku": danmaku,
    }


def test_dependency_ratio_is_percentage_with_one_decimal_place() -> None:
    assert format_dependency_ratio(0.0461009658865671) == "4.6%"
    assert format_dependency_ratio(None) == "-"


def test_unavailable_whale_dependency_hides_columns() -> None:
    assert not has_whale_dependency_data([_row({"status": "unavailable"})])
    assert has_whale_dependency_data([_row({"status": "live"})])


def test_danmaku_ratio_uses_total_and_one_decimal_place() -> None:
    assert format_danmaku_ratio(231, 1000) == "23.1%"
    assert format_danmaku_ratio(None, 1000) == "-"
    assert format_danmaku_ratio(0, 1000) == "0.0%"
    assert format_danmaku_ratio(0, 0) == "-"


def test_all_null_role_counts_hide_only_the_four_role_columns() -> None:
    row = _row(
        {"status": "unavailable"},
        {
            "total": 100,
            "normal": None,
            "captain": None,
            "admiral": None,
            "governor": None,
        },
    )

    assert has_danmaku_data([row])
    assert not has_danmaku_role_data([row])
    pages = build_table_pages("VR斗虫", [row], "2026-09", "测试", show_monthly_details=True)
    assert pages[2].headers == (
        "主播名称",
        "弹幕总数",
        "表情包数",
        "top1",
        "top5",
        "top10",
        "top1%",
    )


def test_monthly_secondary_headers_only_include_whale_top_ratios() -> None:
    row = _row(
        {"status": "live"},
        {"total": 100, "normal": 70, "captain": 20, "admiral": 8, "governor": 2},
    )

    assert build_secondary_headers([row], show_monthly_details=True) == (
        "主播名称",
        "舰长",
        "提督",
        "总督",
        "粉丝团",
        "月付费数",
        "top1",
        "top5",
        "top10",
        "top1%",
    )


def test_null_guard_counts_hide_their_columns_independently() -> None:
    row = _row(
        {"status": "unavailable"},
        {"total": 100, "normal": None, "captain": None, "admiral": None, "governor": None},
    )
    row["guard_1"] = None
    row["guard_3"] = None

    headers = build_secondary_headers([row], show_monthly_details=True)
    pages = build_table_pages(
        "VR斗虫",
        [dict(row)],
        "2026-09",
        "测试",
        show_monthly_details=True,
    )

    assert headers == (
        "主播名称",
        "提督",
        "粉丝团",
        "月付费数",
    )
    assert len(pages) == 3
    assert pages[1].headers == headers
    # 窄表保持最小画布宽度，宽表按列宽之和加外框。
    assert pages[1].width == MIN_PAGE_WIDTH
    assert pages[2].width == 680 + PAGE_CHROME_WIDTH


def test_all_null_danmaku_fields_are_unavailable() -> None:
    row = _row(
        {"status": "unavailable"},
        {"total": None, "normal": None, "captain": None, "admiral": None, "governor": None},
    )

    assert not has_danmaku_data([row])


def test_archived_and_partial_danmaku_ratios_are_independent_of_user_count() -> None:
    rows = [
        _row({}, {"total": 100, "user_count": 8, "dependency": {
            "status": "archived", "top1": 0.12, "top5": 0.33, "top10": 0.66, "top1_percent": 0.25,
        }}),
        _row({}, {"total": 80, "user_count": 8, "dependency": {"status": "partial", "top1": None}}),
    ]
    pages = build_table_pages("大乱斗斗虫", rows, "2026-09", "测试", show_monthly_details=True)
    assert [_texts(row[-4:]) for row in pages[2].rows] == [
        ["12.0%", "33.0%", "66.0%", "25.0%"],
        ["-"] * 4,
    ]


def test_monthly_danmaku_cells_use_their_own_top_ratios_and_hide_zero_totals() -> None:
    whale = {"status": "live", "top1": 0.1, "top5": 0.2, "top10": 0.3, "top1_percent": 0.04}
    dependency = {"status": "live", "top1": 0.12, "top5": 0.33, "top10": 0.66, "top1_percent": 0.25}
    rows = [
        _row(
            whale,
            {
                "total": 100, "emoticon": 12, "normal": 70, "captain": 20, "admiral": 10, "governor": 0,
                "dependency": dependency,
            },
        ),
        _row(
            whale,
            {
                "total": 0, "emoticon": 0, "normal": 0, "captain": 0, "admiral": 0, "governor": 0,
                "dependency": dependency,
            },
        ),
        _row(whale, {"total": 80, "emoticon": 0}),
        _row(whale, {"total": 50}),
    ]
    pages = build_table_pages("VR斗虫", rows, "2026-09", "测试", show_monthly_details=True)
    assert _labels(pages) == [("VR斗虫", "流水概览"), ("VR斗虫", "用户结构"), ("VR斗虫", "弹幕情况")]

    secondary, danmaku = pages[1:]
    for table in (secondary, danmaku):
        assert len(table.headers) == len(table.columns)
        assert all(len(row) == len(table.headers) for row in table.rows)
    first_whale_column = secondary.headers.index("top1")
    for row in secondary.rows:
        assert _texts(row[first_whale_column:]) == ["10.0%", "20.0%", "30.0%", "4.0%"]
    assert danmaku.headers == (
        "主播名称", "弹幕总数", "表情包数", "普通弹幕", "舰长弹幕", "提督弹幕", "总督弹幕",
        "top1", "top5", "top10", "top1%",
    )
    assert [_texts(row[1:]) for row in danmaku.rows] == [
        ["100", "12", "70.0%", "20.0%", "10.0%", "0.0%", "12.0%", "33.0%", "66.0%", "25.0%"],
        ["-"] * 10,
        ["80", "0", *(["-"] * 8)],
        ["50", *(["-"] * 9)],
    ]


@pytest.mark.parametrize("whale_status", ["live", "unavailable"])
def test_month_without_danmaku_omits_the_third_image(whale_status) -> None:
    rows = [
        _row({"status": whale_status}, {"total": "0", "normal": 0, "dependency": {"top1": 0.5}}),
        _row({"status": whale_status}, {"total": None}),
    ]
    pages = build_table_pages("VR斗虫", rows, "2026-09", "测试", show_monthly_details=True)
    assert _labels(pages) == [("VR斗虫", "流水概览"), ("VR斗虫", "用户结构")]


@pytest.mark.parametrize("danmaku", [{"emoticon": 2}, {"dependency": {"top1": 0.5}}])
def test_partial_archives_with_visible_danmaku_still_have_a_third_image(danmaku) -> None:
    row = _row({}, danmaku)
    pages = build_table_pages("VR斗虫", [row], "2026-09", "测试", show_monthly_details=True)
    assert _labels(pages) == [("VR斗虫", "流水概览"), ("VR斗虫", "用户结构"), ("VR斗虫", "弹幕情况")]


def test_render_table_images_renders_every_built_page_in_order(monkeypatch) -> None:
    row = _row({"status": "live"}, {"total": 100, "emoticon": 2})
    rendered = []

    async def capture(page):
        rendered.append(page)
        return f"png-{page.tag}"

    monkeypatch.setattr(_douchong_table, "render_table_image", capture)

    async def run():
        return await render_table_images("VR斗虫", [row], "2026-09", "测试", show_monthly_details=True)

    assert anyio.run(run) == ["png-流水概览", "png-用户结构", "png-弹幕情况"]
    assert all(page.meta == ("测试", "统计周期：2026-09", "数据为每月1号开始统计，月底归档。") for page in rendered)


def test_annual_period_stays_annual_in_january(monkeypatch) -> None:
    monkeypatch.setattr(
        douchong, "_beijing_now",
        lambda: douchong.datetime(2026, 1, 2, tzinfo=douchong._CHINA_TIMEZONE),
    )

    period = douchong.normalize_period_arg("2026")

    assert period == douchong.QueryPeriod("2026", "2026年 1-1月累计", annual=True)
    assert not period.show_monthly_details
    assert not period.show_live_status


def test_live_status_is_only_enabled_for_the_current_month(monkeypatch) -> None:
    monkeypatch.setattr(douchong, "current_month_code", lambda: "202609")

    for raw, expected in [("", True), ("2026-09", True), ("202608", False), ("2026", False)]:
        period = douchong.normalize_period_arg(raw)
        assert period is not None
        assert period.show_live_status is expected


def test_historical_primary_headers_and_image_hide_live_status() -> None:
    row = _row({"status": "unavailable"}, {"total": None})

    pages = build_table_pages(
        "VR斗虫",
        [dict(row)],
        "2026-08",
        "测试",
        show_monthly_details=True,
        show_live_status=False,
    )

    assert build_primary_headers(show_live_status=False) == (
        "主播名称",
        "总计",
        "粉丝数",
        "直播时间",
        "时薪",
        "有效天",
        "盲盒数",
        "盲盒盈亏",
        "礼物",
        "SC",
        "上舰",
    )
    assert len(pages) == 1
    assert pages[0].headers == build_primary_headers(show_live_status=False)
    assert pages[0].width == 1100 + PAGE_CHROME_WIDTH
    assert all(cell.tone not in {"live", "idle"} for row in pages[0].rows for cell in row)


def test_monthly_render_splits_the_requested_columns_into_three_images() -> None:
    row = _row(
        {
            "status": "live",
            "top1": 0.0461009658865671,
            "top5": 0.2,
            "top10": 0.3,
            "top1_percent": 0.04,
        },
        {
            "total": 100, "emoticon": 20, "normal": 70, "captain": 20, "admiral": 8, "governor": 2,
            "dependency": {"status": "live", "top1": 0.2, "top5": 0.5, "top10": 0.8, "top1_percent": 0.35},
        },
    )
    row["status"] = 1
    pages = build_table_pages(
        "VR斗虫",
        [dict(row)],
        "2026-09",
        "测试",
        show_monthly_details=True,
    )

    assert PRIMARY_TABLE_HEADERS == (
        "主播名称",
        "总计",
        "粉丝数",
        "直播状态",
        "直播时间",
        "时薪",
        "有效天",
        "盲盒数",
        "盲盒盈亏",
        "礼物",
        "SC",
        "上舰",
    )
    assert len(pages) == 3
    assert pages[0].headers == PRIMARY_TABLE_HEADERS
    assert [page.width for page in pages] == [
        1192 + PAGE_CHROME_WIDTH,
        864 + PAGE_CHROME_WIDTH,
        1024 + PAGE_CHROME_WIDTH,
    ]
    assert _texts(pages[2].rows[0][-4:]) == ["20.0%", "50.0%", "80.0%", "35.0%"]
    assert all(page.ranked for page in pages)
    primary_row = pages[0].rows[0]
    assert primary_row[PRIMARY_TABLE_HEADERS.index("直播状态")].tone == "live"
    assert pages[0].total_row == build_primary_total_row([row])
    assert [(group.title, [(stat.label, stat.value) for stat in group.stats]) for group in pages[0].overview] == [
        ("总计", [("", "6.0")]),
        ("收入构成", [("礼物", "1.0"), ("SC", "3.0"), ("上舰", "2.0")]),
        ("直播时间", [("", "1.0小时")]),
        ("时薪", [("", "6.00")]),
    ]


def test_primary_image_keeps_the_existing_total_values() -> None:
    total_row = build_primary_total_row(
        [_row({"status": "unavailable"})],
    )

    assert total_row == (
        "合计",
        "6.0",
        "",
        "",
        "1.0小时",
        "6.00",
        "",
        "0",
        "0.0",
        "1.0",
        "3.0",
        "2.0",
    )


def test_monthly_render_returns_only_primary_when_detail_sources_are_unavailable() -> None:
    row = _row(
        {
            "status": "unavailable",
            "top1": None,
            "top5": None,
            "top10": None,
            "top1_percent": None,
        },
        {"total": None, "normal": None, "captain": None, "admiral": None, "governor": None},
    )
    row["guard_1"] = None
    row["guard_2"] = None
    row["guard_3"] = None

    pages = build_table_pages(
        "VR斗虫",
        [dict(row)],
        "2026-08",
        "测试",
        show_monthly_details=True,
    )

    assert len(pages) == 1


def test_annual_render_returns_only_primary_even_when_detail_sources_are_available() -> None:
    row = _row(
        {"status": "live", "top1": 0.1, "top5": 0.2, "top10": 0.3, "top1_percent": 0.04},
        {"total": 100, "normal": 70, "captain": 20, "admiral": 8, "governor": 2},
    )

    pages = build_table_pages(
        "VR斗虫",
        [dict(row)],
        "2026年 1-9月累计",
        "测试",
        show_monthly_details=False,
        show_live_status=False,
    )

    assert len(pages) == 1
    assert pages[0].width == 1100 + PAGE_CHROME_WIDTH
