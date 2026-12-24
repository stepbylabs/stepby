# Stepby 后台管理全链路核查优化方案（2026-12-24 b669）

## 1. 现状取证、方案比较与落地

### 1.1 起点：b664 的「发布级 CI」从未在 fresh runner 上跑过

用户推荐顺序在 b668 收口 P1-1 后进入 **P1-2 发布级 CI 流水线固化**。b664 已把大量门禁写入根仓 `.github/workflows/ci.yml`，但该文件 1106 行、只有 9 个 job（无 `workflow_dispatch`、无顶层 `permissions`、无 job 级 `timeout-minutes`、无聚合发布闸），且根仓 `git remote -v` 为空——**从未在 GitHub runner 上实际执行过**。本轮按真实 clean runner 视角逐项审计，得到可复现的硬证据而不是观感：

1. **backed build.rs 前置缺失（实跑 rc=101）**：`stepby-axum/frontend-dist` 被 `.gitignore` 忽略，而 `stepby-axum/build.rs:88` 在缺 `frontend-dist/index.html` 时 `panic!`。从 `e913ad43`（b668 收口的 axum HEAD）创建干净 worktree `_logs/b669_clean_axum`（无 `frontend-dist`）并执行 `cargo check --locked --lib`，得到 **RC=101**：`panicked at build.rs:88:9 前端构建产物不存在: frontend-dist/`（证据 `_logs/b669_clean_check_evidence.log`）。根 CI 的 `backend`（clippy/test）、`migration-matrix`（`cargo test --lib live_db_smoke` 编译根 crate）与 `cold-start`（`cargo build`）在 clean runner 上全部会因此失败；根 CI 当时**完全没有**前端 embedded 构建或 artifact 分发步骤。
2. **frontend job 缺根仓 checkout**：该 job 只 checkout `stepby-vue` 到 `stepby-vue/`，但其中两步显式 `working-directory: .` 运行 `python3 scripts/prettier_ratchet.py --selftest` 与本体——脚本和 `docs/optimization/prettier-ratchet-baseline.json` 都在根仓，fresh runner 必然找不到文件。
3. **SQLite 活库 smoke 口径倒退**：根 CI `migration-matrix` 的 SQLite 档把 `database_url` 与 `STEPBY_SMOKE_DATABASE_URL` 都设成 `sqlite::memory:`；而子仓 `stepby-axum` CI 早已修正并注释：连接池下 `sqlite::memory:` 每条连接是空库，`up→down→up` 会看不到 schema，必须用文件库 `sqlite://target/ci-smoke.db?mode=rwc`。根 CI 既缺 `smoke_url` 字段，也缺 `mkdir -p target`。
4. **文档门禁缺席 + 2 核 runner 并发漂移**：根 `backend` 没有 `RUSTDOCFLAGS="-D warnings" cargo doc --locked --no-deps --document-private-items`（子仓 axum CI 与 GATES `docgate` 都有），也没有 `RUST_TEST_THREADS=4`（子仓 CI 已因 run 38278563900 的写后读偶发而显式设置）。
5. **14 处子仓 checkout 写死 `ref: main`**：根仓无 `.gitmodules`，gitlink 指针只是目录占位；`ref: main` 测的是「根仓旧指针 + 子仓新 main」的错配组合，违背发布级 CI 的可复现性。root HEAD gitlink 实测为 axum `e913ad43abc685d01d4f8f069cd3b5a7fa6449c9`、vue `acb4d4ad229ada6b2e7eaa2f0870d26e663a34e1`。
6. **守卫盲区**：
   - `scripts/ci_gate_coverage_guard.py` 只识别 `.py/.mjs/.js` 后缀，因此 GATES 中 5 条 cargo 命令门禁（fmt / clippy / docgate / libtest / migtest）与 1 条 `.sh` 门禁 `preflightsynth`（`deploy/scripts/preflight-check.sh --selftest`）**整体在采集面之外**——当时本体报「127 条脚本门禁全部有 CI 载体」，却看不到根 CI 缺 `docgate` 与 `preflightsynth`。
   - `scripts/ci_checkout_guard.py` 只有 L1-L6（子仓引用↔checkout、层级错位、六把零容忍本体），没有任何「根级脚本调用必须有根仓 checkout」「子仓 checkout 必须绑 gitlink」「编译根 crate 必须消费 frontend-dist」「workflow 契约（trigger/permissions/timeout/release-gate）」检查。
