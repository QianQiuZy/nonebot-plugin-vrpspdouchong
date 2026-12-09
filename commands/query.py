# src/plugins/douchong/commands/query.py
from __future__ import annotations

import base64
import re
import time
import datetime
import tempfile
from typing import Any, Dict, List, Optional, Tuple
import asyncio
from pathlib import Path
from uuid import uuid4
import httpx
from nonebot import get_plugin_config, on_command
from nonebot.adapters.onebot.v11 import (
    Bot,
    Message,
    MessageSegment,
    MessageEvent,
    GroupMessageEvent,
    PrivateMessageEvent,
)
from nonebot.params import CommandArg
from nonebot.log import logger

from ..api_client import create_client
from ..api_client import get as api_get
from ..config import Config
from ..message_sender import finish as finish_message
from ..render import (
    CardPage,
    Cell,
    Column,
    Stat,
    StatGroup,
    TablePage,
    render_card,
    render_table,
    signed_tone,
)

cfg = get_plugin_config(Config)
_BEIJING_TZ = datetime.timezone(datetime.timedelta(hours=8))
_RENDER_ERRORS = (OSError, RuntimeError, TypeError, ValueError)

# -------------------- commands --------------------
查直播 = on_command("查直播", block=True, priority=5)
查SC = on_command("查SC", block=True, priority=5)
查粉丝 = on_command("查粉丝", block=True, priority=5)
查流水 = on_command("查流水", priority=20, block=True)

# -------------------- utils: month --------------------
def current_month_code() -> str:
    return time.strftime("%Y%m", time.localtime())


def normalize_month_arg(raw: str) -> Optional[str]:
    if not raw:
        return None
    text = raw.strip()
    m1 = re.fullmatch(r"(\d{4})(\d{2})", text)
    m2 = re.fullmatch(r"(\d{4})-(\d{2})", text)
    if m1:
        yyyy, mm = m1.group(1), m1.group(2)
    elif m2:
        yyyy, mm = m2.group(1), m2.group(2)
    else:
        return None
    try:
        if 1 <= int(mm) <= 12:
            return f"{yyyy}{mm}"
    except Exception:
        pass
    return None


# -------------------- utils: parse args --------------------
def _parse_anchor_and_month(arg_str: str) -> Tuple[str, str]:
    """
    输入：'主播名 [YYYYMM|YYYY-MM]'
    输出：(anchor_kw, month_code)
    """
    raw = (arg_str or "").strip()
    if not raw:
        return "", current_month_code()

    parts = re.split(r"\s+", raw)
    maybe_month = normalize_month_arg(parts[-1]) if parts else None
    if maybe_month:
        month_code = maybe_month
        anchor_kw = " ".join(parts[:-1]).strip()
    else:
        month_code = current_month_code()
        anchor_kw = raw
    return anchor_kw, month_code


# -------------------- utils: anchor search --------------------
def _match_anchor(items: List[Dict[str, Any]], keyword: str) -> Optional[Dict[str, Any]]:
    return next((it for it in items if keyword in str(it.get("anchor_name", ""))), None)


async def _fetch_json(url: str, *, params: httpx.QueryParamTypes | None = None) -> Any:
    async with create_client(timeout=cfg.vr_http_timeout) as client:
        resp = await api_get(client, url, params=params)
        return resp.json()


def _gift_items(data: Any) -> list[dict[str, Any]]:
    items = data.get("data") if isinstance(data, dict) else data
    if isinstance(items, list):
        return [item for item in items if isinstance(item, dict)]
    return []


async def _locate_room_by_anchor(anchor_kw: str) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
    """
    通过 /gift?light=1 列表搜索主播，返回 (chosen_base, match_item)
    顺序请求（稳定优先）。
    """
    bases = [cfg.vr_gift_api_base, cfg.psp_gift_api_base, cfg.vup_gift_api_base]

    for base in bases:
        try:
            data = await _fetch_json(base, params={"light": 1})
            match = _match_anchor(_gift_items(data), anchor_kw)
            if match:
                return base, match

        except Exception as e:
            logger.warning(f"_locate_room_by_anchor fetch {base} failed: {e}")
            continue

    return None, None

