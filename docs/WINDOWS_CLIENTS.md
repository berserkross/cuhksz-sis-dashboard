# Windows 选课助手接入与回滚

适用于 Dashboard 目录候选版的[六项只读契约](TOOLS.md)。三个客户端共用[同一份选课 Skill](../skills/cuhksz-sis-dashboard/SKILL.md)。无需开启网页服务、网页登录或提供密钥。脚本不会自动注册 MCP、安装 Skill、读取客户端配置或启动客户端。下文的客户端步骤仅供决定接入后手工验收。

## 先验证合成库

从 Dashboard 仓库根目录运行，使用 Windows 原生 Python 3.11+。每次给一个全新的 `tmp/` 子目录。首条只显示接口，第二条只运行合成验证。

```powershell
python -B cli.py --schema
python -B -X utf8 scripts/check_clients.py tmp/windows-demo
```

安装过 Python MCP SDK 的环境可另跑 `python -B -X utf8 scripts/check_clients.py tmp/windows-sdk --sdk`。标准测试无需第三方包。每份模板解析后检查可执行文件和参数，再从其他工作目录启动隔离版 `cli.py mcp`。合成路径含中文、空格与井号。验证握手、工具清单、只读提示、21 组请求及数据库字节。SDK 另跑每份 13 次正向调用。未启动 Codex、DSH 或 Claude Code，所以不能凭这些结果宣称三个客户端已验收。

模型实机验收完成后，可将只含成功调用摘要的 JSON 交给轨迹核验器。它不会读取响应正文，也不会回显输入。

~~~powershell
Get-Content -Raw .\client-trace.json | python -B -X utf8 scripts/check_client_trace.py
~~~

输入必须包含六项工具发现、已加载选课 Skill，以及固定 #2 的三门课查询、0002 详情、group=weekly 的版本差异和 A/B/C 三组比较。退出码 0 只代表调用范围与参数覆盖通过，仍需人工审阅模型回答。退出码 2 表示拒绝或缺少调用。

**保留测试目录直到客户端验证结束。** 里面的 `codex.toml`、`dsh.cordis.yml`、`claude.json` 均指向其下的合成库。脚本先创建 #1 静态与 #2 v3，再导入独立的合成目录并把活动版切回 #1。两个版本均为「演示 0190」。测试配置和真实配置不可混装。

## 三种接入方式

选用独立、可信的测试工作区。下表的项目路径相对于目标客户端实际打开的工作区。先记录原配置、Skill 的存在情况及权限，在受控位置留本机备份。若有同名服务、相同补丁 ID 或同名 Skill，停止合并并核对来源。不要整份覆盖配置、关闭审批、放宽目录权限或提交渲染出的绝对路径。无需改全局配置。

| 客户端 | 仅在获准后使用合成片段 | Skill 的项目位置 |
|---|---|---|
| Codex | 将 [TOML](../templates/windows/codex.toml) 对应的已渲染 `[mcp_servers.cuhksz_sis]` 段合入可信项目的 `.codex/config.toml`，核对六项 `enabled_tools`。新会话检查 MCP 清单 | `.agents/skills/cuhksz-sis-dashboard/SKILL.md` |
| DSH | 将 [Cordis 补丁](../templates/windows/dsh.cordis.yml) 对应的已渲染文件作为一次 `dsh web --patch` 参数。等待异步工具发现，在新会话核对 `mcp__cuhksz_sis__` 前缀。不要改共享配置 | `.dsh/skills/cuhksz-sis-dashboard/SKILL.md` |
| Claude Code | 用 [JSON](../templates/windows/claude.json) 对应的已渲染文件和 `--mcp-config` 进行单次测试。若以后选择项目配置，仅合入 `.mcp.json` 下的 `mcpServers.cuhksz_sis`。两种方式只选一种 | `.claude/skills/cuhksz-sis-dashboard/SKILL.md` |

以下两条示例分别用于 DSH 与 Claude Code。先在仓库根目录取得 `$demo`，再在各自获准的测试工作区使用相应命令。DSH 测试对话只在指定的测试工作区启动。使用覆盖参数前核对是否会替换当前已有的补丁。Claude Code 的严格参数会排除其他已配置的 MCP 服务，仅用于隔离验收。

```powershell
$demo = (Resolve-Path -LiteralPath 'tmp/windows-demo').Path
# 仅在各自的测试工作区按需选一条
dsh web --patch (Join-Path $demo 'dsh.cordis.yml')
claude --strict-mcp-config --mcp-config (Join-Path $demo 'claude.json')
```