7. **同类漂移（横向检索所得）**：子仓 `stepby-axum/.github/workflows/ci.yml` 的 `migration-matrix` 只 checkout 自身、不产出 `frontend-dist`，同样会在 fresh runner 被 build.rs 阻断；子仓 `stepby-vue/.github/workflows/ci.yml` 仍裸跑 `npx vue-tsc --noEmit`（根 CI 已改 `scripts/check-vuetsc.mjs` 活性探针+棘轮）；三个仓的 CI 均缺 `workflow_dispatch`、顶层 `permissions: contents: read` 与 job 级 `timeout-minutes`，`cancel-in-progress: true` 会取消 main 分支提交的验证。
8. **CI 同口径活库 smoke 暴露两处既有迁移/单测缺陷**：
   - SQLite 文件库执行 `cargo test --locked -j 4 --lib live_db_smoke -- --ignored`（根 CI `migration-matrix` 与子仓 axum CI 同命令）在回滚阶段 panic（`SMOKE_RC=101`）：`live_db_smoke.rs:240` `[smoke] 全量回滚失败：… SqliteError { code: 1, message: "no such index: idx_sys_logininfor_login_time" }`。根因是 `m20261204_000001_drop_duplicate_indexes::up()` 删除了 `idx_sys_oper_log_oper_time` / `idx_sys_logininfor_login_time` / `idx_flow_demo_doc_tid` / `idx_sys_audit_change_tid`（down 有意不重建），而更早的 `m20260806_000001_add_log_time_indexes::down()` 仍用 `manager.drop_index(...)` 无条件删其中两个索引——全量回滚先跑 20261204（no-op）再跑 20260806 即 `no such index`；同类地，`m20261129_000002_tenant_index_backfill::down()` 在 MySQL 分支无条件 `DROP INDEX … ON`，而 20261204 已删掉其中 `flow_demo_doc`/`sys_audit_change` 的 `_tid` 索引，MySQL 回滚同样会中断。修复前 `migration` 目录另有 `m20260717_000001_add_indexes` / `m20260718_000001_add_more_indexes` / `m20261021_000001_notice_read_user_index` 三处 down 使用非幂等 `manager.drop_index`（当前未直接失败但同属一处缺失即中断整条回滚链的脆弱形态）。
   - 编译通过后单独执行 `cargo test --locked -p migration --lib` 又暴露一个既有失败：`m20261220_000001_webhook_retry_deadletter::tests::ddl_constants_cover_every_governance_column` panic「新增列必须带默认值以兼容存量行: next_retry_time TIMESTAMP NULL」。根 CI `backend` 的 `cargo test --locked --workspace` 同样会跑到 `migration` crate 单测，因此这也是 fresh runner 必红项，不能只修 smoke 放过了事。

### 1.2 方案比较与采用

