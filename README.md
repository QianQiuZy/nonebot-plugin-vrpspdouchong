# nonebot-plugin-vrpspdouchong

基于 NoneBot2 的 VR / PSP / VUP 斗虫统计插件，提供月度榜单、开播列表、单主播直播场次、SC 记录和流水概览查询，并将结果渲染为图片发送。

当前实现主要面向 OneBot v11 适配器，数据来源依赖外部 VR / PSP / VUP 统计接口。

## 功能

- `VR斗虫` / `PSP斗虫` / `VUP斗虫` / `大乱斗斗虫`
  - 查询指定日期、月份或指定年份累计的礼物统计榜单
- `VR开播` / `PSP开播` / `VUP开播` / `大乱斗开播`
  - 查询当前正在直播的房间列表
- `查直播`
  - 查询指定主播某月的直播场次明细
- `查直播详细`
  - 按直播场次拆分图片，展示每个场次的 15 分钟统计明细
- `查SC`
  - 查询指定主播某月的 SC 记录，数据过多时自动分页并用合并转发发送
- `查粉丝`
  - 查询指定主播某月的每日粉丝数快照和涨粉数
- `查流水`
  - 查询指定主播某月的礼物 / SC / 上舰流水概览

## 依赖

- `nonebot2`
- `nonebot-adapter-onebot`
- `httpx[http2]`
- `jinja2`
- `playwright`（及 Chromium 浏览器内核）

所有图片均为 HTML 模板渲染：插件用 Jinja2 生成页面，再由 Playwright 驱动的 Chromium 截图。旧版 Pillow 绘图器已移除，不再需要 `Pillow` / `fonttools` / `regex`。

## 安装

当前仓库为Nonebot2本地插件使用。

1. 将插件放入你的 NoneBot 项目插件目录中（一般为src/plugin）。
2. 建议把目录名改成合法 Python 包名，例如 `nonebot_plugin_vrpspdouchong`。
3. 在 bot 项目中安装运行依赖。

示例：

```bash
pip install "httpx[http2]" jinja2 playwright
playwright install chromium
```

在 Linux 服务器上首次部署时，如缺少 Chromium 的系统库，可执行 `playwright install --with-deps chromium`。浏览器在第一次出图时启动并在进程内复用，Bot 关闭时自动退出。

然后在 `pyproject.toml`、`bot.py` 或你的插件加载配置中加载该插件。

如果你使用的是 `nonebot.load_plugins()` / `nonebot.load_plugin()`，请按你项目现有的本地插件加载方式接入即可。

## 资源文件

- `templates/`：HTML 模板（`base.html` 为公共样式，`table.html` 为表格类图片，`card.html` 为流水概览卡片）
- `resource/`：模板通过 `@font-face` 加载的字体，保证不同服务器上渲染结果一致，请不要删除下列文件：

- `resource/NotoSansSC.ttf`
- `resource/NotoSans.ttf`
- `resource/NotoEmoji.ttf`
- `resource/NotoSansSymbols2.ttf`
- `resource/NotoSansYi.ttf`
- `resource/NotoSerifTibetan.ttf`

渲染页面只允许加载上述字体，其他任何网络请求都会被拦截；主播名、直播标题、SC 内容等文本均经 HTML 转义后再写入模板。

## 配置项

