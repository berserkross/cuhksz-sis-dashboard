# 本机运行与维护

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
