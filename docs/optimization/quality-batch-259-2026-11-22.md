# 质量优化台账 b259（2026-11-22）

## 1 起点与基线

- 起点：根仓 `f8470d9` / stepby-axum `8a97b7b` / stepby-vue `398d859`；三仓 tracked 干净、悬挂 18 枚全在基线无新增。
- 本轮性质：**第 32 个质量轮（变化面轮，全量断面仍 b257 第 30 轮）**——按「每十轮一次全量」规则本轮不跑全量。三路深审（前端数据流/提交竞态、后端数值边界/能力模块、门禁 E2E/监控）并行后台运行；前端路报告完整回读并逐条主审回码坐实；后端/门禁路任务 ID 在会话中失效、报告未可靠回读 ⇒ 按纪律**不采信未回读摘要、不据其立项**。
- 主审独立补查 10 个方向（AK 签名 query 缺口、run-gates 三态分类、RUST_LOG 优先级、后端数值转换、migration 一致性、config_version、WS 断连清理、breaker 状态机、blob URL 释放、E2E 恒真断言），全部 0 立项——项目在第 32 轮呈极高防御密度。
- 立项：**2 项**——F1（P1 前端 12 处提交同步闸置位在异步回调内 = 假闸，系统性双投）、B1（P2 后端 SCIM 数据库原文外泄给外部 IdP）。

## 2 深审结论汇总

- **前端路**（已回读）：报 1 项 P1——回调式 `validate` 提交的同步闸是假闸（`if(loading.value)return` 在前、`loading.value=true` 在 async 回调里），波及 12 个提交入口；其余 5 方向 0 立项。主审独立回码三重坐实：① Element Plus `validate = async (callback) => validateField(...)`，内部多个 await ⇒ 回调在微任务后执行；② 全 src 结构扫描（不靠名单）精确复现 12 处「判闸在 validate 前、置位在 validate 后」；③ 守卫 `submitGuard.guard.test.ts:95` 旧注释明写「不关心 =true 在 validate 哪一侧」⇒ 假绿根因。立项 F1。
- **后端路 / 门禁路**（报告未可靠回读）：不采信其摘要。主审独立补查上述 10 方向 0 立项，详见 §4。
- **主审自主发现**（不在三路报告内）：SCIM 服务层 21 处把 `DbErr` Display 原文拼进 `ScimError.detail`，经 `scim_handler::scim_error_response` 原样序列化给外部 IdP——真实信息泄露，立项 B1。

## 3 立项实施与四维度同类横向检索

### F1（P1）12 处提交同步闸置位在异步回调内（前端）

- **根因**：Element Plus 的 `form.validate(cb)` 是 async（`validateField` 内多个 `await field.validate("")`），回调延迟到微任务后才执行。12 个提交函数写成：
  ```
  if (submitLoading.value) return        // 同步闸读的是尚未置位的 ref
  formRef.validate((valid) => {
    if (valid) { submitLoading.value = true; save() }   // 真正占闸在这里
  })
  ```
  第一次点击到回调之间 ref 恒为 false，第二次点击（连点/双回车）照样穿过闸 ⇒ 双投。真实受害者：登录连按两次回车打出两条 `/login`（累加限流计数）；用户/角色/字典/定时任务新增连点生成两条同名记录；PAT 连点生成两个令牌而第二个密钥只展示一次永久丢失。
