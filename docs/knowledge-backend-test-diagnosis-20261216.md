# 后端测试中断排查与补验（2026-12-16）

## 两个现象分别处理

上轮日志记录了 `Windows fatal exception: access violation`，位置在测试 fixture 创建临时数据库表期间。这是进程级异常记录，不是业务断言失败，也不能仅凭栈位置认定 SQLAlchemy 或线上后端存在缺陷。

本轮原配置最小数据库探针、原 fixture 的两条独立用例、修改后的完整工作区/部门测试和诊断超时转储均能运行。历史内存异常没有复现；无法从现有证据确认其具体触发原因。不能把下面已确认的慢问题等同于内存异常根因。

## 已确认并修复的问题

临时文件 SQLite 数据库此前分别创建 11 张表及各自索引。驱动的 legacy transaction 模式不会在 DDL 前自动开始事务，因此建表阶段会发生大量独立磁盘提交。此行为与 [SQLAlchemy 官方 SQLite 事务说明](https://docs.sqlalchemy.org/en/20/dialects/sqlite.html#legacy-transaction-mode-with-the-sqlite3-driver)一致。

对 `test_project_reclassification_preserves_narrower_file_acl_and_audits_department` 进行 cProfile 对照：

| 指标 | 修改前 | 修改后 |
| --- | --- | --- |
| pytest 报告用时 | 111.24 秒 | 7.30 秒 |
| 整个 profile 用时（含启动） | 111.615 秒 | 8.477 秒 |
| SQLite Cursor.execute 累计耗时 | 95.335 秒 | 0.231 秒 |
| SQLite 显式 commit 调用次数 | 16 | 6 |

本机独立 SQLite 小探针也观察到临时文件建表明显慢于内存建表；未进一步认定磁盘硬件或安全软件异常。上述是单次对照数据，不是产品接口性能指标。

针对初始化耗时的修复在 `test/test_company_workspace.py`：对原来的 11 张表和索引显式 `BEGIN`，在同一个事务和连接里创建，再统一提交。继续使用每个用例独立的文件数据库，保留索引、约束、迁移、回滚及全部断言。未关闭同步写入，未替换为内存数据库，未调整生产数据库配置或安装包。

## 扩展测试发现的问题

初次扩展运行结果为 243 passed、2 failed、3 skipped。两处失败分别处理：

1. **项目列表重复迁移（产品问题）**：`list_projects` 每次请求调用全量 `backfill_company_projects`。移除此读请求副作用，保留启动 schema 升级和后台云目录同步时的迁移。为兼容旧客户端按项目名称上传，将既有迁移的单文件归档逻辑提取为共享函数，在上传事务中关联或创建历史归档项目。上传版本查询和重复文件命名使用该归档 ID，避免目录迁移后断开版本链。原来的权限、部门、名称碰撞处理沿用原迁移逻辑。回归用例额外检查旧客户端上传无需浏览即可获得归档 ID、限制权限保留、再次上传仍为同组 V2。
2. **限流用例混合两个阶段（测试问题）**：失败时两个请求的 `stream` 分别为 false 和 true，是意图识别与回答生成，并非同一次回答重试。旧用例把非流式识别请求也返回为 SSE，触发识别格式错误后的降级。现在在该用例中注入已确认的知识问答路由，只检查回答流的 HTTP200 内嵌限流。原来的 429、无答案/成功事件、不重试、不泄露密钥断言保留，并增加请求确为流式的断言。非流式限流和意图失败降级行为由原有独立测试覆盖，未修改模型错误处理或路由业务规则。

提前归档还使一个旧记录修改用例更早返回 422。将该用例分成“已归档记录拒绝直接改项目名（422）”与“未迁移旧记录发生重名冲突后回滚（409）”两种状态，两者都检查原项目、标签和原件未变化。

最后 3 项 PostgreSQL 检查复用已停止的独立测试集群（仅 127.0.0.1:55449、数据库 knowledge_fixes、指定测试数据目录）。补齐 fixture 缺失的上传回执表；建表改为单事务，并仅在该事务内取消语句超时，运行期仍使用原来的 10 秒语句限制及 2/5 秒请求断言。本机曾在建表阶段等待 `IO/DataFileImmediateSync`，触发旧 fixture 的超时，与请求业务无关。

并发上传测试原先只用 sleep 猜测两个事务重叠，实际可能先后完成并返回两个合法 202。改为在第一个事务已持锁时通过 Event 暂停，再启动第二个请求；严格保留第二个 409、第一个 202、只保存一份文件及浏览不阻塞的要求。

## 验证范围

- 原来未完成的部门及工作区测试：**73 passed，150.32 秒**，默认插件开启。
- 原诊断方式复验：启用 `faulthandler_timeout=3`，迁移/删除恢复用例 **1 passed**，成功输出超时线程栈后继续完成，没有原生异常。超时转储不是测试失败，也不会在默认配置下启用。
- 修复后对 26 个模块进行整组复验：354 项中 350 passed、1 条旧状态预期失败、3 条 PostgreSQL opt-in skipped。随后将旧状态用例拆分并复验为 2 passed，独立 PostgreSQL 补验为 3 passed。按最终逐用例记录汇总为 **355 passed、0 failed、0 skipped**；这是分批复验汇总，不是一次运行 355 项全绿。原始 JUnit 和替代关系均保留在 [诊断摘要](deliverables/knowledge-main-sync-20261216/backend-diagnostic-summary.json)中。
- 独立 PostgreSQL 补验结束后确认本轮 `fix_*` 临时 schema 剩余 0 个，并停止本轮启动的测试服务，保留原有测试集群数据目录。
- 测试沿用 `test/conftest.py` 的隔离设置：临时数据库/对象存储、外部网络拦截、禁止真实向量模型加载。没有连接生产数据库或部署服务器。

证据保存在 `docs/deliverables/knowledge-main-sync-20261216/` 的后端 JUnit、profile 对照和诊断摘要中。

可重复执行原补验命令：

```powershell
& E:\projects\RAG\.venv\Scripts\python.exe -X faulthandler -m pytest -vv --durations=10 test/test_knowledge_departments.py test/test_company_workspace.py
```

在仓库根目录执行。相关模块包括上传、版本/复制、目录/项目删除恢复、权限、笔记、媒体/预览、H5、知识检索契约和并发逻辑。独立 PostgreSQL 仅验证锁与连接池场景，隔离测试不替代真实模型容量、生产数据或线上账号验收。
