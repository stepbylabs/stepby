# 质量优化台账 b264（2026-11-22）

## 1 起点与基线

- 起点：根仓 `ae95e0f`（b263 终态）/ stepby-axum `befb104` / stepby-vue `eada57e`，三仓 tracked 干净、悬挂 18 枚无新增、无残留 stepby 进程（检出的 cargo/rustc 属 `tongzi_secure_manager` 另一项目，不干预）。
- 本轮性质：**三路限时深审（15 tool turns）+ 主审独立回码 + 端到端合成复现 + 2 项落地**。
- 全量断面 b257（第20轮），本轮增量第 7 轮，只测变化面。
- 与 b233–b263 刻意不重叠：不碰步骤上限闸/全局搜索净化/SSO缓存/TC3/邮件三态/dataRule/围栏单源/门禁数同步/CI checkout/useExport重入闸/提交同步闸/焦点族/方言门禁/i18n冻结/悬挂归档/备份失败清理。
- 起点关键门禁 22/22 全绿（gatesynth/文档族/SQL/契约族），悬挂审计 PASS（18 枚均登记、无新增）。

## 2 三路深审与主审复核裁决

> 深审结论一律以主审回码实测为准；夸大项、无受害者项、已有约束项证伪不立项。三路报告均回读。

| 来源 | 候选 | 主审复核 | 裁决 |
| --- | --- | --- | --- |
| 门禁深审 | `rust_hygiene_scan.qualified_reason` 豁免窗口用原始行匹配，注释锚点洗绿 | 端到端复现坐实：真违规行 ±10 行内写 `// std::fs::write(&path, b"probe")` ⇒ `qualified_reason` 返回豁免理由 | **坐实并修复**（3.1） |
| 后端深审 | SCIM deprovision 失败把 `StoreError` 原文外泄给外部 IdP | 回码坐实：`scim_service.rs:206` 把 `{e}`（StoreError::Backend 带 SQL/Redis 原文）拼进 detail；b259 只收口 DbErr | **坐实并修复**（3.2，连带 password error） |
| 前端深审 | `TenantDomainPanel.handleStatusChange` 成功后只 emit 未 loadList、与同文件其它操作不对称 | 回码：v-model 乐观更新 + 失败/成功双回滚，emit→宿主刷新，其他三处是删除/新增需重建列表，状态切换无需 | 证伪，不立项 |
| 前端深审 | 三门禁 cfg 假绿 / 缓存代次等 | 已有守卫；项目防御密度高 | 证伪，不立项 |
| 主审独立 | v-html XSS（`highlightText`/`highlightSearch`/`Prism.highlight`） | 三处均先 `escapeHtml` 再插标签，`sanitizeHtml` 单源 | 证伪（干净面，同 b263） |
| 主审独立 | SCIM N+1（`admin_batch_delete`） | handler 层 `MAX_BATCH_DELETE_SIZE` 有界 + 事务内，与 b252 user/role/post 审计 N+1 不同族 | 不立项 |
| 主审独立 | 部署三项（scheduler env 注入 / RUST_LOG env-only） | 多轮评估为设计取舍（Helm 已注入 RUST_LOG、logger 用 try_from_default_env；cluster_mode 单实例默认 auto 即现状无受害者） | 沿用挂账（b238/b258 判例） |
| 主审独立 | 范围读 fail-open（`dataset_scope.rs:568` 等） | `DatabaseBackend` non_exhaustive 未知方言 fail-closed、Err `?` 上抛；全局铁律三态已落实 | 证伪（干净面） |

## 3 落地项与四维度横查

### 3.1 rust_hygiene 豁免窗口注释锚点洗绿（P2，判据缺陷）

- **证据**：`qualified_reason`（:227）的匹配窗口 `window = "\n".join(lines[ln-11:ln+10])` 用的是**原始行**（含注释），而 `snippet` 来自 `codes[idx]`（代码视图，干净）。`needle in window` 让注释里的一行锚点串给真违规背书。端到端复现：合成 `fs_outside_blocking` 真违规行，其上方注释写 `// … std::fs::write(&path, b"probe") …`，`qualified_reason` 返回了豁免理由 ⇒ 假绿。
- **更优方案判定**：
  - 候选 A（改宽/改窄固定窗）——否决（本族高发缺陷，窗越大越能洗绿）。
  - 候选 B（用 `rust_mask_noise` 剥字符串）——否决（真锚点 `std::fs::write(&path, b"probe")` 含字符串字面量 `b"probe"`，会被剥掉 ⇒ 真豁免失效假红）。
  - **选 C**：用 `code_view(lines)`（本仓行级刀口单源，`scan_text` 全文共用）构造 window——剥注释/保留字符串字面量。实测：注释行掩码成空、真实代码行（含 `b"probe"`）原样保留 ⇒ 真豁免不失效、假锚点不生效。
- **四维度横查**：
  - ① 同一判据（豁免窗口文本匹配）：`qualified_reason` 是该判据唯一实现，无第二副本；`snippet` 侧已是 `codes[idx]` 干净，不需改。
  - ② 同一入口（QUALIFIED 豁免表消费）：全脚本只 `report()` 一处调用 `qualified_reason`（:364），selftest 直接调用若干处——全部经过同一修复函数。
  - ③ 同一渲染分支：无（门禁脚本）。
  - ④ 共享工具调用方：`code_view` 是 `prod_face.py` 既有单源，本脚本顶部已导入、`scan_text` 已用；本次在 `qualified_reason` 内新增一处调用，未改 `code_view` 本身，无级联风险。
