# 质量批次 b188 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181–b188 增量，本轮只测变化面，不跑全量）。

立项：起点为 b188 会话中断的半成品（根仓 3 脚本、axum 5 文件、vue 10 文件，均不在任何台账条目）。
先逐项核验"方向是否对、是否藏第三个缺陷、是否有更优实现"再决定完成/回退；再接 3 路并行只读深审
（后端/前端/门禁），每条线索**回代码逐行取证**，举证失实/面大收益低的登记候选、不落地。
每项真实修复含级联影响点一并处理，禁止占位/TODO/mock。

## 0 半成品核验结论（起点改动逐项）

| 起点改动 | 核验 | 处置 |
|---|---|---|
| root `e2e_assertion_scan.py` 改 finditer 逐处解析同行多 record 调用 | 方向对，偏移按原始行换算正确，selftest 合成双向 | 完成 + 纳入台账 §2.6 |
| root `e2e_flag_discipline.py` R3 扫剥注释 code_view | 方向对，修"注释提到派发被当代码"的假红，行号同源 | 完成 + §2.6 |
| root `tenant-audit.mjs` walk 读失败登记 WALK_ERRORS + gate fail-closed | 方向对但**不完整**：检查在 gateAgainstBaseline，writeReports 已先落盘 ⇒ 残缺结果覆盖好基线（下轮假绿） | 完成并**前移完整性闸到所有写盘之前**（§2.7） |
| axum `data_rule_service.rs::set_role_bindings` 绑角色前校验 tenant_id | 方向对，但校验在写规则主体之后 ⇒ 403 留孤儿规则 | 完成并**前置校验到 save 顶部**（§2.1） |
| axum `sys_role_service.rs::update_data_scope` dept_ids 归属校验 | 方向对；初版 `let raw=…; raw` 触发 clippy let_and_return，与 batch_ids 形状锁要求的 `let raw=dedupe(&raw)` 冲突 | 完成并**重排为 dedupe→校验→消费**（§2.2） |
| axum `batch_ids.rs` 11→13 + 两集成测试 | 形状锁口径同步正确，双向测试可证伪 | 完成 + §2.1/§2.2 |
| vue `upload.ts` 分片链 401 弹重登框 | 方向对；动态导入避开循环依赖成立（request.ts 不 import upload） | 完成 + §2.4 |
| vue `latestRequest.guard.test.ts` begin 必须在首个 await 前 | 方向对，钉住 b181 埋下的"票序=响应序"写错对象缺陷 | 完成 + §2.3 |
| vue oauth provider handleToggle 行级互斥 | 方向对，修全局单值 toggleLoading 三缺陷 | 完成 + §2.5 |
| vue `submitGuard.guard.test.ts` validate 前置位纳入判据 | 方向对，补 b179 判据盲区 | 完成 + §2.4 |
| vue menu handleUpdate 取票提前 + 两 Dialog 同步闸 | 方向对，消除取票晚于 await 致的写错对象/双投 | 完成 + §2.3/§2.4 |

## 1 落地项（每项含级联影响点）

### 2.1【P1·后端】数据规则绑角色校验前置——消除"403 留孤儿规则"（解决 b187 候选 N-187-A）
- **发现**：起点把 `ensure_role_ids_tenant_allowed` 放进 `set_role_bindings`，而它在规则主体
  `insert/update` **已提交之后**才调用 ⇒ 租户绑他租/平台角色拿到 403 时，规则主体已落库成一条
  无绑定的孤儿规则，用户重试又建一条。违反"派生/关联写的前提由代码路径保证"铁律。
- **修复**：把归属校验抽成 `ensure_role_ids_tenant_allowed`，由 `save` 在 `validate_dto` 之后、
  **任何写之前**调用；`set_role_bindings` 退化为纯关联写（保留 dedupe 形状锁）。
- **证伪单测**：`test_data_rule_rejects_cross_tenant_role_binding` 增 ②b 断言——两次 403 后
  `sys_data_rule WHERE tenant_id=9010` 计数必须为 0；把校验挪回 set_role_bindings 之后即变 2 ⇒ 红。
- **验证**：`cargo test --lib integration_tests::data_rule` 4/4；clippy --all-targets / fmt 0。

### 2.2【P1·后端】角色自定义数据范围 dept_ids 跨租绑定拒绝（b188 新缺陷 B1）
- **发现**：`update_data_scope` 只校验角色归属，`dept_ids`（#[garde(skip)]）原样落 `sys_role_dept`
  （无 tenant_id 关联表）⇒ 租户可把他租/平台部门塞进本租角色数据范围，污染范围运算、形成跨租引用。
