from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

import httpx
from nonebot import on_command
from nonebot.adapters.onebot.v11 import Bot, Message, MessageEvent, MessageSegment
from nonebot.log import logger
from nonebot.params import CommandArg

from ..message_sender import finish as finish_message
from ..render import Cell, Column, TablePage, render_table, signed_tone
from .query import (
    _locate_room_by_anchor,
    _parse_anchor_and_month,
    _save_sc_image_file,
    _sc_image_uri,
    _send_forward_images,
    build_query_source_text,
    query_live_sessions,
)

查直播详细 = on_command("查直播详细", block=True, priority=5)
_CHINA_TIMEZONE = datetime.timezone(datetime.timedelta(hours=8))
_DETAIL_COLUMNS = (
    Column("区间", 56, "center"),
    Column("开始时间", 164, "left", "time"),
    Column("结束时间", 164, "left", "time"),
    Column("礼物", 86),
    Column("舰长", 86),
    Column("SC", 80),
    Column("盲盒数", 66),
    Column("盲盒盈亏", 86),
    Column("弹幕数", 72),
    Column("平均同接", 80),
    Column("最高同接", 80),
    Column("采样次数", 76),
    Column("付费人数", 76),
)


def _to_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _to_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _parse_datetime(value: str) -> datetime.datetime | None:
    try:
        return datetime.datetime.strptime(f"{value} +0800", "%Y-%m-%d %H:%M:%S %z")
    except ValueError:
        return None


def _format_duration(session: dict[str, Any]) -> str:
    start = _parse_datetime(str(session.get("start_time") or ""))
    end = _parse_datetime(str(session.get("end_time") or ""))
    if start is None:
        return "00:00:00"
    end_value = end or datetime.datetime.now(_CHINA_TIMEZONE)
    total_seconds = max(0, int((end_value - start).total_seconds()))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def _format_optional_count(value: Any) -> str:
    if value is None or value == "":
        return "-"
    return str(_to_int(value))


def _format_stat_time(value: Any) -> str:
    text = str(value or "")
    return text or "-"


def _session_stats(session: dict[str, Any]) -> list[dict[str, Any]]:
    raw_stats = session.get("stats_15m")
    if not isinstance(raw_stats, list):
        return []
    stats = [item for item in raw_stats if isinstance(item, dict)]
    return sorted(stats, key=lambda item: _to_int(item.get("bucket_index")))


def build_session_detail_page(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    session: dict[str, Any],
    session_index: int,
    total_sessions: int,
    query_source_text: str,
) -> TablePage:
    rows = []
    for stat in _session_stats(session):
        box_profit = _to_float(stat.get("blind_box_profit"))
        rows.append([
            Cell(str(_to_int(stat.get("bucket_index")))),
            Cell(_format_stat_time(stat.get("start_time"))),
            Cell(_format_stat_time(stat.get("end_time"))),
            Cell(f"{_to_float(stat.get('gift')):.1f}"),
            Cell(f"{_to_float(stat.get('guard')):.1f}"),
            Cell(f"{_to_float(stat.get('super_chat')):.1f}"),
            Cell(str(_to_int(stat.get("blind_box_count")))),
            Cell(f"{box_profit:.1f}", signed_tone(box_profit)),
            Cell(str(_to_int(stat.get("danmaku_count")))),
            Cell(_format_optional_count(stat.get("avg_concurrency"))),
            Cell(_format_optional_count(stat.get("max_concurrency"))),
            Cell(str(_to_int(stat.get("sample_count")))),
            Cell(str(_to_int(stat.get("payer_count")))),
        ])

    start_time = str(session.get("start_time") or "-")
    end_time = str(session.get("end_time") or "直播中")
    title = str(session.get("title") or "-")
    month_display = f"{month_code[:4]}-{month_code[4:]}" if len(month_code) == 6 else month_code
    return TablePage(
        title=f"{anchor_name} 直播详细",
        tag=f"第 {session_index}/{total_sessions} 场",
        meta=(
            f"房间号：{room_id}",
            f"统计月份：{month_display}",
            f"开播：{start_time}",
            f"下播：{end_time}",
            f"时长：{_format_duration(session)}",
            f"标题：{title}",
            query_source_text,
        ),
        columns=_DETAIL_COLUMNS,
        rows=rows,
        empty_text="（本场暂无 stats_15m 数据）",
    )


async def render_live_detail_images(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    sessions: list[dict[str, Any]],
    query_source_text: str,
) -> list[Path]:
    total_sessions = len(sessions)
    image_paths: list[Path] = []
    for session_index, session in enumerate(sessions, start=1):
        image_b64 = await render_table(build_session_detail_page(
            anchor_name=anchor_name,
            room_id=room_id,
            month_code=month_code,
            session=session,
            session_index=session_index,
            total_sessions=total_sessions,
            query_source_text=query_source_text,
        ))
        image_paths.append(
            _save_sc_image_file(
                image_b64,
                anchor_name=anchor_name,
                page_no=session_index,
                total_pages=total_sessions,
            )
        )
    return image_paths


@查直播详细.handle()
async def _(bot: Bot, event: MessageEvent, arg: Message = CommandArg()):  # noqa: B008
    anchor_kw, month_code = _parse_anchor_and_month(str(arg))
    if not anchor_kw:
        await 查直播详细.finish(MessageSegment.text("用法：/查直播详细 主播名称 [YYYYMM|YYYY-MM]"))
        return

    query_source_text = build_query_source_text(event)
    logger.info(f"[查直播详细] kw={anchor_kw} month={month_code} user={getattr(event, 'user_id', 0)}")
    base, match = await _locate_room_by_anchor(anchor_kw)
    if not base or not match:
        await 查直播详细.finish(MessageSegment.text("未找到用户"))
        return

    anchor_name = str(match.get("anchor_name") or anchor_kw)
    room_id = str(match.get("room_id") or "")
    if not room_id:
        await 查直播详细.finish(MessageSegment.text("该用户缺少房间信息"))
        return

    try:
        sessions = await query_live_sessions(
            base=base, room_id=room_id, month_code=month_code, include_stats_15m=True
        )
    except (httpx.HTTPError, ValueError) as error:
        await 查直播详细.finish(MessageSegment.text(f"未能获取直播场次：{error}"))
        return

    if not sessions:
        await 查直播详细.finish(MessageSegment.text("该主播本月暂无直播场次"))

    try:
        image_paths = await render_live_detail_images(
            anchor_name=anchor_name,
            room_id=room_id,
            month_code=month_code,
            sessions=sessions,
            query_source_text=query_source_text,
        )
    except (OSError, RuntimeError, TypeError, ValueError) as error:
        logger.exception("render_live_detail_images failed")
        await 查直播详细.finish(MessageSegment.text(f"生成图片失败：{error}"))
        return

    if len(image_paths) == 1:
        await finish_message(查直播详细, MessageSegment.image(_sc_image_uri(image_paths[0])))

    await _send_forward_images(
        bot,
        event,
        title="查直播详细",
        image_paths=image_paths,
        anchor_name=anchor_name,
        item_label="场",
    )
    await 查直播详细.finish()