- **证伪测试**：selftest ⑦ 组新增两条——"注释锚点夹具必须真产出违规命中"（空跑防护）+ "注释里的豁免锚点不得洗绿真违规"。**变异实证**：把 window 改回原始行 ⇒ 第二条精确转红（`HYG_SYNTH_FAIL`、EXIT=1），恢复后 33 条全绿。
- **真树零回归**：修复前后 `scan_out.txt` 对比——open 122 / qualified 50 / 未命中 0 逐字符一致，diff 空。

### 3.2 SCIM 非 DbErr 内部错误原文外泄（P2，b259 同族漏网）

- **证据**：`scim_service.rs` 的 `ScimError.detail` 被 `scim_handler::scim_error_response` 原样序列化给外部 IdP。b259 收口了 DbErr（21 处），但同一「SCIM 对外错误体」入口还有两处把内部错误对象 Display 原文拼进 detail：
  - :206 `format!("会话吊销失败，请重试: {e}")`，`e: StoreError`，其 `StoreError::Backend(String)` 的 Display = `"共享态后端操作失败: {0}"`，`{0}` 为 Redis 命令错误 / **SQL 原文**（`StoreError::backend(e)` 收任意 Display）；
  - :476 `format!("密码哈希失败: {e}")`，`e: argon2::password_hash::Error`（含内部哈希库细节）。
  - b259 的形状锁 `scim_sources_have_no_raw_db_error_format` 只查 `format!("数据库错误: {e}")` 一个精确字面量，两类同族完全逃逸。
- **更优方案判定**：
  - 候选 A（逐处改文案字符串）——否决（补丁式、下次新增还漏，与 b259 否决理由同）。
  - 候选 B（在 `ScimError::new` 一刀切脱敏）——否决（detail 也承载合法 404/409 请求回显文案）。
  - **选 C**：新增 `scim_internal_error(context, err, public_msg)` 泛型单源（原文只进 `tracing::error!`、对外返回调用方按场景选的通用文案），两处收敛到它；复用既有 i18n key（`error.common.cache_failed` / `error.common.password_encrypt_failed`，中英双语在册，无新增 key）；形状锁从"精确字面量"升级为结构判据（SCIM 两源里 `ScimError::new(500, format!(…{e|err|error}…))` 一律红，请求参数回显用 400/403/404 不受影响）。
  - 保留 `user_id` 字段进日志（撤权场景定位需要），仅 detail 脱敏。
- **四维度横查**：
  - ① 同一判据（内部错误对象原文 `format!` 进 ScimError）：全 SCIM 三源文件扫 `format!{e/err/error}`——500 错误体已清零；`scim_group_service` 的 `{val}/{uid}/{t}/{list}/{other}` 都是请求参数回显（400/403/404），不同族。
  - ② 同一入口（SCIM 对外错误体序列化）：`scim_handler::scim_error_response` 唯一序列化点，其自身三处 500 均为写死通用文案（序列化失败），无原文；构造侧脱敏已覆盖全部入口。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`scim_internal_error` 两处生产调用 + 1 行为单测；`scim_db_error` 保持独立（它需按 `sql_err()` 判唯一约束 409，语义不同），两者并列不合并。
- **证伪测试**：新增行为断言 `scim_internal_error_never_publishes_raw_backend_text`（构造带 `db.internal`/`SELECT` 的原文，断言 detail 只等于通用文案）+ 升级形状锁 `scim_sources_have_no_raw_internal_error_format`。**变异实证**：把 :224 改回原文拼接写法 ⇒ 形状锁精确转红"第 224 行把内部错误原文拼进 500 错误体"（EXIT=101），恢复后 6/6 绿。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（22 把文档/SQL/契约） | 22/22 PASS |
| 门禁结构变化面 | hygsynth / hygqualified / rusthyg / pgscan / dialect / placeholder / docnum | 全 PASS（eol 首轮 FAIL 系变异脚本临时 CRLF，归一后复跑 PASS） |
| rust_hygiene selftest | `python scripts/rust_hygiene_scan.py --selftest` | 33 条双向 PASS（原 31 + 新 2），变异转红实证 |
| rust_hygiene 真树 | `python scripts/rust_hygiene_scan.py` | open 122 / qualified 50 / 未命中 0，修复前后逐字符一致 |
| 格式/clippy | `cargo fmt --all --check` / `cargo clippy -j4 --lib -- -D warnings` | 0 警告 |
| SCIM 模块 | `cargo test --lib scim` | 6/6 PASS（含 2 新增测试），形状锁变异转红实证 |
| 行尾纪律 | `python scripts/eol_discipline.py` | 三仓工作树/索引全合规 |
| 悬挂 | `python scripts/dangling_audit.py` | 18 枚红=[] 无新增 |
| 门禁数 | `run-gates.py --count` | 116（三处文档一致，本轮未增删门禁） |

## 5 终态回填

- **改动面**：根仓 `scripts/rust_hygiene_scan.py`（+ 本台账 + CHANGELOG）；stepby-axum `src/service/scim_service.rs`（1 文件），gitlink 随 axum 更新；vue 无改动。
- **深审结论留痕**：8 个候选/观察点逐条回码复核，6 个证伪/挂账、2 个坐实修复；未凑数。
- **提交**：stepby-axum `e522414` → 根仓（台账 + CHANGELOG + rust_hygiene 脚本 + 1 gitlink）。提交信息一次写对，不用 `--amend`（避免中间悬挂）。
- **悬挂**：wip 审计 18 枚 red=[] 无新增；eol 合规；门禁数三处一致。
- **验证补记**：SCIM 全链路 28/28（含 10 个 scim/scim_groups 集成测试，本机 Docker Redis 7 `stepby-redis` 密码 stepby123 就绪后跑，测完 stop 恢复环境）；首轮 `cargo test --lib scim` 的 10 个集成失败系 Redis 未启动（环境依赖，非本轮引入），启动后全绿。
