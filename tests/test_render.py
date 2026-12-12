from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import anyio
import nonebot
import pytest

nonebot.init()

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_PACKAGE_NAME = "nonebot_plugin_vrpspdouchong"
if _PACKAGE_NAME not in sys.modules:
    _PACKAGE_SPEC = importlib.util.spec_from_file_location(
        _PACKAGE_NAME,
        _PACKAGE_ROOT / "__init__.py",
        submodule_search_locations=[str(_PACKAGE_ROOT)],
    )
    assert _PACKAGE_SPEC is not None and _PACKAGE_SPEC.loader is not None
    _PACKAGE = importlib.util.module_from_spec(_PACKAGE_SPEC)
    sys.modules[_PACKAGE_NAME] = _PACKAGE
    _PACKAGE_SPEC.loader.exec_module(_PACKAGE)

render = importlib.import_module(f"{_PACKAGE_NAME}.render")
query = importlib.import_module(f"{_PACKAGE_NAME}.commands.query")
live_list = importlib.import_module(f"{_PACKAGE_NAME}.commands.live_list")
live_detail = importlib.import_module(f"{_PACKAGE_NAME}.commands.live_detail")
douchong_table = importlib.import_module(f"{_PACKAGE_NAME}.commands.douchong_table")


def _texts(page) -> list[list[str]]:
    return [[cell.text for cell in row] for row in page.rows]


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def _page(**overrides):
    values = {
        "title": "VR斗虫",
        "columns": (render.Column("主播名称", 200, "left", "name"), render.Column("总计", 100, kind="total")),
        "rows": [[render.Cell("主播A"), render.Cell("1.0")]],
    }
    values.update(overrides)
    return render.TablePage(**values)


def test_user_text_is_html_escaped() -> None:
    html = render.build_table_html(_page(
        title="<script>alert(1)</script>",
        meta=('由群"1"中<2>查询',),
        rows=[[render.Cell("<img src=x onerror=alert(1)>"), render.Cell("1.0")]],
    ))

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<img src=x" not in html
    assert "&lt;img src=x onerror=alert(1)&gt;" in html
    assert "&lt;2&gt;" in html


def test_table_page_rejects_rows_that_do_not_match_columns() -> None:
    with pytest.raises(ValueError, match="列数"):
        _page(rows=[[render.Cell("主播A")]])
    with pytest.raises(ValueError, match="合计行"):
        _page(total_row=("合计",))


def test_table_html_renders_headers_tones_rank_and_empty_state() -> None:
    page = _page(
        columns=(
            render.Column("主播名称", 200, "left", "name"),
            render.Column("直播状态", 90, "center"),
            render.Column("盲盒盈亏", 90),
        ),
        rows=[
            [render.Cell("主播A"), render.Cell("直播中", "live"), render.Cell("-1.0", "down")],
            [render.Cell("主播B"), render.Cell("未开播", "idle"), render.Cell("2.0", "up")],
        ],
        total_row=("合计", "", "1.0"),
        ranked=True,
    )
    html = render.build_table_html(page)

    for header in page.headers:
        assert f">{header}</th>" in html
    assert 'class="rank r1">1<' in html
    assert 'class="rank r2">2<' in html
    assert 'class="pill pill-live">直播中<' in html
    assert 't-down">-1.0<' in html
    assert "<tfoot>" in html

    empty = render.build_table_html(_page(rows=[], empty_text="（无记录）"))
    assert 'colspan="2">（无记录）<' in empty


def test_only_bundled_fonts_are_served() -> None:
    assert "NotoSansSC.ttf" in render._FONT_FILES
    assert all(name.endswith(".ttf") for name in render._FONT_FILES)
    html = render.build_table_html(_page())
    assert 'url("/fonts/NotoSansSC.ttf")' in html


def test_live_list_page_keeps_its_five_columns() -> None:
    page = live_list.build_live_list_page(
        "VR开播",
        [{"live_time": "2026-09-01 20:00:00", "anchor_name": "主播A", "current_concurrency": "12", "title": "标题"}],
        "测试",
    )

    assert page.headers == ("开播时间", "主播名称", "已开播时长", "即时同接", "直播标题")
    assert _texts(page)[0][:2] == ["2026-09-01 20:00:00", "主播A"]
    assert _texts(page)[0][3:] == ["12", "标题"]
    assert page.meta == ("测试", "仅列出当前正在直播的房间")


