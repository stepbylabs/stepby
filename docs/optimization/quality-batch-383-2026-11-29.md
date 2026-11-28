# 质量优化批次 b383（2026-11-29）

## 一、立案：16 张租户表缺 tenant_id 索引（phase2 批量机制采集面未覆盖后期新表）

多租户读侧主路径 `tenant_scope(...)` 产生 `WHERE tenant_id = ?`。phase2
（m20260925_000001）给**当时存在**的 27 张表批量建了 `idx_<table>_tid` 单列索引
（+ 3 张大表 `(tenant_id, 时间列)` 组合索引），此后新增的租户表**逐表建索引时没有
沿用这条纪律**——静态对账（48 张含 `tenant_id` 的 entity 表 × 全部 migration 索引
定义三形态）实测 **16 张缺 tenant_id 索引**，其中 6 张连任何二级索引都没有
（flow_definition / report_dashboard / report_dataset / sys_audit_change /
sys_recording_command / sys_report_board）。含认证核心表 `sys_user`（租户用户列表）
与认证链 `sys_user_credential`。

后果：这些表的租户列表查询随数据量增长退化为全表扫描。

## 二、修复（全部真实实现）

1. **迁移** `m20261129_000002_tenant_index_backfill`：15 张表补
   `idx_<table>_tid ON <table> (tenant_id)`（全走 `execute_index_ddl_ic` 幂等封装
   ——存在性探测+SAVEPOINT 隔离的唯一实现）；`down()` 对应删索引（方言分支）。
   豁免 `sys_tenant`（平台自身表：tenant_id 恒 0、行数=租户数，phase2 同款甄别）。
   表存在性由迁移链顺序保证（15 张表的建表迁移全部在前），无需逐表探测。
2. **防复发总锁** `integration_tests::tenant_index_guard`（纯静态对账，三腿）：
   - entity 采集面规模下限 ≥48（提取器失效不得静默变绿）；
   - migration 覆盖面规模下限 ≥47（phase2 27 + 显式 5 + b383 补 15）；
   - **精确集合断言**：无 tenant_id 索引的表恰等于豁免集 `["sys_tenant"]`——
     新租户表进来要么带索引要么进豁免并写理由，逼作者决策。
   - 虚锁自证 `extractor_is_not_vacuous`：四类形态抽样判定（phase2 批量/Index::create
     显式/原生 SQL/b383 补索引）+ sys_tenant 必须在 entity 采集面（豁免通道有人走）。
   - **首版对账脚本子串误报教训**：`sys_tenant` 曾误匹配 `sys_tenant_domain` 的
     批量模板行（形态 3 匹配必须取 TABLES 数组**整词成员**）——脚本层踩过、
     总锁从第一天就按整词实现。

## 三、验证（全部真绿）

- migration 测试 16/16（含新增 `backfill_tables_match_audit_findings`——迁移 TABLES
  与实测清单同源锁，防整表抄 ALL 带入豁免表）；
- 总锁 2/2；**变异实证**：从迁移 TABLES 删 `sys_user` 条目 ⇒ 总锁双红
  （every_* 判缺索引 + 虚锁自证对已知覆盖表漏判），还原复绿；
- `cargo check --workspace --all-targets` / fmt / clippy -D warnings 干净（§五终态）。

## 四、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | "批量建索引数组 + 后续新表"模式 | phase2/phase3 是仅有的两个批量点（27+2 张），二者清单均已核对齐；无第三处 |
| ② 同一入口 | 全部 48 张含 tenant_id 的 entity 表 | 本锁全量对账（非抽样）；修复后 47 有索引 + 1 豁免 |
| ③ 同一渲染分支 | `WHERE tenant_id` 的查询路径 | tenant_scope 单源（AGENTS 铁律 1），无旁通路径 |
| ④ 共享工具调用方 | `execute_index_ddl_ic` | 本迁移是第 N 个调用方，走同一幂等实现；无新副本 |

## 五、提交与门禁

- axum：迁移 + 总锁 + mod 注册（提交见 §六）；根仓台账 + CHANGELOG + 子仓指针。
- fmt / clippy / check 全 workspace 干净；docnum/eol 门禁 PASS（集成测试文件数 +1
  未触文档钉死数字）。