# -------------------- utils: time --------------------
def _parse_dt(s: str) -> Optional[datetime.datetime]:
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _sec_to_hms(total_seconds: int) -> str:
    if total_seconds < 0:
        total_seconds = 0
    h = total_seconds // 3600
    m = (total_seconds % 3600) // 60
    s = total_seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def build_query_source_text(event: MessageEvent) -> str:
    group_id = getattr(event, "group_id", None)
    user_id = getattr(event, "user_id", None)
    group_text = str(group_id) if group_id is not None else "未知群"
    user_text = str(user_id) if user_id is not None else "未知用户"
    return f"由群{group_text}中{user_text}查询"


# ========================= ① 查直播：查询函数 =========================
async def query_live_sessions(
    *, base: str, room_id: str, month_code: str, include_stats_15m: bool = False
) -> List[Dict[str, Any]]:
    url = f"{base}/live_sessions?room_id={room_id}&month={month_code}"
    if include_stats_15m:
        url += "&stats_15m=1"
    payload = await _fetch_json(url)

    if not isinstance(payload, dict) or not isinstance(payload.get("sessions"), list):
        return []
    return [x for x in payload["sessions"] if isinstance(x, dict)]


# ========================= ② 查直播：渲染函数 =========================
_LIVE_SESSION_COLUMNS = (
    Column("开播时间", 160, "left", "time"),
    Column("下播时间", 160, "left", "time"),
    Column("本场直播时间", 104, "center"),
    Column("弹幕数", 72),
    Column("平均同接", 80),
    Column("最高同接", 80),
    Column("本场直播标题", 260, "left", "wrap"),
    Column("盲盒数", 64),
    Column("盲盒盈亏", 86),
    Column("付费人数", 76),
    Column("礼物", 92),
    Column("舰长", 92),
    Column("SC", 84),
    Column("总计", 100, kind="total"),
)


def build_live_sessions_page(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    sessions: List[Dict[str, Any]],
    query_source_text: str,
) -> TablePage:
    now = datetime.datetime.now()

    rows: List[Dict[str, Any]] = []
    total_danmu = 0
    total_box = 0
    total_profit = 0.0
    total_payer_count = 0
    total_gift = 0.0
    total_guard = 0.0
    total_sc = 0.0
    total_sum = 0.0
    total_seconds = 0

    for s in sessions:
        start_str = str(s.get("start_time") or "")
        end_str = str(s.get("end_time") or "")
        title = str(s.get("title") or "")

        try:
            danmu = int(s.get("danmaku_count") or 0)
        except Exception:
            danmu = 0

        # NEW: 平均同接/最高同接
        try:
            avg_cc = int(round(float(s.get("avg_concurrency") or 0)))
        except Exception:
            avg_cc = 0
        try:
            max_cc = int(s.get("max_concurrency") or 0)
        except Exception:
            max_cc = 0

        blind_box_count = int(s.get("blind_box_count") or 0)
        blind_box_profit = float(s.get("blind_box_profit") or 0)
        payer_count = int(s.get("payer_count") or 0)
        gift = float(s.get("gift") or 0)
        guard = float(s.get("guard") or 0)
        sc = float(s.get("super_chat") or 0)
        subtotal = gift + guard + sc

        dt_start = _parse_dt(start_str) if start_str else None
        dt_end = _parse_dt(end_str) if end_str else None

        if dt_start:
            if dt_end:
                dur_sec = int((dt_end - dt_start).total_seconds())
                end_disp = end_str
            else:
                dur_sec = int((now - dt_start).total_seconds())
                end_disp = "直播中"
        else:
            dur_sec = 0
            end_disp = end_str or "—"

        rows.append(
            {
                "start": start_str or "—",
                "end": end_disp,
                "duration": _sec_to_hms(dur_sec),
                "danmu": danmu,
                "avg_cc": avg_cc,   # NEW
                "max_cc": max_cc,   # NEW
                "title": title,
                "blind_box_count": blind_box_count,
                "blind_box_profit": blind_box_profit,
                "payer_count": payer_count,
                "gift": gift,
                "guard": guard,
                "sc": sc,
                "sum": subtotal,
            }
        )

        total_box += blind_box_count
        total_profit += blind_box_profit
        total_payer_count += payer_count
        total_danmu += danmu
        total_gift += gift
        total_guard += guard
        total_sc += sc
        total_sum += subtotal
        total_seconds += max(0, dur_sec)

    month_label = "本月" if month_code == current_month_code() else f"{month_code}月"
    return TablePage(
        title=f"{anchor_name}{month_label}直播情况",
        meta=(f"房间号：{room_id}", query_source_text),
        columns=_LIVE_SESSION_COLUMNS,
        rows=[
            [
                Cell(r["start"]),
                Cell(r["end"]),
                Cell(r["duration"]),
                Cell(str(r["danmu"])),
                Cell(str(r["avg_cc"])),
                Cell(str(r["max_cc"])),
                Cell(r["title"]),
                Cell(str(r["blind_box_count"])),
                Cell(f"{r['blind_box_profit']:.1f}", signed_tone(r["blind_box_profit"])),
                Cell(str(r["payer_count"])),
                Cell(f"{r['gift']:.1f}"),
                Cell(f"{r['guard']:.1f}"),
                Cell(f"{r['sc']:.1f}"),
                Cell(f"{r['sum']:.1f}"),
            ]
            for r in rows
        ],
        # 平均同接/最高同接/标题不计算合计。
        total_row=(
            f"场次：{len(rows)}",
            "",
            _sec_to_hms(total_seconds),
            str(total_danmu),
            "",
            "",
            "",
            str(total_box),
            f"{total_profit:.1f}",
            str(total_payer_count),
            f"{total_gift:.1f}",
            f"{total_guard:.1f}",
            f"{total_sc:.1f}",
            f"{total_sum:.1f}",
        ),
    )