- **修复**：`data_scope=="2"` 时批量取 dept 的 tenant_id，任一异租即 403（平台 tid=0 放行、
  不存在 id 跳过），去重后落库。重排为 `dedupe → tenant 校验 → 消费` 以同时满足 clippy 与
  `DEDUPE_USAGE_SITES` 形状锁（`let raw = dedupe(&raw)` 遮蔽模式）。
- **证伪单测**：`it_data_scope_rejects_cross_tenant_dept_ids` 三向（异租 403 / 不存在 id 跳过 /
  平台放行）。
- **验证**：`cargo test --lib integration_tests::data_scope_tenant` 5/5 + batch_ids 锁 6/6。

### 2.3【P1·前端】详情取数"票序=响应序"写错对象（menu handleUpdate + 守卫补强）
- **发现**：`menu/index.vue::handleUpdate` 的 `detailGuard.begin()` 在 `await getTreeselect()` 之后，
  取票顺序变成"树加载完成顺序"而非"点击顺序"：先点 A（树慢）后点 B（树快）时 B 先取票，A 的
  树返回再 invalidate 作废 B 的票 ⇒ 写入 A 的菜单（用户以为在改 B）。
- **修复**：`invalidate()+begin()` 提到第一个 await 之前（树只做下拉选项、不参与详情身份判定）。
- **级联**：`latestRequest.guard.test.ts` 新增"begin 必须在首个 await 之前"判据（用函数体文本
  位置双向比对），防未来再把取票挪到 await 之后而恒绿。
- **验证**：vitest `latestRequest.guard` 10/10（承诺面 30 函数/18 文件）。

### 2.4【P2·前端】分片上传 401 会话失效 + 回调式 validate 同步闸盲区 + 两 Dialog 双投
- **upload.ts**：分片链走裸 axios，无全局拦截器弹"重新登录"框，令牌过期只报笼统"上传失败"⇒
  用户反复传反复失败。新增 `isSessionExpiredError`（只读 e.response.status，双向单测）+
  `notifyChunkSessionExpired`（动态导入避开循环依赖），init 单独 catch + 编排器最终 catch 两处识别。
- **submitGuard.guard**：旧判据只查回调段 `=true` 置位，TreeNodeDialog/CodeTypeDialog 在 validate
  **之前**置位 ⇒ 恒绿双投。改为查整个函数体；`handleConfirm` 首行加 `if (submitLoading.value) return`。
- **验证**：vitest upload 14/14 + submitGuard 5/5；vue-tsc / eslint / prettier 全 0。

### 2.5【P2·前端】oauth provider + EventCatalogSection 行内开关全局单值 → 行级互斥
- **oauth provider**：`handleToggle` 用全局 `toggleLoading`，三缺陷（同行可连点双投 / 另一行 finally
  清 0 抹标志 / 全局值表达不了多行在途）。改 `useRowActionGuard` 的 busy Set + runningIds，
  `:disabled="toggleLoadingIds.includes(providerId)"`。
- **EventCatalogSection（本轮新发现）**：局部 `eventEnabledLoadingId` 同样是单值，":loading 即禁用"
  的豁免理由事实错误（另一行 finally 清 null 抹本行在途标志、同行无同步占位）。改 `guardEventEnabled`
  行级互斥；因用 `:model-value` 无乐观态可回滚，仍登记为状态开关通用判据豁免，但豁免理由改为如实、
  并新增专门用例钉住"豁免页仍必须走行级组合子"（防豁免变成不设防）。
- **验证**：vitest `useRowActionGuard.guard` 12/12（含两条专门用例）；vue-tsc/eslint/prettier 全 0。

### 2.6【P1·门禁】静态判据自身的两处假绿/假红
- **assertscan finditer**：同一行多处 `record(...,true)` 旧实现 `re.search` 只取第一处 ⇒ 第二处逃逸
  （真假绿）。改 `finditer` 逐处按各自偏移解析；SYNTH 补同行两处 record / 两处 recordSkip 双向。
- **flag_discipline R3**：R2 已剥注释、R3 仍扫原始 src ⇒ 注释里"第二条派发"被当代码判假红（终局是
  逼人删注释/关判据）。改扫 `_strip_js_comments_keep_lines(code)` 且行号同源；SYNTH 补注释双向。
- **验证**：两脚本 `--selftest` 全 SYNTH_OK。