- **更优方案判定**：候选 A（agent 建议）复用 `useCrudTable.submitBusy` 普通布尔——否决：12 处多在独立页面（login/register/profile 等），不在 useCrudTable 内，且按钮 `:loading` 绑定需要响应式 ref。候选 B 引入高阶包装器统一包装 validate/action——否决：各页面 action 内有独立的 `.then/.catch/.finally` 与 loading 复位逻辑，强行包装会冲突、改造面更大。**选 C**：Vue 3 的 `ref.value` 读写本身同步（只有 DOM 更新异步），所以响应式 ref 完全可当同步闸——12 处统一把 `gate.value=true` 挪到 validate 之前，回调内 `if(!valid){gate.value=false;return}` 复位，早退分支（login 的 captcha 未取到、role 的 menuTree 未就绪）补复位，保留原有 `.finally` 复位链。无新增工具、无永久卡死风险。
- **修正范围（全 src 结构扫描，不靠名单）**：login#handleLogin、register#handleRegister、UserFormDialog#submitForm、role#submitForm、job#submitForm、dict/data#submitForm、oauth/client#submitForm、SubReportSection#submitSubForm、passkeys#handleAdd、patToken#submitCreate、resetPwd#submit、userInfo#submit —— 共 12 处全覆盖。
- **守卫升级（TDD 先行）**：`submitGuard.guard.test.ts` 的判据从「validate 前有 if 闸即合规」升级为「validate 前**同时**有 if 闸 + `gate.value=true` 置位」；先改判据让真树 12 处红、合成用例绿，再逐处修页面到全绿。两个旧合成 `good` 夹具本身是旧版"合规"形态（if 闸 + 回调内占闸），按新判据更新为真正正确形态。
- **四维度同类横查**：
  - ① 同一判据：全 src 递归扫描（非名单）确认 12 处假闸全改、0 残留；`CodeTypeDialog`/`TreeNodeDialog` 本就是 validate 前置位的正确形态，未受影响。
  - ② 同一入口：提交有按钮 click + 回车两入口，都汇聚同一 submit 函数，统一收口。
  - ③ 同一渲染分支：12 页的 `:loading` 绑定不变（同一 ref），无 UI 回归；pnpm prettier 格式化后守卫仍 6/6 绿。
  - ④ 共享工具：`maskVueSource`/`scanFunctionRanges` 未改。
- **验证**：守卫 6/6；前端全量 vitest 2992/2992（格式化前后各一次）、vue-tsc 0、eslint 0、prettier 0、vite build exit 0；变异实证（退化 login 置位回回调内 ⇒ 守卫精确点名 `login.vue#handleLogin(loading)`）。

### B1（P2）SCIM 数据库错误原文外泄给外部 IdP（后端）

- **根因**：`scim_service.rs` / `scim_group_service.rs` 共 21 处把 `DbErr` 用 `format!("数据库错误: {e}")` 拼进 `ScimError.detail`；`ScimError` 派生 `Serialize`，`scim_handler::scim_error_response` 原样序列化返回。DbErr 的 Display 含 SQL 语句、表名、列名、约束名、连接串片段——SCIM 是面向 Okta/Entra/Google 的跨组织协议，等于把内部数据库结构泄露给外部集成方。而 `common/error.rs:90` 的 `From<DbErr> for ServiceError` 早有脱敏单源（原始错误写日志、对外只返回 `error.common.db_failed` 通用文案），SCIM 自己造了绕过它的第二口径。
- **更优方案判定**：候选 A 逐处改 21 个文案字符串——否决（补丁式、下次新增还会漏）。候选 B 在 `ScimError::new` 一刀切脱敏——否决（detail 也承载合法的 404/409 文案）。**选 C**：新增 `scim_db_error(e)` 唯一构造点——唯一约束冲突（`sql_err()` 按错误码判定）→ 409 + `error.common.duplicate`，其余 → 500 + `error.common.db_failed`，原始 DbErr 只 `tracing::error!/warn!` 进日志；21 处全收敛到它，`From<DbErr> for ScimError` 也复用它。一处单源、复用既有 i18n key（中英双语均在册）。
- **四维度同类横查**：
  - ① 同一判据：全仓 `数据库错误: {e}` 原文拼接只在 SCIM 两文件（21 处），全收敛；`common/error.rs` 是另一条已脱敏口径未改；grep 确认无第三处。
  - ② 同一入口：`From<DbErr> for ScimError` 与 21 处 `map_err` 统一走 `scim_db_error`，所有 DB 错误出口覆盖。
  - ③ 无 UI。
  - ④ 共享工具：新函数仅 SCIM 模块消费；i18n key 复用既有未改。
- **验证**：`cargo check --workspace` 0；`cargo fmt --all` + `clippy --workspace --all-targets -D warnings` 0（19 处 redundant_closure 已简化为 `map_err(scim_db_error)`）；SCIM libtest 5/5（新增 `scim_db_error_never_publishes_raw_backend_text` 断言 detail 不含 SQL/表名/连接串、`scim_sources_have_no_raw_db_error_format` 形状锁）；变异实证（退化一处回原文拼接 ⇒ 形状锁红）。