async def render_live_sessions_image(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    sessions: List[Dict[str, Any]],
    query_source_text: str,
) -> str:
    return await render_table(build_live_sessions_page(
        anchor_name=anchor_name,
        room_id=room_id,
        month_code=month_code,
        sessions=sessions,
        query_source_text=query_source_text,
    ))


# ========================= ③ 查粉丝：查询函数 =========================
AttentionRow = Tuple[
    str,
    Optional[int],
    Optional[int],
    Optional[int],
    Optional[int],
    Optional[int],
    Optional[int],
    Optional[int],
]


def _parse_optional_count(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _format_snapshot_count(value: Optional[int]) -> str:
    return "0" if value is None else str(value)


def _format_attention_count(value: Optional[int]) -> str:
    return "-" if value is None or value == 0 else str(value)


def _format_guard_count(value: Optional[int]) -> str:
    return "-" if value is None else str(value)


def _format_fans_count(value: Optional[int]) -> str:
    return "-" if value is None else str(value)


def _attention_delta(attention_rows: List[AttentionRow]) -> int:
    valid_counts = [
        count
        for _date, count, *_rest in attention_rows
        if count is not None and count != 0
    ]
    return valid_counts[-1] - valid_counts[0] if len(valid_counts) >= 2 else 0


async def query_attention_snapshots(*, base: str, room_id: str, month_code: str) -> List[AttentionRow]:
    url = f"{base}/attention?room_id={room_id}&month={month_code}"
    payload = await _fetch_json(url)

    if not isinstance(payload, dict):
        return []

    items = payload.get("attention")
    if not isinstance(items, list):
        return []

    rows: List[AttentionRow] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        date_text = str(item.get("date") or "").strip()
        if not re.fullmatch(r"\d{8}", date_text):
            continue
        attention = _parse_optional_count(item.get("attention"))
        rows.append(
            (
                date_text,
                attention,
                _parse_optional_count(item.get("guard_1")),
                _parse_optional_count(item.get("guard_2")),
                _parse_optional_count(item.get("guard_3")),
                _parse_optional_count(item.get("fans_count")),
                _parse_optional_count(item.get("payer_count")),
                _parse_optional_count(item.get("steel_coin_count")),
            )
        )

    rows.sort(key=lambda row: row[0])
    return rows


# ========================= ④ 查粉丝：渲染函数 =========================
def _format_attention_date(date_code: str) -> str:
    if re.fullmatch(r"\d{8}", date_code):
        return f"{date_code[:4]}-{date_code[4:6]}-{date_code[6:]}"
    return date_code


_ATTENTION_COLUMNS = (
    Column("日期", 116, "left", "time"),
    Column("粉丝数", 100),
    Column("舰长", 70),
    Column("提督", 70),
    Column("总督", 70),
    Column("粉丝团", 80),
    Column("当日付费人数", 108),
    Column("当日钢镚人数", 108),
)


def build_attention_page(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    attention_rows: List[AttentionRow],
    query_source_text: str,
) -> TablePage:
    month_label = "本月" if month_code == current_month_code() else f"{month_code}月"
    blanks = ("",) * (len(_ATTENTION_COLUMNS) - 2)
    return TablePage(
        title=f"{anchor_name}{month_label}粉丝情况",
        meta=(f"房间号：{room_id}", query_source_text),
        columns=_ATTENTION_COLUMNS,
        rows=[
            [
                Cell(_format_attention_date(date_code)),
                Cell(_format_attention_count(count)),
                Cell(_format_guard_count(guard_1)),
                Cell(_format_guard_count(guard_2)),
                Cell(_format_guard_count(guard_3)),
                Cell(_format_fans_count(fans_count)),
                Cell(_format_snapshot_count(payer_count)),
                Cell(_format_snapshot_count(steel_coin_count)),
            ]
            for date_code, count, guard_1, guard_2, guard_3, fans_count, payer_count, steel_coin_count in attention_rows
        ],
        total_row=("涨粉数", str(_attention_delta(attention_rows)), *blanks),
    )


async def render_attention_image(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    attention_rows: List[AttentionRow],
    query_source_text: str,
) -> str:
    return await render_table(build_attention_page(
        anchor_name=anchor_name,
        room_id=room_id,
        month_code=month_code,
        attention_rows=attention_rows,
        query_source_text=query_source_text,
    ))

# ========================= ⑤ 查SC：查询函数 =========================
async def query_sc_list(*, base: str, room_id: str, month_code: str) -> List[Dict[str, Any]]:
    url = f"{base}/sc?room_id={room_id}&month={month_code}"
    payload = await _fetch_json(url)

    if isinstance(payload, dict):
        lst = payload.get("list")
        if isinstance(lst, list):
            return [x for x in lst if isinstance(x, dict)]
        return []
    if isinstance(payload, list):
        return [x for x in payload if isinstance(x, dict)]
    return []


# ========================= ⑥ 查SC：渲染函数（分页多图） =========================
# 以下尺寸均为 CSS px，只用于估算分页；实际换行由浏览器完成。
# 7000 CSS px × 2 倍像素比 = 14000 px，低于 Chromium 单张截图上限。
SC_MAX_PAGE_HEIGHT = 7000
SC_PAGE_HEADER_H = 200
BASE_ROW_H = 41
EXTRA_PER_LINE = 20
MSG_MAX_CHARS_PER_LINE = 26
_SC_COLUMNS = (
    Column("发送时间", 160, "left", "time"),
    Column("发送人", 170, "left", "name"),
    Column("UID", 120, "left"),
    Column("价格", 66, kind="total"),
    Column("内容", 380, "left", "wrap"),
)

def clean_sc_message(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).replace("\n", " ").replace("\r", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def wrap_sc_message(text: str, max_chars: int) -> List[str]:
    if not text:
        return [""]
    lines: List[str] = []
    i = 0
    while i < len(text):
        lines.append(text[i : i + max_chars])
        i += max_chars
    return lines or [""]

def limit_uname_visual(uname: str, max_units: float = 12.0) -> str:
    uname = uname or ""
    units = 0.0
    kept: List[str] = []
    for ch in uname:
        w = 0.5 if ord(ch) < 128 else 1.0
        if units + w > max_units:
            break
        kept.append(ch)
        units += w
    if len(kept) == len(uname):
        return uname
    ellipsis_w = 1.0
    while kept and units + ellipsis_w > max_units:
        last = kept.pop()
        units -= (0.5 if ord(last) < 128 else 1.0)
    kept.append("…")
    return "".join(kept)

def _safe_dt(s: str) -> datetime.datetime:
    try:
        return datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
    except Exception:
        return datetime.datetime.min

def _paginate_rows_by_height(
    rows: List[Dict[str, Any]],
    *,
    max_canvas_h: int,
    header_h: int,
    table_header_h: int,
    table_padding_h: int = 40,
) -> List[Tuple[int, List[Dict[str, Any]]]]:
    max_data_h = max_canvas_h - header_h - table_header_h - table_padding_h
    if max_data_h <= 0:
        max_data_h = 1

    pages: List[Tuple[int, List[Dict[str, Any]]]] = []
    cur: List[Dict[str, Any]] = []
    cur_h = 0
    start_idx = 0
    global_idx = 0

    for r in rows:
        rh = int(r.get("row_height") or 0)
        if cur and (cur_h + rh > max_data_h):
            pages.append((start_idx, cur))
            cur = []
            cur_h = 0
            start_idx = global_idx

        cur.append(r)
        cur_h += rh
        global_idx += 1

    if cur:
        pages.append((start_idx, cur))

    return pages or [(0, [])]


def _sc_image_temp_dir() -> Path:
    temp_dir = Path(tempfile.gettempdir()) / "nonebot-plugin-vrpspdouchong" / "sc"
    temp_dir.mkdir(parents=True, exist_ok=True)

    expire_before = time.time() - 24 * 3600
    for old_file in temp_dir.glob("*.png"):
        try:
            if old_file.stat().st_mtime < expire_before:
                old_file.unlink()
        except Exception:
            continue

    return temp_dir


def _safe_file_stem(text: str) -> str:
    stem = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", str(text or "").strip())
    stem = stem.strip("_")
    return stem or "sc"


def _save_sc_image_file(image_b64: str, *, anchor_name: str, page_no: int, total_pages: int) -> Path:
    temp_dir = _sc_image_temp_dir()
    filename = (
        f"{_safe_file_stem(anchor_name)}_"
        f"{int(time.time() * 1000)}_{page_no:02d}-{total_pages:02d}_{uuid4().hex[:8]}.png"
    )
    file_path = temp_dir / filename
    file_path.write_bytes(base64.b64decode(image_b64))
    return file_path


def _sc_image_uri(image_path: Path) -> str:
    return image_path.resolve().as_uri()


def build_sc_pages(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    sc_list: List[Dict[str, Any]],
    query_source_text: str,
) -> List[TablePage]:
    sc_sorted = sorted(sc_list, key=lambda it: _safe_dt(str(it.get("send_time", ""))))

    rows: List[Dict[str, Any]] = []
    for item in sc_sorted:
        send_time = str(item.get("send_time", "") or "")
        uname_raw = str(item.get("uname", "") or "")
        uname = limit_uname_visual(uname_raw, max_units=12.0)
        uid = str(item.get("uid", "") or "")[:16]

        try:
            price_val = float(item.get("price") or 0)
        except Exception:
            price_val = 0.0
        price_str = str(int(round(price_val)))[:5]

        msg_clean = clean_sc_message(str(item.get("message", "") or ""))
        line_count = max(1, len(wrap_sc_message(msg_clean, MSG_MAX_CHARS_PER_LINE)))
        row_height = BASE_ROW_H + (line_count - 1) * EXTRA_PER_LINE

        rows.append(
            {
                "time": send_time,
                "uname": uname,
                "uid": uid,
                "price": price_str,
                "message": msg_clean,
                "row_height": row_height,
            }
        )

    pages = _paginate_rows_by_height(
        rows,
        max_canvas_h=SC_MAX_PAGE_HEIGHT,
        header_h=SC_PAGE_HEADER_H,
        table_header_h=BASE_ROW_H,
        table_padding_h=40,
    )

    total_pages = len(pages)
    month_disp = f"{month_code[:4]}-{month_code[4:]}" if len(month_code) == 6 else month_code
    count_str = f"共 {len(rows)} 条" if rows else "暂无记录"
    return [
        TablePage(
            title=f"{anchor_name} {month_disp} SC 记录",
            tag=f"{page_no}/{total_pages}",
            meta=(f"房间号：{room_id}", query_source_text, count_str),
            columns=_SC_COLUMNS,
            rows=[
                [Cell(r["time"]), Cell(r["uname"]), Cell(r["uid"]), Cell(r["price"]), Cell(r["message"])]
                for r in page_rows
            ],
            empty_text="（本月暂无 SC 记录）",
        )
        for page_no, (_start_idx, page_rows) in enumerate(pages, start=1)
    ]


async def render_sc_images(
    *,
    anchor_name: str,
    room_id: str,
    month_code: str,
    sc_list: List[Dict[str, Any]],
    query_source_text: str,
) -> List[Path]:
    pages = build_sc_pages(
        anchor_name=anchor_name,
        room_id=room_id,
        month_code=month_code,
        sc_list=sc_list,
        query_source_text=query_source_text,
    )
    out_files: List[Path] = []
    for page_no, page in enumerate(pages, start=1):
        out_files.append(
            _save_sc_image_file(
                await render_table(page),
                anchor_name=anchor_name,
                page_no=page_no,
                total_pages=len(pages),
            )
        )
    return out_files


# ========================= ⑦ 查SC：发送函数（合并转发） =========================
async def _send_forward_images(
    bot: Bot,
    event: MessageEvent,
    *,
    title: str,
    image_paths: List[Path],
    anchor_name: str = "",
    item_label: str = "页",
) -> None:
    """
    伪造合并转发消息：
    - 每页一条 node_custom，内容为图片
    - 使用 bot.self_id 作为发送者，昵称固定为 title（或你也可改为 cfg.xxx）
    """
    if not image_paths:
        return

    try:
        uin = int(bot.self_id)
    except Exception:
        uin = 0

    nodes = []
    # 可选：首节点放一条说明文本（稳定，且转发预览更友好）
    nodes.append(
        MessageSegment.node_custom(
            user_id=uin,
            nickname=title,
            content=Message(f"{anchor_name} {title}（共 {len(image_paths)} {item_label}）"),
        )
    )
    for image_path in image_paths:
        image_data = base64.b64encode(image_path.read_bytes()).decode("ascii")
        result = await bot.call_api(
            "send_private_msg",
            user_id=uin,
            message=MessageSegment.image(f"base64://{image_data}"),
        )
        nodes.append(MessageSegment.node(int(result["message_id"])))

    if isinstance(event, GroupMessageEvent):
        await bot.call_api("send_forward_msg", group_id=event.group_id, messages=nodes)
    elif isinstance(event, PrivateMessageEvent):
        await bot.call_api("send_private_forward_msg", user_id=event.user_id, messages=nodes)
    else:
        # 兜底：按普通消息发送（极少发生）
        await bot.send(event, MessageSegment.text("不支持的事件类型，无法发送合并消息"))


def _dedup_by_anchor_room(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按 (anchor_name, room_id) 去重，保持稳定顺序。"""
    seen: set[Tuple[str, Any]] = set()
    out: List[Dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        key = (str(it.get("anchor_name") or ""), it.get("room_id"))
        if key in seen:
            continue
        seen.add(key)
        out.append(it)
    return out


def _gift_current_month() -> str:
    return datetime.datetime.now(_BEIJING_TZ).strftime("%Y%m")


async def _fetch_month_list(client: httpx.AsyncClient, base: str, month_code: str) -> List[Dict[str, Any]]:
    try:
        if month_code == _gift_current_month():
            response = await api_get(client, base, params={"light": 1})
            items = _gift_items(response.json())
            # 月末等待限流或重试时可能跨月，按指定月份重新查询。
            if month_code == _gift_current_month() and all(
                item.get("month") == month_code for item in items
            ):
                return items
        response = await api_get(client, f"{base}/by_month", params={"month": month_code})
        return _gift_items(response.json())
    except Exception:
        return []


async def fetch_all_data_by_month(month_code: str) -> List[Dict[str, Any]]:
    """并行拉取 VR+PSP+VUP 按月数据并合并去重。"""
    bases = [cfg.vr_gift_api_base, cfg.psp_gift_api_base, cfg.vup_gift_api_base]
    async with create_client(timeout=cfg.vr_http_timeout) as client:
        lists = await asyncio.gather(*[_fetch_month_list(client, b, month_code) for b in bases])
    merged: List[Dict[str, Any]] = []
    for lst in lists:
        merged.extend(lst or [])
    return _dedup_by_anchor_room(merged)


def _format_duration_hours(live_duration: str) -> str:
    """HH:MM:SS -> xx.xx 小时（失败则返回原串）"""
    try:
        parts = (live_duration or "").split(":")
        if len(parts) == 3:
            h, m, s = map(int, parts)
            total_hours = h + m / 60 + s / 3600
            return f"{total_hours:.2f}小时"
    except Exception:
        pass
    return live_duration or "00:00:00"


def build_liushui_card(
    *,
    month_code: str,
    anchor: str,
    query_source_text: str,
    room_id: Any,
    attention: Any,
    live_duration: str,
    effective_days: Any,
    gift_value: Any,
    guard_value: Any,
    sc_value: Any,
) -> CardPage:
    gift = float(gift_value or 0)
    guard = float(guard_value or 0)
    sc = float(sc_value or 0)
    total = gift + guard + sc

    month_label = "本月" if month_code == current_month_code() else f"{month_code}月"
    month_disp = f"{month_code[:4]}-{month_code[4:]}" if len(month_code) == 6 else month_code

    return CardPage(
        title=anchor,
        tag="流水概览",
        meta=(
            query_source_text,
            f"统计月份：{month_disp}（{month_label}）",
            f"房间号：{room_id}",
            f"粉丝数：{attention}",
        ),
        sections=(
            StatGroup("时长", (
                Stat(f"{month_label}时长", _format_duration_hours(str(live_duration or "00:00:00"))),
                Stat("有效天", str(effective_days)),
            )),
            StatGroup(f"{month_label}流水", (
                Stat("礼物", f"{gift:.1f}"),
                Stat("舰长", f"{guard:.1f}"),
                Stat("SC", f"{sc:.1f}"),
                Stat("总计", f"{total:.1f}", tone="primary"),
            )),
        ),
    )


async def render_liushui_card(
    *,
    month_code: str,
    anchor: str,
    query_source_text: str,
    room_id: Any,
    attention: Any,
    live_duration: str,
    effective_days: Any,
    gift_value: Any,
    guard_value: Any,
    sc_value: Any,
) -> str:
    return await render_card(build_liushui_card(
        month_code=month_code,
        anchor=anchor,
        query_source_text=query_source_text,
        room_id=room_id,
        attention=attention,
        live_duration=live_duration,
        effective_days=effective_days,
        gift_value=gift_value,
        guard_value=guard_value,
        sc_value=sc_value,
    ))

# ========================= handlers =========================
@查直播.handle()
async def _(bot: Bot, event: MessageEvent, arg: Message = CommandArg()):
    anchor_kw, month_code = _parse_anchor_and_month(str(arg))
    if not anchor_kw:
        await 查直播.finish(MessageSegment.text("用法：/查直播 主播名称 [YYYYMM|YYYY-MM]"))
    query_source_text = build_query_source_text(event)

    logger.info(f"[查直播] kw={anchor_kw} month={month_code} user={getattr(event, 'user_id', 0)}")

    base, match = await _locate_room_by_anchor(anchor_kw)
    if not base or not match:
        await 查直播.finish(MessageSegment.text("未找到用户"))

    anchor_name = str(match.get("anchor_name") or anchor_kw)
    room_id = str(match.get("room_id") or "")
    if not room_id:
        await 查直播.finish(MessageSegment.text("该用户缺少房间信息"))

    try:
        sessions = await query_live_sessions(base=base, room_id=room_id, month_code=month_code)
    except Exception as e:
        await 查直播.finish(MessageSegment.text(f"未能获取直播场次：{e}"))

    try:
        b64 = await render_live_sessions_image(
            anchor_name=anchor_name,
            room_id=room_id,
            month_code=month_code,
            sessions=sessions,
            query_source_text=query_source_text,
        )
    except _RENDER_ERRORS as e:
        logger.exception("render_live_sessions_image failed")
        await 查直播.finish(MessageSegment.text(f"生成图片失败：{e}"))
    await finish_message(查直播, MessageSegment.image(f"base64://{b64}"))


@查SC.handle()
async def _(bot: Bot, event: MessageEvent, arg: Message = CommandArg()):
    anchor_kw, month_code = _parse_anchor_and_month(str(arg))
    if not anchor_kw:
        await 查SC.finish(MessageSegment.text("用法：/查SC 主播名称 [YYYYMM|YYYY-MM]"))
    query_source_text = build_query_source_text(event)

    logger.info(f"[查SC] kw={anchor_kw} month={month_code} user={getattr(event, 'user_id', 0)}")

    base, match = await _locate_room_by_anchor(anchor_kw)
    if not base or not match:
        await 查SC.finish(MessageSegment.text("未找到用户"))

    anchor_name = str(match.get("anchor_name") or anchor_kw)
    room_id = str(match.get("room_id") or "")
    if not room_id:
        await 查SC.finish(MessageSegment.text("该用户缺少房间信息"))

    try:
        sc_list = await query_sc_list(base=base, room_id=room_id, month_code=month_code)
    except Exception as e:
        await 查SC.finish(MessageSegment.text(f"未能获取 SC 记录：{e}"))

    try:
        image_paths = await render_sc_images(
            anchor_name=anchor_name,
            room_id=room_id,
            month_code=month_code,
            sc_list=sc_list,
            query_source_text=query_source_text,
        )
    except _RENDER_ERRORS as e:
        logger.exception("render_sc_images failed")
        await 查SC.finish(MessageSegment.text(f"生成图片失败：{e}"))

    # 关键改动：多图 => 合并转发；单图 => 直接发图
    if len(image_paths) <= 1:
        image_path = image_paths[0] if image_paths else None
        if not image_path:
            await 查SC.finish(MessageSegment.text("本月暂无 SC 记录"))
        await finish_message(查SC, MessageSegment.image(_sc_image_uri(image_path)))
    else:
        await _send_forward_images(bot, event, title="查SC", image_paths=image_paths, anchor_name=anchor_name)
        await 查SC.finish()


@查粉丝.handle()
async def _(bot: Bot, event: MessageEvent, arg: Message = CommandArg()):
    anchor_kw, month_code = _parse_anchor_and_month(str(arg))
    if not anchor_kw:
        await 查粉丝.finish(MessageSegment.text("用法：/查粉丝 主播名称 [YYYYMM|YYYY-MM]"))
        return
    query_source_text = build_query_source_text(event)

    logger.info(f"[查粉丝] kw={anchor_kw} month={month_code} user={getattr(event, 'user_id', 0)}")

    base, match = await _locate_room_by_anchor(anchor_kw)
    if not base or not match:
        await 查粉丝.finish(MessageSegment.text("未找到用户"))
        return

    anchor_name = str(match.get("anchor_name") or anchor_kw)
    room_id = str(match.get("room_id") or "")
    if not room_id:
        await 查粉丝.finish(MessageSegment.text("该用户缺少房间信息"))
        return

    try:
        attention_rows = await query_attention_snapshots(base=base, room_id=room_id, month_code=month_code)
    except Exception as e:
        await 查粉丝.finish(MessageSegment.text(f"未能获取粉丝记录：{e}"))
        return

    try:
        b64 = await render_attention_image(
            anchor_name=anchor_name,
            room_id=room_id,
            month_code=month_code,
            attention_rows=attention_rows,
            query_source_text=query_source_text,
        )
    except _RENDER_ERRORS as e:
        logger.exception("render_attention_image failed")
        await 查粉丝.finish(MessageSegment.text(f"生成图片失败：{e}"))
        return
    await finish_message(查粉丝, MessageSegment.image(f"base64://{b64}"))

@查流水.handle()
async def _(bot: Bot, event: GroupMessageEvent | PrivateMessageEvent, arg: Message = CommandArg()):
    anchor_kw, month_code = _parse_anchor_and_month(str(arg))
    if not anchor_kw:
        await 查流水.finish(MessageSegment.text("用法：/查流水 主播名称 [YYYYMM|YYYY-MM]"))
    query_source_text = build_query_source_text(event)

    # 拉取 VR+PSP+VUP 按月合并
    data_list = await fetch_all_data_by_month(month_code)
    if not data_list:
        await 查流水.finish("未找到用户")

    match = next((it for it in data_list if anchor_kw in str(it.get("anchor_name") or "")), None)
    if not match:
        await 查流水.finish("未找到用户")

    try:
        b64 = await render_liushui_card(
            month_code=month_code,
            anchor=str(match.get("anchor_name") or anchor_kw),
            query_source_text=query_source_text,
            room_id=match.get("room_id", 0),
            attention=match.get("attention", 0),
            live_duration=str(match.get("live_duration") or "00:00:00"),
            effective_days=match.get("effective_days", 0),
            gift_value=match.get("gift", 0),
            guard_value=match.get("guard", 0),
            sc_value=match.get("super_chat", 0),
        )
    except _RENDER_ERRORS as e:
        logger.exception("render_liushui_card failed")
        await 查流水.finish(MessageSegment.text(f"生成图片失败：{e}"))

    await finish_message(查流水, MessageSegment.image(f"base64://{b64}"))
