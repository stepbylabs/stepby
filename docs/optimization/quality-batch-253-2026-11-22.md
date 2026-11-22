# 质量优化台账 b253（2026-11-22）

## 1 起点与基线

- 起点：根仓 `8e5d4ec` / stepby-axum `07794aa` / stepby-vue `d2ee31b`，三仓 tracked 干净、无 stash、gitlink 逐字符一致；悬挂审计 18 枚全在基线、归档覆盖 171 枚、无新增。
- 本轮性质：**第 26 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。四路深审（前端数据流/状态一致性、后端事务/数据完整性、门禁覆盖盲区/判据、部署可靠性）并行后台运行；已回读的三路报告逐条主审亲自回码 + 内存复现判定，未回读的不采信。
- 基线门禁：`_b253_baseline.json` 71 把 **PASS 71 / FAIL 0 / UNRUN 0**，EXIT=0（260s）。
- 立项：**3 项**（F-A 三门禁 item-level cfg 假绿 P1、F-C prod_spans 跨行字符串花括号假绿/假红 P1、F-B 会话边界在途缓存跨租污染 P1）。三项均有真树受害者与可证伪锁；F-C 是 F-A 修复过程中暴露的深层根因，一并修复。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（Explore-1，已回读）：报 3 类候选。坐实 1 族真实 P1——会话边界（登出/换号走 SPA `router.replace`，不重载）时 `clearLocalSession().cleanDict()/clearAllApiCache()` 只清缓存表与 pendingMap，但**已发出的请求不会被取消**，其 `.then` 回写把旧账号（按 `operator.tenant_id` 过滤）的字典/部门树/菜单树写进新会话 ⇒ 跨租户数据污染。两处（dict.ts / apiCache.ts）合并为 F-B。另报两处次要观察经回码降级：i18n pendingLoads 加载静态语言包（不含租户数据，对照组）、字典维护页 cleanDict 属自愈链（dictInvalidate 测试 5/5 证明未被破坏）。
- **后端路**（Explore-2，未回读）：主审独立预查事务原子性（69 处 transaction、关联删除多带 `_conn(txn)`）、N+1、唯一约束、软删唯一键、外键清理、枚举 NULL 口径，未发现坐实缺陷，本轮不立项。
- **门禁路**（Explore-3，已回读）：报 3 处。F-A（高）坐实——三门禁各自用 cfg 字面量 `find/rfind` 判测试区，item-level cfg 把其后生产码裁掉（假绿）；F-C 是修复 F-A 时用 prod_spans 暴露的深层根因（逐行 code_view 无法处理跨行字符串里的花括号，测试块提前闭合）；第三处（阈值/计数）经回码属正确对照组。
- **部署路**（Explore-4，未回读）：主审独立预查挂账项（AK 签名、配置 clamp、cancel-after-commit）均无新受害者，不立项。

## 3 立项实施与四维度同类横向检索

### F-A（P1）三门禁 item-level `#[cfg(test)]` 假绿（同族）

- **根因**：`pg_placeholder_scan.prod_view`（`:201`）、`sensitive_route_audit`（`:190`）、`dialect_audit.in_cfg_test`（`:483`）各自用 `#[cfg(test)]` 字面量的 `find`/`rfind` 判测试区起点，把 item-level `#[cfg(test)] fn helper()`（测试专用方法/构造器）误当测试模块起点。真树 `common/breaker.rs:292`（其后 `host_of` 等生产函数）、`common/dataset_scope.rs:61/70`（其后 `dataset_scope::enforce` 等安全关键路径）命中——这些行之后的全部生产码从未被三门禁扫描（假绿）。
- **修复**：`prod_face.prod_mask(text)` 新增等长生产视图（消费 `prod_spans` 单一事实源，测试区整行抹空格、保留换行与偏移），三门禁统一改用它：pg 的 `prod_view` 返回 `prod_mask`；sensitive 的 `masked = rust_mask_noise(prod_mask(full_text))`；dialect 的 `in_cfg_test` 改 `not in_prod(prod_spans(code), pos行号)`。
- **四维度同类横查**：
  - 同一判据：全仓 grep `find("#[cfg(test)]")` / `rfind` / 截断刀口——三处全部命中并修；其它门禁（iflet/rusthyg/placeholder）已走 prod_face 单源，无同类。
  - 同一入口：三门禁的 scan/prod_view 入口语义不变（只换视图来源），行号与字符偏移等长对齐。
  - 同一渲染分支：无（脚本）。
  - 共享工具：`prod_mask` 调用方 3 处（本轮全部覆盖）；`prod_spans` 改动的下游（iflet 26 条 / rusthyg 31 条 / placeholder 采集面 557）全部 selftest + 真树复验。
