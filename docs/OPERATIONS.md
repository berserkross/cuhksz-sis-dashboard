# 本机运行与维护

## 按需查询与导入（Phase 1）

直接启动即可使用离线功能。在线组件使用单独的系统 Chrome 窗口。第一次准备依赖时，可在装有 uv 的 Windows 上双击 `setup-online.cmd`，这会准备隔离运行所需的 Python 3.12 和固定版本的 Playwright 与 greenlet，使用已安装的 Chrome。查询进程只使用已就绪的运行环境，缺少依赖会提示，应用不会静默安装浏览器。

1. 选择 **SIS 查询** → **打开专用 Chrome**。在校方登录界面自行完成 SSO/MFA，进入[开课查询](https://registry.cuhk.edu.cn/en/node/442)。不要复制凭据、Cookie 或日常浏览器目录。窗口检查只确认是否有可识别的校方页面。
2. 选择明确的四位学期号，输入完整课号和后缀，必要时选择修读层次。每次只查询一门，等待返回后再操作另一个页面。若停在导航页，只跟随已核对的同源课程搜索组件。程序仅填查询字段、检查结果、展开全部、查看班级详情和返回。页面异常、访问限制、分页不全或学期不符则停止。
3. 结果首先留在内存中，十分钟内可显式保存。首次单课保存会标明范围。增量按学期、规范课号和字符串班号合并，未见班次保留旧观察。旧结果、班号复用和过期预览均不能直接合并。查询不代表已核实资格或关联班。完成后点 **断开并关闭**，只关闭本应用创建的临时窗口。
4. 通过 **导入数据** 选择 UTF-8 CSV、静态 JSON 或 schema_version 为 3 的 JSON。JSON 学期留空自动识别，手动填写时严格匹配。预览中可看到字段差异，格式转换本身也可能造成差异。文件范围不等于学校的全部课程。演示 JSON 使用独立的演示学期。
5. **数据与版本** 中的“查看”仅预览，切换当前版本会写入一条本地记录。旧版本保持可用，切换后同学期的 A/B/C 方案保持。缺失的班号不自动指向其他课程。并发操作遇到版本冲突请刷新再试。只有同一观测范围才适合判断疑似消失。
6. CLI 可用 `python -B app.py --import-json example.json --no-serve`，可选 `--term` 和 `--mode archive` 或 `--mode merge`。CSV 使用 `--import-csv example.csv --term Demo --no-serve`。默认 version 模式会自动启用符合保护规则的新版本，重复导入不会撤销已有回滚。

升级前使用 `python -B scripts/maintenance.py backup`。首次打开会将 v1 库在单次事务里升级到 v2。保留旧备份，切勿使用旧版服务写入新版库。更换代码后应先退出由自己启动的旧服务，重新运行 `run.cmd`。

### 离线浏览器验收

在准备好依赖后，使用项目下新的临时目录，避免混用日常 Chrome。下面两项只用编造数据，第一项覆盖模拟查询，第二项覆盖本地 GUI。输出保留在选定测试目录供人工审阅，不要提交。

```powershell
uv run --offline --no-project --python 3.12 --with playwright==1.65.2 --with greenlet==3.5.6 python -I -B scripts/check_connector.py
uv run --offline --no-project --python 3.12 --with playwright==1.65.2 --with greenlet==3.5.6 python -I -B scripts/check_gui.py tmp/gui-check
```

## 课程目录

**课程目录 → 更新目录** 提供本机 JSON 与专用 Chrome 两种来源。JSON 接受按课号索引的对象，或 `entries` 列表，示例为 [synthetic-catalog.json](../fixtures/synthetic-catalog.json)。点击预览并核对范围后再保存。演示与非演示记录不能混存。变更的内容保留多版，内容相同仅在观察时间较新时更新。

在专用 Chrome 登录学校，进入 **课程管理 → 课程目录 → [浏览目录](https://registry.cuhk.edu.cn/en/node/443)**。有可核实的同源菜单时，工作台也可依次跟随这些入口。输入含后缀的完整课号。只打开学科和目标课程的详情，保留可见的大纲入口状态。多份资料归属不明、权限改变或分页缺失时停止。看到入口不能证明可以下载、适用某个学期或满足修读条件。未找到菜单时请手动回到浏览目录。

开课学期来自各学期当前版本，点学期可回到对应班次。未观察到开课只表示本机已收录的活动版本无记录。独立目录条目不会修改开课表、容量或个人方案。

## 日常使用

1. 在项目根目录双击 `run.cmd`，或执行 `python -B app.py`，用 Chrome 打开 http://127.0.0.1:8716/ 。首次运行会自动创建 SQLite 数据库，空库装入合成演示。启动器检查本机端口上的首页是否与当前版本相同，已有同版本服务时直接复用。
2. 右上角切换快照。按 `/` 聚焦搜索框，输入课号、课程名、教师、教室或班号，用空格组合关键词。课号搜索是包含匹配，注意区分后缀。点击班次查看要求、日期、人数及采集时间。
3. 在 A、B、C 中选择一个方案，用加号加入教学班。主课和习题班需分别选择。方案在本地自动保存，不向学校发送操作。不同学期隔离，同学期多个版本共享方案。若另一窗口先保存，刷新后再编辑。
4. 在“我的课表”查看周视图和冲突。冲突按实际星期、时间和日期区间检测，首尾相接允许。缺日期时按可能冲突处理。未定时间无法排除冲突。已选不同班次的学分按课号去重，冲突或缺失的学分须另核。
5. 导出 ICS 仅写入已知日期和起止时间的时段，使用深圳时区，未处理临时调课、节假日与考试。课程资格、连选要求和可用座位仍须在校方页面复核。不要将个人日历文件上传到仓库。

## 数据契约

使用 [合成模板](../fixtures/synthetic.csv) 或界面的“下载合成模板”。以 UTF-8 编码保存 CSV，可带 BOM。每行代表一个班次，列名须完整且不重复，顺序不限。最多 20,000 行数据、12 MiB。字段包含逗号或换行时用标准 CSV 引号。禁止导入登录数据、学生身份、个人成绩和网络请求记录。

| 字段 | 语义 |
|---|---|
| code, title | 课号和名称，保留字母后缀 |
| number, section, type | 学期内唯一的数字班号、班次、教学类型 |
| status | open、closed、waitlist，其他值标为未知 |
| enrolled, capacity | 非负整数或留空，实际人数可能超过容量 |
| teachers, rooms | 教师、教室，可留空 |
| time | 如 二 13:30–15:20，多段用竖线分隔 |
| dates | 如 2027-01-11 – 2027-05-14，单段共用或按时段对应 |
| units, seen, requirements | 学分、含时区的采集时间、选课要求 |

指定稳定的学期标识。相同学期和相同字节的 CSV 只保存一次，内容不同则新增快照。界面显示的采集时间取自记录，导入时间单独显示。只有同一学期的快照可比较，按课号与班号识别班次，忽略仅采集时间变化。缺失不能直接解读为取消开课。SIS 人工核对时，注意结果分页及“查看所有区段”。

命令行批量导入示例使用项目内合成文件。

```sh
python -B app.py --term demo --import-csv fixtures/synthetic.csv --no-serve
python -B app.py --port 8716
```

## 备份和断点恢复

数据库路径为 `local/dashboard.sqlite3`，明文保存。该服务仅绑定本机回环，默认信任本机账户和本机进程，不适用于共享服务器。不要做端口转发、隧道或公开部署。

```sh
python -B scripts/maintenance.py check
python -B scripts/maintenance.py backup
```

备份放在 `local/backups/`，文件名为 UTC 时间。备份完成后会复核 SQLite 完整性、班次数、课程数和方案引用。备份同样包含个人数据，请保管在受控目录。

恢复前先停止本项目服务。前台运行可用 Ctrl+C。隐藏服务请在任务管理器核对 Python 命令行与本机监听端口，只处理本项目进程。将现用数据库及同名前缀的日志文件一并移到安全位置留作回滚。使用自己生成的文件名替换下面的示例，已有数据库时恢复命令会拒绝覆盖。

```sh
python -B scripts/maintenance.py restore backup-YYYYMMDD-HHMMSS.sqlite3
python -B scripts/maintenance.py check
```

若恢复失败，保留原件和备份，将不完整目标单独移开后再重试。升级前备份，升级后检查。网页资源更新后刷新，Python 代码更新后重启服务。项目进度见 [开发断点](../PROJECT_STATUS.md)。

## 开发与发布

本地运行只需要 Python 3.11+。开发测试另用 Node 22.7+ 和 Git。测试独立使用合成数据和内存数据库。

```sh
python -B -m unittest discover -s tests
node --check web/app.js
node --test tests/planner.mjs tests/comparison.mjs
git diff --cached --check
python -B scripts/audit.py --history
```

提交前核对每个文件的来源、授权、内容以及 Git 作者邮箱。审计失败时先定位文件再修复，不能跳过检查。审计报告的文件标识是 Git 相对路径字节的 SHA-256 前 12 位。CI 是发布后的回归检查，上传前仍需在本机审查。不要提交数据库、真实样本、浏览器记录、交接原件或机器路径。
