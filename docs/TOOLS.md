# 只读查询工具

Windows 的 Codex、DSH 和 Claude Code 见[配置模板、合成冒烟测试和逐项回滚](WINDOWS_CLIENTS.md)。可用 [A/B/C 比较命令](../scripts/compare_abc.py)在一个固定版本下复用三次 `compare_plans`。输入来自用户逐组提供的班号，工具不会读取已保存方案。

工作台、JSON CLI 与本地 stdio MCP 共用 [查询实现](../dashboard/queries.py)。[项目 Skill](../skills/cuhksz-sis-dashboard/SKILL.md) 附有可执行的合成示例。项目不自动安装 Skill，也不改任何代理客户端的配置。

## 快速验证

从仓库根目录使用 Python 3.11 或更新版本。离线工具仅使用标准库，无须启动网页、联网或登录。

```powershell
python -B cli.py --schema
python -B cli.py list_terms
```

第一条输出 MCP 同款工具清单及 JSON Schema，不打开数据库。第二条从项目的 `local/dashboard.sqlite3` 读取版本，数据库不存在时会返回错误。先用 GUI 导入一个文件，再根据 `active`、`term` 和 `coverage` 选择快照。使用管道传入一个 UTF-8 对象。下面的例子只找已导入的合成学期。

```powershell
'{"name":"search_classes","args":{"term":"\u6f14\u793a 0190","code":"PAP 1001H"}}' | python -B cli.py
'{"term":"\u6f14\u793a 0190","number":"0001"}' | python -B cli.py get_section -
```

CLI 成功返回一个 JSON 对象并退出 0。输入错误或查询失败返回 `{"error":"…"}` 并退出 2。输入不超过 64 KiB，结果不超过 1 MiB。读取较多记录时按 `offset` 和 `limit` 分页，默认每页 20，最大 50。`total` 为全部匹配数。查询系列中使用相同的数字 `snapshot_id`，避免期间切换版本导致结果混用。

| 工具 | 输入 | 如何解读 |
|---|---|---|
| `list_terms` | 可选 `term` 和分页 | `snapshots` 从新到旧列出版本。`created` 是本地写入时间，`coverage.observed` 是来源时间。旧库可能缺少覆盖证据。 |
| `search_classes` | 学期或快照，查询条件，分页 | 课号 `code` 精确匹配，`q` 支持带空格的课号及多词检索。`number` 按同课展开。可组合 `title`、`teacher`、`subject`、`time`、`day`、`start`、`end`。 |
| `get_section` | 学期或快照，字符串 `number`，分页 | `section` 是目标班，`rows` 是同课班次。不要去掉前导零。 |
| `compare_plans` | 学期或快照，`left`、`right` 分别为最多 32 个唯一班号的数组 | 只计算给定集合。可选 `early`、`gap` 和 `freeDays`，默认 540 分钟、10 分钟、每周 2 天。保留未知时段、日期及配对警告。 |
| `diff_snapshots` | 快照 ID `before` 与 `after`，可选 `q`、`group` 和分页 | 同学期、同来源且完整声明范围一致时才标为可比。跨学期不按班号匹配。同学期班号换课单列，单侧缺失不能证明停开。 |

### 筛选快照差异

`q` 精确匹配学科、规范课号或字符串班号。课号可带空格，保留后缀和前导零。换课时新旧课号均可命中。`groups` 是符合 `q` 的差异按类别汇总的数量，每项只算一次。再按 `group` 过滤，`total` 是该分类分页前的数量。各类别保留原始字段差异，补齐缺失字段也会列出。

| `group` | 说明 |
|---|---|
| `after_only` / `before_only` | 单侧可见，另见 `kind` 判断范围是否可比 |
| `reassigned` | 同学期同一班号换了课程 |
| `weekly` | 两版已知周时段的星期和起止分钟去重后不同 |
| `repeats` | 周时段集合相同，至少一个时段的记录次数不同。需另查起止日期及教室 |
| `timing` | 时段证据有差异，一侧缺时段或含待定片段 |
| `details` | 其余字段差异，包括尚未证实为周时段变化的日期、教室或人数 |

`meetings` 为 `null` 表示没有结构化字段，旧 CSV 可按文本理解。空数组表示明确没有结构化时段，不再用旧文本补齐。`unknown_time` 为真时，即使有部分已知时段也须保留待核提示。

“学期或快照”需提供 `term` 和 `snapshot_id` 中的一个。`day` 为 1–7，周一为 1。`start` 和 `end` 是自午夜起的分钟数，同一时段须与查询区间重叠。首尾刚好相接不算重叠。`coverage.origin` 只返回来源类型。`complete` 说明文件或声明范围完整，学校当前开课和余位仍须另行核实。`merged` 含不同时刻的记录，具体以各班 `seen` 为准。

## 本地集成

在可信客户端复用同一契约时，启动命令为本机 Python 解释器，依次传入 `-B`、项目 `cli.py` 的绝对路径与 `mcp`。使用 stdio，无监听端口。MCP 初始化协议版本为 `2025-06-18`。标准输出每行一个 JSON-RPC 消息，工具成功时同时返回 `structuredContent` 和等价 JSON 文本。每个连接每秒最多执行 30 次查询。无效参数使用协议错误，数据不可用使用 `isError`。

网页使用同源 `POST /api/query`，请求形状为 `{"name":"list_terms","args":{}}`。五个接口不提供文件路径、SQL、浏览器、个人模块、已存方案或写入工具。结果可能包含课表及教师字段，客户端如何发送和保存结果由使用者控制。请只在允许处理相应课程数据的环境运行。

## 隔离回归

```powershell
python -B scripts/check_contract.py tmp/contract-example
```

每次选择 `tmp/` 中未使用的子目录。脚本创建临时合成库，逐项比较真实 CLI 子进程、stdio MCP、回环 HTTP 和 Skill 示例，最后逐字节核对合成文件与数据库。已安装 Python MCP SDK 时附加 `--sdk` 可运行独立客户端测试。