def test_live_list_distinguishes_expired_and_zero_concurrency() -> None:
    page = live_list.build_live_list_page(
        "VR开播", [{"current_concurrency": None}, {"current_concurrency": 0}], "测试",
    )
    assert [row[3].text for row in page.rows] == ["-", "0"]


def test_live_sessions_page_keeps_columns_and_totals() -> None:
    page = query.build_live_sessions_page(
        anchor_name="主播A",
        room_id="1",
        month_code="202609",
        sessions=[{
            "start_time": "2026-09-01 20:00:00",
            "end_time": "2026-09-01 22:00:00",
            "title": "测试场次",
            "danmaku": {"total": 10, "user_count": 3},
            "avg_concurrency": 4.6,
            "max_concurrency": 9,
            "blind_box_count": 2,
            "blind_box_profit": -1.5,
            "payer_count": 3,
            "gift": 1,
            "guard": 2,
            "super_chat": 3,
        }],
        query_source_text="测试",
    )

    assert page.headers == (
        "开播时间", "下播时间", "本场直播时间", "弹幕数", "平均同接", "最高同接", "本场直播标题",
        "盲盒数", "盲盒盈亏", "付费人数", "礼物", "舰长", "SC", "总计",
    )
    assert _texts(page) == [[
        "2026-09-01 20:00:00", "2026-09-01 22:00:00", "02:00:00", "10", "5", "9", "测试场次",
        "2", "-1.5", "3", "1.0", "2.0", "3.0", "6.0",
    ]]
    assert page.total_row == (
        "场次：1", "", "02:00:00", "10", "", "", "", "2", "-1.5", "3", "1.0", "2.0", "3.0", "6.0",
    )


def test_session_and_bucket_danmaku_totals_and_missing_values() -> None:
    records = [
        {"danmaku": {"total": 12, "user_count": 3}},
        {"danmaku": {"total": 0}, "avg_concurrency": 0, "max_concurrency": 0},
        {"danmaku": {"total": 7}},
        {"danmaku": None},
        {"danmaku": {"total": "invalid"}},
    ]
    args = {"anchor_name": "主播A", "room_id": "1", "month_code": "202609", "query_source_text": "测试"}
    summary = query.build_live_sessions_page(**args, sessions=records)
    detail = live_detail.build_session_detail_page(
        **args, session={"danmaku": {"total": 19}, "stats_15m": records}, session_index=1, total_sessions=1,
    )
    assert [row[3].text for row in summary.rows] == ["12", "0", "7", "0", "0"]
    assert summary.total_row[3] == "19"
    assert [row[8].text for row in detail.rows] == ["12", "0", "7", "0", "0"]
    assert _texts(summary)[0][4:6] == _texts(detail)[0][9:11] == ["-", "-"]
    assert _texts(summary)[1][4:6] == _texts(detail)[1][9:11] == ["0", "0"]


def test_live_detail_page_keeps_its_thirteen_columns() -> None:
    page = live_detail.build_session_detail_page(
        anchor_name="主播A",
        room_id="1",
        month_code="202609",
        session={
            "start_time": "2026-09-01 20:00:00",
            "danmaku": {"total": 100},
            "stats_15m": [{"bucket_index": 1, "danmaku": {"total": 42, "user_count": 8},
                           "avg_concurrency": 4.6, "max_concurrency": 7, "sample_count": 0}],
        },
        session_index=1,
        total_sessions=2,
        query_source_text="测试",
    )

    assert len(page.headers) == 13
    assert page.tag == "第 1/2 场"
    assert _texts(page)[0][0] == "1"
    assert _texts(page)[0][8:12] == ["42", "5", "7", "0"]
    assert live_detail.build_session_detail_page(
        anchor_name="主播A", room_id="1", month_code="202609", session={},
        session_index=1, total_sessions=1, query_source_text="测试",
    ).empty_text == "（本场暂无 stats_15m 数据）"


