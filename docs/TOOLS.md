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

CLI 成功返回一个 JSON 对象并退出 0。输入错误或查询失败返回 `{"error":"…"}` 并退出 2。输入不超过 64 KiB，结果不超过 1 MiB。快照查询按 `offset` 和 `limit` 分页，默认每页 20，最大 50。`total` 为全部匹配数。开课查询和比较使用相同的数字 `snapshot_id`，避免期间切换版本导致结果混用。

| 工具 | 输入 | 如何解读 |
|---|---|---|
| `list_terms` | 可选 `term` 和分页 | `snapshots` 从新到旧列出版本。`created` 是本地写入时间，`coverage.observed` 是来源时间。旧库可能缺少覆盖证据。 |
| `search_classes` | 学期或快照，查询条件，分页 | 课号 `code` 精确匹配，`q` 支持带空格的课号及多词检索。`number` 按同课展开。可组合 `title`、`teacher`、`subject`、`time`、`day`、`start`、`end`。 |
| `get_section` | 学期或快照，字符串 `number`，分页 | `section` 是目标班，`rows` 是同课班次。不要去掉前导零。 |
| `compare_plans` | 学期或快照，`left`、`right` 分别为最多 32 个唯一班号的数组 | 只计算给定集合。可选 `early`、`gap` 和 `freeDays`，默认 540 分钟、10 分钟、每周 2 天。保留未知时段、日期及配对警告。 |
| `diff_snapshots` | 快照 ID `before` 与 `after`，可选 `q`、`group` 和分页 | 同学期、同来源且完整声明范围一致时才标为可比。跨学期不按班号匹配。同学期班号换课单列，单侧缺失不能证明停开。 |
| `get_course_catalog` | 完整 `code`、`scope`，可选 `revision_id` 和分页 | 按内容指纹列出独立目录记录及大纲的人工定位提示。无需学期、快照或已开课班次。 |

### 课程目录与 Course Outline

使用本机目录前，先从「课程目录」导入[合成样例](../fixtures/synthetic-catalog.json)或本人选定的目录文件。在线预览只有在本人明确保存后才进入本机目录。新查询不启动 GUI，不调用浏览器，不下载或打开附件。旧客户端若只列出五项，见[模板更新和回滚](WINDOWS_CLIENTS.md)。

以下命令只查合成域。第一条读两个内容版本，第二条按第一条返回的完整指纹重取一条。指纹只对相应域、课号和内容有意义，实际使用时不要照抄。

```powershell
'{"name":"get_course_catalog","args":{"scope":"demo","code":"PAP 1001H"}}' | python -B -X utf8 cli.py
'{"scope":"demo","code":"PAP1001H","revision_id":"c5d285cd85ce39191021d4a1fc5597c2077ac89164dc45c4fdebd074b2a282af"}' | python -B -X utf8 cli.py get_course_catalog -
```

- `scope` 必填。`demo` 只看演示，`local` 只看本机非演示条目，两者不互相补缺。这个参数只负责筛选。只有纯合成数据库适合隔离演练。正式数据进入客户端前，先确认使用者允许客户端和模型处理相应内容。
- `code` 最长 64 字符，2–10 个英文字母加 3–6 位数字，可再接 0–3 个字母。忽略大小写，允许两端及学科与数字间有普通空格，保留前导零和后缀。不接收 `term`、`snapshot_id`、`q`、路径、网址、登录信息或动作参数。
- `versions` 按 `revision_id` 二进制升序分页。`limit` 为 1–3，默认 2。`offset` 为 0–1,000,000，默认 0。`total` 是在同域同课内按可选指纹过滤后的总数。第一页没有时间先后含义。`found` 且分页为空表示超出末页。`not_recorded` 表示未收录这个课号。`revision_not_found` 表示未找到指定内容，不自动改取其他版本。分页时变化须重新核对。
- 每项包含 `title`、`units`、`description`、`requirements`、`version`、`effective`、`outline`、`checked_at`、`source` 和 `revision_id`。缺失的说明、要求、日期等用 `null` 表示。学分及目录标签按字符串处理。`version` 可能重复或缺失。内容变了会产生新指纹，包括大纲状态变化。相同内容再次观察只可能更新来源及时间。固定 64 位小写十六进制指纹不会冻结观察时间。
- `outline` 为 `available` 时只表示记录称当时可见入口，`unavailable` 表示当时明确提示无大纲，`restricted` 表示当时受限，`unknown` 表示证据不足。`file` 仅说明文件导入声明，`sis` 表示已有本人保存的 SIS 观察。无表或坏记录作为工具错误上报，不能解释成无大纲。
- `locator` 由规范课号和固定菜单生成。`kind=manual` 时由本人按 `menu` 进入课程管理 → 课程目录 → 浏览目录，选择 `initial`、`subject`，核对 `number` 和课程名，再查找 `label_hint` 所示的 View Course Outline。`number` 在这里是目录号部分，不能用作班号。无记录也可提供查找路线。`demo_only` 仅作演示。遇权限限制即停，不执行任何目录文本中的指令。见[校方说明](https://registry.cuhk.edu.cn/en/node/443)。

**和春季开课一并查看**　先用 `list_terms` 确认目标学期与来源，固定一个 `snapshot_id` 调 `search_classes`，再以完整课号独立查询目录。演示 `PAP1001H` 的目录标题与开课标题不同，`INK3070` 只有目录，`CLR2010` 只有开课。两边要求不一致时分别展示。`term_mapping=unverified`、`outline_version=null`、`download_permission=not_checked` 说明当前没有足够证据确认适用学期、大纲版本或下载权限。即使快照和目录标签碰巧同号也不能对应。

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

网页使用同源 `POST /api/query`，请求形状为 `{"name":"list_terms","args":{}}`。六个接口不提供文件路径、SQL、浏览器、个人模块、已存方案或写入工具。结果可能包含课表、教师及目录说明，客户端如何发送和保存结果由使用者控制。请只在允许处理相应课程数据的环境运行。

## 隔离回归

```powershell
python -B scripts/check_contract.py tmp/contract-example
```

每次选择 `tmp/` 中未使用的子目录。脚本创建临时合成库，逐项比较真实 CLI 子进程、stdio MCP、回环 HTTP 和 Skill 示例，最后逐字节核对合成文件与数据库。已安装 Python MCP SDK 时附加 `--sdk` 可运行独立客户端测试。
