# 质量批次 b550 — 上传暂存/清理根目录配置失配、合并取消重试吞错与密码规则前后端冲突

- 日期：2026-12-16
- 起点：根 `1f5575a427f6a1cf701415a98e9e016626c7c18f` / 后端 `b60f6f18762b24f0002613d864a232693f765e2b` / 前端 `33b15d2cf102ab7eecf687501fca10241fff27a9`（三仓 clean，b549 终态）
- 性质：后端分片暂存与 `.tmp` 清扫在「exe 与 uploads 同目录但 CWD 在别处」或自定义绝对上传目录的部署形态下解析到错误根目录；前端分片合并重试把取消错误当暂态失败，取消后仍空等固定退避并继续重试；前端密码字符集规则与后端强制「字母 + 数字」复杂度叠加出无解约束，注册页还会误拦后端接受的含特殊字符密码。P2 可靠性/UX/前后端一致性

## 1. 扫描取证

本轮继续扫描后端 `common`/`handler`/`scheduler` 与前端 `api`/`utils`/`composables` 的共享能力，并沿上传链路与密码表单链路复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/common/upload.rs` | 已有 `resolve_upload_root` 按候选顺序（CWD → exe 目录 → exe 向上 5 级）解析配置派生根；但相对单段路径调用 `resolve_upload_dir("uploads")` 时 `parent()` 为空串，候选首项 `CWD.join("")` 即 CWD 且必然存在，于是直接返回 `CWD/uploads`，不会继续查 exe 侧 uploads；自定义绝对 `avatar_dir` / `common_dir` 也被忽略 | 确认真实缺陷（P2 可靠性：暂存/最终对象/清扫分叉） |
| `stepby-axum/src/handler/upload_chunk_handler.rs` | 分片 `part`、`session`、`complete`、`abort` 四处硬编码 `resolve_upload_dir("uploads").await`；与 `storage/local.rs` 保存最终对象时使用的 `resolve_upload_dir(common_dir)` 不是同一候选解析结果，生产 CWD 与 exe 分离时暂存写到 CWD、对象落到 exe 侧 uploads（甚至不同磁盘） | 确认真实缺陷（P2 可靠性） |
| `stepby-axum/src/scheduler/mod.rs` | 定期清理分片与上传目录 `.tmp` 孤儿同样使用 `resolve_upload_dir("uploads").await`；扫描树可能不是实际保存/暂存目录，配置绝对目录时 `.tmp` 孤儿永远不会被清扫 | 确认真实缺陷（P2 可靠性） |
| `stepby-vue/src/api/upload.ts` | `isRetryableCompleteError` 在 `response.status` 非数字时返回 `true`，取消类错误（`AbortError` / `CanceledError` / `ERR_CANCELED`）没有响应也被当作可重试；重试循环在 `catch` 中吞掉取消，退避用固定 `setTimeout(..., 800)`，取消落在 complete 在飞或退避窗口时最多拖约 1.6s 才抛错并延后服务端清理 | 确认真实缺陷（P2 可靠性/UX） |
| `stepby-vue/src/utils/passwordRule.ts` | `pwdValidator` / `infoPwdValidator` 无条件附复杂度规则（必须同时含 ASCII 字母与数字）；chrtype 为 `1`（纯数字）或 `2`（纯字母）时字符集规则与复杂度交集为空，任何密码都会至少撞一条。`registerPwdValidator` 固定用 chrtype `3` 的 `[a-zA-Z0-9]+`，后端 `validate_password_complexity` 只要求字母 + 数字，`Stepby@2026` 后端接受而前端误拦 | 确认真实缺陷（P2 一致性/UX） |
| 已核查未定案的相邻候选 | 后端 `common/contact.rs`、`common/encrypted_value.rs`、`common/write_guard.rs`、`common/batch_ids.rs`、`common/upload_chunk.rs` 校验与清扫计数、`utils/ip.rs`、`utils/captcha.rs`；前端 `phone.ts`、`uploadAbort.ts`、`requestAbort.ts`、`safeI18n.ts`、`apiError.ts`、`useVisibilityPause.ts`（`watch` 由 unplugin-auto-import 注入，类型检查与实际产物均合法）、`useVisiblePolling.ts`、`cronPreview.ts`、`saveBlob.ts` | 既有实现或专门单测已覆盖，无新增缺陷 |

## 2. 缺陷取证

- 上传根目录解析失配：以生产常见形态为例，可执行文件为 `D:\app\stepby-axum.exe`、对象目录为 `D:\app\uploads\file` 与 `D:\app\uploads\avatar`，进程 CWD 为 `D:\tmp`。`LocalBackend::save("uploads/file")` 调 `resolve_upload_dir("uploads/file")`，其 root 为 `uploads`，候选依次 `D:\tmp\uploads`（通常不存在）、`D:\app\uploads`（存在）⇒ 最终对象写到 `D:\app\uploads`；而分片与清理调 `resolve_upload_dir("uploads")`，其 `parent()` 为空串，候选首项 `D:\tmp` 必然存在 ⇒ 返回 `D:\tmp\uploads`。结果是分片暂存落到 CWD 盘、最终对象落到 exe 侧盘、定期清扫扫的是 CWD 树；若 `upload.common_dir` / `avatar_dir` 配成 `/data/stepby/uploads/file` 等绝对目录，硬编码 `"uploads"` 更会完全脱离配置。
- 合并取消被重试：`uploadFileChunked` 调 `completeChunk(sessionId, signal)` 时若用户取消，axios 抛 `CanceledError`（含 `code=ERR_CANCELED`）；`isRetryableCompleteError` 因取不到 `e.response.status` 返回 `true`，`catch` 不抛出而是进入下一次循环。下一次循环 `attempt > 0` 先等固定 800ms，随后 `assertActive()` 抛 `AbortError`，又被同一判据判为可重试吞掉，再等 800ms，直到 `attempt === 2` 才抛出；取消后的清理请求与调用方恢复都被无意义延后。
- 密码规则不可满足/越权拦截：`pwdChrtype='1'` 时字符集规则为 `^[0-9]+$`，复杂度规则为必须含 ASCII 字母和数字，二者交集为空；`'2'` 同理。`pwdChrtype` 可能来自旧会话缓存或测试注入；注册页此前为「强制 chrtype 3」，把后端接受的 `Stepby@2026`、`Abc123!` 等含特殊字符密码在客户端拦下，而后端 `validate_password_complexity` 只检查至少一个 ASCII 字母与一个 ASCII 数字 + 弱口令黑名单，前后端判据漂移。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 分片与清理改回 CWD 相对路径 `"uploads"` 或要求运维固定 CWD | 启动脚本 cd 到 exe 目录 | 不采用：部署形态不可控、Windows 服务/容器 CWD 常不同；绝对配置仍失效 |
| B. 只修改 scheduler 的清理根 | 清扫改用配置根，暂存仍走旧路径 | 不采用：暂存与最终对象仍可能分盘，且 `resolve_upload_dir("uploads")` 的 CWD 优先缺陷仍在 |
| C. 抽出共享候选函数 + 配置派生异步根解析，分片与清理统一接入（采用） | 从 `avatar_dir` 父目录派生根；同步/异步共享 `upload_root_candidates`；新增 `resolve_upload_root_async`，四处 handler 与 scheduler 全部改用配置根 | **采用**：与 `resolve_upload_root` / `resolve_upload_dir` 同一候选顺序，保留 CWD→exe→祖先的兼容性，同时遵守绝对配置；异步探测不阻塞 worker |
| D. 在取消重试处仅按错误名临时判断 | `catch` 里 if name === AbortError throw | 不采用：已有统一 `isUploadAborted` 判据（兼容 `DOMException`、`CanceledError`、`ERR_CANCELED`），分散判断会漏形态；纯函数 `isRetryableCompleteError` 也应返回正确语义 |
| E. 取消时保留固定 800ms 退避，只在下一轮检查 signal | 退避后 `assertActive` 立即抛 | 不采用：取消仍要等完整退避窗口，服务端清理与会话释放被拖慢；退避本身应支持 signal |
| F. 去掉复杂度规则或放宽后端复杂度 | 二选一迁移判据 | 不采用：后端强制字母 + 数字是安全基线，去掉会让弱密码通过；改后端会波及其它入口且弱化安全策略 |
| G. 前端按兼容并集收敛字符集规则，复杂度始终保留（采用） | chrtype 1/2 与强制复杂度无解 ⇒ 回落到仅禁非法字符的 `rules['0']`，由复杂度规则继续要求字母 + 数字；注册页同样使用 `rules['0']` + 复杂度 | **采用**：以后端判据为准，消除无解约束与 `Stepby@2026` 误拦，仍禁止尖括号、引号、竖线、反斜杠等高风险符号 |

## 4. 落地

### F1 后端上传暂存/清理根目录统一（`src/common/upload.rs`、`handler/upload_chunk_handler.rs`、`scheduler/mod.rs`）

- `common/upload.rs`：抽出 `upload_root_candidates(root)`（CWD → exe 目录 → exe 向上最多 5 级）与 `configured_upload_root(upload_config)`（取 `avatar_dir` 父目录），让同步 `resolve_upload_root` 与异步 `resolve_upload_dir` 复用同源候选列表；新增 `pub async fn resolve_upload_root_async`，用 `tokio::fs::metadata` 探测、`tokio::fs::create_dir_all` 兜底并保持路径脱敏日志。
- `handler/upload_chunk_handler.rs`：四处 `resolve_upload_dir("uploads")`（part/session/complete/abort）全部替换为 `resolve_upload_root_async(&state.config.upload).await`，与最终对象保存同根。
- `scheduler/mod.rs`：分片与 `.tmp` 清扫根改用 `resolve_upload_root_async(&config.upload).await`，不再扫描未配置的 CWD uploads。
- 测试：`resolve_upload_root_async_uses_configured_parent` 验证绝对配置派生父目录且同步/异步一致；静态守卫 `chunk_temp_and_cleanup_use_configured_upload_root` 断言 handler 四处与 scheduler 均使用配置根、不存在硬编码 `resolve_upload_dir("uploads")`。

### F2 前端分片合并取消立即生效（`src/api/upload.ts`）

- `isRetryableCompleteError` 首行调用 `isUploadAborted(e)`，取消类错误直接返回 `false`，不再进入重试分支。
- 新增私有 `waitBeforeCompleteRetry(signal)`：退避 Promise 监听 `signal` 的 `abort`，取消时清掉定时器并立即以 `uploadAbortError()` 拒绝；重试循环用其替换固定 `setTimeout(..., 800)`，取消落在退避窗口时也不空等完窗口。
- 测试：`isRetryableCompleteError` 纯函数断言新增取消三种形态返回 `false`、429/503/无响应仍可重试、400 不重试；新增「complete 在飞时取消」编排用例，断言立即抛出可识别的取消错误、`complete` 不二次重试、服务端清理仍被调用且取消后耗时 <500ms（旧实现约 1600ms）。

### F3 前端密码规则与后端复杂度对齐（`src/utils/passwordRule.ts`）

- 新增 `effectiveCharSetRule(chrType, rules)`：chrtype `1`（纯数字）/ `2`（纯字母）与后端强制「字母 + 数字」交集为空，回落到 `rules['0']`（仅禁 `<>"'|\\`）并由复杂度规则把关；`pwdValidator` 与 `infoPwdValidator` 统一使用。
- `registerPwdValidator` 由 `rules['3']`（`[a-zA-Z0-9]+`）改为 `rules['0']`，保留复杂度规则：`Stepby@2026` 等后端接受的密码不再被误拦，纯数字/纯字母仍被复杂度规则拦住。
- 测试：更新 chrtype 1/2 的规则断言（无解约束规避、复杂度兜底）；注册页扩充 `Stepby@2026` 放行与 `abc<123` 非法字符拦截、纯数字/纯字母仍拒的断言。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test common::upload --lib` | 74 passed，0 failed，3238 filtered out（含 `upload_chunk` 与新增 2 条；格式化后复跑同结果） |
| 后端 `cargo test handler::upload_chunk_handler --lib` | 5 passed，0 failed |
| 后端 `cargo test scheduler:: --lib` | 53 passed，0 failed |
| 后端 `cargo fmt`、`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面 4 个测试文件（`api/upload.test.ts`、`utils/passwordRule.test.ts`、`utils/fieldLimits.guard.test.ts`、`store/modules/user.test.ts`） | 72 passed，0 failed；最终格式化后改动 2 文件复跑 42 passed（`upload.test` 23、`passwordRule.test` 19） |
| 前端 `npm run typecheck`、`npm run lint`、改动 4 文件 `prettier --check` | 均 EXIT=0，ESLint 零 warning，Prettier 全部符合 |
| 前端 pre-commit lint-staged | 提交 `2aff254` 时对 4 个暂存文件执行 `eslint --fix` 与 `prettier --write` 成功；钩子自动备份 `e9233c0` 已按树哈希尺归档 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端上传根目录解析 | 后端全仓检索 `resolve_upload_dir("uploads")`、`resolve_upload_root_async`、`resolve_upload_dir(`、`"uploads"` | `handler/upload_chunk_handler.rs` 四处全部改为配置根；`scheduler/mod.rs` 清扫改用配置根；其余 `resolve_upload_dir(&dir)` 调用（`storage/local.rs`、`health_probes.rs`、`initialize/tenant.rs`）传入配置目录本身，与 `resolve_upload_root_async` 共用 `upload_root_candidates` 同源候选；无其它硬编码 `"uploads"` 生产调用 |
| 前端分片 complete 重试与取消 | 前端检索 `isRetryableCompleteError`、`completeChunk`、`waitBeforeCompleteRetry`、`setTimeout(.*800)`、`attempt < 3`、`ERR_CANCELED` | 只有 `api/upload.ts` 一处 complete 重试循环，取消判据已统一走 `isUploadAborted`；其余上传请求由 signal 直传，无第二套固定退避重试；`uploadAbort.ts` 双向单测覆盖 DOMException 与 axios CanceledError |
| 密码规则组合 | 前端检索 `getPwdRules`、`complexityRule`、`rules['1'/'2'/'3']`、`pwdValidator`、`infoPwdValidator`、`registerPwdValidator`、`PWD_COMPLEXITY_PATTERN` | 三个导出校验器均已接入 `effectiveCharSetRule` 或 `rules['0']`+复杂度；`pwdPromptValidator` 经 `getPwdRules().rules['0']` + 复杂度一致；无其它表单自行拼接冲突字符集；后端 `validate_password_complexity` 为唯一服务端判据，未改弱 |
| 共享路径候选逻辑 | 后端检索 `upload_root_candidates`、`resolve_upload_root(` | 同步/异步根解析与 `resolve_upload_dir` 三处共用候选列表；无第二份手写候选表 |