### 2.7【P1·门禁】tenant-audit 目录读失败完整性闸前移到所有写盘之前（解决半成品的半成品）
- **发现**：起点把 WALK_ERRORS 检查放在 `gateAgainstBaseline`，但 run() 里 `writeReports` 在其
  之前已覆盖基线 ⇒ 目录读失败时残缺扫描结果写成新基线，下一轮拿残缺基线比对 ⇒ 结构性假绿。
- **修复**：抽 `walkErrorSummary()`（纯函数，空=完整，便于双向）+ `assertScanComplete(where)`；
  run() 在任何 writeReports/游标落盘**之前**无条件调用（不只 gate 模式）；gateAgainstBaseline 保留
  二次调用作双保险。
- **级联**：selftest +6 条双向（摘要空/非空点名目录/复位回 null + 形状锁 guard<writeReports<cursor）。
- **验证**：`--selftest` 51/51（原 45）；`--full --gate` PASS 无新增候选（567 文件/8 候选）。

### 2.8【工程基线】修复 3 处预存 clippy --all-targets 错误（用户明示"预先问题一并修复"）
- `write_guard.rs`: `let _ = tokio::select!{...}`（两分支均 unit）触发 `let_unit_value` ⇒ 去掉绑定。
- `scim_service.rs`: `u64::MAX.max(1)` 触发 `unnecessary_min_or_max`，而它是"旧写法会溢出"的活性
  断言 ⇒ 用闭包 `|v| v.max(1)` 保留 `.max(1)` 真实形状，既可分又不触发 lint（不靠 allow 掩盖）。
- `initialize/menu.rs`: 文件末尾 `use super::*;` 在 test mod 之后触发 `items_after_test_module` ⇒
  移到顶部（模块内 use 与位置无关，名称解析语义不变）。
- **验证**：`cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（门禁同款）；fmt 0。

## 3 判定不落地/已完成的历史候选（写明理由）

- N-187-A（data_rule 跨租绑定）：本轮 §2.1 已真实修复并加孤儿断言，**结案**。
- N-187-B（n_claim `\b` 中文漏采）：台账无假绿实例，维持候选，不强改。
- N-186-A（数据集试跑租户谓词）：承 b186 候选，需单独立项 capability/tenant_scope 口径。
- e2e_assertion_scan finditer 对"字符串/注释内的 record("仍可能计（按行跳过 // 与 * 开头，行内字符串
  未剥）：现有 e2e 源码无该形态的假绿实例，且剥离 JS/TS 字符串需引入完整词法态，面大收益低，登记候选。
- EventCatalogSection 接入组合子后其 `:model-value` 语义（成功后才写 row.enabled）与通用状态开关判据的
  "乐观态回滚"契约不同 ⇒ 保留豁免但理由如实 + 专门用例兜底，不强行套 `if (!executed)`（那是假合规）。

## 4 增量验证（只测变化面，全量按十轮节奏不跑）

| 面 | 命令 | 结果 |
|---|---|---|
| 后端 lint/格式（门禁同款） | `cargo clippy -j 4 --all-targets -- -D warnings` / `cargo fmt --check` | 0 / 0 |
| 后端定向测试 | data_rule / data_scope_tenant / batch_ids | 4/4 + 5/5 + 6/6 |
| 前端守卫+变化页 | vitest useRowActionGuard/latestRequest/submitGuard/upload | 12+10+5+14 = 41/41 |
| 前端静态 | vue-tsc / eslint(changed) / prettier(changed) | 全 0 |
| 三把门禁自检 | e2e_assertion_scan / e2e_flag_discipline / tenant-audit | SYNTH_OK ×2 / 51/51 |
| 租户审计全量门禁 | `tenant-audit.mjs --full --gate` | PASS 无新增候选 |
| 悬挂审计 | `dangling_audit.py` | 无新增不可达提交 |

起点全量基线（本轮未重跑）：前端 vitest 281 文件、后端 lib 2367 过滤集。全量断面按十轮节奏
仍属 b180，下个全量轮再跑。

## 5 剩余挂账

- N-187-B（n_claim `\b`）、N-186-A（数据集试跑租户谓词）维持候选。
- 全量断面仍属 b180；本增量轮不动 `current-baselines.json`。

## 6 终态回填

**提交**：axum `e016cb8` / vue `f9f9494` / 根仓 `9e89dac`（本台账创建提交）。三仓各自干净。
vue lint-staged 钩子备份 `570a8e6` 树哈希尺 = HEAD 整树（`5cdc1fc`，diff 空），无独有内容，
按 b86 §12 纪律归档：archive 包装 `89d7af1` 并入 `refs/archive/lint-staged-backups`，
dispositions 登记（137→138），archived 128→129，悬挂终态 `red=[]`。全量断面仍属 b180，本增量轮未跑。