| 议题 | 方案比较 | 采用与理由 |
| --- | --- | --- |
| 子仓版本固定 | A 保持 `ref: main` 并靠人工对齐；B 在根 CI 每处手写 SHA；C 新增 `prepare` job 从根仓 HEAD gitlink 解析 SHA 并通过 job outputs 传递 | **采用 C**：SHA 的唯一事实源是根仓 HEAD（`git ls-tree`），40 位正则校验失败即红、绝不回退 `main`；jobs 级 output 让 14 处 checkout 不会各写一份而漂移 |
| frontend-dist 供给 | A 每个编译 job 各自构建前端（重复安装/构建，慢且产物可能不同）；B 把 `dist` 提交进仓（违背 gitignore 并引入构建物）；C 单独 `frontend-dist` job 按 pinned vue 构建并上传 artifact，下游显式下载+断言 `index.html` | **采用 C**：一次构建多处消费，且 `needs` + artifact + `test -f` 三重门控；`backend/migration-matrix/cold-start` 的默认 `working-directory` 不同，校验步骤统一显式 `working-directory: .` 解析到 `stepby-axum/frontend-dist/index.html`（实现时首版曾写错成 job defaults 下 double-prefix，已自捕并加守卫 L9 可证伪检查） |
| SQLite 活库 URL | A 保留 `sqlite::memory:` 只放宽 smoke 查询；B 所有 DB 都用文件库（PG/MySQL 无需）；C 矩阵新增 `smoke_url`，SQLite 用文件库、PG/MySQL 保持原 URL，最后一步按 `matrix.smoke_url` 注入并 `mkdir -p target` | **采用 C**：只修真正失真的 SQLite 活库路径，PG/MySQL 口径不变 |
| 子仓 CI 漂移 | A 只改根 CI（子仓照旧裸 `vue-tsc` 与潜在 build.rs panic）；B 子仓 CI 直接删减门禁；C 子仓 axum 补 `frontend-dist` upload/download，子仓 vue 改用 `check-vuetsc.mjs` 自检+本体，两子仓同步 `workflow_dispatch`/最小权限/timeout/PR-only 取消 | **采用 C**：三仓口径一致，且不削减任何门禁 |
| 守卫补盲 | A 新建第二个守卫脚本分别查 cargo/.sh/contract（两份解析器必漂移）；B 扩展现有 `ci_checkout_guard.py` 与 `ci_gate_coverage_guard.py`，保留原有 L1-L6 与 selftest 改为「合成夹具双向 + 真树采集面」 | **采用 B**：GATES 与 CI 的唯一事实源不变；新 selftest 夹具对每条新判据做正反双向，并用改动前 HEAD 的 `ci.yml` 验证能抓出 47 条四类问题（L7/L8/L9/L10）、能抓出缺失 `docgate` 与 `preflightsynth` |
| 发布闸 | A 分支保护逐个勾选 10 个 job；B 新增 `release-gate`（`if: always()`，needs 除软失败 `security` 外全部阻断 job，读 `toJSON(needs)` 判所有 result=success） | **采用 B**：软失败安全审计不阻断合并，其余任一失败聚合 job 非零；分支保护只需一个 required check |
| 活库 smoke 暴露的迁移回滚缺陷 | A 把 `live_db_smoke` 回滚段改成吞错/跳过 20261204 或改测试绕过（掩盖真实回滚链缺陷）；B 修生产迁移 down：全部复用既有跨迁移唯一实现 `crate::drop_index_idempotent`（SQLite/PG 走 `IF EXISTS`，MySQL 先探测再删），不按错误文案吞错；C 让 20261204 down 重建重复索引（把浪费装回去，违背原设计） | **采用 B**：问题根因是旧迁移 down 的裸 `manager.drop_index` 非幂等，不是 smoke 过严；`m20261204` 的有意 no-op 保持不变。同时 `next_retry_time` DDL 显式写 `DEFAULT NULL`（语义等价于可空列隐式 NULL 默认），满足既有治理列单测而非放宽断言 |

### 1.3 实际落地清单

- **根 `.github/workflows/ci.yml`**（9 → 12 jobs）：
  - 顶部补 `workflow_dispatch`、`permissions: contents: read`、`concurrency.cancel-in-progress: ${{ github.event_name == 'pull_request' }}`；头部注释列出 12 个 job 与三仓 pin / build.rs 前置 / SQLite 文件库口径。
  - 新增 `prepare`（root checkout + `git ls-tree HEAD -- stepby-axum/stepby-vue` + `^[0-9a-f]{40}$` 校验 + `$GITHUB_OUTPUT` 输出 `axum`/`vue`）。
  - 新增 `frontend-dist`（pinned vue checkout → Node 22 + pnpm → `pnpm install --frozen-lockfile` → `pnpm run build:embedded` → `test -f dist/index.html` → `upload-artifact@v4`，`if-no-files-found: error`，retention 1 天）。
  - `backend`（needs prepare/frontend-dist，timeout 60）：下载并校验 embedded dist；补 `RUSTDOCFLAGS="-D warnings" cargo doc --locked --no-deps --document-private-items`；`cargo test --locked --workspace` 增加 `RUST_TEST_THREADS: "4"`；保留 TS 类型漂移检查（vue 已 pinned）。
  - `frontend`（needs prepare，timeout 30）：最前补根仓 checkout（供 prettier ratchet 脚本+基线），再检 pinned `stepby-vue`。
  - `compose-config` / `tenant-guard` / `doc-gates` / `repo-history` / `security` / `cold-start`：全部补 `needs: prepare`、timeout、pinned checkout ref；`doc-gates` 增 `bash deploy/scripts/preflight-check.sh --selftest`；`security` matrix 的 pinned ref 用 `matrix.stack == 'rust' && needs.prepare.outputs.axum || needs.prepare.outputs.vue`。
  - `migration-matrix`（needs prepare/backend/frontend-dist，timeout 45）：下载并校验 embedded dist；矩阵增加 `smoke_url`（SQLite 文件库，PG/MySQL 同 database_url）；活库 smoke 步骤 `mkdir -p target` 并注入 `STEPBY_SMOKE_DATABASE_URL: ${{ matrix.smoke_url }}`。
  - `cold-start`（needs prepare/frontend-dist，timeout 40）：下载并校验 embedded dist。
  - 末尾新增 `release-gate`（`if: always()`，timeout 5，needs 10 个阻断 job，排除软失败 `security`），Python 汇总所有 `needs.*.result`，非全 success 则 `::error::` 并非零退出。
