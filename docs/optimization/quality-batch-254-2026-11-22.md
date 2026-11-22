# 质量优化台账 b254（2026-11-22）

## 1 起点与基线

- 起点：根仓 `b482dc6` / stepby-axum `07794aa` / stepby-vue `2815e81`，三仓 tracked 干净、无 stash、gitlink 逐字符一致；悬挂审计 18 枚全在基线、归档覆盖 172 枚、无新增。
- 本轮性质：**第 27 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。四路深审（前端数据流/状态一致性、后端事务/数据完整性、门禁判据鲁棒性、部署可靠性）并行后台运行，四路报告全部回读；但结论一律主审亲自回码 + 端到端复现判定，不采信未回读摘要。
- 基线门禁：本轮额外跑了**全量 114 把**起点（`_b254_baseline.log`），暴露的 13 把非零全部甄别为：① 本轮修复的预先问题（fmt 未格式化、recover 未定性夹具）；② 本机环境缺位（libtest 需 Redis、nginx/helmmatrix 需 Docker、actgate/perfthrottle/backendlog/operlog/endpcov/clickfail 需在线服务/日志/旧断面）；③ 起点口径预期（docdelta 无未提交 md）；④ 本地未跟踪临时日志产物被 config 审计误读（cfgstruct 4 条 `_b25x_*.json` 首行是 `# interpreter=` 而非 JSON）。以上无一本轮引入。
- 立项：**3 项**（B1 后端 custom_scope 类型错配 fail-open P1、G1 门禁 dialect `!=` 假绿 P2、预先问题 fmt/recover 定性 P2）。三项均有可证伪锁；B1 有真实越权受害者链。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（已回读）：0 立项。报的候选经主审独立复核属已守卫对照组（async onMounted 竞态 b252 已用 `useAliveGuard` 守住两处受害者、裸 `permissions.includes` 全仓只在守卫实现/测试里、会话边界 `clearLocalSession` 是唯一清场点且 b253 epoch 方案已接线）。
- **后端路**（已回读）：立项 1 项 B1（custom_scope 类型错配 fail-open）。报的 SCIM 组批量删除 N+1 经回码降级——有界（handler 上限）+ 事务内 + 无审计归属污染，与 b252 修的跨 handler 审计 N+1 不同族，不立项。
- **门禁路**（已回读）：立项 1 项 G1（`!= DatabaseBackend::X` 假绿）。报的 workspace 采集面（dialect/pgscan 硬编码三目录）经回码降级——真树 workspace 成员正好是这三目录、`fuzz` 被 exclude，无实际漏判，属未来隐患挂账（接 `workspace_prod_rust_files` 单源需处理 rel 基准，风险>收益）。
- **部署路**（已回读）：0 立项，全部挂账。Helm `replicaCount=2` + local 后端 + RWO PVC 的矛盾、scheduler `cluster_mode` 无 env 注入口（K8s 无法配置）、`RUST_LOG` 仅 env-only 生效——三者均为"能力缺失/部署策略"而非缺陷，修法需改后端 config 映射 + Helm 模板 + 文档，改动面大，本轮不塞入（见 §4 挂账附精确方案）。

## 3 立项实施与四维度同类横向检索

### B1（P1）custom_scope 类型错配 fail-open（真实越权）

- **根因**：`derive_user_custom_conditions` 对 `data_scope=2` 角色的 `custom_sql` 做白名单解析，解析失败 fail-closed（服务层 400）；但 `parse_single` 只校验 `column op value` 文法 + 列白名单，**不校验类型兼容性**。`status >= 5`（文本列配整数字面量）、`dept_id LIKE 'x'`（整数列配 LIKE）等类型错配能通过解析，到 `sys_user.rs::map_user_custom_scope` 被 `as_str()?`/`as_i64()?` 静默丢弃；若一个角色的全部条件都错配，`build_filter` 返回 `None` ⇒ 字段级过滤完全不注入 ⇒ 越权放大（能看到本不该看的用户），与其 fail-closed 设计自相矛盾。
- **受害者链**：管理员给 data_scope=2 角色配 `status >= 5`（意图"只看 status 大于 5 的用户"）→ 该角色另配有 sys_role_dept 部门 → 部门过滤生效但字段级收紧失效 → 看到该部门下 status 不符的用户。多租户下若部门集合跨租（平台代管），后果更重。
- **修法**：在 `custom_scope.rs` 建立列类型判据单一事实源 `user_column_is_int`（整数列 user_id/dept_id，其余文本列）；派生层 parse 成功后调 `validate_condition_types` 预检，任一条件类型错配即返回 `Err`（与解析失败同路 ⇒ 服务层 400 拒绝本次请求），不让错配条件流入 mapper。保留 mapper 的 `as_str()?`/`as_i64()?` 作 defense-in-depth。
- **四维度同类横查**：
  - ① 同一判据：类型知识原有两处（派生层无 + mapper 的 `int_col!/str_col!`），本轮收敛为 `user_column_is_int` 单源 + 加 `mapper_type_dispatch_matches_single_source` 形状锁（编译期 `include_str!` 读 mapper 源码，逐列比对 int_col!/str_col! 分派，漂移即红）。全仓 `build_filter` 只有 1 个生产调用方（sys_user.rs:346）、`derive_user_custom_conditions` 只有 1 个生产调用方（sys_user_service.rs:1143），无遗漏。
  - ② 同一入口：data_scope=2 是唯一入口（sys_user_service.rs:1132-1150），类型预检在派生层统一做，覆盖所有角色。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`user_column_is_int`/`validate_condition_types` 新增，仅本模块消费；`parse_custom_sql` 的其它测试调用方正控全绿。
