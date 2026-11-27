# 旧工作区遗失文件定性登记（2026-11-27，b350）

## 证据链

- `d9b7fa1`（2026-10-19）"chore(repo): 工作区丢失后的根仓重建"——现行仓库由重建而来，
  部分旧工作区文件未进入重建后的仓库。
- `git log --follow` 对下列文件**零历史**：它们从未在重建后的仓库存在过。
- 引用这些文件的台账（ROUNDS5-7 / ROUNDS101-102 / sso-audit 等）本身是重建幸存者
  （首次提交均为 d9b7fa1 或更晚），其日期（如 2026-07-17）是**原始撰写日期**，
  不是当前仓库的写作日期。

## 遗失文件清单与存活内容指针

| 遗失文件 | 被引用处 | 存活内容指针 |
| --- | --- | --- |
| `OPTIMIZATION_PLAN.md`（主计划） | `OPTIMIZATION_PLAN_ROUNDS5-7.md` 头部链接 | 本文件；分轮附录族 `OPTIMIZATION_PLAN_ROUNDS5-7.md`、`OPTIMIZATION_PLAN_ROUNDS101-102.md` 保留各轮明细 |
| `OPTIMIZATION_PLAN_P0-P3.md` / `P0-P3.md` | sso-audit / ai-nl2sql / all-topics-open-items 等散文引用 | 已落地项的判据分散在各 quality-batch 台账（如 P0-51 → `common/data_scope.rs` + `integration_tests/data_scope_tenant.rs`，见 all-topics-open-items §175） |
| `multitenant-pending-items-ledger-2026-09-25.md`（多租户待办台账） | tier2-filter-matrix / topic-multitenant-sso-audit（965/1963/1993）/ all-topics-open-items / workflow-pending-items-ledger | §3.1 三条统一原则全文保留于 `topic-multitenant-sso-audit-2026-09-23.md`（:965 引文）；F/D/S 组裁决结论以 `all-topics-open-items-2026-09-26.md` §0.6 为现行口径 |

## 处置规则

1. 这些文件的引用**不是待办**：其内容已由上表指针承接，或属于历史叙事（"131 轮体系"）。
2. 后续新增引用一律指向本文件或存活指针，不再直接引用遗失路径。
3. 若未来从备份找回原文件，恢复后在本文件登记恢复哈希并改回直接引用。