- **子仓 `stepby-axum/.github/workflows/ci.yml`**：`backend` 上传 `frontend-dist` artifact（`if-no-files-found: error`）；`migration-matrix` 下载到 `frontend-dist` 并 `test -f frontend-dist/index.html`；各 cargo 命令补 `--locked`（`cargo fetch/clippy/doc/test/run`）与 `cargo fmt --all -- --check`；`workflow_dispatch`/最小权限/PR-only 取消/timeout（60/45/10）补齐。
- **子仓 `stepby-vue/.github/workflows/ci.yml`**：裸 `npx vue-tsc --noEmit` 替换为 `node scripts/check-vuetsc.mjs --selftest` + `node scripts/check-vuetsc.mjs`；补 `workflow_dispatch`/最小权限/PR-only 取消/timeout 30。
- **守卫**：
  - `scripts/ci_checkout_guard.py`：新增 `_job_blocks/_job_needs/_split_steps/_command_lines` 轻量解析与 `scan_release_contract`（L7 根仓 checkout、L8 prepare 输出+全 checkout pin、L9 frontend-dist needs+artifact+有效工作目录下 index.html 断言、L10 workflow 契约/超时/release-gate）；`scan_workflow` 排除 `git ls-tree` 与 `echo` 行的指针名误判；selftest 新增 6 组 release contract 双向夹具（含 L9 有效工作目录反例）并把真树 job 数下限从 8 升到 12（改用 `_job_blocks` 只数 jobs 块，不再把 on.push 混进计数）。
  - `scripts/ci_gate_coverage_guard.py`：`extract_gates` 后缀白名单加 `.sh`（脚本门禁 127→128）；新增 `CommandGate` 与 `extract_command_gates`/`scan_command_gates`（5 条 cargo 语义覆盖 + vitest wrapper 识别；docgate 必须同 step 窗口同一行有 `RUSTDOCFLAGS` 和 `-D warnings`；`echo`/注释行不计入）；`REQUIRED_SNIPPETS` 增 `preflight-check.sh --selftest`；selftest 从 11 条扩到 **22 条**双向（含 `.sh` 缺失旗标、缺 docgate、缺 RUSTDOCFLAGS、echo/注释冒充、libtest 非 workspace、缺 vitest）；main 增命令门禁采集面下限（<6 判 FATAL）。
- **工作树清理**：临时 clean worktree `_logs/b669_clean_axum` 已用 `cmd /c rmdir /s /q` 清除并经 `git -C stepby-axum worktree prune` 确认只剩主工作树与既有 `.release-build/stepby-axum`。
- **既有迁移回滚 / migration 单测缺陷修复（CI 同口径真实步骤暴露，stepby-axum）**：
  - `migration/src/migrations/m20260806_000001_add_log_time_indexes.rs::down()`：4 个索引删除由 `manager.drop_index(...)` 改为 `crate::drop_index_idempotent(conn, table, idx_name).await?`，与 `m20261204_000001_drop_duplicate_indexes::up()` 的删除口径对齐，避免重复索引已被删除后回滚 `no such index`。
  - `migration/src/migrations/m20261129_000002_tenant_index_backfill.rs::down()`：删除自写的 SQLite/PG vs MySQL 方言分支，15 个 `_tid` 索引统一走 `crate::drop_index_idempotent`（原 MySQL 支无条件 `DROP INDEX … ON` 会撞上 20261204 已删的 2 个重复索引）。
  - **同判据横向收口**：`m20260717_000001_add_indexes.rs`、`m20260718_000001_add_more_indexes.rs`、`m20261021_000001_notice_read_user_index.rs` 的 `down()` 非幂等 `manager.drop_index` 一并改走 `crate::drop_index_idempotent`；迁移目录内 `.drop_index(` 调用清零（仅余注释），三方言删索引只保留 `drop_index_plan`/`drop_index_idempotent` 一份实现。
  - `migration/src/migrations/m20261220_000001_webhook_retry_deadletter.rs`：`WEBHOOK_RETRY_COLUMNS` 的 `next_retry_time` DDL 由 `TIMESTAMP NULL` 改为显式 `TIMESTAMP NULL DEFAULT NULL`（SQLite/PG/MySQL 通用；与 `ledger.rs` 启动兜底共用同一常量），使既有 `ddl_constants_cover_every_governance_column` 单测通过且不放宽「新增列必须带默认值」断言。

