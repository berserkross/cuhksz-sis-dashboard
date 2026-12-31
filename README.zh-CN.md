# CUHKSZ SIS Dashboard

[English](README.md) · [操作与恢复](docs/OPERATIONS.md) · [验收矩阵](docs/PHASE1.md) · [项目进度](PROJECT_STATUS.md) · [开发断点](docs/STATUS.md) · [Windows 选课助手](docs/WINDOWS_CLIENTS.md)

**0.3.0-rc.1**　面向香港中文大学（深圳）的非官方本地查课与排课工具。可以离线搜索、比较快照、保存不同方案，或在本人认证后按需查询一门课。学校端只读，无后台采集，不执行注册、退课、购物车操作或申请提交。

## 快速启动

需要 Python 3.11 或更新版本。离线功能仅用标准库，无需登录。Windows 双击 [run.cmd](run.cmd) 会核对服务版本并用系统 Chrome 打开。也可在项目根目录运行以下命令。

```powershell
python -B app.py
```

访问[本机工作台](http://127.0.0.1:8716/)。保持终端开启，按 Ctrl+C 停止服务。更新版本后重启服务并刷新原标签页。

1. **先试合成示例**。新库提供六个虚构教学班。点「导入数据」可依次导入[静态 JSON](fixtures/synthetic-static.json)和 [v3 JSON](fixtures/synthetic-v3.json)。在「同步历史」打开「周时段不同」，展开查看星期变化。导入 [UTF-8 CSV](fixtures/synthetic.csv) 时需填写学期。
2. **查课与排课**。按 `/` 搜索，完整课号和班号可定位同课各班。按教师和时段进一步筛选。加入候选或选定班次，锁班后生成组合。到「排课与周表」查看冲突、待核项、通勤与早课偏好，比较 A/B/C，复制班号或导出 ICS。余量只代表观察时刻，配对和个人资格须按校方依据核实。
3. **换学期或版本**。顶部选择器用于查看，当前版本在「同步历史」中切换。已保存方案按学期独立，同学期各版本共用。预览导入时先核对覆盖与观察时间。增量保留本次未见的班次。
4. **查课程目录**。独立的「课程目录」可以导入[目录 JSON](fixtures/synthetic-catalog.json)，保留说明及版本，列出已见开课学期。目录覆盖与学期开课分别展示。
5. **找大纲入口**。导入上述样例后，可向已接入的助手提问“查演示目录的 PAP1001H，各版有什么不同，在哪里找大纲？” [`get_course_catalog`](docs/TOOLS.md#课程目录与-course-outline) 返回已保存的目录内容与人工查找路径。不能凭入口判断适用学期、下载权限或大纲正文。

## 按需查询

在线功能另需系统 Chrome。使用 uv 的 Windows 环境可运行 [setup-online.cmd](setup-online.cmd) 准备驱动。点「SIS 查询」打开专用窗口，在校方页面自行完成 SSO/MFA。逐门查询，确认预览后再保存至本机。结束时断开专用窗口。

开课和课程目录已核对真实页面。大纲多版本和下载权限尚未实测。个人中心逐模块、逐次同意，只展示通过校验的临时摘要。课业负荷搜索结果未通过真实格式校验，其他摘要只通过模拟测试。可直接查看标明来源的合成演示。详见[验收范围](docs/PHASE1.md)。

## 本机数据与维护

只监听回环地址。数据库与备份以明文存放在 `local/`。不要转发端口、上传真实文件或分享个人导出。更新前先备份。

```powershell
python -B scripts/maintenance.py check
python -B scripts/maintenance.py backup
python -B cli.py --schema
```

[CLI、MCP 与 Skill](docs/TOOLS.md) 共用六项只读工具。客户端安装与配置由使用者控制。提交前检查文件清单和差异，并执行 `python -B scripts/audit.py --history`。仓库只接收工程文件、文档和合成样例。

[复用取舍](docs/REUSE.md) · [离线回归](.github/workflows/check.yml) · [更新记录](CHANGELOG.md) · [权利说明](LICENSE)