- **验证**：custom_scope 33/33（含新增 `derive_rejects_type_mismatch_fail_closed` 5 错配夹具、`derive_accepts_type_compatible_conditions` 5 正控、`type_table_covers_whitelist_exactly`、`mapper_type_dispatch_matches_single_source`）；形状锁变异实证（把 mapper 的 status 分支改成 int_col ⇒ 锁红，恢复即绿）。

### G1（P2）门禁 dialect `!= DatabaseBackend::X` 假绿

- **根因**：`dialect_audit.backend_match_ranges` 的正则把 `== X` 与 `!= X` 用同一个 `(?:==|!=)` 捕获，都登记为"X 方言区间"。`if backend != Postgres { "SELECT data::jsonb FROM t" }`（非 PG 分支用 PG 专属 `::jsonb`，本应报错）被当成 Postgres 区间 ⇒ token 拿到 Postgres 背书 ⇒ 假绿。`_cond_dialect`（if/else 链分析）里还有**第二份同族判据**，用 `[^\{\n]{0,80}?DatabaseBackend::(\w+)` 把 `!= Postgres` 也认成 Postgres 臂。
- **修法**：主 pat 拆开 `==`/`!=`/`matches!` 三组捕获；`==`/`matches!` 仍登记为该方言，`!= X` 登记为**除 X 外所有方言**（与 `_ =>` 兜底臂同语义）；`_cond_dialect` 遇到 `!=` 返回 `None` 让链逻辑跳过（少背书只可能假红，真树 `!=` 计数为 0）。
- **四维度同类横查**：
  - ① 同一判据：全仓 `!= DatabaseBackend/DbBackend/Dialect` 比较判据仅两处副本（主 pat:327、`_cond_dialect` 的正则），本轮两处全部修复；`ARM_TOKEN` 只匹配 arm token、不含比较运算符，语义不同（对照组）；pgscan 的 `DIALECT_BRANCH` 常量定义但未使用（死代码，不消费）。
  - ② 同一入口：pgscan 的 S3 复用 `backend_match_ranges`（单一事实源），本修自动级联，pgscan selftest 23 组复验全绿。
  - ③ 同一渲染分支：无（脚本）。
  - ④ 共享工具调用方：`backend_match_ranges` 下游 dialect 本体 + pgscan 均复验；真树 659 文件 0 finding、合规 token 282 条不变。
- **验证**：dialect selftest 28 类全绿（新增 `ne_postgres_uses_pg_only` 期望 1、`ne_postgres_uses_dollar` 期望 0 对照组）；变异实证（把 `!=` 退回旧行为 + 去掉 `_cond_dialect` 跳过 ⇒ `ne_postgres_uses_pg_only` findings 1→0，锁红，恢复即绿）。

### P2 预先问题：fmt 未格式化 + recover 未定性夹具

- **fmt**：起点 `fmt EXIT=1`，3 文件 7 处纯代码布局换行（b248/b251/b252 形状锁测试里新增代码未跑 fmt 遗留：dataset_scope.rs、sys_post_service.rs、redis_store.rs），字符串字面量与判据文本不变。`cargo fmt --all` 修复，复验 EXIT=0。本轮新增 custom_scope 代码后再次 fmt（注释对齐 + 长行）。
- **recover**：起点全量 `recover EXIT=1`，2 条未定性（`scripts/lib/nested.py` 与 `stepby-axum/src/x.rs`）——均是被台账/判据注释引用的**合成夹具路径，按设计不存在**（nested.py 是 b246 变异测试的 mkdtemp 临时夹具、x.rs 是路径形状样例），与既有 `scripts/definitely_not_a_real_gate.py` 等同族。在 `recovery_gap_allow.json` 补两条定性登记（不建空文件——建了会让反脆弱用例退化）。复跑 `recover` 通过（38/38 定性、未定性 0）。
- **四维度**：① 同一判据——未定性根因是 allow 表缺条目，补表即收敛，无副本；② 同一入口——recover 是唯一消费者；③ 无 UI；④ 共享工具——allow 表仅 recovery_gap.py 消费。