## 4 挂账与证伪

- **AK 签名不含 query**（长期挂账，本轮独立核实维持）：`string_to_sign` 确不含 query，但唯一 AK 保护路由 `/open/v1/profile` 不读任何 query（身份完全来自验签后的 `AkIdentity`），**当前无真实受害者**；且修签名协议需所有 AK 客户端重签（breaking change），按 b238 判例不立项。
- **run-gates 三态分类**：`gate_state` 标签与计数同源、`env_absence` 仅全失败块带标记才折 UNRUN、`overall_exit` 空结果返回 UNRUN，selftest 双向齐全——0 立项。
- **RUST_LOG 优先级**：logger 用 `EnvFilter::try_from_default_env()` 优先 env，`config.toml.example:248` 明写"也可通过环境变量 RUST_LOG 覆盖"——文档化预期行为，0 立项。
- **后端数值转换**：`len() as u32/i32` 诸处（分片 ≤10000、预览步数受资源闸、收件人有上游限）均有界，0 立项。
- **migration 一致性 / config_version**：重复 DDL 全为 `IF NOT EXISTS` 幂等、无序号冲突；config_parity 门禁零漂移——0 立项。
- **WS 断连清理**：`MAX_WS_CONN_PER_USER=20`、fail-closed 黑名单、lagged/close 裁决 + 形状锁齐全——0 立项。
- **breaker 状态机**：cooldown 过期单次探测、取消探测自愈单测齐全，acme/outbox 两调用方 try_acquire+record 配对——0 立项。
- **blob URL / E2E 恒真断言**：`saveBlob` 单源 + PDF 预览三处 revoke；3487 处 `record()` 无字面 true（b248 已收口）——0 立项。
- 其余长期挂账维持：部署三项（Helm RWO 已在 b258 收口；cluster_mode env / RUST_LOG 见上）、SSO consent ticket DEL WARN、MySQL 恢复无事务、Pagination 双请求、password 策略、AK 签名 query、配置 clamp、cancel-after-commit、status 值域全仓约定、i18n 静态语言包。

## 5 验证汇总（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 前端全量 vitest（格式化前/后各一次） | `npx vitest run` | 321 文件 / **2992/2992 PASS** |
| 提交闸守卫 | `vitest submitGuard.guard.test.ts` | 6/6（含 b259 新增双向用例） |
| 前端静态 | `vue-tsc --noEmit` / `eslint` / `prettier --check` | 全 0 |
| 前端构建 | `npx vite build --mode prod` | exit 0 |
| 后端编译/静态 | `cargo check` / `cargo fmt --check` / `cargo clippy -D warnings` | 全 0 |
| SCIM 单测 | `cargo test --lib service::scim_service::tests` | 5/5 |
| 文档守卫 | `run-gates.py --only docdelta/docnum/heading/mdtable/eolcheck` | 8 PASS / 1 UNRUN（无未提交 md，按口径非 FAIL） |
| 起点关键门禁 | `run-gates.py --only dialect/pgscan/rusthyg/iflet/placeholder/sensit/helmvalues/cfgstruct/tsexport` | 15/15 PASS |
| 真实业务链路冒烟 | 启动后端 + `/health` + 登录 + `/getInfo` + 部门树 + 字典 | 全 200、启动日志无 ERROR/panic |

- 全量断面仍 b257（第 30 轮）：libtest 2478/0/1、全量门禁 108/0/6 UNRUN。本轮为变化面轮，未重跑全量 libtest；SCIM 相关 libtest 已针对性验证。
- 两项修复均有退化即红的变异实证。

## 6 终态

- 终态哈希：stepby-axum `825e149`（B1 SCIM 脱敏）、stepby-vue `6f233e5`（F1 12 处提交闸）、根仓待本台账+gitlink 提交后回填。
- 悬挂审计：vue husky 生成 1 枚 WIP `5fb6132`，待树哈希核对与归档（见提交后复验）。
- 验证终态：全量 vitest 2992/2992、守卫 6/6、vue-tsc/eslint/prettier/build 全 0、cargo check/fmt/clippy 0、SCIM 5/5、真实业务链路冒烟全通、文档守卫 8 PASS/1 UNRUN。
