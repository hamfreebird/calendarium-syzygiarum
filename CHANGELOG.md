# Changelog

本文件记录 `calendarium-syzygiarum` 的重要变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。带日期的版本即已发布到 PyPI 的版本。

## [Unreleased]

暂无。

## [0.1.0] - 2026-12-27

首个公开版本。

### Added

- 以 Skyfield + NASA/JPL DE440 真实视黄经差计算的朔、上弦、望、下弦。
- 以真实朔定月首的连续月号（M0 = 2000-01-01 00:00:00 TT 后首个真朔），以及连续月龄日、`ceil(S_k)` 月内日数和下一朔重置规则。
- TT 规范时刻、TT/TAI/UTC 文本与换算；UTC 仅在 1972 年起可用，支持 IANA 时区、闰秒与拒绝歧义本地时间。
- 不可变数据模型：`Instant`、`MoonPhase`、`PhaseEvent`、`MonthEvent`、`Month`、`LunarDay`、`CalendarMoment`。
- 分级发布精度：TT 1600-01-01 起秒级，更早分钟级；`publication_resolution_seconds` 和完整数值字段写入 JSON。核心日期边界始终使用未舍入真值。
- `syzygiarum` 命令行：`info`、`download`、`month`、`day`、`convert`、`phases`；支持文本、JSON、CSV 和文件输出。
- DE440 自动下载：JPL SSD、JPL NAIF、已校验公共镜像依次回退；固定大小与 SHA-256 校验，原子安装，支持本地星历与显式镜像。
- 发布元数据和发布前检查：`scripts/release_check.py`、`scripts/verify_pypi_release.py`，以及由 GitHub Release 触发的 PyPI 发布工作流。
- 自动化测试套件、Ruff 检查、Python 3.11–3.13 的 GitHub Actions 测试矩阵。
- 全段 DE440 验证：54,424 个四相事件、13,606 个真实朔、13,605 个完整月（M−5565 至 M8039），全部满足四相顺序、月长、月首与日区间一致性。
- DE441 敏感性对照：58 个窗口、2,867 个事件，最大差异 0.758879 秒；据此确定 1600-01-01 TT 的分级发布边界。

[Unreleased]: https://github.com/hamfreebird/calendarium-syzygiarum/compare/v0.1.0...main
[0.1.0]: https://github.com/hamfreebird/calendarium-syzygiarum/releases/tag/v0.1.0
