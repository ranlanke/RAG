# Release workflow

## Verify in staging

1. Use an isolated database, storage and vector index. Set environment values using `deploy/app.env.example`; use `deploy/h5-workbench/rag.env.example` for Pageo settings. Enable H5 only after the Pageo service and its application credential are configured.
2. Install locked dependencies with `uv sync --locked`. Run `uv run python scripts/check-production-config.py --env-file <environment-file>`. On the Linux target use `--check-paths` to verify the configured paths.
3. Inspect account migration status with `uv run python scripts/migrate-accounts.py`. After verifying the staging database target and its backup, use the same command with `--apply`. The command uses the process environment and the repository’s local `.env`. Confirm the database target before running it.
4. Run the relevant tests and check the staging site. Exercise each research type through the project entry point. Verify knowledge search, version access, export and preview. Verify H5 with a staging Pageo instance and check that restricted artifacts stay restricted.

## Prepare and activate a release

Build from the reviewed Git commit with `uv run python scripts/build-release.py --ref <commit> --output-dir <directory>`. Record the archive checksum and keep the manifest with the release. Stage the extracted files under a versioned release directory and install the dependencies for that directory. Use `deploy/supermew.service` and `deploy/nginx-production.conf.example` as configuration references.

For an approved Linux release, retain the existing version and verify a recent recoverable backup before using `deploy/activate-release.py`. Pass the staged directory with `--candidate`, the current release directory with `--expected-current`, the application hostname with `--public-host`, and `--run` to activate. This changes the live service. See `--help` before running it. Check the release pointer, public `/version`, and an application smoke test after activation. Keep the previous release available for rollback.

## 公司报告受限验收

受限预览如使用已经初始化的库，可在候选应用进程显式设置 `DATABASE_STARTUP_MODE=verify`。应用用只读事务检查 PostgreSQL 中的模型表、字段、账户迁移记录和管理锁。缺少任何一项会中止启动，后续迁移由数据库负责人决定。此模式跳过启动时的任务恢复、邀请清理、知识库改表和导入恢复。候选切换前需确认旧服务无运行中的任务，并验证旧任务仍可访问。应用路由仍按原权限处理请求，真实建单会由应用写入任务。

候选版本启动后，按 `/version` 返回的完整提交号核对发布包清单和预期提交。同一进程始终报告启动时读取的提交号。旧版本能否用同一模式回退取决于其包内的启动实现。部署前对照上一稳定包的代码，在隔离环境验证其恢复后的版本、任务所有权和下载权限。回退前再次核对运行中的任务及已受理但未开始的任务。
