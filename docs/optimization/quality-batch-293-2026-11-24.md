# 质量优化台账 b293（2026-11-24）

## 1 起点与基线

- 起点：根仓 `16c07cf` / axum `a99b05c` / vue `d8be667`（b292 终态，三仓 tracked 干净、gitlink 一致）。
- 本轮性质：**同类副本专项横查（延续 b292 打法）+ 文档债务补录 + 0 代码立项**。
- 全量断面 b286（第 59 轮），本轮第 64 个质量轮、变化面轮，只测变化面。
- 悬挂 22 枚全在基线、无新增；eol 三仓合规；门禁数 122；起点关键门禁 10/10 全绿。

## 2 同类副本横查（8+ 已修模式，逐一闭合）

延续 b292"以已修模式为靶、全仓 grep 同一判据全部副本找漏网"的方法，本轮挑了 b292 未做靶的模式：

| 靶（已修模式） | 横查方式 | 结论 |
| --- | --- | --- |
| b288 VO 时间格式单源 | `format_utc_naive_local` 全部生产调用方 + 更宽正则（任意闭包变量名、全 src）扫裸 `to_string()` | 13 处全部走单源；唯一裸串命中是 `ChainPayload::from_model` 的链哈希载荷规范化输入（注释明确不能换算，否则破全链历史哈希）——不同族，闭合 |
| b283 危险 SQL 函数单源 | `DANGEROUS_FUNCS` 消费点（AI 问数 / 报表数据集）+ 内联名单 | 两个入口都走单源，其余为注释/测试，闭合 |
| b139 文件下载响应头单源 | 全仓 `CONTENT_DISPOSITION` insert 点（audit/excel/backup/op_recording/sys_user/tool_gen/sys_oper_log） | 全部走 `content_disposition_header` 单源（含用户可控的 `table_name`），闭合 |
| b141 HeldLock RAII 守卫 | 全仓 `lock_acquire` 5 处 vs `HeldLock::new` 3 处 | 差异 2 处（scheduler/cluster.rs:135、scheduler/mod.rs:1485）各有等效 Drop 守卫（`ClusterLock`/`JobLockGuard`），是调度器长驻任务的刻意分工（HeldLock 面向短请求 handler），闭合 |
| b280 oper_url 脱敏（b292 刚修） | 权限拒绝审计其它字段（oper_param/error_msg） | oper_param 为 String::new（不读请求体）、error_msg 是固定 i18n 文案，唯一敏感面已在 b292 收口，闭合 |
| b285 结局指标白名单 | `record_job_execution` 3 个生产调用点 | 全部传 `"0"/"1"` 同口径（含 panic 分支），闭合 |
| 全局铁律权限 | 裸 `permissions.includes()` / 硬编码 perm 字符串 | 唯一命中是注释里的禁令说明，40 处走 checkPermi，闭合 |
| 门禁数一致性 | AGENTS/TESTING/基线 JSON 的门禁数 | 122 一致，无过期 116/120，闭合 |

另核查：`held_lock`/`datetime`/`page` 的形状锁采集面、`sanitize_oper_url` 的 SENSITIVE_QUERY_KEYS、`http_download` 文件名清洗、`tenantIdentityReload` 跨租户守卫——均无"声称唯一却漏副本"的结构性缺陷。

**结论：8+ 已修模式全部闭合，本轮无新的可坐实同类副本漏网。** 这与 b291 一致——项目在第 64 轮防御密度极高，不因"必须产出"而制造假修复（违反"无占位/假功能"铁律）。

## 3 文档债务补录（真实落地项）

- **证据**：b292 有真实代码落地（权限拒绝审计 oper_url 脱敏收口 + 全仓形状锁升级），但 CHANGELOG 完全没有 b292 条目（`grep -c b292 CHANGELOG.md = 0`）——上一轮补录了 b287–b290，却遗漏了当轮自己的新落地。用户明确要求"更新所有文档"。
- **修法**：在 `### 修复` 段顶部补录 b292 条目（缺陷/修法/形状锁升级/变异实证），与 b287–b290 同格式。
- **验证**：文档族 15/15 全绿（含提交前 docdelta）。

## 4 验证（本轮只测变化面，全量断面 b286）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（10 把） | 10/10 PASS |
| 文档族 | docnum/docdelta/mdtable/heading/dupdoc/entryglue/nclaim/mdsurfface/fencesynth | 15/15 PASS |
| 悬挂 | `python scripts/dangling_audit.py` | 22 枚红=[] 无新增 |
| eol / 门禁数 | `eol_discipline.py` / `run-gates.py --count` | 合规 / 122 |

## 5 终态回填

- **改动面**：仅根仓 CHANGELOG（补录 b292）+ 本台账；无代码/子仓改动，gitlink 不变。
- **横查结论留痕**：8+ 已修模式逐条回码/实测闭合，0 新立项（未凑数）。
- **提交**：根仓一次提交（CHANGELOG + 台账）。三仓 tracked 干净、双 gitlink 一致。
