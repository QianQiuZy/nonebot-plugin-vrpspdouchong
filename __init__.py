from nonebot import get_driver
from nonebot.plugin import PluginMetadata

from .config import Config
from .render import close_browser

__plugin_meta__ = PluginMetadata(
    name="vr_gift",
    description="VR/PSP/VUP 礼物统计指令集合（斗虫）",
    usage="/VR斗虫 [YYYYMMDD|YYYYMM|YYYY-MM]\n/PSP斗虫 [YYYYMMDD|YYYYMM|YYYY-MM]\n/VUP斗虫 [YYYYMMDD|YYYYMM|YYYY-MM]\n/VUP开播\n/大乱斗斗虫 [YYYYMMDD|YYYYMM|YYYY-MM]（仅 VR+PSP）",
    config=Config,
)

# Chromium is started lazily on the first render; close it with the bot.
get_driver().on_shutdown(close_browser)

from .commands import douchong as _douchong  # noqa: F401
from .commands import live_list as _live_list  # noqa: F401
from .commands import query as _query  # noqa: F401
from .commands.live_detail import 查直播详细 as _live_detail