def test_sc_pages_split_long_months_and_keep_every_record() -> None:
    sc_list = [
        {"send_time": f"2026-09-01 20:{index // 60:02d}:{index % 60:02d}", "uname": "用户", "uid": index,
         "price": 30, "message": "很长的留言" * 30}
        for index in range(400)
    ]
    pages = query.build_sc_pages(
        anchor_name="主播A", room_id="1", month_code="202609", sc_list=sc_list, query_source_text="测试",
    )

    assert len(pages) > 1
    assert [page.tag for page in pages] == [f"{index}/{len(pages)}" for index in range(1, len(pages) + 1)]
    assert sum(len(page.rows) for page in pages) == 400
    assert pages[0].headers == ("发送时间", "发送人", "UID", "价格", "内容")
    assert pages[0].rows[0][3].text == "30"

    empty = query.build_sc_pages(anchor_name="主播A", room_id="1", month_code="202609", sc_list=[], query_source_text="测试")
    assert len(empty) == 1 and not empty[0].rows


def test_liushui_card_keeps_duration_and_revenue_fields() -> None:
    card = query.build_liushui_card(
        month_code="202609",
        anchor="主播A",
        query_source_text="测试",
        room_id=1,
        attention=100,
        live_duration="01:30:00",
        effective_days=3,
        gift_value=1,
        guard_value=2,
        sc_value=3,
    )

    assert [(section.title, [(stat.label, stat.value) for stat in section.stats]) for section in card.sections] == [
        ("时长", [("202609月时长", "1.50小时"), ("有效天", "3")]),
        ("202609月流水", [("礼物", "1.0"), ("舰长", "2.0"), ("SC", "3.0"), ("总计", "6.0")]),
    ]
    assert "房间号：1" in card.meta and "粉丝数：100" in card.meta


def test_new_page_failure_wraps_error_and_releases_document(monkeypatch) -> None:
    chromium = render._Chromium()
    context = AsyncMock(spec=render.BrowserContext)
    disconnect = render.PlaywrightError("Browser disconnected")
    context.new_page.side_effect = disconnect
    monkeypatch.setattr(chromium, "_ensure_context", AsyncMock(return_value=context))

    async def run() -> None:
        with pytest.raises(render.RenderError, match="Browser disconnected") as error:
            await chromium.screenshot("<p>test</p>", width=200)
        assert error.value.__cause__ is disconnect
        assert not chromium._documents

    anyio.run(run)


@pytest.fixture(scope="module")
def chromium():
    async def probe() -> None:
        try:
            await render.html_to_png("<p>probe</p>", width=200)
        finally:
            await render.close_browser()

    try:
        anyio.run(probe)
    except render.RenderError as error:
        pytest.skip(f"Chromium 不可用：{error}")


def test_chromium_renders_tables_and_cards_at_the_planned_width(chromium) -> None:
    pages = douchong_table.build_table_pages(
        "VR斗虫",
        [{"anchor_name": "主播A😀", "gift": 1, "guard": 2, "super_chat": 3, "status": 1,
          "live_duration": "01:00:00", "whale_dependency": {"status": "live", "top1": 0.5},
          "danmaku": {"total": 10, "dependency": {"status": "live", "top1": 0.2}}}],
        "2026-09",
        "测试",
        show_monthly_details=True,
    )
    card = query.build_liushui_card(
        month_code="202609", anchor="主播A", query_source_text="测试", room_id=1, attention=1,
        live_duration="01:00:00", effective_days=1, gift_value=1, guard_value=2, sc_value=3,
    )

    async def run() -> list[bytes]:
        try:
            images = [await render.html_to_png(render.build_table_html(page), width=page.width) for page in pages]
            images.append(await render.html_to_png(render.build_card_html(card), width=card.width))
            return images
        finally:
            await render.close_browser()

    images = anyio.run(run)
    expected_widths = [page.width for page in pages] + [card.width]
    for data, width in zip(images, expected_widths, strict=True):
        image_width, image_height = _png_size(data)
        assert image_width == width * render.DEVICE_SCALE_FACTOR
        assert image_height > 200
