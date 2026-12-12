# src/plugins/douchong/commands/live_list.py
from __future__ import annotations

import datetime
import asyncio
from typing import Any, Dict, List

from nonebot import get_plugin_config, on_command
from nonebot.adapters.onebot.v11 import MessageSegment, MessageEvent
from nonebot.log import logger

from ..api_client import create_client
from ..api_client import get as api_get
from ..config import Config
from ..message_sender import finish as finish_message
from ..render import Cell, Column, TablePage, format_concurrency, render_table

cfg = get_plugin_config(Config)

_LIVE_LIST_COLUMNS = (
    Column("开播时间", 170, "left", "time"),
    Column("主播名称", 180, "left", "name"),
    Column("已开播时长", 108, "center"),
    Column("即时同接", 92),
    Column("直播标题", 360, "left"),
)

# VR开播：支持 /VR开播 /vr开播
VR开播 = on_command(
    "VR开播",
    aliases={"vr开播"},
    block=True,
    priority=5,
)

# PSP开播：支持 /PSP开播 /psp开播
PSP开播 = on_command(
    "PSP开播",
    aliases={"psp开播"},
    block=True,
    priority=5,
)

VUP开播 = on_command(
    "VUP开播",
    aliases={"vup开播", "Vup开播", "vUp开播", "vuP开播", "VUp开播", "VuP开播", "vUP开播"},
    block=True,
    priority=5,
)

# 大乱斗开播：/大乱斗开播（仅 VR + PSP）
大乱斗开播 = on_command(
    "大乱斗开播",
    block=True,
    priority=5,
)

def _to_int(v: Any, default: int = 0) -> int:
    try:
        return int(v)
    except Exception:
        return default


def _safe_str(v: Any) -> str:
    return "" if v is None else str(v)


def build_query_source_text(event: MessageEvent) -> str:
    group_id = getattr(event, "group_id", None)
    user_id = getattr(event, "user_id", None)
    group_text = str(group_id) if group_id is not None else "未知群"
    user_text = str(user_id) if user_id is not None else "未知用户"
    return f"由群{group_text}中{user_text}查询"


def _calc_live_duration_hms(live_time_str: str) -> str:
    """
    live_time: "YYYY-MM-DD HH:MM:SS"
    失败则回退 "00:00:00"
    """
    try:
        start_dt = datetime.datetime.strptime(live_time_str, "%Y-%m-%d %H:%M:%S")
        now_dt = datetime.datetime.now()
        delta = now_dt - start_dt
        total_seconds = max(0, int(delta.total_seconds()))
        h = total_seconds // 3600
        m = (total_seconds % 3600) // 60
        s = total_seconds % 60
        return f"{h:02d}:{m:02d}:{s:02d}"
    except Exception:
        return "00:00:00"


def build_live_list_page(title: str, live_list: List[Dict[str, Any]], query_source_text: str) -> TablePage:
    """
    列：开播时间、主播名称、已开播时长、即时同接、直播标题
    排序：live_time 降序（已在上层处理）；过长的直播标题由 CSS 省略号裁剪。
    """
    rows = []
    for d in live_list:
        live_time_val = _safe_str(d.get("live_time", "0000-00-00 00:00:00"))
        rows.append([
            Cell(live_time_val),
            Cell(_safe_str(d.get("anchor_name", ""))),
            Cell(_calc_live_duration_hms(live_time_val)),
            Cell(format_concurrency(d.get("current_concurrency"))),
            Cell(_safe_str(d.get("title", ""))),
        ])
    return TablePage(
        title=title,
        tag=f"{len(live_list)} 人直播中",
        meta=(query_source_text, "仅列出当前正在直播的房间"),
        columns=_LIVE_LIST_COLUMNS,
        rows=rows,
    )


async def _render_live_list_image(title: str, live_list: List[Dict[str, Any]], query_source_text: str) -> str:
    return await render_table(build_live_list_page(title, live_list, query_source_text))


async def _fetch_json_list(url: str) -> List[Dict[str, Any]]:
    async with create_client(timeout=cfg.vr_http_timeout) as client:
        resp = await api_get(client, url, params={"light": 1})
        data = resp.json()

    if not isinstance(data, list):
        raise ValueError("接口返回异常：非列表结构")
    return [d for d in data if isinstance(d, dict)]


