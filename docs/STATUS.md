# Phase 1 · 当前状态与恢复

**0.3.0-rc.1 · 2027-01-01 · 目录候选版**。从 `2b11d89` 接续。先运行 `python -B cli.py --schema`，核对原五项之后有 `get_course_catalog`。不变更现有 SQLite，也不从活动开课快照补齐目录。没有授权处理正式数据时仅用[纯合成客户端演练](WINDOWS_CLIENTS.md)。

- 隔离运行 205 项 Python 与 61 项 Node 测试、24 组 CLI/MCP/HTTP 对照、6 个 Skill 示例、独立 SDK 六项调用、三份模板各 21 组请求及 13 次 SDK 调用。恢复演练、六组离线 Chrome 适配器和三组 GUI 场景通过。
- 下一步逐端核对实际服务发现、Skill 和版本判断。未验证真实多版大纲对应、下载权限或个人资格。不要把客户端模板通过计作真实客户端验收。
- 回退时恢复原服务代码和匹配的模板、Skill。无数据库迁移。按下面的旧记录排查历史问题时保留各自时间和授权边界。

## 0.2.0 历史断点

**0.2.0 · 2026-12-28 · main · 功能提交 `1fea49f`**。从 `7532322` 恢复后已完成下表增量，原暂停点仅作历史依据。见 [36 项当前矩阵](PHASE1.md)、[运行维护](OPERATIONS.md)与[发布日志](../CHANGELOG.md)。最近提交用 `git status -sb`、`git log -5 --oneline` 以及 [Actions](https://github.com/berserkross/cuhksz-sis-dashboard/actions) 核对。

### 接手顺序

1. 确认仓库、分支和已有修改。运行 `python -B scripts/maintenance.py check` 核对已有库，修改或升级前先 `backup`。新机器没有现成库时直接启动进入合成演示。
2. Windows 用 `run.cmd` 打开，或运行 `python -B app.py`。旧服务与当前构建不同须先重启。离线回归使用隔离目录，命令见[开发与发布](OPERATIONS.md#开发与发布)。
3. 下一个需要实机证据的项目是课业负荷列表的格式分类。上次未能确认真实摘要，不代表无记录。原按次授权已结束。只有本人另行授权该模块并在专用 Chrome 打开结果页后才进行新验证。遇到异常停止当次读取，不重试认证，不记录原始值。同一窗口始终串行。
4. 无会话时可继续离线导入、对照、排课及模拟回归。未接入常驻同步、系统自启或外部代理客户端。

### 本次执行记录

| 本地时间 UTC+8 | 验证结果与下一步 |
|---|---|
| 02:32 | 校验已有库并执行 `python -B scripts/maintenance.py backup`。在副本演练 v1 → v2、CSV 幂等、两个 JSON 来源、重启回滚与方案逐项一致，原库摘要未变。全量 93 项 Python、15 项 Node、JS 语法通过。下一步接入 HTTP 导入预览、切换与查询。无可用 SIS 标签页，登录需本人操作。 |
| 02:39 | 网页三种文件、比较、切换和重开通过。运行 `python -B scripts/check_gui.py tmp/<新的测试目录>` 需系统 Chrome 与 Playwright，测试只使用合成库。下一步串行连接 SIS 查询。 |
| 02:45 | 在独立系统 Chrome 上用 `scripts/check_connector.py` 验证离线查询。单课适配器与显式增量同步已接线。下一步适配目录与个人中心，实机验收单独记录。 |
| 02:54 | `python -B -m unittest discover -s tests` 145 项通过。`scripts/check_gui.py` 与 `scripts/check_connector.py` 在系统 Chrome 验证目录和开课。`scripts/maintenance.py backup` 通过。下一步接入排课偏好、配对及方案对比。 |
| 02:58 | `python -B scripts/check_connector.py` 的三组离线 Chrome 测试通过。已运行的旧连接保持隔离，更新连接需要重新启动专用窗口。 |
| 03:09 | `python -B scripts/check_connector.py` 通过跳转、单课、分行结构、目录四组 Chrome 测试。真实单课及内存回滚通过。下一步核对目录入口、完成排课与个人中心。 |
| 03:25 | `python -B -m unittest discover -s tests -p test_plan_service.py` 6 项、`test_http.py` 14 项、`python -B scripts/maintenance.py check` 通过。下一步验证目录导航并接入个人中心和排课界面。 |
| 03:29 | `python -B scripts/check_connector.py` 五组断网 Chrome 回归、目录与入口防护单测已通过。实机申请只核对获准模块，初始空行不作无记录，摘要格式校验未通过。下一步接入个人模块的授权、演示和安全停止。 |
| 03:31 | `python -B -m unittest discover -s tests -p test_http.py` 15 项通过，覆盖启动期间文件变更、意外路径和运行中替换文件。下一步接入个人中心 GUI。 |
| 03:32 | `scripts/check_connector.py` 六组、`scripts/check_gui.py` 重开与窄屏、`test_http.py` 16 项和 `node --test tests/personal.mjs` 10 项通过。下一步接入周表、排课搜索和两方案比较。 |
| 03:38 | `scripts/check_gui.py` 实测取消与采用、两方案对比、冲突无解、日历、回滚与窄屏重启。全量 174 项 Python、45 项 Node 通过。下一步加六区侧栏、学期概览及维护工具。 |
| 03:42 | `scripts/check_gui.py` 在 320、390、768、1024、1280 五个视口逐页核查，另在 1440 桌面验收交互。`node --test tests/overview.mjs` 已通过。下一步校验 CLI、MCP 与 HTTP 等价性和仓库内 Skill。 |
| 03:48 | `python -B scripts/check_contract.py tmp/<新目录> --sdk` 通过 11 组多入口一致性检查、5 个 Skill 示例和独立 Python MCP 客户端的 5 项调用。Skill 格式验证通过，样例与库字节未变。六区 GUI 已推送至 `cbf11d8`，CI 通过。下一步做中断恢复和持续回归。 |
| 03:52 | `python -B scripts/check_recovery.py tmp/<新目录>` 两个中断点、备份、重启和冲突目标保护通过。`maintenance.py check` 与两份历史备份的 `verify` 均通过。`b570fd5` 远端检查通过。下一步接入持续回归并复核浏览器。 |
| 03:56 | `python -I -B` 在准备好的系统 Chrome 环境执行本机隔离探针。原始查看器与工作台浏览器对照均通过，方法与范围见 [上游复验](SCHEDULER_CHECK.md)。`6a7b10f` 已推送。下一步将集成回归加入现有检查。 |
| 04:00 | `scripts/check_connector.py` 六组 Chrome 模拟通过，含课业负荷异常分类。Node 与 Python 验证未知诊断不透传。上游浏览器对照已推送 `aa47cd8`。下一步验收大列表和按需同步完整流程。 |
| 04:01 | `scripts/check_gui.py` 在系统 Chrome 验证六区、合成按需合并与 2,001 门 3,000 班的压力用例。切换筛选可中断长列表，恢复后同一课程完整显示 1,000 班。`922494c` 已推送。下一步核对远端 Linux 与 Windows 两组检查。 |
| 04:07 | `08d2e34` Linux 通过，首次 Windows 重启检查未过，日志不足以确认根因。新版 `scripts/check_gui.py` 本机通过多次冷启动、故意阻断模块后恢复、按需合并无脚本异常、时段可见性和大课表。独立 SDK 与时间语义测试通过。下一步复核远端两组结果。 |
| 04:15 | `scripts/check_gui.py` 实测差异分类、跨页返回、重置和版本切换，`scripts/check_contract.py` 加 `--sdk` 完成 14 组跨入口、5 个示例和 5 个独立客户端调用。188 项 Python、61 项 Node、Skill 验证通过。下一步复核恢复文件、当前版本说明与验收边界。 |
| 04:20 | `1fea49f` 的 [两组 CI](https://github.com/berserkross/cuhksz-sis-dashboard/actions/runs/52165534373) 通过。已运行 `maintenance.py check`、`backup`、`verify`、`check_recovery.py` 以及本机只读浏览器复核，原方案和库字节未改。36 项矩阵与原编号一致，本地文档链接通过检查。日后按上方接手顺序复验。 |
| 09:37 | `python -B scripts/check_clients.py tmp/<新目录> --sdk` 三个模板各 13 组请求及 7 个 SDK 调用通过。原契约 14 组和五个示例、192 项 Python、61 项 Node、Skill 格式检查通过。未改客户端配置。下一步按[客户端验收卡](WINDOWS_CLIENTS.md#客户端验收卡)用合成数据分别验证发现、固定快照、三方案和回滚。 |

## 历史记录 · Phase 0.5 暂停与恢复

**2026-12-27 06:51，UTC+8，main。按用户要求暂停，待人工接手。** 保留网页 0.1.0、原 SQLite 文件、备份和历史。未安排后台采集、系统自启或自动恢复。此前关于继续 Phase 1 的行动项在人工恢复后执行。

## 断点

[36 项验收矩阵](GAP_MATRIX.md)中已完成 12 项，部分完成 15 项，尚未完成 5 项，需要重新验证 4 项。每项的范围不同，数量不代表开发完成百分比。另见[复用决策](REUSE.md)和[项目日志](../PROJECT_STATUS.md)。真实差异明细和页面定位说明仅在本机隔离保存。

| 本地时间 | 已核对版本 | 结果 |
|---|---|---|
| 06:05 | `f2e8c78` | 原网页可查课、保存方案、比较快照及导出日历。仅 CSV。 |
| 06:28 起 | 交接输入 | 清单、内包 CRC、`python -B checks/verify_handoff.py` 和数据源逐班核对完成。 |
| 06:45 | `6bb79cf` | 23 项排课测试。上游工作台与采集器的复验分开记录。 |
| 06:47 | `d545422` | 本地五项查询、CLI 与 MCP 的 17 项初始测试。 |
| 06:49 | `b6b2178` | 双格式解析 12 项测试，实际两类文件、两份合成样本均在内存核对。 |
| 06:51 | 本次暂停提交 | 修复含已知和待定时段的班次在查询和分析间丢失待核提示。新增回归，仍检查已知时段的冲突。 |

前三笔新增代码推送均已核对 Actions 成功。本次暂停提交以 `git log -1 --oneline -- docs/STATUS.md` 定位，按完整 SHA 查看[推送检查](https://github.com/berserkross/cuhksz-sis-dashboard/actions)。无须重建仓库或再次采集全量。

## 人工恢复顺序

在原项目根目录执行以下命令，先确认当前分支和未提交变更。不要覆盖接手前其他人的修改。

```powershell
git status -sb
git log -5 --oneline
git remote get-url origin
python -B scripts/maintenance.py check
python -B scripts/audit.py --history
python -B -m unittest discover -s tests
node --check web/app.js
node --test tests/planner.mjs tests/comparison.mjs
```

当前基线通过 85 项 Python、15 项 Node，语法和历史扫描通过，数据库完整性检查通过。另有上游采集器断网恢复用例一项失败，见[复验记录](SCRAPER_CHECK.md)。本项目 CI 不包含真实 SIS、第三方上游、人员授权或浏览器验收。

- 用 `run.cmd` 或 `python -B app.py` 在系统 Chrome 访问 [本机网页](http://127.0.0.1:8716/)。本次复核首页 HTTP 内容与本地版本相同。页面刷新已验，完整重启和窄屏仍待复验。
- `python -B cli.py list_terms` 只读列出本地快照。开课搜索、单班详情和方案比较指定 term 或 snapshot_id。差异使用 before、after。入口还支持 `python -B cli.py mcp`，只走标准输入输出，未安装到任何客户端。结果仅限本机受信环境。
- 恢复后先运行 `python -B scripts/maintenance.py backup`，使用隔离测试库验证局部、失败或过期响应保留完整版本和方案。再将已核对的只读单课查询、两种 JSON 和现有 CSV 接入同一暂存校验与回滚路径。登录过期交本人处理，继续离线测试。详见[恢复用例](GAP_MATRIX.md#恢复后的首个验收用例)。
