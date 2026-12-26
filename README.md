# calendarium-syzygiarum · 朔望历

[![PyPI](https://img.shields.io/pypi/v/calendarium-syzygiarum.svg)](https://pypi.org/project/calendarium-syzygiarum/) [![Python](https://img.shields.io/pypi/pyversions/calendarium-syzygiarum.svg)](https://pypi.org/project/calendarium-syzygiarum/) [![tests](https://github.com/hamfreebird/calendarium-syzygiarum/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/hamfreebird/calendarium-syzygiarum/actions/workflows/ci.yml)

用真实朔望时刻计算的**严格纯月相历** Python 库。月份从真实朔开始，日期是从朔时刻起算的连续 24 小时月龄日；不设太阳年、不置闰、不以午夜换日。

> 这不是农历或阴阳历：没有节气、年份、闰月，也没有“十五必望”的规则。
>
> 例：`M0-D15（月龄[14,15)日；望 14.43528日）` 中望落在第 15 日，是 DE440 算出的真实月龄落在 `[14,15)` 后的结果。

PyPI：[calendarium-syzygiarum](https://pypi.org/project/calendarium-syzygiarum/) · 仓库：[hamfreebird/calendarium-syzygiarum](https://github.com/hamfreebird/calendarium-syzygiarum) · 许可证：[MIT](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/LICENSE)

## 已确认的设计

| 项目 | 本实现采用的口径 |
|---|---|
| 天文基准 | Skyfield 1.55 + NASA/JPL **DE440** 完整 SPK；地心视黄经差 0°/90°/180°/270° |
| 可用星历区间 | TT `[1549-12-31T06:00:00, 2650-01-24T18:00:00]`（DE440 原始范围内两端各留 0.25 日安全边距） |
| 超出范围 | 默认抛出 `EphemerisRangeError`，**不外推**；可换入覆盖更广的 JPL SPK |
| 月号基准 | 2000-01-01 00:00:00 TT 起（含）首个真实朔为 **M0**；该朔实际是 TT 2000-01-06 18:14:42 |
| 月首/月长 | 月首为真实朔；`S_k = 朔(k+1) − 朔(k)`，不取整；月内日数 `ceil(S_k)` |
| 日期 | 第 `n` 日为月龄 `[n−1, n)` 日，左闭右开；最后一日在下一朔立即结束 |
| 发布显示精度 | 分级：TT 1600-01-01 起秒级，更早分钟级；核心始终保留未舍入数值用于日期和月龄计算 |
| 时标 | 全部区间 TT；TAI = TT−32.184 s；UTC 仅 1972-01-01 起；显式 IANA 时区 |
| 事件标注 | 只标注实际落入该日的朔/上弦/望/下弦，并给出精确时刻和月龄 |
| 交付 | Python 库、命令行、JSON/CSV 月表、测试、GitHub Actions |
| 包名 | 发行名 `calendarium-syzygiarum`，import 名 `syzygiarum` |

详细的需求确认记录、边界口径与明确排除项见 [docs/requirements.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/requirements.md)。分级精度的证据和模型误差边界见 [docs/accuracy.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md)。

> **精度政策的由来：** 您最初选择“DE440 全段 + 秒级”。全段验证后，用 DE441 作敏感性对照发现：1550 年窗口的相位时刻差约 0.759 秒、1590 年约 0.518 秒，超过秒级 0.5 秒阈值；1600 年约 0.471 秒、1610 年约 0.426 秒，之后到 2650 年最大约 0.110 秒。经追加确认，现采用分级精度：**`1600-01-01T00:00:00 TT` 起对外文本发布到秒，更早发布到分钟**。全区间仍可查询，核心数值始终未舍入。

## 安装

需要 Python 3.11 或更新版本。从 PyPI 安装：

```powershell
python -m pip install calendarium-syzygiarum
```

安装包只包含库代码，不内嵌约 120 MB 的 DE440 星历（PyPI 单文件上限 100 MB）。首次使用 `LunarCalendar()` 会自动下载并校验星历；也可以在首次使用前显式预取：

```powershell
syzygiarum download
```

默认依次尝试以下来源；下载内容必须通过固定大小与 SHA-256 校验，才会被原子地安装到缓存：

1. JPL Solar System Dynamics：`https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440.bsp`
2. JPL NAIF：`https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440.bsp`
3. 已校验的公共镜像：`https://huggingface.co/datasets/phanerozoic/JPL-DE440-DE441/resolve/main/spk/de440.bsp`

网络受限时可以指定其他镜像，文件字节必须相同：

```powershell
syzygiarum download --url https://example.org/mirror/de440.bsp
```

从源码安装（开发时）：

```powershell
git clone https://github.com/hamfreebird/calendarium-syzygiarum.git
cd calendarium-syzygiarum
python -m pip install .
```

也可以使用自己已有的星历文件：

```powershell
$env:SYZYGIARUM_EPHEMERIS = "D:\data\de440.bsp"
# 或：syzygiarum --ephemeris D:\data\de440.bsp month 0
```

本库不把 JPL 星历文件打进 Git 仓库或 PyPI 分发包。自动下载的校验值固定在库中（见 [docs/accuracy.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md)）。

## Python 快速开始

```python
from syzygiarum import LunarCalendar, MoonPhase, format_instant

cal = LunarCalendar()                       # 默认缓存或 $SYZYGIARUM_EPHEMERIS
month = cal.month(0)                        # 真实朔 2000-01-06 至下一朔

print(month.label, f"{month.length_days:.9f}", month.day_count)
# M0 29.784464234 30

print(cal.day(0, 1).format())
# M0-D1（月龄[0,1)日；朔 0.00000日（2000-01-06T18:14:42 TT；2000-01-06T18:13:38 UTC））

print(cal.day(0, 15).format())
# M0-D15（月龄[14,15)日；望 14.43528日（2000-01-21T04:41:31 TT；2000-01-21T04:40:26 UTC））

print(cal.day(0, 30).format())
# M0-D30（月龄[29,29.78446)日）  ← 最后一日不足 24 小时

moment = cal.at("2000-01-07T00:00:00 TT")
print(moment.label, f"{moment.age_days:.8f}")
# M0-D1 0.23978822

full_moon = next(e for e in month.events if e.phase is MoonPhase.FULL_MOON)
print(full_moon.age_days, full_moon.day)   # 14.435280147008598 15
```

`LunarCalendar.at()` 的字符串必须带时标（`TT`、`TAI`、`UTC`、`Z`/偏移或方括号 IANA 时区）。Python API 也接受带 `tzinfo` 的 `datetime`，或对无时区的 `datetime` 显式使用 `scale=`/`timezone=`；不会猜本地时区。

**全段结果的一个事实：** 在 DE440 的 13,605 个完整月里，真实 `S_k` 的范围是 29.271864693 至 29.832617999 日，因此按 `ceil(S_k)` 算出的月内日数**全部为 30**。这不是把月长固定为 30 日：每个月的 `S_k` 都不同，最后一日实际长度为 6.52 至 19.98 小时（其余日为完整 24 小时），代码没有 29/30 的常量分支。全段望出现在第 14、15、16 日三种情况，也说明望不固定为十五。

### 核心 API

| 调用 | 含义 |
|---|---|
| `cal.new_moon(k)` | M`k` 的精确 TT 朔时刻（`Instant`） |
| `cal.month(k)` | 完整月份：起止、月长、`day_count`、`events` |
| `cal.day(k, n)` | M`k`-D`n` 的 `LunarDay`，只接受 `1 ≤ n ≤ day_count` |
| `cal.months(k1, k2)` | 闭区间的完整月份元组 |
| `cal.at(t)` | 时刻 → 月号、日号、精确月龄、当日事件 |
| `cal.phases_between(a, b)` | 区间内带月/日/月龄标注的四相事件；默认左闭右开 |
| `cal.engine` | 低层 `EphemerisEngine`（原始根查找、相位角及残差、星历信息） |

`Month`、`MonthEvent`、`LunarDay`、`CalendarMoment` 都是不可变 dataclass。常用属性：

- `Month.length_days`、`Month.length_seconds`、`Month.day_count`
- `LunarDay.start`、`end`、`age_start_days`、`age_end_days`、`duration_seconds`
- `MonthEvent.phase`、`MoonPhase.name_zh`、`age_days`、`day`
- `CalendarMoment.age_days`、`events`、`instant`

`cal.month(8039)` 是最后一个完整的 DE440 月份；`M-5565` 是第一个。两端不足一个完整月的短暂时段不强行换算日期，这是拒绝外推的一部分。

### 时标

```python
from syzygiarum import format_dual_time, format_instant, to_instant

try:
    instant = to_instant("2024-01-11T11:57:25 UTC")
    print(format_instant(instant, scale="TT"))      # 2024-01-11T11:58:34 TT
    print(format_instant(instant, timezone="Asia/Shanghai"))
    # 2024-01-11T19:57:25+08:00 Asia/Shanghai
    print(format_dual_time(instant))
    # 2024-01-11T11:58:34 TT；2024-01-11T11:57:25 UTC
except Exception as exc:
    print(type(exc).__name__, exc)
```

- 规范时标是 **TT**，内部为距 `2000-01-01 12:00:00 TT`（J2000.0）的秒数。
- 所有时刻标签的日期字段采用**前推格里高利历**（proleptic Gregorian，自公元 0000 年连续回推，无 1582 年儒略历跳日）；这是 Skyfield 默认的日历口径。
- **文本分辨率默认自动分级**：TT `1600-01-01T00:00:00` 及以后为整秒，更早为整分钟。`format_instant()`、`format_dual_time()` 和所有 `.format()`/CLI/JSON 文本均按此执行；JSON 中每个时刻还记录 `publication_resolution_seconds`（1 或 60），完整数值字段不变。研究用途可显式传 `resolution="second"` 强制秒级技术显示，但那不是标准 8.4 意义上的正式发布精度。
- **TAI** 是 TT−32.184 秒。1972 年前显式使用 TAI 时是追溯换算，不是历史采用声明。
- **UTC** 只在 `1972-01-01T00:00:00 UTC` 及以后接受或输出。更早的 UTC 请求抛出 `UnsupportedTimeScaleError`；更早时间请用 TT（或显式 TAI）。
- 未来的 UTC 换算使用所在 Skyfield 版本内置的闰秒表；它不预测未来新闰秒，所以远未来 `UTC` 标签是“按不再新增闰秒”的条件结果。TT 和日期本身的定义不受影响。
- 夏令时缺口时间、歧义的本地时间会被拒绝；请改给 UTC 或数字偏移。完整闰秒只在 UTC 文本（如 `2016-12-31T23:59:60 UTC`）和正确时区的显示中支持。

## 命令行

```powershell
syzygiarum info
syzygiarum month 0
syzygiarum month 0 --format json --output month0.json
syzygiarum month 0 --format csv --output month0.csv
syzygiarum day 0 15
syzygiarum day 0 15 --format json
syzygiarum convert "2000-01-07T00:00:00 TT"
syzygiarum convert "2000-01-07 00:00:00" --scale TT --format json
syzygiarum phases "2000-01-01T00:00:00 TT" "2000-02-06T00:00:00 TT"
syzygiarum phases "2000-01-01T00:00:00 TT" "2000-02-06T00:00:00 TT" --format csv
syzygiarum month 0 --tz Asia/Shanghai
```

- `--ephemeris PATH` 可放在根命令或子命令前后（也支持 `$SYZYGIARUM_EPHEMERIS`）。
- `--no-download` 可禁止隐式下载；星历缺失时直接报错。
- `phases` 的区间为 `[START, END)`；完全落在 START 的事件也包含在结果中，END 正好是朔时不会纳入区间内。
- JSON 保留 `tt_jd` 和 `tt_seconds_since_j2000` 数值，同时列出按分级精度格式化并带时标标签的 TT/TAI/UTC 文本，以及 `publication_resolution_seconds`；`--tz` 增加 `local` 字段。CSV 每日一行，`events` 列列出当日全部四相；月号列为连续整数，没有年份列。每行还带 `ephemeris`、`ephemeris_sha256`、`valid_from_tt`、`valid_to_tt`、`skyfield_version`、`publication_precision`，保证脱离上下文也注明模型、版本、校验值、有效期和精度政策。
- 月份/日期/四相文本表（`--format text`）以一行 `# 朔望历 | 星历：… | SHA-256：… | 有效区间（TT）：… | Skyfield … | 发布精度：1600-01-01T00:00:00 TT 起秒级、更早分钟级` 元数据开头。空白日与其他行以 `M`/`D` 或四相名称组成，仍可直接阅读。
- 所有导出命令的 `--output PATH` 写 UTF-8 文件；未指定时写标准输出。

JSON 根对象均带 `schema`、`ephemeris`（模型标签、文件名、SHA-256、原始内核范围、有效 TT 范围、Skyfield/jplephem 版本）以及相应数据；不依赖隐式环境。

## 标准符合性对照

| 《朔望历制定标准》验证项 | 实现与验证 |
|---|---|
| 每月第 1 日从朔开始，月龄为 0 | `Month.start == new_moon(k)`；`Month.events[0]` 为朔且月龄 0；`at(new_moon(k))` 必为 M`k`-D1 |
| 日期区间连续覆盖 `[0, S_k)` | `Month.days()` 逐日相接，第 1 日从月首开始，最后一日到 `month.end` 为止；左右端严格左闭右开 |
| 月长等于连续朔时差 | `Month.length_seconds = new_moon(k+1) − new_moon(k)`，`day_count = ceil(length_days)`；全部 13,605 个完整月验证见 [docs/accuracy.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md) |
| 四相时刻与月龄一致 | 事件都是 DE440 真实根；月龄由其精确时刻减月首得到；测试同时检查视黄经残差 |
| 下一朔与下一月第 1 日严格重合 | 每月 `end == next.start == new_moon(k+1)`；同一时刻先属于新一月的 D1 |

不将民用午夜、平均朔望月、固定 29/30 日月长、固定十五望作为算法的一部分。

## 验证与开发

```powershell
python -m pip install -e ".[test]"
python -m pytest -q
ruff check src tests scripts
python scripts/validate_full_range.py   # 约 3 分钟，写出 validation/full_range.json
python scripts/validate_de441_difference.py --de441 .cache\de441_part-1.bsp .cache\de441_part-2.bsp
```

`pytest` 覆盖时间尺度、闰秒、1972 边界、DST 缺口/歧义、分级文本精度边界、月/日边界、负月号、极端月、月长、事件归属、JSON/CSV 和命令行。GitHub Actions 在 Python 3.11–3.13 上重复测试并重新下载校验 DE440。慢速的整段 DE440 验证结果保存在 [validation/full_range.json](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/validation/full_range.json)，DE441 敏感性对照保存在 [validation/de441_crosscheck.json](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/validation/de441_crosscheck.json)；精度证据见 [docs/accuracy.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md)。

## 发布与版本

- 公开发行版：[PyPI · calendarium-syzygiarum](https://pypi.org/project/calendarium-syzygiarum/)；当前版本见 [CHANGELOG.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/CHANGELOG.md)。
- 版本号唯一来源是 [`_version.py`](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/src/syzygiarum/_version.py)；`pyproject.toml` 从它动态读取版本。发布时同时更新 [CITATION.cff](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/CITATION.cff) 与 [CHANGELOG.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/CHANGELOG.md)。
- 发布前检查、人工应急上传、GitHub Release 自动发布、PyPI 验证、失败恢复与令牌安全见 [RELEASING.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/RELEASING.md)。自动发布工作流为 [.github/workflows/publish.yml](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/.github/workflows/publish.yml)，由已发布的 GitHub Release 触发。

## 数据、引用与边界

- 星历：NASA/JPL DE440 SPK。模型来源与引用：Park, Folkner, Williams & Boggs (2021), *The JPL Planetary and Lunar Ephemerides DE440 and DE441*, The Astronomical Journal 161, 105, <https://doi.org/10.3847/1538-3881/abd414>。
- 下载来源：默认依次尝试 JPL SSD（`https://ssd.jpl.nasa.gov/ftp/eph/planets/bsp/de440.bsp`）、JPL NAIF（`https://naif.jpl.nasa.gov/pub/naif/generic_kernels/spk/planets/de440.bsp`）和一个已校验的公共镜像；所有来源都必须通过同一大小和 SHA-256 校验。也可用 `SYZYGIARUM_EPHEMERIS_URL` 或 `--url` 指定自己的镜像。
- 计算库：Skyfield（MIT）与 jplephem。实际版本在运行时的 `cal.info` 和 JSON 导出中记录。
- 本库原始代码和文档采用 [MIT](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/LICENSE)；JPL 星历数据不属于本库，不随仓库再分发。

**重要边界：** DE440 推荐用于 1550–2650，但并不等于“任意年代都有 0.5 秒以内的严格误差保证”。本库采用经确认的 [分级精度政策](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md)：**1600-01-01 TT 起正式文本到秒，更早到分钟**；DE440 与 DE441 在早期边界约 0.759 秒的差异及完整证据均公开在精度文档中。正式科学发布前请阅读 [docs/accuracy.md](https://github.com/hamfreebird/calendarium-syzygiarum/blob/main/docs/accuracy.md)。
