# Phase 0.5 采集器 Windows 离线复验

2026-12-27，Windows x64（构建 26300），Python 3.12.16，Playwright 1.65.2，系统 Chrome 159.0.8154.113。交接清单指定 `cuhksz_sis_scraper` 0.1.0（AGPL-3.0-only），提交 `027de1eb4749297e489fcf5f0097fc24088a8322`。压缩包及两份合成样本的 SHA-256 均与清单相符。包内无 Git 历史，无法独立确认提交归属。

**61 项中 60 项通过，1 项断言失败，0 项跳过。** 46 项非浏览器测试、5 项目录模拟、7 项登录模拟和 1 项嵌套弹窗全部通过。另用原版 `models.validate_catalog` 分别校验两份合成 v3，两份均通过，每份 3 个开课条目、4 个班。

## 两项恢复回归

`tests/test_tabs.py` 的 `TabTests` 中，每项用全新配置独立跑两次，复跑不重复计数。

| 方法 | 结果 | 观察 |
| --- | --- | --- |
| `test_repeated_exports_close_attempt_pages_before_session_restore` | 2/2 通过 | 重试前旧查询页已关闭，三次启动均只有一页。 |
| `test_exports_retire_restored_sis_and_untracked_tabs_across_sessions` | 2/2 失败 | 第 86 行预期只剩无关页，实际还保留 3 个 Chrome 错误页。后续测试 Cookie 断言未执行。 |

**失败分类为断网恢复场景下的标签识别问题。** 首次启动的模拟路由没有跨进程保留。恢复后，三个地址都显示为 `chrome-error://chromewebdata/`，按当前 URL 分类的 `_restored_query` 无法识别它们。单独对照时，核对这三页的导航历史后，在第二次启动时原位重放首次的三份内存响应，原测试的标签和 Cookie 断言均通过。对照改变了恢复条件，未计入通过数。不能据此推断真实站点的恢复行为。

## 离线复现

1. 仅取采集器源码、测试及依赖元数据，按 `uv.lock` 只读加载已缓存的 Windows 依赖。将 `src` 加入导入路径，工作目录、用户配置、`TEMP` 和 `TMP` 均指向空白测试目录。设置 `SIS_TEST_CHANNEL=chrome`，仅用系统 Chrome 无头运行。
2. 先在启动器禁止 Python 对外连接及非测试子进程。Chrome 启动时加入 `--host-resolver-rules=MAP * ~NOTFOUND`、`--proxy-server=http://offline.invalid:9` 和 `--proxy-bypass-list=<-loopback>`，禁用后台联网。上下文设 `offline=True`、`service_workers="block"`，先注册全匹配拒绝路由，再让测试注册内存响应。保留原恢复参数。无法保证启动期断网时跳过浏览器组。
3. 用 `unittest.defaultTestLoader.discover("tests")` 按上述分组串行执行。两项恢复测试各用独立子进程，单次 Chrome 启动限 18 秒，单项总限 80 秒。初试的调试管道错误和启动超时归为环境问题，使用隔离短路径及 Chrome 自身沙箱后重跑。全程未运行线上采集或使用日常浏览器配置。