## 2. 同类横向检索（四维）

**检索键 1：CI `actions/checkout` 子仓引用（同入口/共享配置）**

- 根 CI 14 处子仓 checkout 全部改为 `${{ needs.prepare.outputs.axum|vue }}`（`prepare` 自身 root checkout 除外）；`security` 动态 `matrix.path` 用条件表达式按 stack 取对应输出；`shellcheck` 未涉及。
- 子仓 axum `migration-matrix` 的 `frontend-dist` 前置缺失同属「编译根 crate 缺 build.rs 产物」，已由 backend artifact 供给并断言；子仓 `release.yml` 本身已真实构建前端产物并 `cp -r stepby-vue/dist/. frontend-dist/`，无需改动（`Select-String` 核对两处均产出）。
- 根/子仓全部 workflow 的 `ref: main` 检索：改动后根 CI 0 处；子仓 CI 无该模式。

**检索键 2：SQLite 活库 `sqlite::memory:` / `smoke_url`（同判据）**

- 检索全部 `.github/workflows/*.yml`：根 CI 的 `database_url: "sqlite::memory:"` 仅保留在 backend 普通单测（与 GATES 同口径），`migration-matrix` 的 SQLite 档额外有 `smoke_url: "sqlite://target/ci-smoke.db?mode=rwc"`，`STEPBY_SMOKE_DATABASE_URL` 已切到 `matrix.smoke_url`。
- 子仓 axum CI 的 SQLite matrix 已是文件 `smoke_url`（注释说明连接池空库）；子仓 vue CI 无 DB；无其它同类点。

**检索键 3：文档门禁 `docgate` / `vue-tsc` 类型门禁（同判据，跨仓）**

- 根 CI `backend` 新增 `Doc check (deny rustdoc warnings)`，与 GATES `docgate`、子仓 axum CI 的 `RUSTDOCFLAGS=-D warnings cargo doc --locked --no-deps --document-private-items` 三处同尺（子仓 axum 本轮补 `--locked`）。
- 子仓 vue CI 原 `npx vue-tsc --noEmit` 替换为 `scripts/check-vuetsc.mjs` 自检+本体，与根 CI `frontend` 同脚本；本地 `node scripts/check-vuetsc.mjs --selftest` 41 条双向通过、本体类型债 0 且探针 2 条全命中（`_logs/b669_vuetsc_body.log`）。
- `prettier_ratchet.py` 在根 CI 的调用位于显式 `working-directory: .`，已由 L7 检查覆盖根仓 checkout 前置。

**检索键 4：共享守卫函数/工作流基础设施（共享工具全部调用方）**

- `scripts/ci_checkout_guard.py`：旧 `scan_workflow` 的 `git ls-tree`/`echo` 假引用已排除；新增 `scan_release_contract` 并入主入口，原 L1-L6 与 selftest 全保留并回归通过；真树 job 采集面改用 `_job_blocks`（12 个）。
- `scripts/ci_gate_coverage_guard.py`：`extract_gates` 改变后对真树 128 条脚本门禁全部复核通过；新增命令门禁调用 `scan_command_gates` 并入主入口；selftest 自检 `EXEMPT` 临时插入/清理逻辑保留。
- `scripts/ci_lockfile_guard.py` 核验新增 `cargo doc --locked` 后受管 8 条 cargo 命令仍全通过（selftest + 本体 EXIT=0）。
- 三个仓 CI 共同缺的 workflow 契约（`workflow_dispatch`/最小权限/PR-only 取消/timeout）已三处同步；`release-gate` 仅根仓有（根仓是三仓组合发布入口），子仓保持原 job 结构只补缺陷。
- 候选修复中新写 `test -f stepby-axum/frontend-dist/index.html` 在 `backend/migration-matrix` 的 job defaults（`working-directory: stepby-axum`）下会 double-prefix；检索三处 verify 步骤后统一加 `working-directory: .`，并把该形状写入守卫 L9 反例（`release_bad_verify_path`）防止回归。

