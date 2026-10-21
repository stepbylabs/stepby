# Stepby 测试与代码质量检查指南

本文档汇总前后端工程常用的测试 / Lint / 静态检查命令。CI 已按本指南在 `.github/workflows/ci.yml` 中自动执行。

分层说明：

- **后端**：Rust（axum），命令在 `stepby-axum/` 目录下执行。
- **前端**：Vue 3 + TypeScript + Vite，命令在 `stepby-vue/` 目录下执行。

---

## 1. 后端（stepby-axum）

```bash
cd stepby-axum

# 1) 代码格式化检查（不修改，仅校验）
cargo fmt -- --check
# 若需自动修正：cargo fmt

# 2) Clippy 静态检查（警告视为错误）
cargo clippy --all-targets --all-features -- -D warnings

# 3) 单元 / 集成测试（含 ts-rs 类型导出一致性校验）
#    SQLite 内存库运行单元测试；集成测试额外需要本机可达的 Redis
DATABASE_URL="sqlite::memory:" cargo test --workspace
```

> 说明：
> - 单元测试通过 `DATABASE_URL` 选用数据库后端，`sqlite::memory:` 在无外部数据库时也能执行。
> - **集成测试（`src/integration_tests/`）依赖本机 Redis（默认 `127.0.0.1:6379`，无密码）**：每个测试独占一个 Redis DB 索引（`1..=15` 轮询分配）并 `FLUSHDB` 清空，同时使用独立临时 SQLite 文件与独立 peer IP，保证并行/串行均可重复执行且互不干扰。Redis 不可用时集成测试会以清晰错误信息失败。CI 已通过 `services.redis` 启动 Redis 容器。
> - 若需针对 PostgreSQL / MySQL 做迁移验证，参考 `cargo run -p migration`（见 `README.md`）；
>   回滚验证用同一入口的 `--down` 档：`DATABASE_URL=<连接串> cargo run -p migration -- --down [步数]`
>   （逐条回退并在失败时打印卡住的迁移名，批七十六 R-10 新增；三库演练步骤见 `stepby-vue/tests/e2e/RUN-RECIPE.md`）。

### 更多后端命令

```bash
# 仅格式化：cargo fmt
# 构建（Release，含前端静态资源嵌入时请先 build:embedded）
cargo build
# 行覆盖统计（需已安装 cargo-llvm-cov）
cargo llvm-cov --all-features --workspace
# 性能基准（criterion，真实基准：benches/hot_paths.rs）
cargo bench                                   # 全量采样
cargo bench --bench hot_paths -- --sample-size 20   # 快速跑一轮
```

### 后端测试与覆盖率现状

- `cargo test --lib` 基线 **1561 通过 / 0 失败 / 1 ignored**（2026-10-21 批八十终程实测，`--list` 交叉核对为 **1562** = 1561 + 1 条 `#[ignore]`；批七十九为 1554/1555、批七十七为 1544；批七十六终程 1538、本轮前半批记 1537、批七十四轮 30 终值 1507、轮 28 记 1502（少计 5 条 B6 凭据族用例，轮 30 核正）、轮 26 为 1454、轮 25 为 1447、轮 24 为 1445、b73 为 1437、b72 为 1426、b71 为 1394、b70 为 1372——基线数字必须两处同写、每批复跑，并以 `cargo test --lib -- --list` 交叉核对总数。含 `src/integration_tests/` 隔离临时库 + teardown 的 **307** 项集成测试（b80 +7：5 条公告查询白名单/同源谓词单测 + `test_notice_visibility_consistency` + `test_tenant_nav_remount_after_unmount`；b79 为 305；轮 26 +1：`it_opl_delete_anchor_follows_tenant_scope`；轮 28 +4：请求行上限 414 契约与路径段编解码往返对账）；批六十四新增 menu del_flag 归一回归锁；批六十五新增 4 项 webauthn 契约测试；批六十八新增 `shared_store::local_store` 全 trait 面 15 例；**批七十二 +32 例**：敏感操作独立限流 19 档的三条形状锁（档位 ⊆ router 注册模板 / 严格紧于全局默认 / `{id}` 占位符形态）+ 自有档位桶隔离单测与跨档饿死集成锁 + `/health` 外部探活 11 例（off 档契约锁 / basic 档形状、顺序、脱敏与 `probe:*` 指标锁 / 探针全部已实现 / 阻塞 IO 必在 `spawn_blocking` / 写探测无残留 / panic 隔离为 DOWN）+ `spawn_tracked` 形状锁（裸 `tokio::spawn` 必须 panic 隔离**且**超时或 EXEMPT 带理由）+ AI 并发闸（闸满 429 与 `/ai/chat`+`/ai/replay` 同口径）+ uptime 起算 2 例（`mark_process_start` 幂等 / 单调增长）。**批七十四轮 26 +7 例**：锚点↔删除影响面一致性（越权 4 支含平台删他租对照组 + 租户档断段行为锁 + `segment_chain_runs` 纯函数 5 条含与 `resolve_prev_seed` 的闭环单锚点反证）。**initialize schema 等价性总锁本批再次抓回一次真遗漏**：新增 `ensure_sensitive_rate_limit_tiers` 未登记进 `run_all_initialize_fallbacks` 与 `harness_covers` 即红——该总锁确实在防"兜底与迁移漂移"。**批七十六 +5 例、两把新锁**：`integration_tests/flow_action_dict.rs`（2 例：从 `sys_flow_service.rs` **穷举**引擎写入 `sys_flow_log.action` 的字面量（不硬编码清单、第 5 实参按顶层逗号切分并跳过函数定义行），再查"由 `Migrator::up` 建出来的测试隔离库"的 `sys_flow_action` 值域做包含判定，并比对迁移侧与 `initialize::flow` 兜底侧两段种子文本——R-1 的"引擎 9 个动作、字典只有 7 个"就是被这三处各自声明拖出来的；另一例是恒真防护，抽取器/比较器/`array_block` 定位全部在合成样本上验过"抓得到坏例"且缺种子时硬失败）+ `integration_tests/migration_registry.rs`（3 例：`migrations/*.rs` 文件集合 == `mod.rs` 的 `pub mod` == `lib.rs` 的 `Box::new(...::Migration)`，两处登记顺序严格字典序，显式 `fn name()` 必须等于文件名 stem；`lib.rs` 头部那句"聚合全部迁移（86 个）"在实测 119 时还是 86，已改成不写死条数）。**两把锁都做过变异证伪**：临时取消 `m20261018_000001_flow_action_dict` 的登记后，前者报出缺失的三个动作名、后者报出登记不一致（`_b76_mutation.log`）。**批七十六终程 +1 例（→1538）并把两把锁改成双向**：`flow_action_dict` 除"引擎动作 ⊆ 字典值"外新增"字典值 ⊆ 引擎动作"与"initialize 兜底种子与引擎恰好相等"（`seed_dict_values()` 按"首元是纯数字"取元组第 3 元，避开同行类型标注 `(i64, &str, …)`），`migration_registry` 新增第 4 条判据 `test_every_migration_implements_down`——起因是本批新建的回滚档 `cargo run -p migration -- --down` 做了**本仓第一次全量回滚**，当场照出 `m20260806_000002` 是 121 条里唯一没写 `down()` 的（默认实现返回 `Migration("We Don't Do That Here")`，不编译报错、不影响前滚，只在回滚现场第一次暴露），另有 3 处 `down()` 在 MySQL 上语法不可执行（`DROP INDEX IF EXISTS` / 对没有组合索引的表越界删索引）。四处变异证伪（掏空新迁移 up()、把 716 塞回兜底种子、把 auto_approve 塞回前端类型、抹掉一条 down()）均按预期转红；三库演练结果与未收口的 R-11 见 `docs/optimization/quality-batch-76-2026-10-19.md` §10.2/§10.3。**批七十七 +6 例（→1544）并新增 1 条 `#[ignore]` 活库用例**：`integration_tests/ddl_dialect_discipline.rs` 四条判据（A=按错误文案判幂等、B=`INDEX IF NOT EXISTS`（MySQL 1064 家族）、C=索引 DDL 必须由 `migration::ensure_index_ddl` 发起、D=兜底段每条索引 DDL 字面量必须能被 `parse_index_ddl` 解析）+ 合成样本变异证伪 + 扫描面下限；`integration_tests/live_db_smoke.rs` 用 `STEPBY_SMOKE_DATABASE_URL` 指向真实 MySQL/PostgreSQL 跑「迁移 up→down→up + 兜底段 11 函数 4 轮 + 19 个索引回查」，SQLite/MySQL/PG 三库实测全绿，CI `migration-matrix` 已加第三趟（重放）与该 smoke 步骤。详见 `docs/optimization/quality-batch-77-2026-10-19.md`。）
  批七十一净增 22 例，全部可证伪行为/形状锁：`page` offset 矩阵 + i64::MAX 钳制 2 例（替换原"饱和到 u64::MAX"用例）；`region_phone` 编译后正则表逐项映射 + crate 优先/未知区域 fail-closed 2 例；`global_search` 3 例；`sys_frontend_error` 3 例；`test_webhook_retry_reports_real_delivery_result`（集成）；`test_scim_group_members_reject_unknown_users_in_input_order`（集成）；**`test_scim_external_id_and_events` 扩 4 组断言**（PUT 冲突 409 / PUT 超长 400 / PUT 自身值放行 / PATCH no-path 冲突 409）；**`handler/fail_closed_guard.rs` 7 例**（守卫读取 fail-closed、审计归属预读必须 WARN 留痕的形状总锁；扫描面剔除注释行，避免治理点文档被误判成回归）。
- 覆盖关键路由链路：user/role/config/dict/menu/dept/notice/logininfor/operlog/msg/backup/oauth/
  rate-limit/report/schedule/task/post/user_pref/tool_gen/totp/http-debug/online/cache/webhook/flow/
  sso/scim/pat/alert/webhook-log 等。
- `cargo llvm-cov --all-features --workspace` 行覆盖率约 **76.6%**（函数 74.8%、区域 79.3%，b68 实测；b67 前基线 76.4%）：
  middleware（auth / permission / rate-limit / security-headers / locale）、sanitize/password/crypto
  等核心工具类均 >90%；storage/local 93%，storage/s3、sigv4 高覆盖。剩余低覆盖集中在巨型 service
  （sys_user/oauth/gen_table/backup）的深度错误分支，以及启动/嵌入类代码（`main.rs`、`initialize/`、
  `embedded_assets.rs` 等，拟在覆盖基线中按业界惯例剔除）。
- 真实基准（`benches/hot_paths.rs`，criterion）覆盖热路径（sanitize / 密码哈希 / 权限判定等），
  报告输出 `target/criterion/report/index.html`。
- 关键回归锁：`initialize/tests.rs` 的 **schema 等价性总锁**（迁移产出 ⇄ 兜底产出全量对账，
  锁住"新增兜底必入对账"）+ `single_source_sql_tests` 手抄 DDL 锁 + `seed_diff.py` 种子漂移审计。