## 7. 已知边界

- 分片暂存根由 `UploadConfig.avatar_dir` 的父目录派生（沿用既有 `resolve_upload_root` 约定）；若运维把 `common_dir` 与 `avatar_dir` 放在不同父目录下，分片暂存落在 `avatar_dir` 父目录而最终对象写到各自配置目录，但候选解析仍基于真实配置且不再回退到无关 CWD；常规部署两者同属 `uploads/` 父目录不受影响。
- 密码字符集 `rules['0']` 仍禁止 `<>"'|\\`（前端表单防注入约束，比后端更严格）；用户的 `Stepby@2026` 等常见特殊字符放行，后端弱口令黑名单仍生效。
- 本轮按每十轮一次约定未跑全量测试；改动面为后端上传目录解析/分片与清理链路、前端分片上传与密码校验，无数据库迁移、路由变更或新增依赖。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `1f5575a427f6a1cf701415a98e9e016626c7c18f`、后端 `b60f6f18762b24f0002613d864a232693f765e2b`、前端 `33b15d2cf102ab7eecf687501fca10241fff27a9`。
- 后台与前端代码提交已完成：
  - 后端 `c1cf2ad33d48d88037b98f302591b87223c53ab2` `fix(backend,b550): resolve chunk temp and cleanup root from configured upload config`（3 文件 +127/−59，树 `621ebdf39042b0f683d39451893e6712584910cf`）。
  - 前端 `2aff2546c4ca564a9563957b2c59726d063b925a` `fix(frontend,b550): abort chunk complete retry promptly and align password rules with backend`（4 文件 +137/−21，树 `6d2ce6b5eccefb1f2f291b1f2a29ee5c2e920940`）。
