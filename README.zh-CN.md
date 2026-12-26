# CUHKSZ SIS Dashboard

[English](README.md) · [项目进度](PROJECT_STATUS.md) · [恢复入口](docs/STATUS.md) · [差距矩阵](docs/GAP_MATRIX.md)

网页 0.1.0 目前导入 CSV。静态和 v3 JSON 解析、独立排课内核、JSON CLI 与只读 stdio 服务已通过离线测试，网页整合与 SIS 在线同步仍待开发。

在本机查询课程、比较班次和安排课表。不执行注册、退课、验证或购物车变更。仓库只接收经过检查的工程文件和合成样例，真实数据保留在本机。

使用 Python 3.11+ 与 Git。提交前运行 `python -B scripts/audit.py`，追加 `--history` 可检查历史版本。推送前仍需人工检查文件清单和改动。

## 快速启动

- Windows 双击 [run.cmd](run.cmd)，自动检查端口并用系统 Chrome 打开。
- 也可执行 `python -B app.py` 后访问[本地工作台](http://127.0.0.1:8716/)。无需安装第三方 Python 包或登录学校系统。
- 空库提供 6 个合成教学班。点击“导入数据”，选择符合[模板](fixtures/synthetic.csv)的 UTF-8 CSV，并输入稳定的学期标识。

按 `/` 搜索课程，点班次查看详情，用 **＋** 加入方案。可分别保存 A、B、C 三套课表，查看上课冲突、导出 ICS 日历，或比较同一学期的两份快照。余量和状态只反映采集当时，资格、连选限制和调课需在校方页面另行核对。

## 维护

仅监听本机回环。数据库和备份以明文存放在 `local/`，请勿共享或转发端口。用 `python -B scripts/maintenance.py check` 检查完整性，用 `python -B scripts/maintenance.py backup` 备份。

[操作与恢复手册](docs/OPERATIONS.md) · [离线测试](.github/workflows/check.yml) · [更新记录](CHANGELOG.md) · [权利说明](LICENSE)。本项目为非官方工具。