**检索键 5：迁移 down 删除索引 `drop_index(` / `crate::drop_index_idempotent`（同判据、共享工具全部调用方、跨方言入口）**

- `migration/src/migrations/*.rs` 全量检索 `.drop_index(`：改动前 4 个文件 6 处调用（`m20260717` 3 处、`m20260718` 1 处（循环 12 项）、`m20260806` 1 处（循环 4 项）、`m20261021` 1 处；另有 `m20261129` 自写 `DROP INDEX` 字符串 2 处）——`m20260806` 在 SQLite 活库回滚已实证失败，`m20261129` MySQL 支与 20261204 已删索引冲突属同缺陷（无探活无条件删）；`m20260717`/`m20260718`/`m20261021` 当前索引未被更晚迁移删除故未直接报错，但同属「索引缺失即中断整条回滚链」的脆弱形态，**判定同缺陷、全部连带改为 `crate::drop_index_idempotent`**。改后 `.drop_index(` 仅剩注释 1 处（`m20260806` 说明注释），无生产调用。
- `migration/src/lib.rs` 的 `drop_index_idempotent` / `drop_index_plan` 是三方言唯一实现（SQLite/PG `Direct("DROP INDEX IF EXISTS …")`，其它 `ProbeThen` 先 `index_exists` 再 `DROP INDEX … ON …`，探测失败上抛不折叠为不存在）；本次修的全部调用方复用它，没有新写第二份方言分派或按错误文案吞错。
- `cargo test --locked -p migration --lib` 暴露的 `next_retry_time` 裸 `NULL` 无 `DEFAULT`：全仓检索 `WEBHOOK_RETRY_COLUMNS` 只有 `m20261220_000001_webhook_retry_deadletter.rs` 一份常量，`src/initialize/ledger.rs::ensure_webhook_event_tables` 启动兜底直接复用同一常量——改常量一处即迁移与启动兜底同步生效，无需第二处改 DDL；其它治理列均已有显式 `DEFAULT`。全仓检索 `新增列必须带默认值` 仅此一条单测断言，不放宽判据而是把列 DDL 写显式。

## 3. 本地可复现验证

- **YAML 与语义**：`python _logs/b669_validate_ci.py`（PyYAML `safe_load` + 12 job 顺序/依赖/输出引用 + 14 处 pin 命中 + artifact 消费 + 有效工作目录校验 + 子仓 CI 断言 + 旧版守卫命中取证）**VALIDATE_OK**（`_logs/b669_validate_ci.log`）：根 HEAD gitlink `{stepby-axum: e913ad43…, stepby-vue: acb4d4ad…}` 与子仓 HEAD 一致；新 checkout 守卫在改动前 HEAD 的 `ci.yml` 上抓出 **47 条 / L7+L8+L9+L10 四类**；新 coverage 守卫在改动前 HEAD 上抓出缺失 `preflightsynth` 与 `docgate`。
- **守卫**：`ci_checkout_guard.py --selftest` EXIT=0、本体 EXIT=0；`ci_gate_coverage_guard.py --selftest` **SYNTH_OK 22 条** EXIT=0、本体 **脚本门禁 128 + 命令门禁 6（豁免 15）** EXIT=0；`ci_lockfile_guard.py --selftest`/本体 EXIT=0（8 条受管 cargo 命令）；`run-gates.py --selftest` EXIT=0（89 条双向）、`--count` = 134。
- **docgate 真跑**：`RUSTDOCFLAGS="-D warnings" cargo doc --locked --no-deps --document-private-items`（stepby-axum，离线）**DOCGATE_RC=0**（`_logs/b669_docgate.log`，1m28s，零 rustdoc 警告）。
- **prettier 棘轮真跑**：`python scripts/prettier_ratchet.py --selftest` SYNTH_OK 26 条 EXIT=0；本体采集面 1107 tracked / 不合规 0，EXIT=0（`_logs/b669_prettier_ratchet.log`）。
- **vue 类型门禁真跑**：`node scripts/check-vuetsc.mjs --selftest` SYNTH_OK 41 条 EXIT=0；本体类型债 0 条（基线 0，探针 2 条全命中），EXIT=0（`_logs/b669_vuetsc_body.log`）。
- **发布预检 selftest**：`wsl.exe bash -lc "cd /mnt/d/Projects/stepby && bash deploy/scripts/preflight-check.sh --selftest"` **SYNTH_OK 判定 57 条双向（失败 0）**，EXIT=0（`_logs/b669_preflight_selftest.log`）。
- **SQLite 活库 smoke（CI matrix 同口径）**：`DATABASE_URL=sqlite::memory:` + `STEPBY_SMOKE_DATABASE_URL=sqlite://target/ci-smoke.db?mode=rwc` + `cargo test --locked -j 4 --lib live_db_smoke -- --ignored`（stepby-axum，test 前 `mkdir -p target`）：**`live_dialect_migration_and_fallback_lifecycle` 1 passed / 0 failed / 0 ignored，38.96s，编译 14m55s，SMOKE_RC=0**（`_logs/b669_live_db_smoke_sqlite.log`）。此前同命令在修复迁移前 `SMOKE_RC=101`（`no such index: idx_sys_logininfor_login_time`，见 §1.1 第 8 条）；修复后全量上/回滚/重放通过。
- **迁移与 schema 定向回归（stepby-axum）**：`cargo test --locked -j 4 -p migration --lib` **30 passed / 0 failed**（`MIGTEST_RC=0`，`_logs/b669_migration_tests.log`，含修前失败的 `ddl_constants_cover_every_governance_column`）；`cargo clippy --locked -p migration --all-targets -- -D warnings` **MIGCLIPPY_RC=0**（`_logs/b669_migration_clippy.log`）；`cargo test --locked -j 4 --lib schema_equivalence` **8 passed / 0 failed**（`SCHEMA_EQUIV_RC=0`，`_logs/b669_schema_equiv.log`）；`cargo fmt --all -- --check` RC=0。
- **clean worktree 反例**：改动前在 `stepby-axum` 干净 worktree 跑 `cargo check --locked --lib` 得 RC=101（`_logs/b669_clean_check_evidence.log`），证明原 CI 非假想失败；worktree 已清理。