## 4 挂账与证伪

- 门禁 workspace 采集面（dialect/pgscan 硬编码三目录）：真树 workspace 成员=根+governance+migration 正好三目录，`fuzz` 被 exclude，无漏判；未来新增成员才暴露，届时接 `prod_face.workspace_prod_rust_files`（注意 rel 基准要补仓根前缀，b247 教训⑤）。
- 部署三项（Helm RWO 矛盾 / scheduler env 缺口 / RUST_LOG env-only）：均为能力缺失/策略决策，精确方案见部署 agent 报告与本台账 §2；本轮变化面轮不塞入需改后端 config + Helm + 文档的大改动。
- SCIM 组批量删除 N+1：有界 + 事务内 + 无审计污染，非 b252 同族，不立项。
- 长期挂账维持（逐轮重评无更优方案）：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验、i18n 静态语言包。
- 全量断面仍 b247（第20轮）；本轮变化面轮按约定不跑全量。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| B1 单测 | `cargo test -p stepby-axum --lib common::custom_scope` | 33/33（含 4 条新锁） |
| B1 形状锁变异 | 改 mapper status 分派 → 锁红；恢复 → 绿 | 非虚锁 |
| G1 selftest | `python scripts/dialect_audit.py --selftest` | 28 类 + 豁免通道全绿 |
| G1 变异 | `!=` 退回旧行为 → 夹具假绿；恢复 → 绿 | 非虚锁 |
| G1 级联 | `python scripts/pg_placeholder_scan.py --selftest` | 23 组全绿、真树 0 违规 |
| 真树 dialect | `python scripts/dialect_audit.py` | 659 文件、合规 282、0 finding |
| recover | `python scripts/recovery_gap.py --strict-docs` | 38/38 定性、未定性 0、PASS |
| fmt | `cargo fmt --all -- --check`（axum） | EXIT=0 |
| 变化面门禁批 | `run-gates.py --only {18 组 31 把}` (`_b254_changed_gates.log`) | PASS 30 / FAIL 1（fmt 是批启动时快照）/ UNRUN 0；fmt 修复后单独复跑 PASS ⇒ **31/31 全绿** |
| clippy | `cargo clippy -j 4 --workspace --all-targets -- -D warnings` | 最终字节 EXIT=0、零警告 |
| 文档守卫 | docdelta / docnum / eol | 全绿（2 份 md 合规、手册数字 21/28/17 一致、三仓行尾符合 .gitattributes） |

**说明**：变化面门禁批的 fmt FAIL 是批启动瞬间（尚未跑 `cargo fmt`）的快照，之后已 `cargo fmt --all` 修复并单独复跑 fmt 门禁 PASS；其余 30 把均在最终相关字节上通过。全量 libtest（Redis 未启动）与 E2E 类门禁属本机环境缺位，本轮变化面轮按约定不跑。

## 6 终态回填

- **门禁终态**：起点全量 114 把的非零项逐条甄别（无一本轮引入）；本轮变化面 31 把全绿（fmt 修复后复跑）、B1 33/33、G1 28 类、pgscan 23 组、recover 38/38、文档守卫全绿。
- **错误警告终态**：vue 无改动（vue-tsc/eslint/prettier 沿用 b253 终态 0）；axum clippy 0 警告、cargo fmt 0 diff、cargo doc（docgate）EXIT=0。
- **改动文件**：根仓 `scripts/dialect_audit.py`、`scripts/recovery_gap_allow.json`、`CHANGELOG.md`、本台账；axum `src/common/custom_scope.rs`（B1）、`src/common/dataset_scope.rs` / `src/service/sys_post_service.rs` / `src/shared_store/redis_store.rs`（fmt 预先问题）；vue 无改动、gitlink 不变。

## 7 悬挂提交处理与提交

- **悬挂分析**：起点唯一裸悬挂 `4682cf9` 是 b242 的 amend 旧提交——`4682cf9^{tree}=89924745` 与已落地的 `a05b343^{tree}` 逐字符相同、`git diff` 零输出，无独有内容，早已登记在 `dangling-audit-baseline.json` 的已知悬挂（根仓无 archive ref 机制）。按 b86 §12 树哈希尺，合并只会制造内容为空的 merge commit，故**维持登记不合并**。
- **提交序列**：axum `f0cea2d`（B1 + fmt）→ 根仓（脚本 + 台账 + CHANGELOG + axum gitlink）。vue 无改动、不提交、gitlink 不变。
- **悬挂审计**：提交前/后均 `合计 18 枚；基线=有，无新增不可达提交`。三仓 tracked 干净、gitlink 逐字符一致。
- **终态三仓哈希**：stepby-axum `f0cea2d` / stepby-vue `2815e81`（无改动）/ 根仓 `1ed9e9b`（主提交，台账自引用哈希由随后的 docs 回填提交记录，按惯例本台账无法记录自己所在的提交哈希）。