### SSO（OIDC Provider）专项

- 集成测试：`src/integration_tests/sso.rs`（真实 HTTP 全栈 + Redis + sqlite，`--test-threads=2`）。
  - 快乐路径：发现文档 → 免同意/需同意授权码 → PKCE(S256) 交换 → userinfo → 授权码一次性重放拒绝；
  - v4 加固专项（opaque token / end_session / 强制 redirect_uri / 禁用即时失效 / email 链路 / 自助撤销）：
    - `test_sso_v4_opaque_token_isolation_and_claims`：SSO access_token 为不透明令牌（非 JWT）、
      调平台业务 API（/getInfo）必须 401、token 响应携带 `Cache-Control: no-store`、
      id_token 携带 `auth_time`/`at_hash`、email scope 全链路（userinfo 返回 email + email_verified:false）；
    - `test_sso_v4_token_redirect_uri_mandatory`：token 请求缺 redirect_uri → 400 invalid_grant（v4 §7）；
    - `test_sso_v4_end_session_real_logout`：跨站无 hint 登出无副作用（防登出 CSRF）；同源 Cookie 登出
      → 302 回跳白名单、SSO AT 全量吊销、浏览器会话 JWT 进黑名单（v4-P0-B）；
    - `test_sso_v4_end_session_hint_fail_closed`：id_token_hint 验签通过 → 跨端登出 + 302；
      hint 被篡改 → fail-closed（200、不回跳）；
    - `test_sso_v4_disabled_client_invalidates_at`：客户端停用后名下 SSO AT 立即 401（v3-K3）；
    - `test_sso_v4_grants_list_and_revoke`：consent 批准 → grants 列表（client_name 快照 + consentedAt）
      → 撤销授权 → AT 级联吊销 + 记录软删（v4-R8）。
  - 环境要求：`SSO_ENABLED=true` + `SSO_ISSUER=https://sso.test`（v4-P1-2 起 enabled 强制要求 https issuer），
    由 `sso_ctx()` 注入；Redis 必须可用（授权码 GETDEL / 不透明令牌绑定 / 黑名单）。
- 前端自助入口：个人中心 → 「已授权应用」页签（`profile/ssoGrants.vue`，走
  `/system/user/profile/sso-grants` 两个仅登录端点）。

---

## 2. 前端（stepby-vue）

对应 `package.json` 中的 scripts：

| 命令 | 作用 | 对应 npm script / 命令 |
|------|------|------------------------|
| 类型检查 | TypeScript 全量类型校验 | `npm run typecheck`（即 `vue-tsc --noEmit`） |
| Lint | ESLint 静态检查 | `npm run lint`（即 `eslint .`） |
| 单测（Watch） | 交互式运行测试 | `npm run test` |
| 单测（单次） | 跑完退出，CI 使用 | `npm run test:run`（即 `vitest run`） |
| 覆盖率 | 生成覆盖率报告 | `npm run test:coverage` |

```bash
cd stepby-vue

pnpm typecheck   # vue-tsc --noEmit
pnpm lint        # eslint .
pnpm test:run    # vitest run（单次，CI 使用）
```

### 更多前端命令

```bash
# 生产构建（CI 亦执行，验证可构建产物）
pnpm build:prod       # vite build
# 代码格式化
pnpm format           # prettier --write "src/**/...md"
# 修 Lint
pnpm lint:fix         # eslint . --fix
# 覆盖率报告
pnpm test:coverage    # vitest run --coverage
```

> 前端测试基于 **Vitest**（`vitest` 4.x），断言库 / 组件挂载由 `@vue/test-utils` 提供。前端依赖管理使用 **pnpm**（见 `packageManager` 字段），CI 中通过 `pnpm install --frozen-lockfile` 安装。

### 前端测试与覆盖率现状

