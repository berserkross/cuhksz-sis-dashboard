# Phase 0.5 复用决策

> Phase 1 已按下述取舍实施。离线核心沿用标准库、SQLite 和原生网页，按需在线读取另启固定依赖的 Chrome 驱动。[工作台对照](SCHEDULER_CHECK.md)补充了浏览器验证。[验收矩阵](PHASE1.md)记录尚未取得的证据。

2026-12-27（UTC+8）复核。保留现有 Python 标准库、SQLite、原生 JavaScript、回环 HTTP 和 CSV 导入。当前没有足以抵消迁移风险的新运行时依赖。新逻辑先通过纯函数和只读查询层验证，后续由同一个服务向 GUI 和本机工具提供数据。保留现有计划和历史记录。

## 核查范围

下表覆盖研究清单的 48 个条目（含部署、镜像与同源项目），按本项目缺口重新分组。前两个在固定提交离线复验，另三个直接核查指定源码。其余根据交接研究和本项目实际需求筛选，部分核对远端版本，未逐个运行或审计许可。编号沿用原清单顺序。

- [Joxos/sislib · b88cdc9](https://github.com/Joxos/sislib/blob/b88cdc9c926af92ba3bac8338b79096443b11c53/packages/cuhksz-sislib/src/peoplesoft/myApplication.ts)
- [owfadev/owfa-cuhksz · 7440bbd](https://github.com/owfadev/owfa-cuhksz/blob/7440bbdb738b2c1c34a6e6ace5abb7b80f78b8f3/connectors/cuhksz-cli/siscli/parser.py)
- [LKCY23/SIS-MCP · 5d43a71](https://github.com/LKCY23/SIS-MCP/blob/5d43a71fac342c9c3b73b8333215e03df25aa6e3/src/mcp_server_sis/sis.py)
- [5ext9fca/cuhksz_sis_scraper · 027de1e](https://github.com/5ext9fca/cuhksz_sis_scraper/blob/027de1eb4749297e489fcf5f0097fc24088a8322/pyproject.toml)
- [5ext9fca/cuhksz_course_scheduler · bf47e7c](https://github.com/5ext9fca/cuhksz_course_scheduler/blob/bf47e7c8c4c0b3631e559c9b8cb77c006b341280/pyproject.toml)

两项核心上游在核对时均无更新的默认分支提交。两者标明 AGPL-3.0-only，固定版本只在本机隔离运行，未复制实现、资源或课程数据到本仓库。拟引入源码前需逐项确认版本、许可、署名、修改及分发义务。技术拆分不替代许可判断。详见[采集器复验](SCRAPER_CHECK.md)和[工作台复验](SCHEDULER_CHECK.md)。

| 条目 | 处理 | 对当前实现的影响 |
|---|---|---|
| 1. [5ext9fca/cuhksz_sis_scraper](https://github.com/5ext9fca/cuhksz_sis_scraper/tree/027de1eb4749297e489fcf5f0097fc24088a8322) | 隔离复验 | 把 v3 校验、标签页重启、模拟登录作为兼容性对照。恢复失败需独立处理，暂停直接接入。 |
| 2. [5ext9fca/cuhksz_course_scheduler](https://github.com/5ext9fca/cuhksz_course_scheduler/tree/bf47e7c8c4c0b3631e559c9b8cb77c006b341280) | 隔离复验 | 保留合成导入和穷举参照，未知讲辅规则须显式待核。禁用会同步个人记录的一键刷新。 |
| 3. [Joxos/sislib](https://github.com/Joxos/sislib/tree/b88cdc9c926af92ba3bac8338b79096443b11c53) | 研究接口 | 借鉴申请类型、状态检索的边界。搜索返回网页，审批流另验。子包的 MIT 标记不能代表整个站点，排除写入路径。 |
| 4. [owfadev/owfa-cuhksz](https://github.com/owfadev/owfa-cuhksz/tree/7440bbdb738b2c1c34a6e6ace5abb7b80f78b8f3) | 研究接口 | 复核个人中心和暑期学期选择。只提取授权模块的最少字段，学期用可见回显确认。 |
| 5. [LKCY23/SIS-MCP](https://github.com/LKCY23/SIS-MCP/tree/5d43a71fac342c9c3b73b8333215e03df25aa6e3) | 研究接口 | 沿用工具划分，改用受限参数和结构化输出，拒绝任意会话操作。 |
| 6. [Josh-Zhangccc/better-sissearch-source](https://github.com/Josh-Zhangccc/better-sissearch-source/tree/0084e4d418a77ecb7ee891dcf2df4af40cf8c9b1)、7. [Josh-Zhangccc/better-sissearch](https://github.com/Josh-Zhangccc/better-sissearch/tree/c967e8b8ba489052e723d4989da8b8b924ea3ea2) | 格式对照 | 源码与部署视为同一产品。保留静态导入，拒绝把代表班详情扩到其他班。 |
| 8. [rrr090/cuhksz-course-explorer](https://github.com/rrr090/cuhksz-course-explorer/tree/33469f1742104bb3857cc746ca0ace5c860bcf68)、12. [Harlan66/cuhk-courseplan](https://github.com/Harlan66/cuhk-courseplan/tree/ad42f60732d7c45831d97e93195ca0669bf3da6d)、14. [jsyzlbw/courses-schedular](https://github.com/jsyzlbw/courses-schedular/tree/7eb6cc416be076e7e5c8b0638cea645144f9af13)、19. [qCanoe/CSC4130_project](https://github.com/qCanoe/CSC4130_project/tree/32527713a1788e6ee9bb05a7b8061f0a67c5b488)、25. [Aplkalex/Queuesis](https://github.com/Aplkalex/Queuesis/tree/711f8c6465af80b1c6c3a9c855a36e28c323f7b0)、29. [GowshikRajan/scheduler-udst-revamp](https://github.com/GowshikRajan/scheduler-udst-revamp/tree/82912c0a69ddb886994bdaa9bd9a3cf442afd4f4)、35. [nusmodifications/nusmods](https://github.com/nusmodifications/nusmods/tree/c85387aa566413c673a0cc3d0dabf40804a90ac8) | 交互参考 | 取搜索截断提示、候选联动和多方案比较思路。跨学校的周次、资格、课程组件须用本地证据复核。 |
| 9. [sukiii-gary/cuhksz-course-planner](https://github.com/sukiii-gary/cuhksz-course-planner/tree/54a7f249b6fe0ab4cb877284d18a72e8f491391d)、11. [unko-wn/cuhksz-course-planner](https://github.com/unko-wn/cuhksz-course-planner/tree/4f5d86af91fc8eea3e71909b9105238119c2ec31)、17. [byn17Z/course-selection](https://github.com/byn17Z/course-selection/tree/aecebace76371d18c0f004d226a042e68b81d6bb)、21. [Depersonalizc/CSC4001-Better-SIS](https://github.com/Depersonalizc/CSC4001-Better-SIS/tree/7a0d4c231e6f653e408c465cf8c71e98fca5c923) | 降级参考 | 人工文件输入优先。暂缓粘贴 HTML、绑定历史页面和写死通勤间隔。 |
| 10. [Mattya-Liang/awesome-cuhksz](https://github.com/Mattya-Liang/awesome-cuhksz/tree/c23a32fad33b52b69ac91261d4b5b38b867464c8)、22. [Mattya-Liang/CUHKSZ-SIS-ICS-Creator](https://github.com/Mattya-Liang/CUHKSZ-SIS-ICS-Creator/tree/36493d88628757f296e7f1f11a3d19c84c1f8b2a)、26. [TOHgoto/cuhk-timetable-exporter](https://github.com/TOHgoto/cuhk-timetable-exporter/tree/8cc612e0034d384ad37369bff995e7865584589b)、30. [zmievsa/unischeduler_web_ts](https://github.com/zmievsa/unischeduler_web_ts/tree/d343ccc6bf92515573943ee1fe19cdea2c61547d)、41. [demogv/ClassScheduleToICS](https://gitlab.com/demogv/ClassScheduleToICS/-/tree/03b44447efd4df6989f62e7bf3d1fef72277d7f4) | 用例参考 | 沿用本项目 ICS 输出。补跨行、首课日期、去重和个人日历边界即可，无需第二套导出器。 |
| 13. [cutopia-labs/cuhk-course-data](https://github.com/cutopia-labs/cuhk-course-data/tree/4ab23bb5b90d7c9a041b472054584933738e41a4)、20. [CUHKSZ-SIS/CUHKSZ-SIS.github.io](https://github.com/CUHKSZ-SIS/CUHKSZ-SIS.github.io/tree/534c72274e320f4ea7aab0431221f39240173f3a)、24. [cutopia-labs/CUtopia](https://github.com/cutopia-labs/CUtopia/tree/3a74f0832b11177efaec1db3a00528582e15f023)、43. [modulplaner/frontend](https://gitlab.fhnw.ch/modulplaner/frontend)、44. [modulplaner/backend](https://gitlab.fhnw.ch/modulplaner/backend)、45. [uvic-course-scheduler/uvic-course-scraper](https://gitlab.com/uvic-course-scheduler/uvic-course-scraper)、46. [uvic-course-scheduler/course-scheduler](https://gitlab.com/uvic-course-scheduler/course-scheduler)、47. [ums.development/brightspace-etl](https://gitlab.com/ums.development/brightspace-etl) | 结构参考 | 分开存来源与修订，保留离线回放能力。第三方数据、学校管理接口和云发布均不接入。 |
| 15. [owfadev/owfa-registry](https://github.com/owfadev/owfa-registry/tree/2225d8e06c6377cff94df1df86ae9334d855f924)、16. [BetterAndBetterII/Chat-With-CUHKSZ](https://github.com/BetterAndBetterII/Chat-With-CUHKSZ/tree/0babd0df59176d6b9c1dabe776b8e2b6840f4613)、23. [645-t/cuhksz-course-helper-Agent-Skill](https://github.com/645-t/cuhksz-course-helper-Agent-Skill/tree/f84cb62e45862faba759283fbcb8089b76cb1e1f) | 排除 | 包索引、问答和课程材料整理无法证明当期开课及个人权限。 |
| 18. [grantdehoog/penn-course-mcp](https://github.com/grantdehoog/penn-course-mcp/tree/3534b2869e4dadd12dd4a88c9c33069f9e17c151)、28. [johnnyrobot/laccd-class-search-cli](https://github.com/johnnyrobot/laccd-class-search-cli/tree/339af5862311cea85025b39543313ff9e9479791)、32. [Lucasuiii/fudan-campus-mcp](https://github.com/Lucasuiii/fudan-campus-mcp/tree/8809e656e9cc86bebefcf5dd0002f7b31f20bdd0)、34. [RichardYi-SYSU/sysu-jwxt-mcp](https://github.com/RichardYi-SYSU/sysu-jwxt-mcp/tree/d0e9d9359d8f29993c60bb09e5ce860f449a8b12)、36. [c-wenlong/nusmods-mcp](https://github.com/c-wenlong/nusmods-mcp/tree/1a97ab8301ddeba9558ab154b62499d06cb16873) | 契约参考 | 共享查询接口，显式指定学期、只读字段和范围。异校访客权限与会话彼此隔离。 |
| 27. [Gameboy612/CUHK-CUSIS-Registration](https://github.com/Gameboy612/CUHK-CUSIS-Registration/tree/205d7bd5f6ab95278b508af6930703bad4d52662)、31. [rosshamish/classtime](https://github.com/rosshamish/classtime/tree/42b704def7be2893c73cf4682d78a20524d27cc7)、48. [MEGASTACK/classtime](https://gitlab.com/MEGASTACK/classtime) | 测试参考 | 借鉴穷举和教学组件关联案例。排除注册动作和已弃用实现。 |
| 33. [ZilaiWang/njfu-mcp](https://github.com/ZilaiWang/njfu-mcp/tree/eea2f3b1d4e29fb86215ef70a51c58aa80957d5f)、40. [nickqyz/cuhksz-sis-seat-monitor](https://github.com/nickqyz/cuhksz-sis-seat-monitor/tree/028253c963ec5ac8a329ac38e05ff876e1fe4ef1)、42. [demogv/ClassScheduleToICS-track](https://gitlab.com/demogv/ClassScheduleToICS-track) | 排除 | 分别存在使用条件待核、持续轮询或跟踪风险。 |
| 37. [UniTime/cpsolver](https://github.com/UniTime/cpsolver/tree/956649b757f49b95a63bb2923fb670c1454bd445)、38. [google/or-tools](https://github.com/google/or-tools/tree/017b6e219a35be26bc8ae6ce5b23218e8f606549) | 延后 | 小规模自有求解器先与穷举对照。规模或偏好复杂度有证据超出预算后再评估 CP-SAT。 |
| 39. [fzyzcjy/CUHKSZHelper](https://github.com/fzyzcjy/CUHKSZHelper/tree/b06350ce5dfc372d59c642f235cc819c8481945c) | 历史参考 | 按入口漂移组织回归场景，历史定位器须重新核实。 |

## 后续边界

- 教学班、总目录和个人申请分开授权与建模。课程存在、当期开班、允许选课、余位可用分别核验。
- 先由只读适配器产出带来源和覆盖范围的快照。解析、完整性判断、版本切换、回退与计划校验独立测试。不能确认范围的响应不得替换完整快照。
- 先接可人工选择的文件，再对同一数据契约逐项验收按需查询。线上访问须串行，遇认证失效或范围不符就退出该次读取。禁止写入、后台轮询及传出个人状态。