- **验证**：三门禁 selftest 全绿（pg 23 组 / dialect 26 类 / sensitive 全树）；prod_face selftest 69 条（含 item-level cfg 与跨行字符串双向夹具）。

### F-C（P1）prod_spans 逐行视图无法处理跨行字符串花括号（F-A 修复暴露）

- **根因**：`prod_face.prod_spans` 的块配对用 `code_view(lines)`（逐行词法），无法处理跨行字符串字面量——`shared_store/local_store.rs:1206-1208` 的 `"...\n }\n ...\n"` 把串内 `}` 当真括号，令 `#[cfg(test)] mod tests` 块在 line 1207 提前闭合，其后数百行测试夹具被当生产码（F-A 改 prod_mask 后以假红形式暴露：`local_store.rs:1621` 测试夹具的裸 `?` SQL 被 pg 门禁报出）。
- **修复**：prod_spans 的视图由逐行 `code_view` 升级为 `rust_mask_noise(text)` 全文词法掩码的逐行切片（等长保行、能整段抹掉跨行字符串）；行数不等时 `fatal`（不静默退回旧视图）。属性判定/形状/配对仍消费同一份视图（b220 纪律不破）。
- **四维度同类横查**：
  - 同一判据：`code_view` 在 prod_face 还有一处使用（test_module_map:142，声明形 mod 路径）——该路径只取行首属性+声明，不逐行配花括号，无同类配对风险；生产码视图只有 prod_spans 一处，已修。
  - 同一入口：prod_spans 被 placeholder/iflet/rusthyg/prod_mask 共用，改动后全部下游复验通过。
  - 同一渲染分支：无（脚本）。
  - 共享工具：`rust_mask_noise` 来自 lib.rust_lex 单一事实源，未改。
- **验证**：prod_face selftest 69 条（新增 2 条：跨行字符串内 `}` 不得提前闭合测试块 + 块外生产函数仍在面）；证伪——旧逐行 view 对夹具判定闭合于行 4（应 7），修复后正确；pg 真树违规从 1（假红）恢复 0。

### F-B（P1）会话边界在途请求回写 ⇒ 跨租户数据污染（同族两处）

- **根因**：`goLogin()` 是 SPA `router.replace`（不重载），`clearLocalSession()` 调 `cleanDict()`/`clearAllApiCache()` 只清缓存表与 pendingMap；但**已发出的 Promise 不会取消**。dict.ts 的 `ensureDictLoaded` 在 `.then` 里无条件 `store.setDict`，apiCache.ts 的 `cachedApi` 在 `.then` 里无条件 `setEntry`——旧账号（按 `operator.tenant_id` 过滤）的字典/部门树/菜单树响应在换号后回来，写进新会话缓存 ⇒ B 租户看到 A 租户数据。旧 `.finally` 的 `pendingMap.delete` 还会误删新会话刚建立的同 key 在途项。
- **修复**：统一会话代次（epoch）方案——
  - apiCache.ts：模块级 `sessionEpoch`，`clearAllApiCache` 递增；`cachedApi` 记 `epochAtStart`，`.then` 写缓存前判代次、`.finally` 只删属于自己且代次未变的 pending；
  - dict.ts + dict store：`DictState.epoch`，`cleanDict()` 递增；`ensureDictLoaded` 记代次，回写/失败归因前判代次，**pending key 带 epoch**（`${epoch}:${dictType}`）使新会话不复用旧在途项。
- **四维度同类横查**：
  - 同一判据：全仓 3 个 in-flight 去重表（dict.ts / apiCache.ts / i18n pendingLoads）——前两处命中并修；i18n 加载静态语言包（locale 索引、不含租户数据）属对照组。
  - 同一入口：`clearLocalSession` 是唯一会话边界入口（user.ts:279，crossTabHandlers 也走它），两处清理均在该链；字典维护页的 cleanDict 属自愈链（dictInvalidate 5/5 证明未破坏）。
  - 同一渲染分支：无。
  - 共享工具：epoch 方案只改两个模块内部状态，未新增跨模块共享工具。