- 共 **102** 个测试文件、**1260** 项测试全部通过（`vitest run`，2026-10-21 批八十二实测：新增 `src/utils/e2eClickPolicy.guard.test.ts` 3 例（N-8 收口的静态守卫：`tests/e2e` 入口 + `modules/` 里 `force: true` 必须 0 处、合成违规必须被抓、注释/`force: false`/`fs.rmSync` 不得误报）；批八十一为 101/1257，新增 `src/i18n/tooltipAria.test.ts` 2 例（可访问名必须能解析为词条、禁止把键名当 aria-label）；批八十为 100/1255，b80 在 `notice.test.ts` 新增 2 例：`totalCount` 驱动 `readCount` 与缺字段 fail-safe、`markAllUnreadRead` 归零未读但保留可见总数；批七十九为 1253，同批 `cargo`/`clippy`/门禁 24 把全绿；批七十七为 99/1244、批七十四为 95/1212、批七十三为 93/1203、批七十二为 92/1162、批七十一为 87/1096、批七十为 81/1047）。**批七十九新增 `src/utils/formValidate.guard.test.ts`（7 例）**：EP 表单校验单一入口 `utils/formValidate.ts::validateForm` 的形状锁——全 `src` 扫"零实参 `.validate()` 且同语句无 `.catch(`"（命中即红，五处已接线站点逐个点名），含 4 段合成违规（含"catch 写到三条之外"）、7 类合法写法反例（含回调形式 `.validate(cb)`，EP 内部不拒绝）与一条**活体对照**（逃逸的拒绝必须真触发 `process.on('unhandledRejection')`，否则这条锁只是在测自己的返回值）。判据本体用 `maskNonCode()` 先剥注释/字符串，避免"文档里写了反例"被当成违规；文件路径比较一律过 `posix()`——`walk()` 在 Windows 上返回 `src\utils\...`，与常量 `'src/utils/...'` 直接比会**永不等于**，于是守卫把自己的本体算成违规（本批实测踩过，属分隔符静默失效家族）。**批七十六新增三套"链路对账"守卫**（三套都从"能力存在但入口缺失/承诺与实现分叉"这一类缺陷出发，且各带变异证伪与对照组）：**`src/views/system/flow/countersign.link.test.ts`**（10 例：加签/减签的 api 函数、按钮、派发三处同时存在；并把**后端 Rust 实际写入的流水动作值**逐个要求 zh/en 词条——时间线用 `t('flow.action.' + log.action)` 动态拼键，`i18n-keys.test.ts` 的字面量扫描结构上覆盖不到，`countersign_add`/`countersign_del`/`delegate` 三个动作此前长期渲染成裸键文本；对照组含"待办行 taskType 四模式必须与后端 `NodeSpec::task_type()` 同源"）、**`src/views/report/dataset/sqlBackfill.test.ts`**（4 例：`DatasetVo` 恒不含 SQL 明文，编辑对话框必须经 `POST /report/dataset/{id}/sql` 回填，否则改名称也被迫重敲整段 SQL；把坏形态"读 VO 的 sqlTemplate"钉成永久负例，并锁 `{count}` 之外的失败提示词条两侧齐备）、**`src/views/system/message/log/markPending.link.test.ts`**（6 例：「标记待重试」的 UI 承诺（只交回失败终态、如实回报交回条数）与仓储层 `status='1'` 过滤 + `retry_count` 归零**同源**钉住——旧实现会把混选中的成功行也置为待重试，调度器随即对已送达的收件人重复发短信/邮件）。**批七十六后半程再加一套 `src/utils/bundleAnalyze.link.test.ts`（8 例）**：把"文档声称已完成"的 bundle 体积分析档四段链路钉成同源——`.env.analyze` 必须存在且除 `VITE_ANALYZE` 外逐字等于 `.env.production`（分析的就是上线包）→ `vite/plugins/index.ts` 的闸门判据 `viteEnv.VITE_ANALYZE === 'true'` → `visualizer.ts` 的 `filename` 必须落在 `dist/` 下（插件按 **cwd** 解析路径，裸 `stats.html` 会把 2 MB 报告丢进 git 跟踪区）→ `docs/performance.md` 承诺的产物口径；并内置 gitignore 规则模拟器复现历史失误（老规则"忽略 `.env.*` + 只 `!.env.example`"确实吞掉过 `.env.embedded` 与 `.env.analyze`，模拟器在老规则下必须判"被忽略"，否则上面的绿色是虚的）。同批 `frontendErrorReporter` 补 1 例：body 超过 keepalive 的 64 KiB 上限时改用普通请求——超限时 `fetch` 是**直接 reject**（不是退化发送），旧代码的静默 catch 会把整批观测数据丢掉。**批七十四新增两套静态守卫**：**`src/api/urlPathSegment.guard.test.ts`**（URL **路径段**拼接自由字符串必须 `encodeURIComponent`——`#` 会让浏览器把其后内容当片段丢弃、`/` 多解析一层段、`%` 二次转义，用户可见后果是"清理/查询类指令静默作用到另一个目标"；只对形参类型可为 `string` 的站点判据（数字 ID 结构上不可能含这些字符，本仓 85 处路径拼参全是这一类），已编码的不判、名字以 `Id`/`Ids` 结尾的不判；豁免表当前仅 1 条 `reportBoard.sourceKey` 且必须带理由；含"内存里的合成源码必须被抓到"的控制组，与 `routeParamNumber.guard.test.ts` 同范式）、**`src/composables/useMobileFilter.binding.test.ts`**（移动端筛选接线锁：同文件内出现 `v-if/v-show="showSearch"` 控件 **且** `:inline="true"` 表单 ⇒ 必须调用 `useMobileFilter(showSearch`；含孤儿接线反查、体量探针 `candidates >= 30`、3 支合成违规 + 3 支合规不报的反例；实测 36 处合规 / 0 违规 / 0 孤儿——原立案写的是"页面数量相等"，那种判据换个写法就红或换个写法就漏，改成按控件点逐个对账）。批七十二新增五套（**+66 例**）：**`src/permission.test.ts`**（17：导航守卫全分支——白名单直放 / 无 token 跳登录 / 有 token 无角色 / 动态路由加载失败 / `next(false)` / **redirect 转义契约**（`/login?redirect=…` 内不得出现裸 `&`，并用 `URLSearchParams` decode 往返证明可还原）；类型化桩 `RouteLike`/`RouteRecord`/`GuardResult`/`GuardFn`/`ErrLike` 消 13 处 `no-explicit-any`）、**`directive/permission/hasPermi.test.ts`**（19）与 **`hasRole.test.ts`**（21）——两文件同族同测，抓到**真缺陷：`updated` 钩子的"恢复显示"分支把 `display` 基线采集写在写 `none` 之后 ⇒ 权限由无到有后按钮永久隐藏**（授权页签来回切换、角色变更后必然触发）；含四原值 `it.each` 驱动矩阵（`flex|grid|inline-block|block` 均须按原值恢复）、非法入参两侧一致隐藏、钩子集只有 `mounted/updated` 且二者同源，以及**形状锁**（`hide()` 内先 `getOriginalDisplay` 再写 `none`、全文件裸写 `display:none` 仅 1 处）——**变异证伪：把 `hide()` 改回"先写 none 再采集"时形状锁与行为锁同时变红**；**`utils/unhandledPromise.guard.test.ts`**（全仓 `.then(` 无 `catch` 静态守卫 + 白名单逐条对账，配合本批收口的 `operlog/downloadArchive`、`report/view` 的 `watch(mode)` 链、`ErrorMonitor/goDetail` 动态 `import('@/router')` 三处）、**`views/tool/build/useTreeNode.test.ts`**（7：锁"丢数据必须当场可见 + 不关对话框"，回归 b70 只做半截的 DEV-only `console.warn` 真缺陷）。批七十一新增六套：**`utils/request.upload.test.ts`**（4 例，真实 service 实例 + 桩适配器锁"上传载荷不得带 Content-Type、FormData 不得被 JSON 化"，含变异证伪 + 全仓"禁手写 `Content-Type: multipart/form-data`"静态守卫）、`composables/useUnsavedGuard.test.ts`、`utils/auth.test.ts`、`plugins/download.test.ts`（15：`resolveFilename` 防 `undefined` 文件名/URIError 丢 blob/loading 配对/非 blob 错误链）、`plugins/modal.test.ts`（15）、`utils/dict.test.ts`（8）。批七十死代码清理净删除 25 个零引用导出（初版删 27 项，其中 `makeMap`/`titleCase` 被 `src/utils/generator/*.js` 消费，经 CI 生产构建红暴露后恢复并补回归测试——扫描盲区事故详见 `docs/optimization/quality-batch-70-2026-10-16.md` §3.6）；用例 1129→1047（删 95 个对应用例，新增 `src/api/system/file.test.ts` 9 例 + 回归测试 4 例）。新增的 `src/api/system/file.test.ts`（9 例：api 契约 4 + 文件页接线守卫 5——禁裸 request/禁手动 Content-Type/类型单一事实源/uploadFile 直传/allSettled deleteFile）。覆盖 `utils`/`plugins`/`i18n`/`composables`/`store/modules` 全量 + 关键组件与视图，含：**i18n 全叶子报文编译回归**（`createI18n` 逐条编译 zh-CN/en-US 所有叶子文案，捕获任何含未转义保留字符 `{}`/`@`/`|` 的报文），**i18n 键完整性 + 语言包对等静态守卫**（`i18n-keys.test.ts`：① 扫描全部 `.vue/.ts` 源码 `t('a.b')` 字面量键，断言 zh-CN/en-US 目录均已定义，对"错误前缀/未渲染分支"零漏报；② 断言 zh-CN 与 en-US 叶子键集合完全一致，防语言包漂移致切英文时渲染裸键），**字段级审计 diff 解析单测**（`views/monitor/operlog/diff.test.ts`：`parseOperDiff` 服务端权威 diff、`heuristicDiff` 历史回退、`formatDiffValue` 值格式化），**可拖拽仪表盘布局归一化单测**（`views/dashboard/dashboardLayout.test.ts`：`normalizeLayout` 丢弃未知/去重/钳制跨度/保留用户顺序并追加缺失、`moveById` 顺序移动、`nextSpan` 步长循环），**行内编辑组件单测**（`components/EditableCell/index.test.ts`），**文件页下载静态守卫**（`views/system/file/index.guard.test.ts`：断言下载统一走 `@/plugins/download` 的 `/common/download` 存储后端代理、不再信任列表返回的外部 `row.url` 用 `<a download>` 裸跳），**操作日志模块标题展示 util 单测 + widget 守卫**（`utils/operModuleTitle.test.ts`），以及 `safeI18n`/`progress`/`passwordRule`/`navigation`/`frontendErrorReporter` 等工具盲区用例。批六十五覆盖率工程新增四套（**47 例**）：`utils/websocket.test.ts`（15：连接/心跳/双派发/容错/指数退避重连/重连耗尽/手动重连/订阅）、`components/Tour/index.test.ts`（12：显隐/步骤流转/键盘/遮罩/目标缺失跳步/定位边界/焦点回退）、`components/CommandPalette/index.test.ts`（10：菜单命令收集/本地+全局搜索合并/防抖/外链与路由/执行异常兜底）、`components/TaskProgress/index.test.ts`（10：WS 订阅/任务合并/截断回收/状态映射/关闭单条/清除已完成/折叠切换）。批六十七覆盖率工程新增四套（**60 例**，补齐 `layout/*` 与 `HeaderSearch` 此前的 0–3% 覆盖洼地——`src` 覆盖率最大缺口）：`layout/components/TagsView/ScrollPane.test.ts`（9：scroll 监听生命周期/滚轮换算/rAF 平滑滚动与落位/左右边界/无容器守卫/expose 契约）、`layout/components/TopNav/index.test.ts`（12：topMenus 过滤与「/取首子路由」/childrenMenus 路径合成/activeMenu 归一/activeRoutes 联动/handleSelect 三分支+query 解析/resize 生命周期）、`layout/components/HeaderNotice/index.test.ts`（19：按需拉取/类型三元映射/toggleNotice 与浏览器权限按需/Esc 关闭/markAllRead 守卫与失败兜底/previewNotice 已读判定/角标/延时取消/卸载清理）、`components/HeaderSearch/index.test.ts`（20：generateRoutes 过滤与 title 累积/querySearch 合并与 250ms 防抖+过期丢弃/searchData 三级聚合与 allSettled 隔离/畸形响应兜底/键盘导航钳制/highlightText XSS 转义）。
- `vitest run --coverage`（@vitest/coverage-v8，`all: true` 默认口径 = 全 `src`，含未被单测加载的文件）分目录覆盖率（**2026-10-18 批七十四实测**；b70 同口径 67.50/61.14/53.46/68.55 → b71 68.66/62.09/55.40/69.69 → b72 69.30/62.86/55.80/70.33 → b73 未复跑覆盖率（该批增量为闸门类纯函数与形状锁，当时如实写"待刷新"而未引用数字）→ b74 **69.44/63.17/55.97/70.45**，四列连续三批全升；b71 最大跃升在 `plugins`——b70 的 30% 函数覆盖由 `modal.test.ts`/`download.test.ts` 补齐，**b72 增益全部落在此前零覆盖的三处**：`src/permission.ts` 导航守卫、`src/directive/permission/*` 双指令、`src/views/tool/build/useTreeNode.ts`，见下表新增三行）：

  | 目录 | % Stmts | % Branch | % Funcs | % Lines |
  |------|--------:|---------:|--------:|--------:|
  | All files | 69.44 | 63.17 | 55.97 | 70.45 |
  | `src`（根级，含 `permission.ts` 导航守卫） | 95.52 | 87.27 | 80.00 | 95.38 |
  | `src/directive/permission` | 100 | 89.47 | 100 | 100 |
  | `src/views/tool/build` | 88.46 | 91.66 | 62.50 | 88.00 |
  | `utils` | 83.71 | 76.90 | 80.78 | 84.96 |
  | `plugins` | 87.34 | 68.62 | 82.69 | 87.24 |
  | `i18n` | 100 | 75.00 | 100 | 100 |
  | `composables` | 94.49 | 82.93 | 96.92 | 96.95 |
  | `store/modules` | 96.36 | 85.63 | 91.35 | 97.52 |

  b72 实测要点：全量四列上移（69.30/62.86/55.80/70.33），而 `utils`/`plugins`/`i18n`/`composables`/`store/modules` **五行逐列与 b71 完全相同**——本批增量的落点是此前零覆盖的三处：`src/permission.ts`（导航守卫，根级行升至 95.52）、`src/directive/permission/*`（双指令 **100% 语句/函数/行**，仅 `if (import.meta.env.DEV)` 双分支留良性缺口）、`src/views/tool/build/useTreeNode.ts`（88.46）。覆盖率表因此**新增三行目录**（原 6 行表看不到本批真实增益，属表格口径缺陷）。

  b74 实测要点：全量四列小幅上移（69.30/62.86/55.80/70.33 → 69.44/63.17/55.97/70.45），而本批 9 例增量**全是静态守卫类**（扫源码形状 + 内存合成违规控制组），它们只在自己内部执行断言、不加载被测业务模块，因此覆盖率增益只落在两处：`utils`（+0.07/+0.27/+0.08/+0.06，`validate.ts::toPositiveInt` 这类纯函数被守卫真调用）与 `composables`（+0.04/+0.85/+0.06/+0.07，`useMobileFilter` 被接线锁真导入），其余七行逐列与 b72 完全相同。**读数纪律**：覆盖率不适合用来评估静态守卫的价值——`routeParamNumber.guard.test.ts` / `urlPathSegment.guard.test.ts` / `useMobileFilter.binding.test.ts` 三把"是否真的在约束"只能看各自的合成违规用例是否转红（三把都带该控制组），b74 另以 `i18n-keys.test.ts` 的变异探针（塞入错命名空间键 ⇒ 当场红）做了同口径示范。

  少量未覆盖分支集中在 `if (import.meta.env.DEV)` 一类的双分支（测试环境恒为 DEV），属良性缺口；`utils`/`plugins` 中 0% 文件（`pdf.ts`/`printTable.ts`/`scroll-to.ts`/`oauth.ts`/`dict.ts` 等）为 e2e 真链路或按需引入覆盖，不在单测口径内。
- `vitest.config.ts` 现与生产构建一致地加载 `unplugin-auto-import`（复用 `vite/plugins/auto-import`），使被测源码中裸用的 `ref`/`computed`/`watch`/`nextTick`/`defineStore` 等在测试转换阶段被静态注入；测试文件因此不再需要手工挂载 `globalThis` 兜底。
- 校验门槛（CI 同款）：`vue-tsc --noEmit` 0 错误、`eslint .` 0 error 0 warning、`vitest run` **1299 通过**（107 文件，b83 实测：+5 文件 / +39 例 = `useRetryAfterLock.test.ts` 13 + `request.retryAfter.test.ts` 7 + `e2eBrowserBoundary.guard.test.ts` 6 + `e2eLocaleLabelSpacing.guard.test.ts` 6 + `e2eCwdPath.guard.test.ts` 4 + 既有 `e2eClickPolicy.guard.test.ts` 3→6，b82 为 102/1260）；删除类改动另跑 `vite build` 生产构建（CI 同款，b70 起固化——`.js` 消费方不在 tsc/eslint 覆盖范围，只有真实打包能抓出 MISSING_EXPORT）。**b71 补：构建模式正确性要 grep 入口 chunk**（`static/js/index-*.js` 里数 `/prod-api`），`index.html` 查不到该注入，用它判模式是空探针。**b72 补：mock 的 `t()` 抓不住 i18n 命名空间错误**——`tool.build.x` 与 `build.x` 在被 mock 的 `t` 下返回同一桩串； locale 聚合是 `...tool` 展开，故 `tool.ts` 顶层键的真实前缀是 `build.*`；这类缺陷的唯一兜底是 `i18n-keys.test.ts` 静态守卫（本批即由它当场变红抓回）。

