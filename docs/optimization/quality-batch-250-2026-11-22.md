# 质量优化台账 b250（2026-11-22）

## 1 起点与基线

- 起点：根仓 `46ae6fb` / stepby-axum `b2c5916` / stepby-vue `938bfc3`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记、根仓 1 枚 amend + vue 17 枚归档/WIP）。
- 本轮性质：**第 23 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。三路深审（后端并发/租户、前端数据流、门禁语义）并行后台运行，结果未回读（网络原因，历史有先例），主审亲自逐路回码 + 端到端复现立项，不采信任何未回读的口头摘要。
- 基线门禁：`_b250_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**，EXIT=0（耗时 200s，vitest 全量在内）。起点 e2e 恒真断言 `--strict` 0 处（b248 修复后干净）。
- 立项：**2 项**（G1 假绿 P2、G2 假红 P2），均为门禁判据正确性缺陷，端到端合成复现坐实。无业务代码改动。

## 2 深审结论汇总（逐条回码判定）

### 后端路：0 立项

- `scan_out.txt` 标记的 `spawn_unguarded`（`sys_backup_service.rs:1377`）：回码确认写侧 `tokio::spawn` 已用 `catch_unwind` 收敛 panic，外层 `timeout(BACKUP_TIMEOUT_SECS, child.wait_with_output())` + `writer.abort()` 兜住超时——扫描器"超时=False"是只看 spawn 不看外层 wait 的误报，无真实受害者。
- `n_plus_one`（`scim_group_service.rs:1048`）：批量删除上限由 handler `MAX_BATCH_DELETE_SIZE` 限制，逐条 `find_by_id` 在**同一事务内先全量校验再统一拆除**（b130 前已去 O(n²)），语义清晰、规模有界，非缺陷。
- 其它租户/并发/权限方向：`tenant_scope` 谓词、write_guard 覆盖、角色默认授权单一事实源均有成熟守卫，与 b244/b249 结论一致，不动。

### 前端路：0 立项（1 候选降级）

- 候选「`getJSON` 只校验 JSON 语法不校验形状，3 处 `as FavoriteMenu[]`/`RecentView[]`/`View[]` cast 无 `Array.isArray`」：坐实现象（`useMenuFavorites.ts:31`/`useRecentViews.ts:33`/`tagsView.ts:55`，`getJSON` 解析失败回 null、`|| []` 只挡 null 不挡对象/数字），但**降级排除**：① 这三处 localStorage 键只有本站 `setJSON(key, list)` 写入，正常路径恒为数组；非数组只能来自用户手动篡改或旧版本残留（用户清站点数据即可自修，属可恢复）；② `getJSON` 是通用工具、返回 `unknown`，形状由调用方判定是合理契约，其余调用方（`AnnouncementBanner`/`RightToolbar`/`useSearchPersistence`/`request.ts`）均 `as {…}|null` 后取字段，全仓同构，单改三处制造不一致（b249 判例）；③ 无真实、不可自修的受害者。结论：防御性改进而非坐实缺陷，按「宁缺毋滥」不立项。
- `[intlify] Not found 'iconSelect.selectIcon' key in 'en' locale` 等告警：真实 i18n 键在 `en-US/common.ts:393` 有定义，告警来自测试夹具 `createI18n({ messages: {} })`（全仓仅 2 处），是测试环境噪音而非产品缺陷，不立项。
- `[Vue warn]` 未解析组件/extraneous 属性：测试用轻量桩替换 element-plus 的既有做法，同上非产品缺陷。

### 门禁路：2 立项（详见 §3）

## 3 立项实施与四维度同类横向检索

### G1（P2，假绿）`scripts/pg_placeholder_scan.py` 同函数兄弟语句洗绿

- **缺陷机理**：S2/S3 方言声明判据取 `wide = masked[fn_scope_start : close+1]`（本函数起点到调用结束）。同函数内一条**合法的**上游 `ph(...)` 构造或 `match backend` 落在 wide 里，就把下游一条**独立的**、无任何声明的裸 `?` SQL 洗绿。
- **端到端复现**（真实 `scan()` + 临时目录）：合法 S2 句构造 `sql1` 后紧接 `from_sql_and_values(backend, "DELETE FROM u WHERE id = ?", …)`，旧口径违规数 **0**（应 1）；S3 同形态（`let sql = match backend …` 后接独立裸 SQL）亦 0。
- **修法**：S2 只认调用实参内的 `ph()`；S3 判调用起点是否落在 `dialect_audit.backend_match_ranges(text)` 的方言 arm 区间内（`s <= m.start() < e`），与方言审计本体单一事实源一致。删除失效的 `fn_scope_start`/`WIDE_FALLBACK_CHARS`。
- **四维度横查**：
  - ① 同一判据（固定/宽窗）：全脚本 Grep `pos-N`/`[pos:pos+N]`——`dialect_audit:600` 的 220 窗是 `lit is None` 异常兜底（主路径已按字面量判定，语义不同）；`n_claim_check`/`placeholder_flag_scan`/`rust_hygiene_scan` 的窗是行级上下文（+-2/+-3/+-11 行）用于"引号内"判定，非"找声明背书"，均判定不同 → 无连带修复。
  - ② 同一入口（SQL 方言安全判据）：pgscan 与 dialect_audit 两把门禁此前各算一套 S3；本次收敛到 `backend_match_ranges` 单一事实源（已连带统一）。
  - ③ 同一渲染分支：不适用（后端脚本无 UI）。
  - ④ 共享工具调用方：`backend_match_ranges` 现被 dialect_audit + pgscan 共用；`rust_mask_noise` 被 config_parity/iflet/rust_hygiene/sensitive_route/dialect 共用，本次未改其语义，无级联。pgscan import dialect_audit 为纯函数、顶层无副作用，run-gates 子进程隔离无串扰（门禁批验证）。
- **证伪**：新增 2 个反例夹具（`s2_sibling_*`/`s3_sibling_*`），退化回宽窗立即 0 假绿 → selftest 红；新判据 1 → 绿。
- **验证**：pgscan selftest 21 组全绿、真树 0 违规、gate EXIT=0。

### G2（P2，假红）`scripts/dialect_audit.py` 固定 300 向前窗

- **缺陷机理**：`let sql = format!("…$n…")` 的适配豁免取 `let_from = max(0, pos - 300)`。长 `format!` 里距 `let` 超过 300 字符的尾部 `$2` 找不到本函数的 let ⇒ 整条**已被 `adapt_placeholders(backend, &sql)` 适配**的 SQL 尾部被误报。
- **端到端复现**：长串夹具（`$1` 在 300 窗内获豁免、尾部 `$2` 在外）旧口径 findings=**1**（应 0）。
- **修法**：新增 `function_scope_start`（`rust_mask_noise` 掩码视图上 `rfind("fn ")`，与 `function_scope_end` 同口径），向前窗改止于本函数起点；既覆盖长串，也不会拉进上一函数的同名 let（b242 约束保留）。
- **四维度横查**：
  - ① 同一判据：G1 维度①已全脚本扫过，`dialect_audit` 内另一处固定窗（220）为字面量兜底，不同语义 → 无连带。
  - ② 同一入口：`function_scope_end`（b242 修跨函数假绿）与新增 `function_scope_start` 同为函数界口径，方向相反、互不冲突；`placeholder_crossfn`/`placeholder_partial` 夹具仍绿（跨函数洗绿与同函数部分适配守卫未被破坏）。
  - ③ 不适用。
  - ④ `rust_mask_noise` 语义未改，无级联。
- **证伪**：新增夹具 `placeholder_long_via_var`（期望 0），退化回 `pos-300` 立即假红 1 → selftest 红；新判据 0 → 绿。
- **验证**：dialect selftest 26 类全绿、真树 659 文件 0 FINDING / 282 合规 token / 56 测试豁免、gate EXIT=0。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定——本轮无新受害者，不动。
- 全量断面仍 b247（第20轮，SSO 本机环境限制已量化记录）；本轮变化面轮按约定不跑全量。
- 变异实证总表：退化 G1 旧宽窗 ⇒ 2 反例假绿 0（红）；退化 G2 旧固定窗 ⇒ 长串假红 1（红）；两新口径均正确。两把门禁不是虚锁。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b250_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| e2e 恒真断言 | `e2e_assertion_scan.py --strict` | 0 处（b248 后干净） |
| pgscan | `--selftest` / 本体 gate | 21 组全绿 / 真树 0 违规 / EXIT=0 |
| dialect | `--selftest` / `--gate` | 26 类全绿 / 659 文件 0 FINDING / EXIT=0 |
| 变化面门禁批 | `run-gates.py --only {dialect*,pgscan,pcdisc,docnum*,eolcheck,rusthyg}` (`_b250_gates1.log`) | PASS 8 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |
| 文档守卫 | `run-gates` 内 docnum/docnumsynth | PASS（提交后复验） |

## 6 悬挂提交处理

- 起点悬挂审计：18 枚已登记（vue 17 枚归档/WIP + 根仓 1 枚 `4682cf9` amend）。
- 根仓 `4682cf9`（b242 提交信息误入 `@` 后 amend 的旧提交）：树哈希 `89924745`，与 amend 后继 `a05b343` 逐文件 diff **空输出** ⇒ 内容已 100% 落地，仅提交信息不同，**无需合并**（合并无内容可合）。按 b242 惯例登记为"已知悬挂"，不新建归档 ref（根仓无 archive ref）。
- 本轮无子仓提交，未新增 WIP；终点复验见 §5。

## 7 提交

- 根仓提交：两把门禁脚本修复 + CHANGELOG + 本台账。无子仓代码改动、gitlink 不变。提交后复验悬挂审计与关键门禁。