- **验证**：`vitest run apiCache.test.ts dict.test.ts dictInvalidate.test.ts dictLocaleSwitch.test.ts dictFailureWiring.guard.test.ts` 45/45（含新增两条会话边界取证：旧响应不写新会话缓存 + 不误删新 pending）；格式化后 apiCache+dict 31/31 复验；vue-tsc 0 错误。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验——本轮逐一重评，无一有可证伪、不破坏链路的更优方案，不动。
  - AK 签名：本轮复核 `ak_sign.rs:134/254` 仍用 `uri.path()`，当前 AK 保护端点无 query 参数；纳入 query 会改变外部客户端签名协议（破坏性变更），维持。
  - 配置 clamp：`pool.rs` 传 `max_connections`/`acquire_timeout_secs` 无 clamp，但非法 0 值 fail-closed（启动失败/全站 503）而非假绿，属运维配置错误响亮失败，维持。
  - cancel-after-commit：`useCrudTable.ts:740` catch 已按 `e instanceof Error` 区分 cancel 与 API 错误，结构上取消在前提交在后，窗口不存在，属已处理对照组。
- 全量断面仍 b247（第20轮）；本轮变化面轮按约定不跑全量。
- 变异实证总表：F-A 恢复 `find("#[cfg(test)]")` 截断 → 真树 breaker/dataset_scope 之后生产码不进面（假绿）；F-C 恢复逐行 code_view → local_store 测试块提前闭合、pg 报 1 处假红；F-B 去掉 epoch 判据 → 两条新测试红（旧值写进新会话缓存）。三项均非虚锁。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {71 把}` (`_b253_baseline.json`) | PASS 71 / FAIL 0 / UNRUN 0 |
| 门禁单源 | `prod_face.py --selftest` | 69 条双向（含 F-A/F-C 夹具） |
| F-A 三门禁 | pg 23 组 / dialect 26 类 / sensitive 全树 | selftest 全绿、真树 0 违规 |
| F-C 级联 | iflet 26 / rusthyg 31 / placeholder 面 557 | 全绿、无回归 |
| F-B 前端 | `vitest run {apiCache,dict,*} 5 文件` | 45/45（含 2 条新取证） |
| 前端类型/lint/格式 | `vue-tsc --noEmit` / `eslint` / `prettier --check` | 0 错误 / 0 警告 / 全合规 |
| 变化面门禁批 | `run-gates.py --only {18 把}` (`_b253_changed_gates.json`) | PASS 74 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 见 §7 回填 |

**说明**：本轮三项均为"假绿/假红被修复后暴露更深根因"的连锁——F-A（item-level cfg 假绿）修复过程暴露 F-C（逐行词法跨行字符串假红），F-C 修复后 pg 真树违规从 1（假红）恢复 0。全部在变化面门禁复验中全绿，无残留。

## 6 终态回填

- **三仓终态哈希**：stepby-vue `2815e81` / stepby-axum `07794aa`（本轮无 axum 源代码改动，HEAD 不变）/ 根仓 `b280bc2`（台账哈希回填为随后的 docs 提交，按惯例本台账无法记录自己的提交哈希）。
- **门禁终态**：起点 71 PASS + 变化面 74 PASS = 全绿，FAIL 0 / UNRUN 0。
- **错误警告终态**：vue-tsc 0 / eslint 0 警告 / prettier 全合规 / 三门禁 selftest 全绿 / prod_face 69 条 / eol 一致。

## 7 悬挂提交处理与提交

- 提交序列：vue `2815e81` → 根仓 `b280bc2`（脚本 + CHANGELOG + 本台账 + vue gitlink）→ 哈希回填 docs 提交。本轮无 axum 源代码改动（HEAD 仍 `07794aa`，gitlink 不变）。
- **悬挂**：vue 提交 2815e81 的 lint-staged（eslint --fix + prettier --write）生成 1 枚 WIP `074ac15`（父 d2ee31b）。树哈希尺回查：`074ac15^{tree}=bfc5a42` 与 `2815e81^{tree}` 逐字符相同、`git diff` 零输出 ⇒ 钩子未改一字、无独有内容。按 b86 §12 / b91 通道 `commit-tree` 双父包装 `3975fb2`（父=旧 ref 5bb8c17+074ac15，树=HEAD bfc5a42）挂 `refs/archive/lint-staged-backups`；disposition 登记入 baseline，`--update-baseline` 后归档覆盖 171→172 枚。终点悬挂审计 ✅：18 枚全在基线、无新增。三仓 tracked 干净、gitlink 逐字符一致。