> 本机运行注意：`pnpm` 在无 TTY 时会尝试重装依赖并中断；直接调用本地二进制并置 `CI=true` 即可（`CI=true node_modules/.bin/vitest run`）。后端集成测试依赖本机可达的 Redis（默认 `127.0.0.1:6379`），无 Redis 时可用 `cargo clippy --all-targets` 编译校验新增用例。

---

## 3. 真实浏览器 E2E（stepby-vue/tests/e2e）

- **当前基线（批八十三收口；main / deep / a11y 均为本批在重建后的 exe 与 `frontend-dist` 上实测，四个浏览器入口段段预检"产物新鲜且服务即产物"）**：`main.mjs` **144 个 feature** 全绿——**b83 全量单轮 `_main_b83_full2.log`：1263 断言 / 0 失败 / 8 SKIP / 0 pageerror / EXIT=0**（⚠ 与 b82 的 1263 **数值相同、成因不同**：F0 注册表自检每段各跑一次 ⇒ 六段求和把它算 6 遍，单轮只 1 遍（−5），而本批 F3 +1、F52 +4（+5）正好抵消；只看总数会把"新增 5 条判据"读成"零漂移"，逐功能对账与取数口径见台账 b83 §16.1）；**b82 六段合计 1263 断言 / 0 失败 / 8 SKIP（逐段 189+222+340+223+139+150，`_main_b82_all2.log`，六条 `SEG … EXIT=0` 凭证首次逐段落盘**——b81 那轮的分段退出码因脱离启动器丢掉采集面而无法归因，见台账 b82 §12；b81 六段同数）；b80 只复跑受影响功能：F7=8/8、F21+F113 合跑 40/40（0 失败）；F7 新增 3 条公告状态筛选判据（真实下拉 + 请求带 `status=1` + 返回集合只含关闭夹具）⇒ 1260 + 3 = **1263 已由 b81/b82/b83 三轮实测坐实**；F117 为设计内 SKIP（**批七十三订正：此为假结论**——`git log -S "testFeature117"` 与 `-S "{ id: 117, fn:"` 均为空，117 从未注册过用例，既非用例也非 SKIP；文档把"注册表空洞"洗成了"设计内"。b73 起 F117 是真实的深链数字参数闸门用例（见 RUN-RECIPE §3.59.12），并由 `main.mjs` features 数组之后的**注册表自检**（编号 1..N 连续 + 无重复 + 用例数===最大编号）把这类"文档数字与真实注册数不符"变成当场可失败的对账，见 §3.59.13）；passkeys 两项已由质量工程轮激活：CDP 虚拟认证器；SCIM 组/TOTP UI 解绑/ssoGrants 撤销链/msgPref 恢复已激活，见 RUN-RECIPE §3.6-3.8；新增 F136 运行监控 / F137 变更留痕 / F138 我的导航 / F139 域名管理 / F140 报表看板 / **F141 文件页 UI 全链（②工具栏与上传入口 ③表格渲染 ④UI 上传落库——上传前后列表首行对比，后端存 UUID 文件名故禁用原名过滤断言 ⑤UI 删除+API 复核）/ F142 redirect 防护（安全路径跳转 + 开放重定向不外跳）**）。**b69 起终局信息捕获闭环**：无论用例成败都无条件汇聚 capture-hub 三通道——`pageerror`（未捕获页面异常，**计入退出码**：`failed===0 && pageErrors===0` 才 EXIT=0）、可疑反馈 Toast（失败/错误/异常语义聚合，供信噪比分析不判红）、hub 镜像 console error（按 `EXT_NOISE_RE` + SW 阻断同口径分「已知环境噪声 / 未分类」，未分类数进报告 JSON 供轮间对账）；报告 JSON 新增 `pageErrors / suspiciousToasts / toastTotal / hubConsoleErrors{total,noise,unclassified}` 字段。**批七十九补第四层：`bizPartialTotal`**——批量接口把失败写在响应体里（`{code:200,data:{successCount,failed:[…]}}`），HTTP≥400 / `body.code` / Toast 三层同时可以全绿，故新增只读写请求 2xx JSON 体的 `detectPartialFailure` 判据（判据做窄：读接口、空明细、非 JSON、`code≠200`、超长体一律不报；自检 12 条双向 + 删守卫即转红）。
  `deep-e2e.mjs`（补充深测）——**现行基线以 `AGENTS.md`《测试门禁全景》的 deep-e2e 行为唯一事实源**，
  模块总数由 `node tests/e2e/deep-e2e.mjs --plan` 现打（批八十三为 90，六段 1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-90），本文件不再抄数：
  抄一次就漂移一次（此处曾长期挂"86 模块 / 1053✅ / 48 SKIP"，而 b71 的这条记录本身正是用来
  证伪更早的"84 模块 / 2106✅"翻倍错误的——详见 RUN-RECIPE §3.57.6，其"现行基线"措辞已于 b79
  改为指向 AGENTS）。量级对账口径同样写明为可复现命令，不再留"1167 处"这种不可复现的数：
  `cat deep-e2e.mjs modules/*.mjs | grep -o 'record(\|recordSkip(\|recordSoft(' | wc -l` = **1606**
  （b83 实测：入口 1565 + `modules/` 41；含函数定义行。**采集面必须含 `modules/`**——b82 起 M89/M90 两个模块的用例
  写在 `modules/*.mjs` 里，只看入口文件的上界会把迁出去的记录点漏掉，与恒真断言扫描器同一族缺陷，
  见台账 b82 §6.1），单轮总数必须 ≤ 该值。
  `a11y-full.mjs` **560 项检查 / 0 FAIL**（全站无障碍，b71 首轮 559/560 抓到 `el-avatar` 缺 `alt` 后修复复跑；**b83 复跑同数**（`_a11y_b83.log`，本批前端改动只在 e2e 判据与 `utils/request` 拦截器，未新增路由、未改可访问名 ⇒ 清单零漂移；**新增 `aria-label`/改文案时必须复跑本项**，b71 那次补 `aria-label="刷新"` 撞全页 `getByRole(name)` 的教训仍生效）；**b82 在重建后的 `frontend-dist` 上复跑同数**，并做"逐路由求和 == 汇总行"对账——b81 那次记的 560 跑在改动之前的包上，见台账 b82 §10。求和时**必须剔除 `总计：` 那一行**（与逐条目行同形，算进去就翻倍，本批在 §3.57.3 的取证里又踩到一次）。
  运行配方、环境前置（可用内存 ≥2GB、全量期间零并行编译/测试）见 `stepby-vue/tests/e2e/RUN-RECIPE.md`。
- `main.mjs`（Playwright 无头，登录 + 逐功能真实交互 + source-check 断言）。功能 26（通用文件上传）自 Tier A #7 存储多后端起新增"/common/download 正向回环"断言：上传→`GET /common/download?fileName=…&delete=false` 回读字节与原内容逐字节一致 + `download-filename` 头非空→按 `delete=true` 删除→再 `GET` 期望 404，把"下载代理（后端经 `state.storage` 读盘/取对象）真的能读能删"钉成真实链路，综合项由 10→11；功能 10 审计追踪自 Tier-S #2 起额外断言 `oper_diff` 字段级差异（API 级中间件真实产出 + UI 级详情页变更对比卡片渲染）；功能 48（Tier-S #3 PAT）真实浏览器链路验证令牌 scope 内 200 / 越权 403 / 令牌不得管理令牌 403 / 吊销后 401 + 个人中心令牌 tab 与 `/monitor/pat` 管理页渲染；功能 49（Tier-S #4 可拖拽仪表盘）真实浏览器验证工具栏渲染、echarts canvas 出图（3 张）、进入编辑态出现 6 个拖拽抓手、隐藏卡片出现占位、布局写入 `localStorage('dashboard-layout')` 且含 `visible:false`、刷新后持久化恢复为 5 张可见、恢复默认回到 6 张全显；功能 50（Tier-S #5 行内可编辑表格）在参数设置页真实双击 `configValue` 单元格 → 输入唯一值 → 回车触发 `PUT /system/config`（200 / code 0）→ 成功 toast + 单元格回显新值（实证 `shallowRef` 数组重赋值生效）→ 空值被必填校验拦截（不发 PUT + 错误 toast）→ 测试后直连 API 恢复原值（清理 LIVE 数据）。功能 41/42 的静态守卫（Perf-1 按需导入 / U5 单次聚合 / U14 用户趋势 / U18 resize 防抖 / U20 加载错误态）已随仪表盘卡片化重构同步更新：图表代码迁至 `views/dashboard/widgets/*` + `composables/useEchartsWidget.ts`，`useDashboardCharts.ts` 退役，改由 `useChart` 的实例级 `ResizeObserver` 承载自适应。
- `collect-warnings.mjs`：告警/错误采集器。路由清单以 **`getRouters`（`sys_menu` status=0 父子 path 递归组合）为权威源**，覆盖 **56 条页面**（清单唯一事实源 = `stepby-vue/tests/e2e/route-list.mjs`，`collect-warnings.mjs` 与 `a11y-full.mjs` 共用同一份，**禁止各自内联**——此前两处手抄 56 条，加页面时必有一侧静默漏扫；含 `/index`、`/workbench/index`、`/system/dict-data/index/1`、`/system/flow/todo`、8 个 `/user/profile/*` 隐藏页与 `/monitor/server`），逐页采集 **11 类信号**：`console`、`pageerror`、`requestfailed`、非预期 HTTP `response`（排除 favicon 与 401）、同源 JSON 的**业务错误码**（`code!=200/0`，捕获被页面静默吞掉的失败）、Toast（仅 error/warning 计数）、`.el-dialog`/`.el-message-box` 弹窗、真实 404 页、后端运行日志，以及两类"静默渲染缺陷"：**#10 i18n 未翻译键泄漏**（`t()` 词条缺失时 vue-i18n 回退渲染裸键，无 console/HTTP/Toast 任何信号；用真实聚合的顶层命名空间全集匹配，文件名/TLD/URL 三重护栏降误报，按"任一段命中命名空间"覆盖错误前缀型泄漏）、**#11 图片解码失败**（`<img>` 拿到 200 却 `naturalWidth=0`）。`INTERACT=1` 交互态三段扫描：**只读按钮 → 打开“新增”对话框 → 打开行内“编辑/查看”对话框/抽屉**（均只开不提、防污染数据），暴露仅交互态才渲染的报错（i18n 编译错误、数据水合错误）；行操作按钮是图标-only，故按 **`aria-label` 可访问名**（`getByRole`）命中而非文本；`EXT_NOISE_RE` 过滤浏览器扩展在严格 CSP 下的加载噪声；打印**交互动作覆盖计数**（只读 N / 新增 X 页开 Y / 行内编辑·查看 M 页开 K）防“扫描器静默空转”的假绿。**embed :8080 为权威全栈目标**（同源、真实后端与数据），基线 **INTERACT 56 页 1/56 有信号（b78 两轮实测同数，覆盖 只读 68 / 新增 21 页开 19 / 行内编辑·查看 18 页开 18 / 导出 12 页物证 12）；console/pageError/toast/i18nLeak/brokenImg/404 全 0**。唯一信号页 `/system/notice` 的 3 条 DIALOG 是 **UX-5 未保存守卫（b73 落地）与交互扫描器关闭链的叠框残留**（扫描器自诱导，非产品错误；旧「54/54 页 0 信号」是守卫存在之前测的），收尾清理已补守卫应答、余下立案 R-32（见 b78 台账 §6.6.4/§6.6.6），引用时必须写明口径。Tier-S #3 起交互扫描前先 `dismissTour` 移除首访引导遮罩（`.stepby-tour-mask` 会拦截「新增/编辑」点击致对话框根本没打开、使覆盖计数静默退化为 0），并把对话框信号判据从"仅看 `.el-dialog__wrapper` 是否 display:none"改为"有布局盒 `getClientRects()>0` 且最近浮层容器（`.el-dialog__wrapper`/`.el-overlay`）未隐藏"，修正了 `append-to-body` 关闭后残留隐藏节点被误报为信号的假阳性。运行时采集器只看单次可见渲染，静态 `i18n-keys.test.ts` 补齐未渲染分支/错误前缀的零漏防线（详见 `stepby-vue/tests/e2e/RUN-RECIPE.md`（原深化文档正文已不在库内，以库内测试文件与运行配方为准））。**#10 泄漏信号的一次真实命中**：Tier A #7 后复跑采集器曾报 `/dashboard i18nLeak=module.config`（数据相关，亦见 `module.other`）——仪表盘 `RecentOperLogWidget` 直接 `prop="title"` 裸渲染后端存储的 `module.xxx`，绕过了 `operlog` 页已有的标题翻译逻辑；抽出 `utils/operModuleTitle.ts` 共享纯函数并让 widget 复现后，`/dashboard` 由 `sig=1`→`0`，全量回到 0/54（实证该信号能抓 console/HTTP/Toast 全哑火的"看得见的坏"）。
- 运行环境、两构建顺序（embedded→:8080 与 prod→:4173）、Playwright 浏览器目录、WS 计数与 source-check 防混淆约定见 `stepby-vue/tests/e2e/RUN-RECIPE.md`。
- **跑任何浏览器级验证前先核对 :8080 是谁在服务**（批七十七新增，RUN-RECIPE §1 有完整判据）：
  `stepby-axum/start-backend.mjs` 的 `ALREADY_UP` 分支会比对监听进程镜像路径与 `target/debug/stepby-axum.exe`，
  不一致 ⇒ `[FATAL]` + 退出码 1。起因是恢复期在 `C:\stepby-restore` 编的 debug 服务从 09:12 起一直占着
  8080，期间所有 e2e 测的是另一棵树的代码而**脚本一声不吭**；`PLAYWRIGHT_BROWSERS_PATH` 也会因
  playwright 版本与目录内构建号（1228 vs 1234）失配而让套件起手即崩。