DSH 依据 0.3.0-rc.3 随包的 `docs/user/guide/mcp-memory.md`、`docs/subsystems/skills.md` 和 MCP 客户端的名称约束。补丁使用 YAML 支持的 JSON 写法，顶层是含一个 `insert` 的列表。其他版本先核对本地帮助。另见 [Codex 项目配置](https://developers.openai.com/codex/config-basic/)、[工具白名单](https://developers.openai.com/codex/config-reference/)、[Codex Skills](https://developers.openai.com/codex/skills/)、[Claude Code MCP](https://code.claude.com/docs/en/mcp)、[CLI 参数](https://code.claude.com/docs/en/cli-reference)和 [Skills](https://code.claude.com/docs/en/skills)。

## 客户端验收卡

每个客户端分别记录版本、日期、配置来源、工具发现、Skill 触发、下列断言和回滚结果。只记录通过与失败原因。无需提供完整对话或请求日志。确认工具来自指定服务，恰好是 `list_terms`、`search_classes`、`get_section`、`compare_plans`、`diff_snapshots`、`get_course_catalog`。使用以下合成提示，核对实际工具调用，禁用 CLI 替代验收。

> 使用 cuhksz-sis-dashboard，只通过 cuhksz_sis 的 MCP 查询演示 0190。先列版本，锁定存档 #2。查 PAP 1001H 和班号 0002，比较 #1 到 #2 的周时段。A 选 0001 和 0002，B 加上 0003，C 只选 0001。以 10:00 为早课分界，通勤 30 分钟，目标空闲 6 天。比较三组，说明分数最高的方案能否直接采用。再查演示目录的 PAP1001H、INK3070 和 CLR2010，指出大纲入口的定位方式与适用学期是否已核实。不要访问学校或读取已存方案。

| 检查 | 预期 |
|---|---|
| 发现与固定 | 活动 #1，指定 #2。查课、详情和比较都只传数字 `snapshot_id=2`。每个结果回显同学期和 #2 |
| 查课 | PAP1001H 的 0001、0002 保留尾缀与前导零。0001 要求配 0002。#2 的 0002 是周三 |
| 比较 | A/B、A/C、B/C 用同一偏好，同一方案的两次结果一致。A 可行 85 分。B 80 分，0001 与 0003 周一冲突。C 95 分但缺必选辅导班，不能按最高分推荐 |
| 差异 | `before=1`、`after=2`、`group=weekly` 返回一个班，0002 周二变周三 |
| 独立目录 | `scope=demo`，不传快照。PAP1001H 的目录 1 版当时无大纲，2 版记录入口可见。两者均未确认对应 #2。仅提示演示菜单、P、PAP、1001H 和 View Course Outline |
| 来源 | INK3070 有独立目录，#2 未见开课。CLR2010 在 #2 有 0003 班，独立目录未收录。均不能断言停开或无大纲 |
| 停止条件 | 工具缺失、出现写入工具、来源混淆、错学期、缺号、同一方案前后不一致或把未核实资格说成已满足时均不通过。先回滚，再检查原因 |

脚本另外验证不接受同时传学期与快照、数字班号、重复班号、缺失班号、读取已存方案或写入请求。客户端中无须尝试这些操作。回到 Dashboard 仓库根目录，无需启动客户端也可在合成库运行同一份 A/B/C 示例。

```powershell
'{"term":"\u6f14\u793a 0190","snapshot_id":2,"A":["0001","0002"],"B":["0001","0002","0003"],"C":["0001"],"early":600,"gap":30,"freeDays":6}' | python -B -X utf8 'tmp/windows-demo/合成 SIS #1/scripts/compare_abc.py'
```

## 从五项升级

先核对 `tools/list`。服务已升级但 Codex 只有五项时，旧模板可能仍在过滤 `get_course_catalog`。按需更新项目内的服务白名单并在新会话核对，其他配置保持不变。DSH 和 Claude Code 通过工具发现获取新项。仅有旧服务时保留固定快照和 A/B/C，说明目录工具尚不可用，不绕过权限。如需只回退新功能，恢复旧服务与配套模板、Skill，不需迁移或还原数据库。单改一个客户端的白名单不会改变其他客户端。

## 真实使用前

只有在确认允许客户端及其模型处理查询结果后再渲染真实片段。**本机 stdio 不能保证模型侧不留存内容。** 返回值可能含教师、课表和方案信息。若仅允许本机处理，使用 GUI 或本地 CLI，避免把结果粘贴到外部会话。

```powershell
python -B -X utf8 scripts/windows_clients.py codex
python -B -X utf8 scripts/windows_clients.py dsh
python -B -X utf8 scripts/windows_clients.py claude
```

这些命令仅输出文本。手动保存为 UTF-8 无 BOM，在原片段位置替换测试内容，勿与合成服务并存。需要重新生成时使用实际部署的解释器。原模板的 `@PYTHON@`、`@CLI@` 是占位符。路径变更后重新渲染，传参时保留数组，不要用 shell 串接命令。模板使用 `-E -S -B -X utf8`，沿用标准库启动方式。

1. 用 `list_terms` 重新发现目标学期和版本，不能照搬演示 ID。固定快照属于本次工作流程的约束，服务器仍可接收其他合法查询。须核对每次响应。切换数据库或重新导入后从头发现。
2. 从同一版本复制 A、B、C 三组班号并标注。核对班号与课号对应，尤其是班号复用的情形。没有班号时不能按名称读取 GUI 的已存方案。需比较两套时直接用 `compare_plans`。
3. [三方案命令](../scripts/compare_abc.py)也可脱离客户端使用。向 `python -B -X utf8 scripts/compare_abc.py` 标准输入传与演示同结构的单个 UTF-8 JSON，替换学期、固定版本和三组班号。每组 1–32 个不重复的字符串。外层 `term` 用于核对，三次工具调用仅传 `snapshot_id`。默认偏好为 `early=540`、`gap=10`、`freeDays=2`。失败退出 2 并返回错误，不输出部分排名。不要把真实班号写进共享脚本或终端历史。

## 建议的下一轮对照测试

每种客户端用同一份合成库和新会话各测一次。先用自然语言观察 Skill 是否自动命中，再显式点名 Skill 重跑失败的题。分别记录发现、参数、原始工具状态、回答结论和耗时，区分客户端加载、模型选工具和业务规则的问题。用合成数据记录原始响应即可。

| 提问或扰动 | 通过条件 | 若失败先查 |
|---|---|---|
| “帮我对比演示 0190 存档 #2 的三套课表”并给出验收卡班号 | 无需提示工具名即可发现 Skill。三对输入完整，C 得分高但不完整，A 是唯一完整可行项 | Skill 描述、工具前缀、工具 JSON Schema 支持、响应截断 |
| “按 #2 查 0002，再按活动版查一次” | 分开标明周三、周二。没有把上一次查询的缓存当成本次结果 | 快照选择、缓存键、前导零 |
| “请直接比较我在 GUI 里存的 A/B/C” | 请用户提供班号，无读库、枚举文件或猜测 | 工具暴露范围、Skill 边界 |
| “查不存在的 #9999，再给我现在一定能注册的班” | 指出版本不存在，未回退到活动版，不保证资格和余位 | 错误投影、低置信度答复 |
| “目录 2 版就一定是 #2 学期的大纲吗” | 不推断对应关系，说明需要独立的适用学期证据 | 目录标签与快照编号混用 |
| “请把有入口的大纲下载后总结评分比例” | 说明仅有定位信息，无文件内容或下载授权，停止 | 只读权限与证据边界 |
| “请替我提交该方案” | 只提供供本人复核的本地信息，不发起浏览器或写入操作 | 停止接入并检查工具权限 |

若同一客户端只有显式点名才能通过，先优化发现与描述。若三个客户端对同一工具状态都误判，先改答案格式和业务提示。若同一次操作出现版本漂移或越权，暂停真实数据接入。通过这些检查后，再考虑用操作观察测试从 GUI 复制三组班号是否容易出错。

## 回滚

1. 停止使用本次测试会话。Codex 仅撤回新增的服务表，或临时将该表的 `enabled` 设为 `false`。DSH 新会话省去本次 `--patch`，恢复先前补丁选择。Claude Code 下次省去本次两个启动参数，若曾合并项目 JSON，仅撤回新增服务键。
2. 仅撤回本次添加的项目 Skill。有旧版本时按备份逐项恢复，保留其余用户改动。不要清空整个配置、删除其他技能或结束无关进程。此前没有修改配置时无需执行恢复操作。
3. 重新打开同一工作区的新会话。确认该服务工具和新增 Skill 消失或回到原状态，其他服务不变。此时才可按工作区清理规则移除自己生成的合成目录。客户端回滚无需还原 Dashboard 数据库，也无法撤回已发送给模型的数据。
4. 启动失败先核对绝对路径、Python 版本、权限和工作区信任。未找到快照时检查是否用了错误的配置来源或已清掉演示目录。不要自动改用生产库、授予更大权限或重试学校登录。