插件配置定义见 [config.py](https://github.com/QianQiuZy/nonebot-plugin-vrpspdouchong/blob/main/config.py)。

可用配置如下：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `vr_gift_api_base` | `https://vr.qianqiuzy.cn/gift` | VR 礼物统计 API 基址 |
| `psp_gift_api_base` | `https://psp.qianqiuzy.cn/gift` | PSP 礼物统计 API 基址 |
| `vup_gift_api_base` | `https://vup.qianqiuzy.cn/gift` | VUP 礼物统计 API 基址 |
| `vr_douchong_title` | `VR斗虫` | VR 斗虫榜单图片标题 |
| `psp_douchong_title` | `PSP斗虫` | PSP 斗虫榜单图片标题 |
| `vup_douchong_title` | `VUP斗虫` | VUP 斗虫榜单图片标题 |
| `vr_live_title` | `VR开播` | VR 开播列表图片标题 |
| `psp_live_title` | `PSP开播` | PSP 开播列表图片标题 |
| `vup_live_title` | `VUP开播` | VUP 开播列表图片标题 |

## 请求限流与重试

插件访问统计 API 时统一使用 HTTP/2，自定义 API 地址也需支持 HTTP/2。

同一 Bot 进程内，所有指令、群聊及 VR / PSP / VUP 数据源共用 **15 TPS** 请求限额，请求启动间隔至少约 67 毫秒；日榜逐房间查询和重试请求也计入限额。

开播列表、查询指令的房间定位、日榜的房间列表和当月流水使用 `/gift?light=1`。轻量响应和年度汇总都省略 `danmaku` 和 `whale_dependency`。

收到 HTTP `429` 时，全局请求暂停 **1 秒**，随后重新排队重试同一请求，最多重试 **3 次**（含首次请求共 4 次）。持续返回 `429` 时交由原有错误处理逻辑处理，其他 HTTP 错误不自动重试。多个 Bot 进程各自限流，不共享额度。

## 图片发送限速

同一 Bot 进程内，本插件所有指令、群聊、私聊及 Bot 实例共用图片发送限速：普通图片消息的发送请求启动间隔至少 **0.3 秒**，首张图片无需额外等待。文字消息不受限制。

合并转发及其图片预上传步骤不参与此限速。图片发送限速与上述 VR / PSP / VUP HTTP 请求限流独立；多个 Bot 进程各自限速，不共享额度。

## 指令说明

`/VUP斗虫`、`/VUP开播` 支持任意大小写组合，例如 `/vup斗虫`、`/Vup开播`。
通用查询（查直播、查直播详细、查SC、查粉丝、查流水）覆盖 VR、PSP、VUP；
名称匹配仍按 VR → PSP → VUP 的优先级查找。`/大乱斗斗虫`、`/大乱斗开播` 仅聚合 VR 和 PSP，不包含 VUP。

### 斗虫榜单

支持指令：

- `/VR斗虫 [统计周期]`
- `/PSP斗虫 [统计周期]`
- `/VUP斗虫 [统计周期]`
- `/大乱斗斗虫 [统计周期]`

统计周期支持以下格式：

- 留空：默认当前月
- `YYYYMM`
- `YYYY-MM`
- `YYYYMMDD`（按日查询）
- `YYYY`

其中：

- 指定 `YYYY` 时，历史年份会统计 `1-12` 月累计
- 指定当年时，会统计当年 `1-当前月` 累计

示例：

```text
/VR斗虫
/VR斗虫 202603
/VR斗虫 2026-03
/VR斗虫 20260913
/VR斗虫 2025
/PSP斗虫 2024
/大乱斗斗虫 2026
```

年度查询直接使用各数据源的 `/gift/by_month?year=YYYY` 汇总，每个源只查一次，大乱斗只查询 VR 和 PSP。年度榜单只返回流水概览图。“直播状态”列仅在查询当前月份时显示。

月榜第一张是流水概览。接口提供鲸鱼依赖或弹幕统计时，第二张显示用户结构。所查月份有弹幕时，第三张显示弹幕情况。所有主播的弹幕统计均缺失或总数均为零时，省略第三张。

当年榜单的在播时长是估算值，跨年直播仅从北京时间 1 月 1 日零点起计入当年；历史年度直接显示服务端汇总。

**第一张 · 流水概览**

- 主播名称
- 总计
- 粉丝数
- 直播状态（仅当前月份查询显示）
- 直播时间
- 时薪
- 有效天
- 盲盒数 / 盲盒盈亏
- 礼物 / SC / 上舰金额

**第二张 · 用户结构**

- 主播名称
- 舰长 / 提督 / 总督数量（对应字段至少有一条非 `null` 数据时）
- 粉丝团数量
- 月付费人数
- top1 / top5 / top10 / top1%（鲸鱼依赖数据可用时）

**第三张 · 弹幕情况**

- 主播名称
- 弹幕总数 / 表情包数
- 普通 / 舰长 / 提督 / 总督弹幕占比（分类数据可用时）
- top1 / top5 / top10 / top1%（弹幕前排占比，位于弹幕分组最右侧）

月榜从 `danmaku.dependency` 读取弹幕前排占比，第二张图的付费占比仍取自 `whale_dependency`。

某位主播的弹幕总数为 0 时，该行从弹幕总数到右侧的弹幕列均显示 `-`。弹幕总数大于 0 且没有收到表情包时，表情包数显示 `0`。历史月份缺失的字段显示 `-`。

若历史月份缺少弹幕总数，但有大于零的表情包数或弹幕前排占比，仍展示弹幕情况。所有主播的四类弹幕数均缺失时，省略四个分类占比列。

按日查询使用 `/gift?light=1` 获取全部房间号，再逐个请求 `/gift/attention?room_id=房间号` 并筛选目标日期。日榜图片表格仅保留：

- 主播名称
- 舰长
- SC
- 礼物
- 总计

### 开播列表

支持指令：

- `/VR开播`
- `/PSP开播`
- `/VUP开播`
- `/大乱斗开播`

返回当前正在直播的房间列表，包含：

- 开播时间
- 主播名称
- 已开播时长
- 即时同接
- 直播标题

即时同接样本过期或缺失时显示 `-`，实测为零时显示 `0`。

### 查直播

指令格式：

```text
/查直播 主播名称 [YYYYMM|YYYY-MM]
```

示例：

```text
/查直播 花礼
/查直播 花礼 202603
/查直播 花礼 2026-03
```

功能说明：

- 先在 VR / PSP / VUP 数据源中按主播名称模糊匹配房间
- 再查询该主播指定月份的直播场次
- 返回图片明细表

表格字段包括：

- 开播时间
- 下播时间
- 本场直播时间
- 弹幕数
- 平均同接
- 最高同接
- 本场直播标题
- 盲盒数 / 盲盒盈亏
- 付费人数
- 礼物 / 舰长 / SC / 总计

### 查直播详细

指令格式：

```text
/查直播详细 主播名称 [YYYYMM|YYYY-MM]
```

该指令调用 `/gift/live_sessions` 时传入 `stats_15m=1`，获取 15 分钟统计。每个直播场次生成一张图片，多场次时通过 OneBot v11 合并转发发送。图片包含区间序号、起止时间、礼物、舰长、SC、盲盒、弹幕、同接采样和付费人数等字段。

斗虫 API v1.2.2 的整场与区间弹幕数分别取自 `sessions[].danmaku.total` 和 `stats_15m[].danmaku.total`。

两种直播查询均按整数显示接口返回的同接，缺失时显示 `-`。区间采样次数为 0 时，上一时段延续的有效观测仍可能产生平均同接和最高同接。

### 查SC

指令格式：

```text
/查SC 主播名称 [YYYYMM|YYYY-MM]
```

示例：

```text
/查SC 花礼
/查SC 花礼 202603
```

功能说明：

- 先按主播名称定位房间
- 查询指定月份 SC 记录
- 单页时直接发图
- 多页时通过合并转发发送

### 查粉丝

指令格式：

```text
/查粉丝 主播名称 [YYYYMM|YYYY-MM]
```

示例：

```text
/查粉丝 花礼
/查粉丝 花礼 202603
/查粉丝 花礼 2026-03
```

功能说明：

- 先按主播名称定位房间
- 查询指定月份每日粉丝数快照
- 返回表格图片：日期、粉丝数、舰长、提督、总督、粉丝团、当日付费人数、当日钢镚人数
- 最后一行为涨粉数，按本月最后一条有效粉丝数减第一条有效粉丝数计算，可为负数
- 粉丝数（`attention`）为 `0` 或 `null` 时显示 `-`；舰长 / 提督 / 总督仅在 `null` 时显示 `-`；粉丝团（`fans_count`）为 `null` 时显示 `-`
- 无效粉丝数快照不参与涨粉数计算

### 查流水

指令格式：

```text
/查流水 主播名称 [YYYYMM|YYYY-MM]
```

示例：

```text
/查流水 花礼
/查流水 花礼 2026-03
```

功能说明：

- 同时拉取 VR、PSP 和 VUP 的指定月份数据。当月请求 `/gift?light=1`，其他月份请求 `/gift/by_month?month=YYYYMM`
- 按主播名称模糊匹配
- 返回该主播当月的流水概览卡片

## 返回形式

- 大部分指令返回单张图片
- `VR斗虫` / `PSP斗虫` / `VUP斗虫` / `大乱斗斗虫` 返回一张图时按普通图片发送，两张或三张图时通过 OneBot v11 按顺序合并转发
- `查SC` 在记录较多时会拆分为多张图片，并通过 OneBot v11 的合并转发接口发送
- `查直播详细` 按直播场次拆分图片，多场次时通过 OneBot v11 的合并转发接口发送

因此如果你的平台或适配器不支持合并转发，上述多图发送能力可能无法正常工作。

## 注意事项

- 插件当前实现依赖 OneBot v11，其他适配器不能直接使用
- 外部接口不可用时，相关指令会返回“请求数据失败”
- 主播匹配采用包含判断，不是严格精确匹配
- 图片渲染依赖 Playwright + Chromium 和 `resource/` 字体；未安装 Chromium 时指令会返回“生成图片失败”并提示安装命令
- `大乱斗` 系列指令会合并 VR 和 PSP 数据，但当前不会在表格中额外标注来源平台

## 项目结构

```text
nonebot-plugin-vrpspdouchong/
├── __init__.py
├── config.py
├── render.py              # HTML → PNG 渲染（Jinja2 + Playwright）
├── commands/
│   ├── douchong.py
│   ├── douchong_daily.py
│   ├── douchong_table.py
│   ├── live_list.py
│   ├── live_detail.py
│   └── query.py
├── templates/
└── resource/
```

## 开源协议

本项目使用 [MIT License](https://github.com/QianQiuZy/nonebot-plugin-vrpspdouchong/blob/main/LICENSE)。