- 真实浏览器循环捕获并修复（第一轮）：可观测性列表端点响应形状（扁平 `TableDataInfo`）、陈旧 dev DB 缺失 webhook 表/菜单导致的每登录 WARN 与 404 页、echarts resize 逻辑统一到 `useChart().resize()`。
- 第二轮（`INTERACT` 交互态 · embed :8080）捕获并修复：三处 i18n 报文含未转义 `{}`/`{{}}` 致对话框表单编译报错（`msg/channel` 的 SMTP JSON 示例、`msg/template` 的 `{{变量}}` 提示、`report` 的 JSON 占位符，均以 `{'…'}` 字面量块转义）、`report` 页脚 `|` 被当复数分隔符截断（同法转义）、`/tool/swagger` iframe 被 PWA workbox `navigateFallback:'/index.html'` 兜底成 SPA shell（带 `X-Frame-Options: DENY`）而拦截（补 `navigateFallbackDenylist` 排除 `/swagger-ui`、`/v3/api-docs`、`/actuator`）。详见 `stepby-vue/tests/e2e/RUN-RECIPE.md`（原深化文档正文已不在库内，以库内测试文件与运行配方为准）。

---

## 3.5 常驻扫描器（判据质量与数据面，批七十三固化）

下表全是**可失败的机械对账**，不是报告型脚本；每把都配了"必须能抓到合成缺陷"的自检，
防止"扫描器静默空转"式假绿。**把数不写在这里**——`python scripts/run-gates.py` 的三态汇总会打印真实条数。