async def _handle_live_list(*, api_url: str, title: str, user_id: int, query_source_text: str) -> MessageSegment:
    logger.info(f"[{title}] user={user_id}")

    try:
        data_list = await _fetch_json_list(api_url)
    except Exception as e:
        return MessageSegment.text(f"请求数据失败：{e}")

    # status == 1 表示直播中
    live_list = [d for d in data_list if _to_int(d.get("status", 0)) == 1]

    if not live_list:
        return MessageSegment.text("当前没有主播正在直播。")

    # live_time 越新越靠前（字符串降序即可）
    live_list.sort(key=lambda d: _safe_str(d.get("live_time", "")), reverse=True)

    try:
        b64 = await _render_live_list_image(title, live_list, query_source_text)
    except Exception as e:
        logger.exception("render_live_list_image failed")
        return MessageSegment.text(f"生成图片失败：{e}")

    return MessageSegment.image(f"base64://{b64}")

async def _handle_live_list_brawl(
    *,
    vr_api_url: str,
    psp_api_url: str,
    title: str,
    user_id: int,
    query_source_text: str,
) -> MessageSegment:
    """
    /大乱斗开播
    拉取 VR + PSP 两份列表，合并直播中数据并排序，绘图复用 _render_live_list_image。
    """
    logger.info(f"[{title}] user={user_id}")

    try:
        vr_data, psp_data = await asyncio.gather(
            _fetch_json_list(vr_api_url),
            _fetch_json_list(psp_api_url),
        )
    except Exception as e:
        return MessageSegment.text(f"请求数据失败：{e}")

    # 标识来源（不改绘图结构）
    for d in vr_data:
        if isinstance(d, dict):
            d["anchor_name"] = f"{_safe_str(d.get('anchor_name', ''))}"
    for d in psp_data:
        if isinstance(d, dict):
            d["anchor_name"] = f"{_safe_str(d.get('anchor_name', ''))}"

    data_list: List[Dict[str, Any]] = []
    data_list.extend([d for d in vr_data if isinstance(d, dict)])
    data_list.extend([d for d in psp_data if isinstance(d, dict)])

    # status == 1 表示直播中
    live_list = [d for d in data_list if _to_int(d.get("status", 0)) == 1]
    if not live_list:
        return MessageSegment.text("当前没有主播正在直播。")

    # live_time 越新越靠前（字符串降序即可）
    live_list.sort(key=lambda d: _safe_str(d.get("live_time", "")), reverse=True)

    try:
        b64 = await _render_live_list_image(title, live_list, query_source_text)
    except Exception as e:
        logger.exception("render_live_list_image failed")
        return MessageSegment.text(f"生成图片失败：{e}")

    return MessageSegment.image(f"base64://{b64}")

@VR开播.handle()
async def _(event: MessageEvent):
    seg = await _handle_live_list(
        api_url=cfg.vr_gift_api_base,   # 直接请求 /gift（该值本身就是 https://vr.qianqiuzy.cn/gift）
        title=cfg.vr_live_title,
        user_id=getattr(event, "user_id", 0),
        query_source_text=build_query_source_text(event),
    )
    await finish_message(VR开播, seg)


@PSP开播.handle()
async def _(event: MessageEvent):
    seg = await _handle_live_list(
        api_url=cfg.psp_gift_api_base,  # https://psp.qianqiuzy.cn/gift
        title=cfg.psp_live_title,
        user_id=getattr(event, "user_id", 0),
        query_source_text=build_query_source_text(event),
    )
    await finish_message(PSP开播, seg)

@VUP开播.handle()
async def _(event: MessageEvent):
    seg = await _handle_live_list(
        api_url=cfg.vup_gift_api_base,
        title=cfg.vup_live_title,
        user_id=getattr(event, "user_id", 0),
        query_source_text=build_query_source_text(event),
    )
    await finish_message(VUP开播, seg)


@大乱斗开播.handle()
async def _(event: MessageEvent):
    seg = await _handle_live_list_brawl(
        vr_api_url=cfg.vr_gift_api_base,
        psp_api_url=cfg.psp_gift_api_base,
        title="VRPSP大乱斗",
        user_id=getattr(event, "user_id", 0),
        query_source_text=build_query_source_text(event),
    )
    await finish_message(大乱斗开播, seg)