## 4. 文档、Graphify、悬挂审计与三仓提交

- 文档：新增本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 追加 §78；`deploy/README.md` 发布级 CI 段更新为 12 job + 128 脚本/6 命令门禁口径；`README.md` 工程化/CI 与 CI 生效状态段同步（保留「根仓无远端、GitHub 未实际触发」事实）；`CHANGELOG.md` 追加 b669 条目。
- 门禁与产物收尾：文档门禁 PASS 7 / FAIL 0 / UNRUN 0（189s，docgate 172.6s，EXIT=0，回填后终跑）；静态矩阵 39 节全部 EXIT=0（`_logs/b669_static_audits.log`）；11 项手工守卫全部 EXIT=0（`_logs/b669_manual_guards.log`）；Graphify update EXIT=0（`_logs/b669_graphify.log`：51621 nodes / 108484 edges / 1850 communities，graph.html aggregated 1850 community nodes / 7559 cross-community edges）；提交前悬挂审计 EXIT=0（`_logs/b669_dangling_pre.log`：合计 20 枚无新增，archived 433 枚逐枚核对）；三仓提交：stepby-axum `93dc0333c8cd25c0577bb12ab2d501c6105a935c`、stepby-vue `0d2da6a15812c78318aad04ee62553ec2beeae2a`、root 主提交 `705bf040cf5b2aeab4b314e276b77af4b9dce12c` + 收尾哈希记录补提交（三仓 clean、stash 0、root gitlink 与子仓 HEAD 一致，核验 `_logs/b669_git_verify.log`）。

## 5. 未验证边界

- 根仓 `git remote -v` 为空，GitHub Actions 运行面**仍未实际触发**；本轮已完成的是 fresh-runner 视角的静态可跑性审计、真实等价步骤本地执行（docgate/prettier/vuetsc/preflight/SQLite smoke）与守卫反例取证，不能冒充远端跑绿。推送根仓到 `stepbylabs/stepby` 前须把两个 pinned 子仓提交推送到对应远端，否则 `prepare` 的精确 SHA checkout 会按预期 fail-closed。
- 真实 PostgreSQL 17 / MySQL 8.0 service 容器、GitHub hosted runner 的 Node/pnpm/Redis/磁盘环境未在本机重复执行；相关 workflow 语义已由 PyYAML 校验与本地脚本验证覆盖，不 mock 声称已跑。
- 主库与 8080 零写入；不触碰生产容器；未改写任何历史证据日志。