| 扫描器 | 命令 | 判据 | 何时必跑 |
|---|---|---|---|
| e2e 断言质量棘轮 | `python scripts/e2e_assertion_scan.py --strict --baseline scripts/e2e-assertion-baseline.json`（`--show N` 列明细、`--selftest`） | 统计三类"等于没检验"的断言：`n >= 0` 恒真 / `catch(() => record(..., true))` / 字面 `true`；与 `scripts/e2e-assertion-baseline.json` 比对，**只允许下降**，新增即红（b73 终值 **0**，轨迹 158→157→155→0：轮 18-19 把"页面加载"与"登录取 token"两大家族分别换成 `assertPageLoaded` 与 `!!adminToken`）；`--selftest` 对合成样本验证"该报的恰好报、不该报的一处不报"。**b83 两处根治**：① **采集面由事实派生，不再按名字枚举**——递归 `tests/e2e` 且"凡出现记录族调用点即进面"，三条反脆弱 fail-closed（目录缺失 / 面 `<6` / 已知记录点文件消失），真树面 7 → **11 个文件**；b82 补 `modules/` 只是把下一次迁移留给下一个人踩（实测仍有 5 个含 28 个记录点的文件在面外），自检用临时树钉住"嵌套新目录也必须进面"；② **补载体**：`run-gates.py` 的 `assertscan` 原先不带判定旗标，而 plain 模式扫到违规也 `return 0`，`--baseline` 全仓**从未被任何地方调用**——AGENTS 却一直写"棘轮 0，只许降"（"只打提示、没有动作通道 = 没判"）。现 run-gates 与 `ci.yml` 都跑 `--strict --baseline …`；`--json` 时"扫描面"横幅改走 stderr（快照靠 `--json > 文件` 重定向，stdout 多一行就把下次刷新写成坏 JSON）。**判据清零不等于判据变强**：`assertPageLoaded` 的 `contentRoot`（含 SPA 外壳 `.app-container` 与 `.el-empty`）与 `text`（取 `body.innerText`）两条近乎恒真，b74 T1 处理 | 改 `main.mjs` / `deep-e2e.mjs` / `modules/*.mjs` 判据后 |
| 视图可达性 | `python scripts/view_reachability_scan.py` | 孤儿 `.vue`（无人 import 也无菜单引用）+ `sys_menu.component` 断链（菜单指向不存在的视图）；`Layout`/`ParentView` 哨兵特判 | views 增删改名、菜单种子改动后 |
| 视图可达性自检 | `python scripts/view_reachability_selftest.py` | 向临时副本注入"一个孤儿视图 + 一个假 component"，断言**两条都转红**且干净仓库转绿（输出 `SYNTH_OK`）——证明上一行不是虚锁 | 与上行同批 |
| 运行库数据卫生 | `python scripts/db_state_audit.py`（`--selftest` **14 条**双向判据：时间归一 8 + 锚点段完整性 6） | 软删残留、状态机卡死（如 `running` 永不终态）、超期未清、孤儿引用、**防篡改锚点段完整性**（`sys_log_archive_anchor` 区间内含幸存链行 ⇒ WARN，b74 轮 26 新增：这类锚点是修复前登记产生的，会让 verify-chain 报 broken 却与篡改无关，且代码修好后存量不会自动消失）；CRIT 必须为 0，INFO 需**逐条回库定性**后才允许动数据。**b74 轮 25 修掉一处静默少报**：`%f` 只吃 1–6 位小数秒而 sea-orm/PG 落库是 9 位 ⇒ `parse_time` 返回 None ⇒ 该行被全部时间判据跳过（6 行未来只报 1 行）；报告与退出码如常，属"少报"而非"报错"。自检即为此类形态而设：9 位必须解析、脏串必须拒 | 涉数据面的改动后、轮间对比 |
| capture-kit 自检 | `node tests/e2e/capture-kit-selftest.mjs` | 断言工具自身形状判据：`evalError` 必须自曝（工具 bug 不得降级成产品缺陷）、失败请求聚合**不得抽样**、hub 上限生效 | 改 `capture-kit.mjs` / `e2e/run/runner.mjs` 后 |
| Markdown 表格守卫 | `python scripts/md_table_guard.py`（`--selftest`） | 表头列数 === 每一数据行列数（分隔行参与校验）；单元格内出现**未转义**的字面 `\|` 一律红。台账大量写有 `off\|on`、`unwrap_or_else(\|e\| …)`、`(\?\|$)` 这类含竖线的内容，此前**静默撑破列**——渲染出一个空列并把后续单元格整体右移，而 diff 只有 1 个字符变化，人眼几乎发现不了（b73 实测踩到两次，b74 首跑全仓 **17 处**已渲染错位的表格）。`--selftest` 双向：注入字面竖线与缺分隔行两处合成违规必须**都转红**，干净样本必须零误报（`SYNTH_OK`） | 写/改任何含表格的 `.md`（AGENTS / TESTING / README / 台账）后 |
| 租户隔离门禁自检 | `node scripts/tenant-audit.mjs --selftest`（门禁本体 `--full --gate`） | 10 条双向判据：R3 的三类权限键噪声（`perms: "a:b:c"` / 权限路由表 / `TENANT_FILTER_MATRIX` 前缀）不得报、两类真实键构造（`format!("report:{}", id)` 无 tid）**必须报**；R9 的模块引用必须**命名空间限定**（`entity:sys_oauth_user` 不算 `repository:sys_oauth_user` 的调用方），且 `use crate::repository::{a, b}` 分组形态逐个识别（否则真调用方看不见 = 漏报）。**接线**：ci.yml `tenant-guard` job 在门禁之后单列一步跑自检，`doc-gates` job 跑上述三把扫描器 | 改 `scripts/tenant-audit.mjs` 判据、或新增 Redis 键 / 白名单函数调用点时 |
| 全链路双向对账 | `node scripts/verify/link-audit.mjs --gate`（`--selftest`、`--baseline`、`--db <sqlite>`） | 四计数（tables / routes / apis / pages）对 `scripts/link-audit-baseline.json` 不许漂移，且三类硬项非空即红：**L0** 生产端点注册在文件名不含 router 的 .rs（命名约定漂移会让扫描面静默缩小——`src/audit/router.rs` 的 3 条端点就是这么漏的）、**L1** 前端调的路径后端没有（点了必 404）、**L2** 实体层之外全仓无人使用的表。`--selftest` 58 条双向判据专门钉住实测踩过的假阳性成因：`'/system/pat/' + patId + '/rotate-ak'` 只取首字面量会截成 `/system/pat/*`；`{x}` 与 `${x}` 替换顺序写反会剩一个 `$*` 段；`#[cfg(test)]` 里的 `.route(` 不剔除则端点数虚高；花括号导入让 `entity::<table>` 形态不出现，会把在用的 `sys_role_data_rule` 误判成孤儿表；链路面因此**不收 `url:` 一种写法**——views/composables/store/utils 里 `axios.post(\`${BASE}/…\`)`、`fetch(...)`、`new WebSocket(wsUrl)`（含同文件一次性 const 的初值回溯）都算调用方。**口径全写在脚本头注释** | 增删路由 / api / 视图 / 实体，或改本脚本判据后 |
| SQL 方言分支审计 | `python scripts/dialect_audit.py --gate`（`--selftest` 16 类样本） | SQLite-only token（`INSERT OR IGNORE`、`ON CONFLICT`、`RETURNING`、`$n` 占位符等）出现在**未按后端分叉**的位置即红；豁免通道：`#[cfg(test)]`、测试面文件、`adapt_placeholders(backend, sql)` 的调用实参、`match` 带 `_ =>` 兜底（该臂覆盖未点名方言）。实证动机：`initialize/menu.rs` 的归档菜单兜底只写了 SQLite 形态，PG 侧启动即 42601（迁移已分叉、兜底没分叉是本类缺陷的典型成对形态） | 新增/修改任何 `execute_raw`、迁移兜底、仓储 SQL 后 |
| 门禁跑批入口 | `python scripts/run-gates.py`（`--only <子串>`、`--log <路径>`、`--selftest`；b78 新增，b79 加自检） | 一次跑完清单里的**全部**判据（把数由脚本自己的三态汇总打印，文档不抄数——抄一次就漂一次，b79 实测此处曾长期挂"23 把"而清单已扩到 30+）并输出 **PASS / FAIL / UNRUN** 三态汇总；任一非 PASS 整体退出码非 0。三态语义是本工具存在的理由：`2=UNRUN`（缺依赖/缺外部工具）与 `1=FAIL` 严格分开；**而"取不到分类"绝不能落进 PASS**——b79 实测旧实现标签写 `FAIL(101)`、计数按 `rc == 1` ⇒ clippy 真编译失败被汇总算进 PASS（打的是 `PASS 31 / FAIL 2`，被点名的没有它）。现在 `gate_state` / `gate_label` / `overall_exit` 三个纯函数同源，`--selftest` 11 条双向（0/1/2 各归其位、101/127/负信号必须 fail、两条正控），已接 `ci.yml` 的 `doc-gates`；变异证伪实测：把兜底改回旧口径 ⇒ 六条同时红、EXIT=1——`helm_render_matrix` 等三把门禁此前在没装 PyYAML 的解释器上直接 `ModuleNotFoundError` 裸栈退出，人看到的是"脚本坏了"而不是"依赖没装"，且**同一份清单能跑出"一个绿两个红"取决于 PATH 上是哪个 python**（系统 `C:\Python314` 有 yaml 6.0.3、托管 3.13 没有）。解释器自检：自动挑一个能 `import yaml` 的 python（依赖声明在 `scripts/requirements.txt`，守卫在 `scripts/_deps.py`）。**JS 门禁一律指向真实 JS 入口**（`vitest/vitest.mjs` 等）——Windows 上 `node node_modules/.bin/vitest` 会把 sh 垫片当 JS 解析，报 `_load`/`run_main_module` 栈，看起来像"门禁红了"其实是调用方式错 | 每批收尾（替代手写临时门禁脚本）；增删门禁只改 `GATES` 一处 |
| 逐页动作清单 | `node stepby-vue/tests/e2e/action-inventory.mjs`（`--route=<路径>`、`--gate`、`--update-baseline`；b78 新增） | 以**页面真实控件**为分母（工具栏按钮 + 行内操作 + 常驻表单控件 + 表头，aria-label 兜底图标按钮），以 `main.mjs`/`deep-e2e.mjs` 源码出现过的文案为分子，产出 `tests/e2e/reports/action-inventory.{json,md}`。基线 `action-inventory-baseline.json`：56 路由 / **404 动作 / 404 覆盖（100.0%）/ 盲区 0 条**（b78 二次循环为 384/405=94.8% → b79 收口补 M87 的 87.19–87.22 四条后 100%，`--gate` 实测通过）。两条口径注记：① 分母从 405 变 404 的**原因本批未定性**（基线 JSON 只存聚合数，逐页明细被本轮覆盖，无一手数据可比 ⇒ 已立案 N-10，不得凭直觉写成"数据漂移"）；② 基线只存 `totalActions/totalCovered/coverage/routes`，所以 `--gate` 能钉住的是"覆盖率不降 >1pp + 路由数不减"，逐页动作数不在棘轮面内；`--gate` 时覆盖率下降 >1pp 或路由数减少即红（**广度只能涨不能退**，与 SKIP 棘轮同思路）。判据是**下界**：文案出现 ≠ 一定点过，但没出现基本等于没测过。工具自身两条纪律（都是实测踩出来的）：el-tabs 非激活 pane 是 `display:none`，不逐 tab 点击会把多 tab 页整页判成"动作 0"（`/monitor/cache` 实测 0→4）；表头/控件**不跨 tab 合并**（否则 `/user/profile/userAvatar` 显示 PAT 页的 8 列表头，页面身份串了）。0 动作但有表头/多 tab 的页面自曝 `⚠ 采集可疑`，iframe 页（Swagger）单独标注 | 新增页面 / 新增按钮 / 改路由清单后；每批收尾 `--gate` |
| 判据确定性对账（两轮 verdict 差集） | `node tests/e2e/deep-verdict-diff.mjs <r1.log> <r2.log>`（自检 `--selftest` = `run-gates.py` 的 `verdictsynth`） | 同一产物两轮全量日志逐条比 verdict，抓"判据与环境/竞态耦合"：b79 实测两轮 1210 条里唯一翻转的是骨架屏软断言（`goto` 后 500ms 看一眼，抓到与否取决于网络快慢），而这类 SKIP 会喂给"只许降"的棘轮 ⇒ 门禁绿红可被环境决定。修法一律是**构造该状态**（`page.route` 按住响应造加载态 + 反向断"放行后必消失"），不是放宽基线。三条解析前提由自检钉住（detail 可整体缺失 / 竖线只属于凭证 / 内部键用 NUL 分隔）：按"必须有 ` - `"解析会**静默丢 427 条**却仍报"两轮一致" | 改 `deep-e2e.mjs` 判据后、每批两轮收口 |
| SKIP 棘轮比较式自检 | `node tests/e2e/skip-ratchet-selftest.mjs`（= `run-gates.py` 的 `skiprsynth`） | 6 条双向钉 `skipRatchet` 纯函数：退步/持平/收紧/首建/**取不到数**（`NaN > 容差` 恒 false，"没采到数"不得读成"没有退步"）。存在理由：三个收紧入口原本**无条件回写基线**，一轮变差的跑批执行"收紧"就会把天花板抬高，而 `--gate` 下次读的正是被放松后的值 | 改棘轮写入路径后 |
| 写端点触达对账 | `node tests/e2e/endpoint-coverage.mjs --selftest \| --gate --operlog \| --update-baseline \| --migrate-baseline`（窗口**不再由人抄**：`--operlog` 自动取数据集的 `windowStart/windowEnd`；`--since=/--until=` 只留给历史对账） | 判据取**运行期真出过的路径**而非源码字符串：静态法答不了"这一轮到底有没有真出网"，且两种误差都会犯（UI 触发的端点源码里没有路径字面量 ⇒ 假报未覆盖；`87.14` 里 `/monitor/slow-sql/clear` 是断言"取消后 DELETE 必须 0 次"才出现的字符串 ⇒ 假报已覆盖）。触达源两路**并集**：客户端 `deep-e2e-reqstats.json`（必须 `full: true`）+ 服务端 `sys_oper_log` 按窗口过滤（只并第一路会把主套件天天打的 `PUT /system/user` 报成盲区——实测单源 197 条写路由里 161 条"未触达"，相当比例属这一类误报）。基线记 `sources`，源集合不一致 `--gate` **拒绝比对**（b79 实测：旧一源基线喂给新两源判据时 `--gate` 曾**静默通过**，`assertComparableBaseline` 上线前是绿的 ⇒ 缺 `sources`/`window` 一律 EXIT=2，迁移走 `--migrate-baseline` 并把旧值写进 `migratedFrom`）。棘轮比较是**集合式** `coverageRegressions` 而非"未触达条数只许降"——只看总数会放过"补了一条又新漏一条"。四条输入必须响亮失败 + 一条**正控**（数条数 / 验跨行 / 验过滤方向）：自检曾"只期望抛错"，而实现写的是根本不存在的 `re.entries(text)` ⇒ 每个文件都抛、一条路由也没解析出来却全绿。**未触达理由登记表** `endpoint-coverage-reasons.json`（b79）：未登记、`why` 只有空白、**或 `why` 含"同上"这类跨条目指代** ⇒ 红，`kind` 表外值 ⇒ 红，"这轮打过了"⇒ 只 ℹ，`kind=todo` 单独计数每轮打印（实测 `136/136 条已签名（todo 欠账 18 条）`）——理由只写在台账里时，新添一条未触达只要总数在降就照样绿。**表上线后第一个被抓的是填表人自己**：136 条里 93 条共用同一句模板、1 条只写"同上"⇒ "同上"与空白同罪（条目集合一变，指代就指向另一条理由），并已把 94 条 `other-suite` 逐条换成可复核证据（只读查 `sys_oper_log` 在基线窗口外的真实留痕：行数 + 首末 UTC 时刻 + 样例 URL；今日窗口外留痕 1287 行，94 条全部命中 ⇒ 分类不是凭印象）。自检 **53 条双向**（既有 18 + 基线可比性 9 + 集合式棘轮 3 + 登记表对账 10 + 退役登记 4 + 执行完整性闸 5）。详见 `RUN-RECIPE.md §3.64/§3.68` | 新增写端点、或改套件出网面后；**换一轮新的 deep-e2e 全量轮后重生成登记表**（窗口由数据集自证字段给出，主套件后续写库不改变它） |
| 测试数据态审计 | `node tests/e2e/test-data-audit.mjs`（`--selftest` = `testdatasynth`；本体 = `testdata`，归 `LIVE_DB_GATES` ⇒ **必须在浏览器套件停止后跑**） | ① **清理盲区**：命中测试命名族的行有没有任何一条清理谓词会删掉它——谓词直接取 `residue-cleanup.mjs` 导出的 `RESIDUE_STEPS`，每条原文写成 `CASE WHEN (<谓词>) THEN 1 ELSE 0 END` 与候选列一次 SELECT（不手抄第二份家族串；b78 实测过手抄失效形状：清理写 `'e2e75-%'`、用例产出 `'e2e75b-doc-…'`，残留每轮 +1 无人报；也不做"每族取前 N 行"的逐行取样——同族内 `status`/`del_flag` 分裂时已覆盖行排在前面会把盲区洗白）。② **数据终态**：测试数据族的软删残留（必须带命名信号：运行库实测 `sys_menu` 有 6 行 `del_flag='2'` 是 `m20261007_000011` **故意**软删的假入口，报成测试残留就是每轮必红）/ 跨表孤儿 / 状态枚举越界 / 未来时间（"现在"由 SQL 侧 `datetime('now','localtime','+1 hour')` 给，UTC 串会前挪 8 小时把正常行判成未来）。候选面由 `PRAGMA table_info` **自动发现**并带体量下限；扫描失败/扫描截断/查询失败一律算发现（第一跑就靠它抓出两处臆测列名）。③ **时序前置由工具自己证**（b79 N-14）：距最近一条 `sys_oper_log` 写入不足 2 分钟 ⇒ 报告照常打印，随后 `[FATAL] …不作数` 并 EXIT=2；所以**红=数据真有洞**、**UNRUN=证不了"没人在写库"**。实现里的坑是 `Number(null) === 0`（把"空库"误读成"刚写过"）以及被它掩盖的"时间不可解析"分支，两道都由自检正控抓红。自检 **97 条双向**（含 `SYNTH_PRESENCE` 十三条实弹核对，防"不得报"用例因缺 `INSERT` 空跑恒绿；其中 12 条是这道时序闸的双向）+ 27 条变异证伪全部被抓 | 改动 e2e 数据命名前缀 / 清理清单 / 运行库数据面后 |
| 前端产物新鲜度（b82 新增） | `node tests/e2e/build-freshness.mjs`（`--artifact-dir=` / `--base-url=`；`--selftest` = `run-gates.py` 的 `freshsynth`、`ci.yml` 的 `doc-gates`） | 两道 fail-closed 闸补上本表《门禁全景》① 缺的另一条腿：后端早有"核对 :8080 镜像路径属于本仓当前构建"，前端从来没有把"src 改了"与"产物重建了"连起来的判据。b82 实测缺口是实的：`:8080` 内嵌的 `stepby-axum/frontend-dist/` 停在 06:37 构建，而 `job/user` 两视图属 07:27 的 `3592eaf` ⇒ 上一批"改动后复跑"的 UI 判据加载的是改动**之前**的包。① `src/**` 有文件 mtime 晚于产物 `index.html` ⇒ `[FATAL] 产物陈旧…首推 <文件>` + EXIT=2（排除 `*.test.ts` 与 `src/types/api/generated/**`——两者不进包，计入会让每次跑 vitest 都被迫重构建，判据就成噪声）；② 从产物 `index.html` 解析入口 chunk，向被测 URL 取同一资源的 `content-length` 与磁盘字节对账 ⇒ 不一致即"服务的是另一份产物/另一棵树"（比 sha 不下 5.8 MB）；③ 应用源码扫到 `<100` 个文件 ⇒ 拒绝判据，"扫不到文件"不得读成"没有改动"。自检 **8 组双向**；变异证伪：把 `job/index.vue` 的 mtime 推到产物之后 ⇒ EXIT=2 且点名该文件，还原 ⇒ EXIT=0。**第一次变异（+1h）没红**——+1h 仍早于新产物（11:49）：变异必须算准它相对判据阈值的位置，否则测的是自己的算术而不是闸。**b83 补第三腿 `staleBackendSources()`**（台账 b83 §10 真实缺陷 G：三轮全量跑在**旧 exe** 上，而 `start-backend.mjs` 那条"核对 :8080 监听进程镜像路径属于本仓"比的是**路径**，同一路径上的旧 exe 一样放行；`/health` 又刻意不打印构建身份）：exe 必须存在、扫描面有下限、任何生产源码文件 mtime 晚于 exe ⇒ `[FATAL] 后端产物陈旧…首推 <文件>（比 exe 新 N 分钟）` + EXIT=2，且**排在另两条之前**（口径闸先于内容闸：先说清"测的是谁"）。`src/integration_tests/` 挂 `#[cfg(test)]`、不进 exe ⇒ 不计入陈旧（与前端排除 `*.test.ts` 完全同口径，否则改个集成测试也要重构建，判据沦为噪声）。自检 **8 组 → 14 组双向**（新增 ⑨ 干净 exe 正控 / ⑩ 陈旧源文件点名 / ⑪ exe 缺失 / ⑫ 采集面下限 / ⑬ **总闸必须真的走到后端这一腿**（写了没接线=没写）/ ⑭ cfg(test) 目录不计入），现 **14 组** | 任何浏览器级验证之前（`deep-e2e` / `main` / `a11y-full` / `action-inventory` 四个入口已把它做成启动预检，忘了手动跑也会被拦）；改 `src/**` 后必须按 RUN-RECIPE §1/§2 顺序重建：`build:embedded` → 拷入 `frontend-dist/` → `build:prod` |
| 长套件脱离进程树启动（b82 新增） | `node tests/e2e/run-detached.mjs --log=<新文件> -- <命令>`，再 `--wait=<log>.pid --timeout=<秒>` | 不可分段的全量单轮（只有它能收紧 SKIP / 风暴 / 触达三份基线）实测 45–55 分钟，超前台 10 分钟上限；而 b82 连吃两次外部打断，第二轮 node 进程整个消失在 M24 登录行之后——日志里既无 JS 栈也无 `FATAL ERROR:`（stdout/stderr 同文件）、Windows 应用日志无 node/chrome 的 WER 事件、进程表里两者都不在、外层 shell 记 `EXIT=127`（既不是 0 也不是崩溃码）⇒ 进程树被外部 `TerminateProcess`；期间后台通知**两次提前**报 `completed (exit code 0)`（那是外层 `echo` 的码）。落法与后端服务同构：`detached` + `unref` + stdio→日志，启动器立刻返回。三条判据写在工具里：`--log` 目标**必须不存在**（追加写把上一轮正文留在原地 ⇒ "读整份日志"读到两轮拼接、汇总行取旧那轮）；必须有 `--` 分隔符（少了它 `slice(sep+1)` 会把启动器自己的 argv 再启动一遍——实测真的递归起来了）；PID 文件缺失/非数字 ⇒ EXIT=2、超时 ⇒ 1，**"进程没了"⇒ 0 只表示可以去读日志，不表示通过** | 跑全量单轮 / 主套件全量 / `cargo test --release` 等 10 分钟以上的不可分段任务；等待期间只探 PID，结论一律从日志正文的汇总行与退出码取（RUN-RECIPE §3.75/§3.77） |
| 点击落地判据（b83 新增） | `node tests/e2e/click-failure-audit.mjs --gate`（`--selftest` = `run-gates.py` 的 `clicksynth`、`ci.yml` 的 `doc-gates`；`--retire-stale` 退役本轮没再出现的条目） | 把"点击到底落没落地"从**写法约束**变成**每轮运行时事实**：`capture-kit.mjs` 给 `_Frame.prototype` + `_ElementHandle.prototype` 共 12 个方法打补丁采集（`probeClickChannel` 三通道各 +1 自证，缺一条即"通道坏了"），本工具只对**未被后续同键成功救回**那一桶零容忍——同键后续点击成功说明这一次失败是重试前的抖动，判红只会逼人放宽白名单。四条输入 fail-closed：`channelProbe.ok`、`instrumented`/`handleInstrumented`、`methodsPatched === expectedPatched`、`overflow`（容量打满 = 证据被截断，不得判通过）；另判 `full` / 窗口 / `PASS+SKIP == 逐条判定行` 自洽。允许表 `click-failure-allowlist.json` 逐条 `source/tag/method` 精确 + `selectorRe` 锚定 + `messageRe` 窄匹配 + 自足 `why`。**b83 收口补 ⑳/⑳b**：`messageRe` 比对的是 `msgFull` **整段**而不是给人看的 160 字符 `sample`——否则"关键子句正好被截断处切掉"会让一条真实形状永久对不上（证据通道自己也是判据对象，同前言 ⑫）。自检 **24 组双向**；权威轮实测 deep 9 失败 / 1 未救回 / 3 类形状（已登记 1：M81 对话框关闭动画，`element is not stable` 与 `detached from the DOM` 是同一件事的两个时刻，故 `messageRe` 取并集而不是只钉一句），main 0 / 0 / 0，`--gate` EXIT=0 | 改任何 e2e 点击判据 / `capture-kit` 采集面后；每批收尾两套件各出一次断面 |
| e2e 旗标纪律扫描（b83 新增） | `python scripts/e2e_flag_discipline.py`（`--selftest` = `run-gates.py` 的 `flagsynth`，本体 `flagdisc`） | 判"承诺有没有落到代码上"三条：R1 脚本头注释/文档里写了的 `--旗标`，代码里必须有不带尖括号的字面读点（否则那是一条**假通道**——跑批的人以为自己在筛，实际那条分支不存在）；R2 `CONFIG.x` 有写点必须有读处（**死字段**）；R3 同一文件两条 `--selftest` 派发 ⇒ 第二条永远走不到。上线即抓回四处：`deep-e2e --domain=`（注册表只有 id→函数，从未实现）、`main.mjs CONFIG.mergeOnly`（`--merge` 在文件顶部就 return）、两份审计脚本"文档写了 `--gate` 但代码从不读"、`backend-log-audit` 里第二条不可达派发。**口径**（扫错方向=误报一片）：R1 只看**同一行同时含 `node` 与本文件 basename** 的调用；R1/R2 读点集合一律**全树**反查（帮助模块里的 `includes('--range')` 是真读点） | 增删/改名任何判据脚本旗标后 |
| 台账 N 项状态对账（b83 新增） | `python scripts/n_claim_check.py`（`--selftest` = `nclaimsynth`，本体 `nclaim`） | 同一台账里一个编号既出现在"收口/已落地"类句子、又出现在"未开工/遗留"类句子里 ⇒ 报。**这是常驻判据而不是本批一次性核对**——b82 的 N-8"已落地"与 b83 台账开头"遗留未开工"曾长期同时成立。三条实现教训（写进脚本注释）：① 表格行必须**按格取编号**，整行取数会把"未开工"挂到第一格那一串编号上（写订正表时一次误报五条）；② 引用与反引号里的内容不参与判定（否则"这条纪律叫 N-9"会变成主张）；③ 采集面下限（台账份数、命中数）必须 fail-closed 且必须有一条**真实文件正控**——"扫不到"不得读成"没有矛盾"。真树实测 19 份台账 / 19 处落地 / 0 处未开工主张 ⇒ EXIT=0 | 写/改任何 `quality-batch-*.md` 台账后 |
| 判据脚本控制台编码纪律（b83 新增） | `python scripts/py_console_discipline.py`（`--selftest` = `run-gates.py` 的 `pcdsynth`，本体 `pcdisc`） | Windows 默认 GBK：忘 `reconfigure(utf-8)` 的判据脚本会在**第一条中文 print** 上抛 `UnicodeEncodeError` ⇒ "门禁发现问题"退化成"门禁自己崩了"。同一坑已在三个工具上复发过，故做成默认动作而非记忆。合成夹具必须住在 `scripts/`（作用域目录），挪进包目录会让 `--gate` 的输入源被自己删掉；跨工具副作用走 `recovery_gap.py` 的 `SELF_SOURCE_SKIP` 通道，而不是给判据加特例 | 新增/修改 `scripts/**.py`、`deploy/scripts/**.py` 后 |
| 文档章节号唯一闸（b83 新增） | `python scripts/doc_heading_guard.py`（`--selftest`） | 同一文件内 `^#{1,4} <编号>` 必须唯一（围栏代码块里的伪标题不参与），否则 `§编号` 这类引用**无法确定指向**。上线第一跑抓回 6 处重号（RUN-RECIPE 的 3.6 / 3.7×2 / 3.8 / 3.50 / 3.68 与 deploy/README 的 3.4），其中 `main.mjs:18408`"分片跑法见 §3.7"**已经指错**到同号的另一节。修法按工具打印的提示执行：取当前最大号 +1 重编号并**同步改引用**，不给旧号加字母后缀（`§3.6` 与 `§3.6b` 看着仍像同一节，等于没修）。范围口径：历史台账 `quality-batch-*.md` 不参与（其 `§N-x` 是批次内部坐标，收口即冻结）；第二条 R2"引用了不存在的编号"刻意不做，登记为台账 b83 §15 N-31（判它必须先解析引用归属，误报一片的结局是逼人删引用） | 新增/改名任何现行文档的章节后 |
| e2e 文案双语形 + 落盘锚定两条静态守卫（b83 新增） | `npx vitest run src/utils/e2eLocaleLabelSpacing.guard.test.ts src/utils/e2eCwdPath.guard.test.ts`（共用采集面 `src/utils/e2eSuiteScanKit.ts`） | ① 本仓 zh-CN 双字按钮是**字面带空格**的（`'确 定'`/`'取 消'`/`'关 闭'`），Playwright 只折叠空白、不会替你去空格 ⇒ `:has-text("取消")` 一类选择器**结构上永远匹配不到**，用例照样绿而交互从未发生。判据要求每个字面标签成对给双语形，且**空格集合由 `zh-CN` 文案自己派生**（不手抄清单），带"输入自证（≥4 个标签且必含 确 定/取 消）"+"真实树 0 违规且命中数 > 200"+"逐文件插入合成违规必抓 + 掩码长度不变式"。② `tests/` 下脚本不得用 `process.cwd()` 反推仓根或落盘——同一套件因启动目录不同把断面写进**两棵树**（实测 `main-clickfails.json` 在仓根与 `tests/e2e/` 各一份，`--gate` 读到的那份永远可能是旧的）；面自证 85 个 `.mjs`、真实树 0 处、差异法活性要求**每个**被扫文件末尾插一条合成违规都被抓到 | 改 e2e 选择器 / 新增判据脚本的落盘点后 |
| 出站请求密度棘轮 | `node tests/e2e/request-storm.mjs --selftest \| --gate \| --update-baseline \| --accept-new-key='METHOD /path'`（`--selftest` = `stormsynth`；本体 = `storm`） | reqstats 的 `count` 维度自 b74 就在采、**从来没有判据消费**（采了不判=没采）。判的不是"每轮总次数"而是 **`次数 / max(1, 文档级导航数)`**：总次数同时由"本轮访问了几页"与"机器快慢（轮询类与墙钟成正比）"驱动，任何绝对阈值都是与环境耦合的判据（b74 立案原文）。分母由 `capture-kit.mjs` 的 `navCount` 采集（只数 main frame 的 http(s) `framenavigated`；少计让密度偏高=可发现的错，多计让密度偏低=发现不了的错；行里缺 `navs` 一律硬失败，**缺分母绝不能当 0**——那会把密度放大成 total 全线误报），基线记 `metric` 口径名与 `tolerance`/`newDensityFloor` 两个参数，比对时逐条与代码常量核——**换判据必须与重生成基线同批**，否则是拿更松的尺量旧数字。**新键必须能登记**：`--accept-new-key=` 显式签名吸收并写进 `acceptedNewKeys` 留痕，否则正常加一个接口就让棘轮永久锁死，唯一出路变成放宽阈值。与写端点触达**共用同一份纯函数模块** `dataset-window.mjs`：判据脚本入口 import 即按 `argv` 执行，共享入口脚本会把调用方的自检洗成对方的 `SYNTH_OK`（b79 实测踩过）。自检 **15 组双向** + 五组变异证伪（b82 追加 ⑮ 执行完整性闸 5 条）（含"把 `filterAccepted` 写死成永远空集" ⇒ ⑬ 三条同时红）。实测基线：226 键 / 6550 请求，Top1 `GET /system/notice/listTop` 875 次 ⇒ **0.53/导航**（分母 1638 次导航）。详见 `RUN-RECIPE.md §3.67` | 改动 e2e 判据或 reqstats 采集字段后必跑；`--gate` 的前置与 `endpcov` 同一条——必须刚跑完一轮**全量**，缺数据集或旧格式一律 EXIT=2 ⇒ UNRUN（"没跑"不冒充"干净"） |
| e2e 残留自清理（共用实现） | 两个套件**收尾自动执行**（`E2E_SKIP_CLEANUP=1` 跳过；b78 抽出 `tests/e2e/residue-cleanup.mjs`） | 物理删除软删（`del_flag='2'`）测试实体及关联，40+ 张表一条清单、两处调用（`main.mjs` 正常/异常收尾 + `deep-e2e.mjs` 成功/失败收尾）。**为什么必须共用**：deep-e2e 此前完全没有收尾——86 个模块造的 hook/oauth/report/flow 数据只能等下一次主套件跑批顺带扫掉；实测代价是一个遗留的**活跃** webhook（`event_types` 空串=订阅全部事件、目标 `1.1.1.1:81`、超时 10s）在 8 分钟里产出 12 条失败投递。清理判据本身也修了一处静默失效：`title LIKE 'e2e75-%'` 而 deep-e2e M75 实际生成 `e2e75b-doc-…`，前缀不匹配 ⇒ 每轮残留 1 单 + 3 任务从未被清（回库实测 5 单/15 任务）⇒ 改 `e2e75%` | 改动任何测试的数据命名前缀后（**判据必须与生成端同前缀**，此处曾是盲区） |
| 租户索引计划验证 | `psql -f scripts/verify/mt6-tenant-index-plan-pg.sql`、`mysql < scripts/verify/mt6-tenant-index-plan-mysql.sql` | 两库各自用真实探针表跑 `EXPLAIN`（PG）与 `Handler_*/Sort_rows` 前后差值（MySQL），断言 `(tenant_id, login_time)` 复合索引在两种规模下都被命中且无 Sort；不符合期望计划形态时 **RAISE EXCEPTION / SIGNAL 让退出码非零**，这样预检能直接当门禁，而不是让人猜为什么红。实测结论与口径（含"MySQL 小表不索引命中不能当缺陷"）见 `deploy/README.md` §7.1 | 改租户表索引、分页排序或依赖 planner 行为的查询后 |
| ts-rs 导出覆盖审计 | `python scripts/ts_export_audit.py`（`--selftest`、`--build`） | 把 `src/**/*.rs` 里**所有** `#[ts(export…)]` 的期望 `.ts` 名（两种落盘形态都算：写 `export_to` 的、只写 `export` 按类型名或 `rename` 落盘的）与"`export_ts` 实出集合"做包含判定，再对前端 `src/types/api/generated/` 反查孤儿。批七十六实测：根清单漏登 22 个类型（占声明数 20%）⇒ 按文档命令 `cargo ts` 刷新的类型是**过期的**且 CI 看不出来（CI 跑的是 `cargo test`，derive 兜底会把全部类型刷全，所以只有本地链路断）；收口后 声明 86 == 实出 86 == 库内 86。防误收：声明锚点限定行首（`export_ts.rs` 文件头那句"新增带 \`#[ts(export)]\` 的类型"是散文，不是声明），找不到可执行文件退出 2 而不是返回 0 | 改实体/VO 的 `#[ts(...)]`、`export_ts.rs` 根清单或前端生成类型目录后 |