- 根仓首提交 `b88690bfb1651eb73760c79c6368e5386b59ce1c` `docs(b550): record upload root, cancel retry and password rule fixes`（5 文件 +130/−3，树 `557f53ec7f11075d487a4b08d499c5aba8c52ed6`），含本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b550_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，199s）**；docgate 183.4s、dupdoc 1.1s、docdeltasynth 11.0s、docdelta 0.5s、metricsdoc 0.9s、docnumsynth 1.9s、docnum 0.3s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b550_docgate3.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，17s）**（docgate 3.5s、dupdoc 0.7s、docdeltasynth 9.1s、docdelta 0.7s、metricsdoc 0.7s、docnumsynth 1.9s、docnum 0.3s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。
- 悬挂提交审计：提交后只读 `python scripts\dangling_audit.py` 发现前端新增 1 枚 lint-staged 备份 `e9233c0a8d2ad23bf4bb56f95e18fd364b90a2d4`；其 `^{tree}` 与 HEAD `2aff254^{tree}` 逐字符相同（`6d2ce6b5eccefb1f2f291b1f2a29ee5c2e920940`），`git diff --name-only e9233c0 HEAD` 为空，无独有内容缺失。已以旧归档 tip `9c58acadcdac155190d52a57377f3c8e0bc37d27` 与本枚为父生成归档包装 `6323d3f7146ad300724e51887aa55ec869a19cf1`（tree=HEAD^{tree}），`refs/archive/lint-staged-backups` 前移并逐枚核对可达；在基线 `dispositions` 登记逐枚证据并执行 `--update-baseline`，archived 段由 362 枚增至 363 枚，`dangling_audit.py` 恢复 43 枚（根 11 / 后端 6 / 前端 26）EXIT=0，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b550_graphify.log`（EXIT=0）：增量重提取 18/2743 个扫描文件，重建 45626 nodes / 95165 edges / 1676 communities（b549 为 45619 / 95134 / 1689）；保留 407 saved labels，264 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。

## 9. 文件清单

- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/handler/upload_chunk_handler.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-vue/src/api/upload.ts`
- 修改：`stepby-vue/src/api/upload.test.ts`
- 修改：`stepby-vue/src/utils/passwordRule.ts`
- 修改：`stepby-vue/src/utils/passwordRule.test.ts`
- 新增：`docs/optimization/quality-batch-550-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（archived 362 → 363，新增备份 `e9233c0` 的逐枚证据；只读审计维持 43 枚）