> **门禁"绿"必须能被证伪**（b74 教训固化）：`--gate` 打印的 PASS 只描述"扫描器这轮看见了什么"，不描述"代码处于什么状态"。
> 租户审计器基线停在 2026-09-28、其后各批按增量口径跑（扫描文件 0 ⇒ 候选天然 0），台账据此记"PASS（基线键 0 → 0）"，
> 实测 `--full --gate` 却新增 30 项；同期 R4 因输入路径腐化**数周从未真跑**，只产一条固定 high 被基线当噪声消化。
> 因此：`--gate` 必须与 `--full` 成对（否则退出 1）、基线必须带 `full: true`、增量跑只写 `.incremental.*`、
> 规则**读不到输入**一律硬失败并打印"校验没有跑"，不得降级成一条候选。同一口径适用于所有常驻扫描器——
> 缺运行库 / 缺目标文件时退出码 2 才是正确行为，返回 0 的"跳过"就是假绿。

> **载体的生效状态（b74 核实，防止把"写了 workflow"当成"有人在跑"）**：本根仓 `git remote -v` 为空
> ⇒ `.github/workflows/ci.yml`（含 `doc-gates` / `tenant-guard`）**从未在任何平台执行过**；在跑的是
> `stepbylabs/stepby-axum` 与 `stepbylabs/stepby-vue` 两个子仓的 CI。因此这批扫描器的**当日载体**是
> ①发布预检 `deploy/scripts/preflight-check.sh §7`（需 SQLite 运行库的两把），②每批次收尾时人工执行
> 下表全部命令并在台账留凭证。要让 ci.yml 真正生效，需用户明确指示后把根仓推送到 `stepbylabs/stepby`。

---

## 4. CI 自动化参考

- `.github/workflows/ci.yml`：push/PR 到 `main`/`master` 时自动执行 后端 fmt/clippy/test（含 ts-rs 类型漂移检查：校验生成的 TS 类型与 `stepby-vue/src/types/api/generated/` 一致）、前端 typecheck/lint/test/build、多库 migration、`compose-config` job（对全部 5 个编排执行 `docker compose config --quiet`，覆盖 `include` 复用的 `deploy/docker-compose.db.yml`），以及尽力而为的安全审计。
- `.github/workflows/security.yml`：独立安全流水线（cargo-audit / pnpm audit / gitleaks / cargo-deny，含每周定时）。
- 负载压测脚本见 `load-test/`，使用说明见 `load-test/README.md`。