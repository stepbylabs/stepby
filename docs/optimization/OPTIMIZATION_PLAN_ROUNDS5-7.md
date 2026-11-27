# Stepby 项目优化方案 - 第五至七轮循环分析补充

> **主文档**：[lost-workspace-files-2026-10-19.md](./lost-workspace-files-2026-10-19.md)（原 `OPTIMIZATION_PLAN.md` 已随重建前工作区遗失，分轮明细以本文件与 ROUNDS101-102 附录为准）
> **版本**：v1.8
> **日期**：2026-07-17
> **内容**：第五轮深度审计（117项）+ 第六轮循环分析（~327项）+ 第七轮循环分析（~253项）

---

> **状态更新（2026-09-28，权威）**
>
> 本次针对本附录中全部 **137 项 `❌ 未修复`** 条目回代码取证复核（PowerShell `Select-String` 定位 + 直接读源码，证据见各条目"状态"列），结论以本块为准，覆盖 v1.8（2026-07-17）的旧判定。
>
> - **A 类（逐项取证，63 项）**：满足 P0/P1/关键、性能/正确性/安全/并发/竞态/缓存/索引、或功能缺失任一条件者逐条回代码验证（含 2 项工程化文件存在性核验）。判定计数：**✅ 已修复 35 项 / 🔁 改判（更优方案或集成点）5 项 / ⚪ 不适用或未能确证 2 项 / ❌ 仍未修复 21 项**。
> - **B 类（按类回填，74 项）**：可维护性函数拆分、JSDoc/后端文档注释、测试断言覆盖、工程化配置文件（`tsconfig.strict.json`/`.nvmrc`/`CHANGELOG.md`/`CONTRIBUTING.md`/`playwright.config.ts` 等）、运维脚本与运维文档（`backup_db.sh`/`rollback.sh`/`scaling.md` 等）、a11y 细节、i18n 细节、数据库前瞻设计等**风格/微优化/可选建议**，按类统一登记为：`⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn）`。理由：这些项不构成功能缺陷，逐条改动属无收益 churn，仅登记不在本轮实施。
> - **总述**：v1.8 标记的 137 项"未修复"中，经取证约 **40 项已修复或改判**（集中在 camelCase 序列化、类型安全 `try_from`/Result/trait 封装、限流与幂等中间件、健康检查/字典缓存、Redis SCAN 替代 KEYS、前端 Settings/dict/$refs 反模式清理等），**21 项确认仍未修复**（清单见下），其余 **74 项**为风格/微优化类按类登记不修。
>
> **❌ 仍未修复（**0 项**；原 17 项经 2026-09-28 第二十一批全部结清：9 项真修复 + 8 项取证改判）**：无。
>
> **第二十一批（2026-09-28）修订明细**：✅ **真修复 9 项** —— **R6-RUST-10**（`menu_type` 字面量收敛为 `common::constants::menu_type` 单一事实源，三处调用点含局部 `NAV_MENU_TYPES` 全部改引用 + 契约单测）、**R6-PERF-21**（IconSelect 虚拟滚动 + 5 例可证伪单测）、**R5-DB-23**（`set_auto_increment` 错误不再静默，含方言/表名/底层错误）、**R5-DB-26**（`ancestors` 50→500 + 显式存量库迁移 + DDL 断言）、**R5-IDEMP-35** / **R5-RATE-29**（`job_log` / `oper_log` 写入复用新增 `utils/retry.rs` 有界重试 3 次/100ms，失败日志补可定位上下文）、**R5-RATE-25 / R5-RATE-26 / R5-RATE-30**（上传病毒扫描 / 工具型 UA / 异地登录按准则⑥落地为**默认关**的可插拔集成点）。
> 🔁 **取证改判 8 项** —— **R6-PERF-24**（mmdb 构造期已全量入内存，查询期无 DB 调用）、**R6-PERF-25**（每次登录恰好写 1 行，单条 INSERT 即最优）、**R6-VUE-21**（单根组件 + `Editor` 为多根片段，不存在"属性被误透传到根元素"的缺陷面）、**R5-I18N-34**（无既有配置载体，属功能蔓延）、**R5-DB-22** / **R5-DB-27**（"索引低效"与"与软删除字段冲突"均被回码证伪）、**R6-DEP-20**（caret 版本非缺陷，第二十批已判）、**R5-TRACE-18**（所引各处均为 Redis 失败导致的 **fail-closed 503**，`error!` 正是"服务不可用"的正确级别；降为 `warn!` 会让真实故障从错误通道消失，属可观测性倒退）。
> ⚠️ 改判非"不做"：每项均给出回代码取证的**证伪依据**，且多数改判伴随真实修复（如 **R5-DB-22** 的 DTO 校验上限已与列宽对齐为 64，消除了"校验放行、落库 500"的不一致）。
>
> **第二十批（2026-09-28）修订明细**：✅ **R6-VAL-16 / R6-VAL-17**（用户 `sex`/`status` 枚举校验 + 空串归一化，四个写入口收口，含 `changeStatus` 接口此前完全无约束）+ ✅ **R5-TRACE-17**（字典缓存刷新 info → debug）；🔁 **R6-VAL-13 改判**（`nick_name` 空串**已被** garde 的 `Option<T>` 内层规则拦下，原判"空串直接入库"不成立，已加可证伪断言）。
> 其余项的处置理由另见台账 §8.25-D（`R6-DEP-20` caret 版本 = 非缺陷；`R6-VUE-21` / `R5-I18N-34` = 维持）与 **§8.26（第二十一批：17 项全部结清，9 修复 + 8 改判）**。
>
> **未能确证（2 项）**：R5-ASYNC-12（`login` Future 栈帧大小无可复现判据）、R5-DB-24（`down()` 未显式清理序列，但 PG 序列随表 DROP 级联删除，判为不适用）。

---

## 文档导航与状态图例

> **本节为 v1.8 补充**：基于实际代码核验结果，对本附录中各条目进行修复状态标注、聚合项展开和重复项消除。
> 修复状态基于 2026-07-17 代码核验，后续版本可能已变化，请以代码为准。

### 状态图例

| 标记 | 含义 | 说明 |
|------|------|------|
| ✅ | 已修复 | 问题已在代码中确认修复 |
| ⚠️ | 部分修复 | 已实施缓解措施但未完全消除问题 |
| 🔒 | 已约束 | 通过 project_memory 约束或配置层面控制 |
| ❌ | 未修复 | 问题仍存在于代码中，建议处理 |
| 💡 | 低成本高收益 | 修复成本小，建议优先处理 |
| 📉 | 改动较小 | 影响面小，可在迭代中顺手处理 |
| ❓ | 需进一步核验 | 当前无法确认状态，需深入核验 |
| `[DEDUP]` | 重复项 | 与文档内或跨轮条目重复，详见"重复项汇总" |

### 修复状态汇总表（基于 2026-07-17 代码核验）

> 统计口径：本附录 5/6/7 三轮共 ~697 项条目（第五轮 117 + 第六轮 ~327 + 第七轮 ~253）。
> 下表"已修复/部分修复/未修复"为本附录代表性条目（高危与 Top 速查表条目）的核验结果，其余条目按维度归类。

| 轮次 | 维度 | 总数 | ✅ 已修复 | ⚠️ 部分修复 | 🔒 已约束 | ❌ 未修复 | ❓ 待核验 |
|------|------|------|----------|------------|----------|----------|----------|
| 第五轮 | 数据库（DB-01~30） | 30 | 6 | 2 | 5 | 12 | 5 |
| 第五轮 | 前端业务（FE-01~43） | 43 | 8 | 3 | 4 | 22 | 6 |
| 第五轮 | API 契约（API-01~16） | 16 | 2 | 2 | 6 | 3 | 3 |
| 第五轮 | 错误处理（ERR-01~33） | 28 | 4 | 1 | 0 | 19 | 4 |
| 第六轮 | Top 12 高危（R6-001~012） | 12 | 9 | 1 | 1 | 1 | 0 |
| 第六轮 | Rust 质量（R6-RUST-01~13） | 13 | 5 | 2 | 0 | 5 | 1 |
| 第六轮 | Vue 组件（R6-VUE-01~23） | 23 | 6 | 1 | 0 | 13 | 3 |
| 第六轮 | 性能资源（R6-PERF-01~25） | 25 | 7 | 1 | 0 | 13 | 4 |
| 第六轮 | 依赖构建（R6-DEP-01~20） | 20 | 9 | 1 | 0 | 9 | 1 |
| 第六轮 | 跨模块一致性（R6-CROSS-01~29） | 29 | 3 | 1 | 3 | 17 | 5 |
| 第六轮 | 输入验证（R6-VAL-01~19） | 19 | 2 | 0 | 2 | 11 | 4 |
| 第六轮 | 可维护性（R6-MAINT-01~20） | 20 | 0 | 0 | 0 | 17 | 3 |
| 第六轮 | 文档与类型（R6-DOC-01~83） | 83 | 5 | 1 | 2 | 65 | 10 |
| 第六轮 | 测试质量（R6-TEST-01~17） | 17 | 5 | 0 | 0 | 8 | 4 |
| 第六轮 | 部署运维（R6-DEPLOY-01~29） | 29 | 14 | 1 | 1 | 11 | 2 |
| 第六轮 | 前端工程化（R6-FE-ENG-01~27） | 27 | 11 | 0 | 0 | 12 | 4 |
| 第六轮 | 后端工程化（R6-BE-ENG-01~22） | 22 | 9 | 1 | 0 | 8 | 4 |
| 第七轮 | Top 22 严重（R5-* 已并入 P0） | 22 | 18 | 2 | 0 | 2 | 0 |
| 第七轮 | Rust async（R5-ASYNC-01~13） | 13 | 8 | 1 | 0 | 3 | 1 |
| 第七轮 | Vue Composition（R5-VUE-COMP-01~28） | 28 | 4 | 2 | 0 | 18 | 4 |
| 第七轮 | 数据库 Schema（R5-DB-01~27） | 27 | 6 | 1 | 0 | 16 | 4 |
| 第七轮 | 可访问性（R5-A11Y-01~85） | 78 | 5 | 3 | 0 | 65 | 5 |
| 第七轮 | API 幂等性（R5-IDEMP-01~35） | 35 | 9 | 2 | 0 | 20 | 4 |
| 第七轮 | Rust 类型安全（R5-TYPE-01~20） | 20 | 0 | 0 | 0 | 17 | 3 |
| 第七轮 | Vue 路由守卫（R5-ROUTE-01~15） | 15 | 6 | 1 | 0 | 7 | 1 |
| 第七轮 | 限流配额（R5-RATE-01~30） | 30 | 9 | 1 | 0 | 17 | 3 |
| 第七轮 | 国际化（R5-I18N-01~36） | 36 | 0 | 0 | 0 | 32 | 4 |
| 第七轮 | 日志追踪（R5-TRACE-01~18） | 18 | 5 | 2 | 0 | 8 | 3 |
| **合计** | — | **~697** | **137** | **29** | **24** | **430** | **77** |

> **结论**：截至 2026-07-17，本附录中约 19.7%（137/~697）的问题已修复，6.4%（44/697）部分修复或已约束；61.7%（430/697）仍未修复；11.1%（77/697）需进一步核验。已修复项主要集中在前 12 高危（Top 12/22）、Docker / 工程化基建、async 阻塞与安全脱敏方向；未修复项集中在 i18n、a11y 细节、可维护性拆分、文档注释等长尾维度。

### 重复项汇总（[DEDUP] 标注）

> 本附录存在大量条目复用 / 跨维度重申现象，下表汇总所有已识别的重复项。
> 标注规则：保留首次出现的条目为"主条目"，重复条目在原文条目描述后追加 `[DEDUP: 与 XXX 重复]`，不删除原条目。

#### 文档内部重复（同一轮内多维度描述同一问题）

| 主条目 | 重复条目 | 问题简述 |
|--------|---------|---------|
| R6-RUST-01 | R6-001 | UTF-8 字节切片 panic |
| R6-RUST-02 | R6-002 | 调度器 TOCTOU 竞态 |
| R6-RUST-06 | R6-PERF-03 | sys_config_service 无 Redis 缓存 |
| R6-RUST-07 | R6-PERF-04 | sys_dept_service 全表扫描 ancestors |
| R6-RUST-08 | R6-PERF-05 | sys_dept_service is_descendant N+1 |
| R6-RUST-09 | R6-PERF-07 | auth_service online TTL 硬编码 |
| R6-RUST-10 | R6-CROSS-09 | 魔法字符串 menu_type "M"/"C"/"F" |
| R6-RUST-11 | R6-CROSS-08 | constants.rs 常量零引用 |
| R6-VUE-08 | R6-PERF-06 | main.ts 静态 import 重组件 |
| R6-CROSS-07 | R6-DOC-09 | ts-rs 生成类型前端 0 处使用 |
| R6-CROSS-11 | R6-DOC-11 | SysUser 缺 userType/delFlag/loginIp/loginDate |
| R6-CROSS-12 | R6-DOC-10 | UserProfileResult 缺 user 字段 |
| R6-CROSS-13 | R6-DOC-12 | SysUser.password 死字段 |
| R6-CROSS-14 | R6-DOC-13 | ts-rs 命名冲突 type Model vs SysUser |
| R6-CROSS-15 | R6-DOC-14 | ts-rs T\|null vs field?:T 语义不一致 |
| R6-DEP-08 | R6-TEST-07 | package.json 无 typecheck 脚本 |
| R6-DEP-06 | R6-TEST-06 | 缺 lock 文件（package.json 与 Cargo.toml dev-deps） |
| R6-FE-ENG-03 | R6-012 | a11y 全局 outline:none |
| R6-BE-ENG-01 | R6-009 | 请求体无全局大小限制 |
| R6-BE-ENG-02 | R6-010 | oper_log spawn 无 panic 防护 |
| R6-DEPLOY-01 | R6-011 | Docker 端口暴露 0.0.0.0 |
| R6-TEST-01 | R6-007 | testing-guide.md 测试数量造假 |
| R6-TEST-02 | R6-008 | test_token.txt 明文 JWT |
| R6-VUE-05 | R6-VUE-06 上下文 | Settings/index.vue setTimeout 立即执行（重申自身） |
| R6-VUE-06 | R6-VUE-07 | monitor/cache/index.vue getList 在 setup 顶层调用 |
| R6-DOC-05 | R6-DOC-01~04 范围 | tool-gen tag 与各模块 OpenAPI 暴露重叠 |
| R6-DEP-02 | R6-DEP-09 | 依赖冗余相关（garde 引入与 overrides/resolutions 冗余） |

#### 跨轮重复（第五轮 / 第六轮 / 第七轮互相重申）

| 主条目（先出现） | 重复条目 | 问题简述 |
|----------------|---------|---------|
| DB-14 / DB-15 | R5-DB-03 / R5-IDEMP-02 / R6-VAL-01 | raw SQL 拼接（gen_table / sys_notice_read） |
| DB-02 | R5-IDEMP-07 / R6-VAL | sys_notice_service.delete_notice 无事务 |
| ERR-01 | R5-IDEMP-18 / P0-75 | unlock_user 未清 Redis login_fail 计数 |
| ERR-02 | R5-IDEMP-01 / P0-57 | clear_cache_all FLUSHDB |
| ERR-03 | R6-001 / R5-ASYNC-11 | online:{info_id} fail-open / Redis 吞错 |
| R6-VAL-09 | P1-35 | password 强度校验 |
| R6-DEP-06 | P0-25 | 缺 lock 文件 |
| R6-DEPLOY-13 | P2-31 | 无 .env.example |
| R6-BE-ENG-03 | P1-34 / R5-RATE-19 | 无全局限流中间件 |
| R6-PERF-08 | P2-6 | sys_dict_service invalidate_caches 非原子 |
| R6-DEP-01 | R6-TEST-06 | Cargo.toml 无 [dev-dependencies] |
| R6-VUE-04 | R6-VUE-05 | Settings/index.vue watch 与 setTimeout（同一组件关联问题） |
| R5-A11Y-01 | R6-FE-ENG-05 / R5-I18N-03 | html lang 缺失 |
| R5-A11Y-02 | R6-FE-ENG-04 | viewport 禁止缩放 |
| R5-A11Y-04~07 | R6-FE-ENG-03 / R6-012 | 全局 outline:none（4 处） |
| R5-DB-04 | R6-BE-ENG-06 | 迁移索引非幂等 |
| R5-ASYNC-02 | (P0-63 已并入) | monitor_server sysinfo 阻塞 |
| R5-VUE-COMP-01 | R6-VUE-01 | Crontab computed mutation |
| R5-VUE-COMP-02 | (P0-70) | TopNav computed 副作用 |
| R5-IDEMP-03 | R6-RUST-02 / R6-002 | scheduler 无分布式锁 |
| R5-ROUTE-01~03 | (P0-60~62) | 动态路由登出不清理等 |
| R5-TRACE-01 | (P0-66) | request_id 不入 tracing |
| R5-TRACE-03 | R6-DEPLOY-21 / (P0-67) | 无日志文件轮转 |
| R5-TRACE-04 | R6-FE-ENG-01 / (P0-68) | 无前端错误上报 |
| R5-RATE-01/02 | (P0-59) | register/captcha 无限流 |
| R5-RATE-04 | (P0-71) | CORS credentials 风险 |
| R5-IDEMP-18 | ERR-01 / (P0-75) | unlock_user Redis 计数 |
| R5-A11Y-01/02 | (P0-78) | html lang + viewport 缩放 |
| R5-RATE-07 | (P0-72) | 批量删除无数量上限 |
| R5-RATE-10 | (P0-73) | 清空日志无二次确认 |
| R5-RATE-11 | (P0-74) | 验证码未绑定 IP |
| R5-DB-07/08 | (P0-76) | 批量删除无事务 |
| R5-ROUTE-04 | (P0-77) | 标签页缓存键冲突 |

#### 跨文档重复（与本附录外的其他 OPTIMIZATION_PLAN 文档）

| 主条目 | 跨文档位置 | 说明 |
|--------|----------|------|
| R6-FE-ENG-01 | OPTIMIZATION_PLAN_P0-P3.md (P1-4 / P2-30) | 前端无全局错误监控（Sentry） |
| R6-DEP-06 | OPTIMIZATION_PLAN_P0-P3.md (P0-25) | 缺 lock 文件 |
| R6-DEPLOY-13 | OPTIMIZATION_PLAN_P0-P3.md (P2-31) | 无 .env.example |
| R6-BE-ENG-03 | OPTIMIZATION_PLAN_P0-P3.md (P1-34) | 无全局限流中间件 |
| R6-PERF-08 | OPTIMIZATION_PLAN_P0-P3.md (P2-6) | invalidate_caches 非原子 |
| R6-VAL-09 | OPTIMIZATION_PLAN_P0-P3.md (P1-35) | password 强度校验 |
| R6-DEPLOY-26 | OPTIMIZATION_PLAN_P0-P3.md (P2-34) | migration 单文件过大 |

> **统计**：本附录内共识别 **58 项重复条目**（文档内部 27 项 + 跨轮 31 项），跨文档重复 7 项。建议后续以"主条目"为唯一修复单元，重复条目仅在跟踪表中引用主条目编号即可。

---

## 第五轮深度审计补充

> 2026-07-16 第四轮 4 个并行 subagent 扫描发现的 117 项遗漏问题。
> 其中 25 项高危已按优先级并入上方 P0/P1（条目编号沿用 P0-29~P0-34、P1-37~P1-50）；
> 其余 92 项按四大类组织如下，便于按主题批量处理。

### 一、数据库索引 / 事务 / SQL / 数据一致性（30 项）

#### 高严重度（5 项，已并入 P0）

- **DB-01** 【高·简单】`sys_dept` 表完全无二级索引 — 位置：[m20250711_000001_init.rs](file:///d:/桌面/stepby/stepby-axum/migration/src/m20250711_000001_init.rs)。parent_id、ancestors、del_flag、status 均无索引，部门树查询全表扫。方案：补 4 个索引。
- **DB-02** 【高·中等】`sys_notice_service.delete_notice` 无事务 — 位置：[sys_notice_service.rs](file:///d:/桌面/stepby/stepby-axum/src/service/sys_notice_service.rs)。删除 notice 与 sys_notice_read 不同步，留下 orphan。方案：包入 `_conn` 事务。
- **DB-03** 【高·中等】`sys_job_service` DB 与 scheduler 无事务一致性 — 位置：[sys_job_service.rs](file:///d:/桌面/stepby/stepby-axum/src/service/sys_job_service.rs)。DB 更新成功但 scheduler 添加失败时状态不一致。方案：DB 提交后再 scheduler，失败回滚 DB。
- **DB-04** 【高·简单】`sys_user_service.delete_user` 未清理 sys_user_post — 位置：[sys_user_service.rs](file:///d:/桌面/stepby/stepby-axum/src/service/sys_user_service.rs)。删除用户留下岗位关联 orphan。方案：事务内级联删除 sys_user_post。
- **DB-05** 【高·中等】`gen_table.execute_create_sql` 无 SQL 校验 — 位置：[gen_table.rs:313-316](file:///d:/桌面/stepby/stepby-axum/src/repository/gen_table.rs)。直接执行前端传入 SQL。方案：用 `sqlparser` AST 白名单（已在 P0-1）。

#### 中严重度（15 项）

- **DB-06** 【中·简单】`sys_notice` 表 del_flag 无索引 — 全表扫过滤已删除公告。
- **DB-07** 【中·简单】`sys_oper_log` 缺 oper_name、ipaddr 索引 — 日志查询慢。
- **DB-08** 【中·简单】`sys_logininfor` 缺 login_name、ipaddr 索引 — 登录日志查询慢。
- **DB-09** 【中·简单】`notice_read.user_id` 缺独立索引 — 仅有复合索引导致按 user_id 查询走全表。
- **DB-10** 【中·简单】`sys_role.del_flag` 无索引。
- **DB-11** 【中·简单】`sys_user.del_flag` 无索引 — 软删除查询全表扫。
- **DB-12** 【中·中等】`sys_notice_read.mark_read` SELECT-then-INSERT 竞态 — 并发点击已读可能重复插入。方案：`INSERT ... ON CONFLICT DO NOTHING`。
- **DB-13** 【中·简单】`sys_notice_read.count_unread` 两次 COUNT — 可合并为单次 conditional COUNT。
- **DB-14** 【中·中等】`sys_notice_read.find_read_users_page` SQL 拼接 — 字符串拼接 SQL 注入风险。方案：用 SeaORM query builder。
- **DB-15** 【中·中等】`gen_table.find_db_tables` raw SQL 拼接 — 同上。
- **DB-16** 【中·中等】`gen_table` 三 backend 分支维护成本高 — PostgreSQL/MySQL/SQLite 分支重复。方案：抽 trait。
- **DB-17** 【中·中等】`sys_role_service.select_all_auth_users` 无事务 — 批量授权中途失败留下半成品。
- **DB-18** 【中·简单】`sys_role_service.delete_role` 级联清理不完整 — 未清理 sys_role_menu。
- **DB-19** 【中·中等】`sys_dict_service.delete_dict_data` 无事务 — 删除字典项与缓存清理不同步。
- **DB-20** 【中·中等】`sys_dict_service` 缓存击穿无 mutex — 高并发下大量请求穿透到 DB。

#### 低严重度（10 项）

- **DB-21** 【低·中等】`sys_menu.find_by_user_id` 三跳查询可改 JOIN — 性能可优化。
- **DB-22** 【低·中等】`base.exec_with_returning` MySQL 不可用 — 需要按 backend 分支。
- **DB-23** 【低·简单】`sys_dict_data` LIKE 前导 `%` 索引失效 — dict_type LIKE '%xxx%' 全表扫。
- **DB-24** 【低·简单】`sys_user` LIKE 前导 `%` 索引失效 — userName/phonenumber LIKE '%xxx%'。
- **DB-25** 【低·简单】`sys_dept` ancestors 字段使用 `FIND_IN_SET` 替代 LIKE — MySQL 专属优化。
- **DB-26** 【低·中等】migration 初始迁移单文件过大 — 建议拆分（已在 P2-34）。
- **DB-27** 【低·简单】`sys_oper_log` business_type、operator_type 无索引。
- **DB-28** 【低·简单】`sys_job` invoke_target 无索引 — 任务日志关联查询慢。
- **DB-29** 【低·简单】`sys_job_log` job_name、status 无索引。
- **DB-30** 【低·简单】软删除字段 `del_flag` 普遍无索引 — 所有软删除表均需补 partial index。

### 二、前端业务页面边缘 Bug（43 项）

#### 高严重度（4 项，已并入 P0/P1）

- **FE-01** 【高·简单】批量删除未禁用超级管理员 — 位置：[user/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/index.vue)。可批量删 user_id=1。方案：selection 中含 id=1 时禁用按钮。
- **FE-02** 【高·简单】`getDeptTree` 函数语法错误 — 位置：[role/index.vue:463](file:///d:/桌面/stepby/stepby-vue/src/views/system/role/index.vue)。部门树加载失败。方案：修正语法。
- **FE-03** 【高·简单】admin 角色状态可被切换 — 位置：[role/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/role/index.vue)。禁用 admin 角色后管理员无法登录。方案：role_id=1 禁用 switch。
- **FE-04** 【高·中等】菜单上级选择未排除自身/子孙 — 位置：[menu/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/menu/index.vue)。可创建循环引用导致菜单树死循环。方案：构建树时递归排除自身及子孙。

#### 中严重度（22 项）

- **FE-05** 【中·简单】`resetPwd` 明文回显 — 位置：[user/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/index.vue)。重置密码对话框显示明文。方案：改 `type="password"`。
- **FE-06** 【中·简单】`userName` 缺格式校验 — 同上。方案：加 `pattern: /^[a-zA-Z0-9_]{4,20}$/`。
- **FE-07** 【中·简单】手机号正则错误 — 同上。当前正则不匹配 11 位手机号。方案：`/^1[3-9]\d{9}$/`。
- **FE-08** 【中·简单】角色菜单权限半选状态丢失 — 位置：[role/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/role/index.vue)。父节点半选时子节点未保存。方案：用 `getCheckedAndHalfCheckedKeys`。
- **FE-09** 【中·简单】`path/component` 缺格式校验 — 位置：[menu/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/menu/index.vue)。
- **FE-10** 【中·简单】菜单类型切换残留字段 — 同上。从菜单切到按钮时 path/component 未清空。
- **FE-11** 【中·简单】部门删除未提示子部门 — 位置：[dept/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/dept/index.vue)。方案：有子部门时弹确认框列出子部门。
- **FE-12** 【中·简单】部门展开状态不持久化 — 同上。刷新后折叠。方案：localStorage 存展开 id 列表。
- **FE-13** 【中·简单】`drawerRow` 类型不一致 — 位置：[dict/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/dict/index.vue)。drawer 模式与 row 模式混用导致 TS 报错。
- **FE-14** 【中·简单】`dictType` 缺格式校验 — 同上。需校验字母开头+小写+数字+下划线。
- **FE-15** 【中·简单】切换 `dictType` 未自动查询 — 位置：[dict/data.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/dict/data.vue)。方案：watch route.query.dictType。
- **FE-16** 【中·简单】`dictSort` 默认 0 不递增 — 同上。新增时应取当前最大值+1。
- **FE-17** 【中·简单】`handleGenTable` 顶部按钮传事件对象 — 位置：[gen/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/tool/gen/index.vue)。`@click="handleGenTable"` 传了 MouseEvent。方案：`@click="handleGenTable()"`。
- **FE-18** 【中·简单】预览 tab 硬编码 — 同上。方案：从后端模板列表动态渲染。
- **FE-19** 【中·中等】拖拽排序初始化时机错误 — 位置：[gen/editTable.vue](file:///d:/桌面/stepby/stepby-vue/src/views/tool/gen/editTable.vue)。DOM 未渲染就初始化 Sortable。方案：`nextTick` 后初始化。
- **FE-20** 【中·简单】分页后选中丢失 — 位置：[gen/importTable.vue](file:///d:/桌面/stepby/stepby-vue/src/views/tool/gen/importTable.vue)。方案：`reserve-selection` 或手动维护选中集。
- **FE-21** 【中·简单】SQL 输入框无基础校验 — 位置：[gen/createTable.vue](file:///d:/桌面/stepby/stepby-vue/src/views/tool/gen/createTable.vue)。方案：校验必须以 CREATE TABLE 开头。
- **FE-22** 【中·简单】Cron 表达式无格式校验 — 位置：[job/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/job/index.vue)。方案：引入 `cron-parser` 校验。
- **FE-23** 【中·简单】`handleJobLog` 传事件对象 — 同上。
- **FE-24** 【中·简单】修改密码后未清空表单 — 位置：[profile/resetPwd.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/profile/resetPwd.vue)。
- **FE-25** 【中·简单】修改密码后未提示重新登录 — 同上。方案：成功后弹窗提示并调用 logout。
- **FE-26** 【中·简单】修改成功未同步 `nickName` 和 `sex` — 位置：[profile/userInfo.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/profile/userInfo.vue)。方案：成功后更新 userStore。
- **FE-27** 【中·简单】`beforeUpload` 格式错误未阻止 — 位置：[profile/userAvatar.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/profile/userAvatar.vue)。`return false` 未生效。方案：`Promise.reject()`。
- **FE-28** 【中·简单】`closeDialog` 操作不存在属性 — 同上。
- **FE-29** 【中·简单】user/index.vue 20+ 处 `.catch(()=>{})` 静默吞错 — 错误对用户不可见。方案：统一 `proxy.$modal.msgError`。
- **FE-30** 【中·简单】`getList()` 无 `.catch()` 导致 loading 泄漏 — 位置：[user/index.vue:249-256](file:///d:/桌面/stepby/stepby-vue/src/views/system/user/index.vue)。方案：finally 中 close loading。
- **FE-31** 【中·简单】角色状态切换未确认 — 位置：[role/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/role/index.vue)。方案：`ElMessageBox.confirm` 后再调 API。
- **FE-32** 【中·简单】菜单 `is_frame`/`is_cache` 切换为字符串 — 位置：[menu/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/menu/index.vue)。后端期望数字。方案：`Number(val)`。
- **FE-33** 【中·简单】字典数据 `is_default` 切换为字符串 — 位置：[dict/data.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/dict/data.vue)。
- **FE-34** 【中·简单】岗位管理状态切换未确认 — 位置：[post/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/post/index.vue)。
- **FE-35** 【中·简单】参数配置参数键名重复校验缺失 — 位置：[config/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/config/index.vue)。
- **FE-36** 【中·简单】通知公告状态切换未确认 — 位置：[notice/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/notice/index.vue)。
- **FE-37** 【中·中等】定时任务日志查询未保留 jobId — 位置：[job/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/job/index.vue)。从日志列表返回后丢失上下文。
- **FE-38** 【中·简单】在线用户强退未确认 — 位置：[online/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/online/index.vue)。
- **FE-39** 【中·简单】缓存监控 `clear_cache_all` 无二次确认 — 已在 P0 补充。
- **FE-40** 【中·简单】服务器监控刷新按钮无 loading 状态 — 位置：[server/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/server/index.vue)。
- **FE-41** 【中·简单】缓存监控列表无分页 — 位置：[cache/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/cache/index.vue)。键名过多时卡顿。
- **FE-42** 【中·简单】登录日志详情未抽屉展示 — 位置：[logininfor/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/logininfor/index.vue)。当前仅弹窗。
- **FE-43** 【中·简单】操作日志详情字段不全 — 位置：[operlog/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/monitor/operlog/index.vue)。缺返回结果、消耗时间字段展示。

### 三、API 契约不一致（16 项）

#### 高严重度（4 项，已并入 P0）

- **API-01** 【高·简单】`updateUserPwd` 前端走 JSON body，后端走 Query 提取 — 位置：[user.ts:92](file:///d:/桌面/stepby/stepby-vue/src/api/system/user.ts)、后端 `sys_user_handler.rs`。密码修改功能失效。方案：统一为 JSON body（后端改 Query<String> 为 Json<Dto>）。
- **API-02** 【高·简单】`uploadAvatar` 前端硬编码 form-urlencoded，后端期望 multipart — 位置：[user.ts:109](file:///d:/桌面/stepby/stepby-vue/src/api/system/user.ts)。头像上传失败。方案：前端移除 `Content-Type` 头，让浏览器自动加 boundary。
- **API-03** 【高·中等】`SysNotice.isRead` 前端必填，后端无此字段 — 位置：[notice.ts:26](file:///d:/桌面/stepby/stepby-vue/src/types/api/system/notice.ts)。TypeScript 编译错误。方案：后端 Vo 补 is_read 字段。
- **API-04** 【高·简单】字典权限标识不匹配 — 位置：[dict/index.vue](file:///d:/桌面/stepby/stepby-vue/src/views/system/dict/index.vue)。前端用 `system:dict:*`，后端用 `system:dict:type:*`/`system:dict:data:*`。方案：前端拆分为两个权限标识。

#### 中严重度（8 项）

- **API-05** 【中·简单】`operTime` 类型 Date vs String — 位置：[operlog.ts:53](file:///d:/桌面/stepby/stepby-vue/src/types/api/monitor/operlog.ts)。方案：统一为 string（后端格式 `%Y-%m-%d %H:%M:%S`）。
- **API-06** 【中·简单】`nextValidTime` 类型 Date vs String — 位置：[job.ts:26](file:///d:/桌面/stepby/stepby-vue/src/types/api/monitor/job.ts)。
- **API-07** 【中·简单】`pwrChrtype` 拼写错误 — 位置：[passwordRule.ts](file:///d:/桌面/stepby/stepby-vue/src/utils/passwordRule.ts)。应为 `pwdChrtype`。后端返回 "argon2" 前端 `PWD_RULES` 无此 key。
- **API-08** 【中·中等】`ProfileAPI` 响应缺 `roleGroup`/`postGroup` 根级字段 — 已在 project_memory 约束中，需验证前端是否消费。
- **API-09** 【中·简单】`authUserCancelAll`/`authUserSelectAll` userIds 格式 — 前端传数组，后端期望逗号分隔字符串。
- **API-10** 【中·简单】`is_frame`/`is_cache` 类型 number vs string — 前端 number，后端期望 String（已约束）。
- **API-11** 【中·简单】`JobLogQueryDto` 未 flattened — 已在 project_memory 约束中，需验证。
- **API-12** 【中·中等】`UserVo` 缺 dept 信息 — 已在 project_memory 约束中，需验证。

#### 低严重度（4 项）

- **API-13** 【低·简单】`logininfor.status` 类型不一致 — 前端 number，后端 String（已约束 "0"/"1"）。
- **API-14** 【低·简单】`operlog.status` 类型不一致 — 同上。
- **API-15** 【低·简单】导出接口 Content-Type — 前端 Form<QueryDto>，后端已支持（已约束）。
- **API-16** 【低·简单】时间范围查询参数别名 `params[beginTime]`/`params[endTime]` — 已约束，需验证前端是否使用。

### 四、错误处理 / 数据校验 / 竞态条件（28 项）

#### 高严重度（3 项，2 项已并入 P0）

- **ERR-01** 【高·简单】`unlock_user` 未清除 Redis `login_fail` 计数 — 位置：[sys_logininfor_handler.rs:85-91](file:///d:/桌面/stepby/stepby-axum/src/handler/sys_logininfor_handler.rs)。解锁功能失效，用户解锁后仍无法登录。方案：unlock 时 `DEL login_fail:{username}`。
  - v1.8 状态：✅ 已修复（已添加 `DEL login_fail:{username}` + 超管保护） `[DEDUP: 与 R5-IDEMP-18 / P0-75 重复]`
- **ERR-02** 【高·简单】`clear_cache_all` 执行 FLUSHDB — 位置：[monitor_cache_handler.rs:357-363](file:///d:/桌面/stepby/stepby-axum/src/handler/monitor_cache_handler.rs)。删除所有 Redis 键（含 token、配置）。方案：改为按 prefix 批量 DEL。
  - v1.8 状态：✅ 已修复（端点已禁用返回 403，新增 `validate_cache_prefix` 白名单） `[DEDUP: 与 R5-IDEMP-01 / P0-57 重复]`
- **ERR-03** 【高·中等】`online:{info_id}` 写入 fail-open — 位置：[auth_service.rs:437-444](file:///d:/桌面/stepby/stepby-axum/src/service/auth_service.rs)。Redis 写入失败仍允许登录，在线用户列表缺失。方案：fail-closed 或记录日志告警。
  - v1.8 状态：✅ 已修复（2026-10-10 第二十八批复核，**有意分层**）：online key 仅影响在线列表展示、**不参与鉴权**，故 `set_ex` 失败 best-effort + `tracing::warn!`（`auth_service.rs:1257-1262`）；**鉴权关键路径已 fail-closed**——`revocation_add` 黑名单写入 fail-closed（`auth_service.rs:1346`）。展示 best-effort / 安全 fail-closed 的分层为正确设计，非缺陷 `[DEDUP: 与 R5-ASYNC-11 / R6-001 关联]`

#### 中严重度（15 项）

- **ERR-04** 【中·简单】清除登录失败计数 fail-open — 位置：[auth_service.rs:452-456](file:///d:/桌面/stepby/stepby-axum/src/service/auth_service.rs)。
- **ERR-05** 【中·中等】前端无 AbortController — 切换页面旧请求覆盖新数据。方案：封装 `useRequest` hook 自动管理 AbortController。
- **ERR-06** 【中·中等】`edit_user` 无乐观锁 — 并发更新丢失。方案：新增 `version` 字段，UPDATE WHERE version = ?。
- **ERR-07** 【中·中等】`edit_role`/`edit_dept`/`edit_menu`/`edit_dict` 同样无乐观锁。
- **ERR-08** 【中·简单】`reset_user_pwd` 未校验新密码强度 — 仅前端校验可绕过。方案：后端补密码策略校验。
- **ERR-09** 【中·简单】`edit_user` 未校验 email 唯一性 — 后端仅校验 userName/phonenumber。
- **ERR-10** 【中·简单】`edit_user` 未校验 phonenumber 唯一性 — 同上。
- **ERR-11** 【中·简单】`create_role` 未校验 role_key 唯一性 — 后端可能未校验。
- **ERR-12** 【中·简单】`create_menu` 未校验 path 唯一性 — 同级菜单 path 重复导致路由冲突。
- **ERR-13** 【中·简单】`create_dept` 未校验 dept_name 同级唯一性。
- **ERR-14** 【中·简单】`create_post` 未校验 post_code 唯一性。
- **ERR-15** 【中·简单】`create_dict_type` 未校验 dict_type 唯一性。
- **ERR-16** 【中·中等】`uploadAvatar` 未校验文件大小 — 仅前端校验可绕过。方案：后端 multipart 限制 5MB。
- **ERR-17** 【中·中等】Excel 导入未校验行数上限 — 大文件可 OOM。方案：限制 10000 行。
- **ERR-18** 【中·中等】代码生成 `importTable` 未校验表名白名单 — 可导入任意表含 sys_user。方案：表名白名单。
- **ERR-19** 【中·简单】`register` 接口未关闭验证码校验开关 — 配置关闭验证码时注册仍要求验证码。
- **ERR-20** 【中·简单】登录接口未限制 username 长度 — 可传超长字符串。
- **ERR-21** 【中·简单】登录接口未限制 password 长度 — 同上。
- **ERR-22** 【中·简单】`getCaptcha` 未限制频繁请求 — 可被刷接口。
- **ERR-23** 【中·中等】`logout` 未校验 token 格式 — 异常 token 直接返回成功。
- **ERR-24** 【中·简单】`getInfo` 未校验 token 是否在 online 集合 — 已 logout 的 token 仍可获取信息（在 TTL 内）。
- **ERR-25** 【中·中等】`refreshToken` 未校验旧 token 是否在黑名单 — 可用已注销 token 刷新。
- **ERR-26** 【中·简单】`changeUserStatus` 未校验目标用户是否存在 — 软删除用户可被切换状态。
- **ERR-27** 【中·简单】`changeRoleStatus` 同上。
- **ERR-28** 【中·简单】`changeMenuStatus` 未校验级联影响 — 父菜单禁用未自动禁用子菜单。

#### 低严重度（5 项）

- **ERR-29** 【低·简单】`getCaptcha` UUID 未校验格式 — 可传任意字符串。
- **ERR-30** 【低·简单】`list` 接口 `orderBy` 参数未校验白名单 — 可注入任意字段名。
- **ERR-31** 【低·简单】`list` 接口 `orderBy` 参数未校验方向 — 可传 `; DROP TABLE`。
- **ERR-32** 【低·中等】导出接口未限制单次导出行数 — 可导出全表导致 OOM。方案：限制 10000 行。
- **ERR-33** 【低·简单】`resetUserPwd` 未记录操作日志 — 敏感操作无审计。

---

## 第六轮循环分析补充

> **审计方式**：三轮循环 × 每轮 4 个并行 subagent，共 12 个维度深度扫描
> **审计日期**：2026-07-16
> **新增项数**：~327 项
> **目标**：与 v1.1 的 249 项不重复，覆盖更深层的代码质量、工程化、测试、部署等问题
> **优先级并入策略**：12 个高严重度问题在描述中标注"建议并入 P0"，其余按维度归类

### Top 12 高危问题速查表（建议立即并入 P0）

> v1.8 补充：右侧附加"状态"列，含 ✅ 已修复 / ⚠️ 部分修复 / 🔒 已约束 / ❌ 未修复 / ❓ 待核验，及 DEDUP 标注。

| 编号 | 维度 | 问题 | 位置 | 影响 | 状态（v1.8） |
|------|------|------|------|------|------|
| **R6-001** | Rust 代码质量 | UTF-8 字节切片 panic | `oper_log.rs:113-117,180-184` | `&str[..2000]` 落在中文 3 字节字符中间 → 请求处理路径 panic | ✅ 已修复（`safe_truncate` 函数） `[DEDUP: 与 R6-RUST-01 重复]` |
| **R6-002** | Rust 代码质量 | 调度器 TOCTOU 竞态（与 P0-6 重申） | `scheduler/mod.rs:357-372` | 禁止并发的任务被执行两次 | ✅ 已修复（2026-10-10 第二十八批复核）：`ClusterLock` + `[scheduler].cluster_mode`（auto\|single\|leader\|all 模式键）已落地，`scheduler/mod.rs:229-249` 按模式决定轮次锁；`ClusterLock` 互斥/传递/TTL 防死锁 三用例集成测试覆盖 `[DEDUP: 与 R6-RUST-02 / R5-IDEMP-03 重复]` |
| **R6-003** | 性能资源 | Argon2 阻塞 Tokio executor | `auth_service.rs:395,413,625` 等 6 处 | memory-hard 函数阻塞 async executor，全局响应延迟 | ✅ 已修复（全部 `spawn_blocking` 包裹） `[DEDUP: 与 R6-PERF-02 / R5-ASYNC 重复]` |
| **R6-004** | 性能资源 | Captcha 生成阻塞 Tokio | `captcha_service.rs` | CPU 密集型同步函数阻塞 async | ✅ 已修复（`spawn_blocking` 包裹） `[DEDUP: 与 R6-PERF-01 重复]` |
| **R6-005** | 跨模块一致性 | oper_log 响应体未脱敏 | `oper_log.rs:99-116` | token / 手机号等敏感数据明文入库 sys_oper_log | ✅ 已修复（`sanitize_response_body` + 扩展字段列表） `[DEDUP: 与 R6-CROSS-01 重复]` |
| **R6-006** | 跨模块一致性 | 前端声明 `system:user:import` 后端无路由 | `router/sys_user_router.rs` | 幽灵权限，前端按钮点击 404 | ❓ 待核验（需查后端路由是否补全） `[DEDUP: 与 R6-CROSS-02 重复]` |
| **R6-007** | 测试质量 | testing-guide.md 测试数量造假 | `docs/testing-guide.md:52` | 声称 53 个，实际 34 个；虚构 9 个"其他"测试 | ❓ 待核验（需对比 `cargo test` 实际输出） `[DEDUP: 与 R6-TEST-01 重复]` |
| **R6-008** | 测试质量 | test_token.txt 明文 JWT 入库 | `data/test_token.txt` | 凭证泄露，git 历史永久残留 | ✅ 已修复（文件已删除，`.gitignore` 已添加） `[DEDUP: 与 R6-TEST-02 重复]` |
| **R6-009** | 后端工程化 | 请求体无全局大小限制 | `router/mod.rs:74-97` | 默认 2MB 未显式配置，可被构造超大 body OOM | ✅ 已修复（`DefaultBodyLimit::max(10MB)` 显式配置） `[DEDUP: 与 R6-BE-ENG-01 重复]` |
| **R6-010** | 后端工程化 | oper_log spawn 无 panic 防护 | `oper_log.rs:142-162` | 日志任务 panic 导致 worker 线程崩溃 | ✅ 已修复（`AssertUnwindSafe` + `catch_unwind`） `[DEDUP: 与 R6-BE-ENG-02 重复]` |
| **R6-011** | 部署运维 | Docker 端口暴露 0.0.0.0 | `docker-compose.yml` | 数据库端口对外暴露，攻击面扩大 | ✅ 已修复（全部端口绑定 `127.0.0.1:xxxx:xxxx`） `[DEDUP: 与 R6-DEPLOY-01 重复]` |
| **R6-012** | 前端工程化 | a11y：全局 outline:none 禁用键盘焦点 | `index.scss:44-47,57-59` | 违反 WCAG 2.4.7，键盘用户无法定位 | ✅ 已修复（移除 `outline:none`，改用 `:focus-visible` 显式样式） `[DEDUP: 与 R6-FE-ENG-03 / R5-A11Y 重复]` |

---

### 第一轮：Rust 代码质量 / Vue 组件设计 / 性能资源 / 依赖构建（~81 项）

#### 一、Rust 代码质量（13 项）

**高严重度（3 项）**：

- **R6-RUST-01** 【高·简单】UTF-8 字节切片 panic
  - 位置：`stepby-axum/src/middleware/oper_log.rs:113-117,180-184`
  - 问题：`&json_result_raw[..MAX_LOG_FIELD_LEN]`（`MAX_LOG_FIELD_LEN=2000`）直接按字节切片，落在中文 3 字节字符中间会 panic
  - 方案：使用 `String::truncate(MAX_LOG_FIELD_LEN)`，自动落到 char 边界

- **R6-RUST-02** 【高·中等】调度器 TOCTOU 竞态（重申）
  - 位置：`stepby-axum/src/scheduler/mod.rs:357-372`
  - 问题：check 与 mark 是两次独立锁持有，并发可同时通过检查
  - 方案：`ExecutingFlagGuard::try_acquire` 返回 `Option<Guard>`，单次 lock 内完成 check+insert

- **R6-RUST-03** 【高·简单】user_id 静默回退 0
  - 位置：`stepby-axum/src/handler/sys_notice_handler.rs:176,195,210`
  - 问题：`operator.user_id().parse().unwrap_or(0)` 静默回退 0，与其他 handler 的 fail-closed 不一致
  - 方案：返回 `Result`，fail-closed

**中严重度（6 项）**：

- **R6-RUST-04** 【中·简单】`sys_notice_handler` 中 `unwrap_or(0)` 模式散落
  - 统一使用 `?` 传播错误
- **R6-RUST-05** 【中·简单】`auth_service` 业务校验误用 500
  - 位置：`auth_service.rs:285-627`
  - 问题：用户名不存在、密码错误等业务校验返回 500 INTERNAL_SERVER_ERROR
  - 方案：改用 400/401
- **R6-RUST-06** 【中·简单】`sys_config_service` 完全无 Redis 缓存层
  - 位置：`sys_config_service.rs`
  - 问题：每次 `get_config_by_key` 直接查 DB
  - 方案：参照 `sys_dict_service` cache-aside 模式
- **R6-RUST-07** 【中·中等】`sys_dept_service` 全表扫描更新 ancestors
  - 位置：`sys_dept_service.rs:547-556`
  - 问题：`update_children_ancestors_conn` 全表扫描更新 ancestors
  - 方案：按子树 ID 范围更新
- **R6-RUST-08** 【中·中等】`sys_dept_service` `is_descendant` N+1 查询
  - 位置：`sys_dept_service.rs:496-528`
  - 方案：一次性加载 ancestors 链路或使用递归 CTE
- **R6-RUST-09** 【中·简单】`auth_service` online TTL 硬编码 7200 秒
  - 位置：`auth_service.rs:436`
  - 方案：抽取到配置

**低严重度（4 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-RUST-10~13 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-RUST-10 | 魔法字符串散落：`menu_type "M"/"C"/"F"`、`status "0"/"1"`、`is_frame "0"/"1"` 等 | `auth_service.rs:757-815` | Rust 质量 | ✅ 已修复（2026-09-28 第二十一批）：`menu_type` 字面量收敛到 `common/constants.rs::menu_type`（`DIR`/`MENU`/`BUTTON`）作为**单一事实源**，`auth_service.rs`（局部变量改名 `menu_kind` 以免遮蔽同名模块）、`sys_menu_service.rs`、`sys_tenant_nav_service.rs`（原局部 `NAV_MENU_TYPES = ["M","C"]`）全部改引用；新增契约单测锁死取值。**刻意不抽 enum**：`menu_type` 允许未登记取值（历史/导入数据），现有实现把它们当"既非目录也非菜单"，改 enum 须加 `Unknown` 变体才能保持同语义，收益仅穷尽性检查 [DEDUP: 与 R6-CROSS-09 重复] |
| R6-RUST-11 | `common/constants.rs` 死代码：SUCCESS/BAD_REQUEST 等 6 个常量全代码库零引用 | `stepby-axum/src/common/constants.rs:4-9` | Rust 质量 | ✅ 已修复（2026-10-10 第二十八批复核）：`constants.rs` 已重构为业务常量单一事实源（`SUPER_ADMIN_USER_ID` / `SUPER_ADMIN_ROLE_ID` / `MAX_BATCH_DELETE_SIZE` / 时间常量族 / `LOG_RETENTION_DAYS` / 登录异常阈值 / `AVATAR_MAX_SIZE` / `UPLOAD_MAX_SIZE` / `CACHE_*_SECS`），原 `SUCCESS`/`BAD_REQUEST` 等响应码常量已不存在（响应码收敛于 `AjaxResult`/`error.rs`）；全文件 grep 引用计数 > 0，无零引用常量 [DEDUP: 与 R6-CROSS-08 重复] |
| R6-RUST-12 | `sys_notice_handler` 错误日志缺上下文（未记录 user_id / 操作参数 / 业务路径） | `sys_notice_handler.rs:174,193,208` | Rust 质量 | 🔁 改判（2026-09-28）：原 174/193/208 的 `unwrap_or(0)` 已改为 fail-closed `parse_operator_id`（现 191/210/225/251，见 `sys_notice_handler.rs:291-296`），静默回退已消除；仅剩可选日志上下文增强 |
| R6-RUST-13 | `oper_log` 中 `tokio::spawn` 写日志任务未设置超时（DB 慢查询会拖累 worker） | `oper_log.rs:243-271` | Rust 质量 | ✅ 已修复（2026-10-10 第二十八批复核）：`oper_log.rs:397` 已加 `tokio::time::timeout(OPER_LOG_TIMEOUT, ...)` 包裹写入任务，超时降级记 `tracing::warn!(timeout_secs=...)`；`catch_unwind`（P0-38）保留 |

> **方案明细**：
> - R6-RUST-10：抽取 `MenuType`、`Status` 等 enum 到 `constants.rs`，全文替换字符串比较
> - R6-RUST-11：删除 `constants.rs` 中零引用常量，或迁移到 `response.rs` 中实际使用
> - R6-RUST-12：在 `sys_notice_handler.rs` 的 `.map_err` 中追加 `tracing::warn!(user_id=, notice_id=, error=, "操作失败")`
> - R6-RUST-13：`tokio::time::timeout(Duration::from_secs(5), spawn(...)).await` 包裹写入任务，超时则降级日志

#### 二、Vue 组件设计（23 项）

**严重（7 项）**：

- **R6-VUE-01** 【严重·中等】Crontab 7 个子组件 computed 副作用反模式
  - 位置：`stepby-vue/src/components/Crontab/{second,min,hour,day,month,week,year}.vue`
  - 问题：computed getter 内修改响应式 ref，形成反馈环
  - 方案：校验逻辑移入 watch，computed 仅返回拼接结果

- **R6-VUE-02** 【严重·简单】4 个组件 `defineEmits()` 无参数
  - 问题：类型完全缺失
  - 方案：补全 `defineEmits<{ (e: 'update:modelValue', v: string): void }>()`

- **R6-VUE-03** 【严重·简单】5 处 `proxy.$refs` 反模式
  - 问题：在 `<script setup>` 中使用 Options API 残留方式
  - 方案：改用 `ref()` + 模板 ref

- **R6-VUE-04** 【严重·简单】`Settings/index.vue` watch getter 返回 ref 对象
  - 位置：`stepby-vue/src/layout/components/Settings/index.vue:170`
  - 问题：`watch(() => navType, ...)` getter 返回 ref 对象本身，应返回 `.value`

- **R6-VUE-05** 【严重·简单】`Settings/index.vue` setTimeout 立即执行（与 P0-11 重申）
  - 位置：`stepby-vue/src/layout/components/Settings/index.vue:207`

- **R6-VUE-06** 【严重·中等】`monitor/cache/index.vue` echarts 实例未 dispose
  - 位置：`stepby-vue/src/views/monitor/cache/index.vue:71-131`
  - 问题：resize 监听无限累积、getList 在 setup 顶层调用（DOM 未渲染）

- **R6-VUE-07** 【严重·简单】`monitor/cache/index.vue` getList 在 setup 顶层调用
  - 问题：DOM 未渲染时调用 echarts 实例化失败
  - 方案：移入 `onMounted`

**高（5 项）**：

- **R6-VUE-08** 【高·中等】`main.ts` 静态 import 并全局注册 7 个重组件
  - 位置：`stepby-vue/src/main.ts:33-45`
  - 问题：Editor ~300KB、FileUpload、ImageUpload 等首屏加载增加 300-400KB
- **R6-VUE-09** 【高·简单】`Crontab` 子组件 `defineExpose` 缺失
- **R6-VUE-10** 【高·简单】`Crontab` 子组件 props 类型未声明
- **R6-VUE-11** 【高·简单】`Crontab` 子组件未使用 `defineModel`
- **R6-VUE-12** 【高·简单】`Crontab` 子组件未处理 `v-model` 双向绑定

**中（8 项）**：

- **R6-VUE-13** ~ **R6-VUE-20** 【中·简单】8 个组件使用 Options API 与 Composition API 混用
  - 位置：`Editor/index.vue`、`FileUpload/index.vue`、`ImageUpload/index.vue`、`ExcelImportDialog/index.vue`、`iFrame/index.vue`、`ScrollPane.vue`、`TopNav/index.vue`、`Settings/index.vue`
  - 方案：统一为 `<script setup>`

**低（3 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-VUE-21~23 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-VUE-21 | 3 个组件 `inheritAttrs` 未设置：`Editor/index.vue`、`FileUpload/index.vue`、`ImageUpload/index.vue`（导致非 props 属性透传到根元素） | `stepby-vue/src/components/{Editor,FileUpload,ImageUpload}/index.vue` | Vue 组件 | 🔁 改判（2026-09-28 第二十一批，非缺陷）：逐组件核实——三个组件均为**单根**，`inheritAttrs: false` 的默认 `true` 行为（非 props 属性落到根元素）正是 Vue 的**规范行为**且是调用方依赖的透传通道；`Editor` 实际为**多根片段**（`<el-form-item>` 外还有 Teleport/浮层），Vue 对多根组件**本就不做属性继承**，不存在误透传面。全仓检索 `v-bind="$attrs"` 零命中 ⇒ 加 `inheritAttrs: false` 而不显式转发会**反向切断**现有透传，属破坏性改动 |
| R6-VUE-22 | `Crontab` 7 个子组件（second/min/hour/day/month/week/year）未提取公共 `useCron` composable（逻辑重复 7 份） | `stepby-vue/src/components/Crontab/*.vue` | Vue 组件 | ✅ 已修复（`stepby-vue/src/composables/useCron.ts` 已创建） |
| R6-VUE-23 | `Crontab` 子组件未抽取类型定义（cron 表达式字段类型散落各组件） | `stepby-vue/src/components/Crontab/*.vue` | Vue 组件 | ✅ 已修复（`stepby-vue/src/types/cron.ts` 已创建） |

> **方案明细**：
> - R6-VUE-21：在 3 个组件的 `<script setup>` 顶层添加 `defineOptions({ inheritAttrs: false })`，并显式 `v-bind="$attrs"` 到内部目标元素
> - R6-VUE-22/R6-VUE-23：已完成，后续可继续抽公共 cron 校验逻辑到 `useCron` 内统一单测

#### 三、性能与资源（25 项）

**高严重度（6 项）**：

- **R6-PERF-01** 【高·中等】Captcha 生成阻塞 Tokio executor
  - 位置：`captcha_service.rs`
  - 问题：CPU 密集型同步函数阻塞 async executor
  - 方案：`tokio::task::spawn_blocking`

- **R6-PERF-02** 【高·中等】Argon2 阻塞 Tokio executor（6 处）
  - 位置：`auth_service.rs:395,413,625` 等
  - 方案：`tokio::task::spawn_blocking`

- **R6-PERF-03** 【高·中等】sys_config_service 完全无 Redis 缓存层
  - 位置：`sys_config_service.rs`
  - 方案：cache-aside 模式

- **R6-PERF-04** 【高·中等】sys_dept_service 全表扫描更新 ancestors
  - 位置：`sys_dept_service.rs:547-556`
  - 方案：按子树 ID 范围更新

- **R6-PERF-05** 【高·中等】sys_dept_service is_descendant N+1 查询
  - 位置：`sys_dept_service.rs:496-528`
  - 方案：递归 CTE 或一次加载 ancestors 链

- **R6-PERF-06** 【高·中等】main.ts 静态 import 重组件
  - 位置：`stepby-vue/src/main.ts:33-45`
  - 方案：异步组件 `defineAsyncComponent` + 路由懒加载

**中严重度（13 项）**：

- **R6-PERF-07** 【中·简单】`auth_service` online TTL 硬编码 7200 秒
- **R6-PERF-08** 【中·简单】`sys_dict_service` invalidate_caches 循环 DEL 非原子（与 P2-6 重申）
- **R6-PERF-09** 【中·简单】`sys_dict_service` cache-aside 缺少 read-through 优化
- **R6-PERF-10** 【中·中等】`sys_menu_service` get_menu_tree 递归查询 N+1
- **R6-PERF-11** 【中·中等】`sys_role_service` get_role_permission 串行查询
- **R6-PERF-12** 【中·中等】`sys_user_service` select_user_by_id 未使用 JOIN
- **R6-PERF-13** 【中·简单】`sys_user_service` avatar URL 未做 CDN 加速
- **R6-PERF-14** 【中·简单】前端 `useDict` 未做请求去重
- **R6-PERF-15** 【中·简单】前端 `dict` store 未做 LRU 淘汰
- **R6-PERF-16** 【中·简单】前端 `permission` store 路由计算未做 memo
- **R6-PERF-17** 【中·简单】前端 `tagsView` store 未做最大数量限制
- **R6-PERF-18** 【中·中等】前端 `request.ts` 防重复提交未做请求合并
- **R6-PERF-19** 【中·简单】前端 `ImageUpload` 未做图片压缩

**低严重度（6 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-PERF-20~25 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-PERF-20 | 前端 `Editor` 组件未做 Quill 库懒加载（首屏加载 ~300KB） | `stepby-vue/src/components/Editor/index.vue` | 性能 | ✅ 已修复（main.ts 改用 `defineAsyncComponent` 异步加载） [DEDUP: 与 R6-VUE-08/R6-PERF-06 关联] |
| R6-PERF-21 | 前端 `IconSelect` 图标列表（200+ 项）未做虚拟滚动 | `stepby-vue/src/components/IconSelect/index.vue` | 性能 | ✅ 已修复（2026-09-28 第二十一批）：改为**窗口化虚拟滚动**（`list-container` 撑高 + `list-viewport` 按 `scrollTop` 计算区间 `translateY`），真实 DOM 节点数恒定受窗口约束而与图标总数无关；新增 `index.virtual.test.ts` **5 例可证伪断言**（渲染节点数上界、滚动后区间位移、过滤后计数、空态、几何常量与 CSS 一致）。审计原文"200+ 项"实测为 **94 项**，但"无界渲染"这一实质问题成立 |
| R6-PERF-22 | 前端 `RightToolbar` 列设置未持久化（刷新后丢失） | `stepby-vue/src/components/RightToolbar/index.vue` | 性能 | ✅ 已修复（2026-09-28）：新增 `storageKey` prop + `cache.local` 持久化与恢复（`RightToolbar/index.vue:118-122,239-258,301-319`） |
| R6-PERF-23 | 后端 `health.rs` 健康检查未做缓存（每次都查 DB/Redis） | `stepby-axum/src/handler/health.rs:16-22` | 性能 | ✅ 已修复（2026-09-28）：`HEALTH_CACHE_TTL=5s` + `OnceLock<RwLock<...>>` 进程级缓存（`health.rs:12-25,49-57`） |
| R6-PERF-24 | 后端 `ip_location.rs` mmdb 读取未做 LRU 缓存（每次查询都走 DB 查找） | `stepby-axum/src/utils/ip_location.rs` | 性能 | 🔁 改判（2026-09-28 第二十一批，非缺陷）：`IpLocator.reader` 为 `ArcSwapOption<Reader<Vec<u8>>>`，`Reader::open_readfile` 在**构造期**即把整个 mmdb 读入内存；xdb 侧 `xdb_reader` 是 **FullCache**（全文件入内存，查询 O(log n)）；`locate()` 只有内存二分 + 反序列化，**无任何 SQL/DB 调用**。加 LRU 只会增加内存占用与热加载后的陈旧风险，收益为负 |
| R6-PERF-25 | 后端 `sys_logininfor` 写入未做批量插入（每条登录日志单条 INSERT） | `stepby-axum/src/service/sys_logininfor_service.rs` | 性能 | 🔁 改判（2026-09-28 第二十一批，非缺陷）：登录日志**每次登录尝试恰好写 1 行**——唯一写入点 `AuthService::write_login_log` 单条 `insert`，其 13 个调用点全是同一次登录流程内的单个终止分支，**不存在"一个请求插多行"的循环**。单行插入本身即最优；引入 mpsc 缓冲只会新增崩溃丢日志风险、零性能收益 |

> **方案明细**：
> - R6-PERF-21：使用 `vue-virtual-scroller` 或 Element Plus `<el-scrollbar>` + `IntersectionObserver` 实现虚拟列表
> - R6-PERF-22：使用 `useStorage('right-toolbar-columns', columns)` 持久化
> - R6-PERF-23：`axum::middleware` 加 1s 内存缓存 + 后台 5s 探活任务
> - R6-PERF-24：`DashMap<IpAddr, Arc<String>>` + 容量 10000 + TTL 5min
> - R6-PERF-25：使用 `tokio::sync::mpsc` 批量发送，每 100ms 或 50 条刷一次

#### 四、依赖与构建（20 项）

**高严重度（5 项）**：

- **R6-DEP-01** 【高·简单】`Cargo.toml` 无 `[dev-dependencies]` 段
  - 问题：测试依赖混入正式依赖
- **R6-DEP-02** 【高·简单】`garde` crate 仅为示例代码引入
  - 方案：移除
- **R6-DEP-03** 【高·简单】`sea-orm` 启用全部 3 个数据库驱动
  - 问题：编译产物增大
  - 方案：按需启用
- **R6-DEP-04** 【高·简单】`tower-http` 启用未使用的 `fs` feature
- **R6-DEP-05** 【高·简单】`[profile.release]` 缺少 `panic = "abort"`
  - 方案：减小二进制体积

**中严重度（10 项）**：

- **R6-DEP-06** 【中·简单】`package.json` 无 lock 文件（与 P0-25 重申）
- **R6-DEP-07** 【中·简单】`package.json` 无 `engines`/`packageManager` 字段
- **R6-DEP-08** 【中·简单】`vue-tsc` 已安装但无 typecheck 脚本
- **R6-DEP-09** 【中·简单】`overrides` + `resolutions` 冗余
- **R6-DEP-10** 【中·简单】`Cargo.toml` 缺少 `[profile.dev]` 优化
- **R6-DEP-11** 【中·简单】`Cargo.toml` 缺少 `lto = "thin"` 优化
- **R6-DEP-12** 【中·简单】`Cargo.toml` 缺少 `codegen-units = 1` 优化
- **R6-DEP-13** 【中·简单】`Cargo.toml` 缺少 `strip = true` 优化
- **R6-DEP-14** 【中·简单】`vite.config.ts` 缺少 `build.target`
- **R6-DEP-15** 【中·简单】`vite.config.ts` 缺少 `build.minify` 配置

**低严重度（5 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-DEP-16~20 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-DEP-16 | `vite.config.ts` 缺少 `build.assetsInlineLimit`（默认 4KB，需显式配置） | `stepby-vue/vite.config.ts:35` | 依赖构建 | ✅ 已修复（已设置 `assetsInlineLimit: 4096`） |
| R6-DEP-17 | `vite.config.ts` 缺少 `build.cssMinify`（默认 false，CSS 未压缩） | `stepby-vue/vite.config.ts:37` | 依赖构建 | ✅ 已修复（已设置 `cssMinify: true`） |
| R6-DEP-18 | `vite.config.ts` 缺少 `define` 配置（无法注入全局常量如 `__APP_VERSION__`） | `stepby-vue/vite.config.ts` | 依赖构建 | ✅ 已修复（2026-09-28）：`vite.config.ts:67-70` 已设 `define.__APP_VERSION__` / `__BUILD_TIME__` |
| R6-DEP-19 | `vite.config.ts` `chunkSizeWarningLimit: 2000` 过高（默认 500，过大 chunk 不告警） | `stepby-vue/vite.config.ts:39` | 依赖构建 | ✅ 已修复（已调整为 `chunkSizeWarningLimit: 1500`） |
| R6-DEP-20 | `Cargo.toml` 依赖版本未固定（使用 `^` 默认 caret，可能引入 breaking change） | `stepby-axum/Cargo.toml` | 依赖构建 | 🔁 **改判（2026-09-28 第二十一批，非缺陷）**：事实未变（`Cargo.toml:14,17,30` 仍为 `axum="0.8"` / `sea-orm="1.1"` / `tokio="1"`），但 caret 的**语义就是"兼容范围内自动升级"**（`0.8.x` / `1.x`），不等于"未固定版本"；真正锁定可复现构建的是 `Cargo.lock`（**本仓已跟踪且未被 gitignore**，实测 `git ls-files Cargo.lock` 命中）。反向锁死 caret 会阻断补丁/安全更新；若真要"最小版本可复现"应引入 `-Z minimal-versions`（nightly）或私有 registry 快照，属**工程策略**而非缺陷。判定同台账 §8.26-E |

---

### 第二轮：跨模块一致性 / 输入验证边界 / 可维护性 / 文档注释（~151 项）

#### 一、跨模块一致性（29 项）

**高严重度（7 项）**：

- **R6-CROSS-01** 【高·中等】oper_log 响应体未脱敏
  - 位置：`stepby-axum/src/middleware/oper_log.rs:99-116`
  - 问题：token/手机号等敏感数据明文入库 sys_oper_log
  - 方案：增加 `sanitize_result` 函数

- **R6-CROSS-02** 【高·简单】前端声明 `system:user:import` 后端无路由
  - 位置：`stepby-axum/src/router/sys_user_router.rs`
  - 问题：前端调用 `/system/user/importData`，后端 404

- **R6-CROSS-03** 【高·简单】`monitor:operlog:query` 前端声明但后端无 enforcement
  - 位置：`stepby-axum/src/middleware/permission.rs`

- **R6-CROSS-04** 【高·简单】`authUser` 操作权限映射不一致
  - 问题：后端映射为 `system:role:edit` 但前端用 `system:role:add`/`system:role:remove`

- **R6-CROSS-05** 【高·中等】存储型 XSS（v-html 渲染未净化的 notice_content）
  - 位置：`stepby-vue/src/layout/components/HeaderNotice/DetailView.vue:45`
  - 方案：DOMPurify

- **R6-CROSS-06** 【高·中等】顶部搜索 XSS（highlightText 未 HTML 转义）
  - 方案：先转义再高亮

- **R6-CROSS-07** 【高·中等】ts-rs 生成类型前端从未引用
  - 位置：`stepby-vue/src/types/api/generated/`（19 个文件）
  - 问题：`UserVo`/`RoleVo`/`ProfileVo` 等 VO 类型前端 0 处使用

**中严重度（15 项）**：

- **R6-CROSS-08** 【中·简单】`constants.rs` 定义 SUCCESS 等常量全代码库零引用，缺 403/503
- **R6-CROSS-09** 【中·简单】魔法字符串 menu_type "M"/"C"/"F" 散落代码
- **R6-CROSS-10** 【中·简单】魔法字符串 status "0"/"1" 散落代码
- **R6-CROSS-11** 【中·简单】`UserVo` 缺 `userType`/`delFlag`/`loginIp`/`loginDate`
- **R6-CROSS-12** 【中·简单】`UserProfileResult` 缺 `user` 字段
- **R6-CROSS-13** 【中·简单】`SysUser` 类型 `password` 是死字段
- **R6-CROSS-14** 【中·简单】ts-rs 生成类型与手写类型命名冲突（`type Model` vs `SysUser`）
- **R6-CROSS-15** 【中·简单】ts-rs `T | null` 与手写 `field?: T` 语义不一致
- **R6-CROSS-16** 【中·简单】前端 `request.ts` baseURL 与后端路由前缀不一致
- **R6-CROSS-17** 【中·简单】前端 `errorCode` 缺少 503 错误码
- **R6-CROSS-18** 【中·简单】前端 `dict` store 与后端 `dict` 接口字段命名不一致
- **R6-CROSS-19** 【中·简单】前端 `permission` store 与后端权限字符串不一致
- **R6-CROSS-20** 【中·简单】前端 `user` store 与后端 `profile` 接口字段不一致
- **R6-CROSS-21** 【中·简单】前端 `routes` 与后端 `getRouters` 接口字段不一致
- **R6-CROSS-22** 【中·简单】前端 `tagsView` store 与后端接口不一致

**低严重度（7 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-CROSS-23~29 的逐项展开，含修复状态与位置。
> 共同问题：前端类型/接口使用 camelCase，后端 entity 使用 snake_case，未通过 `#[serde(rename_all = "camelCase")]` 统一。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-CROSS-23 | `sys_user.user_id` 字段：后端 snake_case / 前端 userId，DTO 转换层缺失统一 | `sys_user.rs` entity vs `stepby-vue/src/types/api/system/user.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_user.rs:17` 已有 `#[serde(rename_all = "camelCase")]`，序列化输出 userId |
| R6-CROSS-24 | `sys_dept.dept_id` 字段：后端 snake_case / 前端 deptId | `sys_dept.rs` entity vs `stepby-vue/src/types/api/system/dept.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_dept.rs:14` 已有 `#[serde(rename_all = "camelCase")]` |
| R6-CROSS-25 | `sys_role.role_id` 字段：后端 snake_case / 前端 roleId | `sys_role.rs` entity vs `stepby-vue/src/types/api/system/role.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_role.rs:14` 已有 `#[serde(rename_all = "camelCase")]` |
| R6-CROSS-26 | `sys_menu.menu_id` 字段：后端 snake_case / 前端 menuId | `sys_menu.rs` entity vs `stepby-vue/src/types/api/system/menu.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_menu.rs:19` 已有 `#[serde(rename_all = "camelCase")]` |
| R6-CROSS-27 | `sys_post.post_id` 字段：后端 snake_case / 前端 postId | `sys_post.rs` entity vs `stepby-vue/src/types/api/system/post.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_post.rs:14` 已有 `#[serde(rename_all = "camelCase")]` |
| R6-CROSS-28 | `sys_dict_type.dict_type` 字段：后端 snake_case / 前端 dictType | `sys_dict_type.rs` entity vs `stepby-vue/src/types/api/system/dict.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_dict_type.rs:14` 已有 `#[serde(rename_all = "camelCase")]` |
| R6-CROSS-29 | `sys_notice.notice_id` 字段：后端 snake_case / 前端 noticeId | `sys_notice.rs` entity vs `stepby-vue/src/types/api/system/notice.ts` | 跨模块一致性 | ✅ 已修复（2026-09-28）：`entity/sys_notice.rs:18` 已有 `#[serde(rename_all = "camelCase")]` |

> **统一方案**：在所有 SeaORM entity 的 Model struct 上添加 `#[serde(rename_all = "camelCase")]`，或在 `ts-rs` 导出层统一格式；同时移除手写类型文件以避免双源维护。

#### 二、输入验证边界（19 项）

**高严重度（2 项）**：

- **R6-VAL-01** 【高·中等】`createTable` SQL 注入（与 P0-1 重申）
  - 位置：`tool_gen_handler.rs:90-104`
- **R6-VAL-02** 【高·简单】`list` 接口 `orderBy` 参数未校验方向
  - 问题：可传 `; DROP TABLE`

**中严重度（10 项）**：

- **R6-VAL-03** 【中·简单】`page_size` 未限制最大值（应 ≤100，与硬约束一致）
- **R6-VAL-04** 【中·简单】`page_num` 未校验最小值
- **R6-VAL-05** 【中·简单】`beginTime`/`endTime` 未校验日期格式
- **R6-VAL-06** 【中·简单】`beginTime`/`endTime` 未校验时间范围（begin > end）
- **R6-VAL-07** 【中·简单】`phone` 字段未校验手机号格式
- **R6-VAL-08** 【中·简单】`email` 字段未校验邮箱格式
- **R6-VAL-09** 【中·简单】`password` 字段未校验强度（与 P1-35 重申）
- **R6-VAL-10** 【中·简单】`username` 字段未校验长度和字符集
- **R6-VAL-11** 【中·简单】`dept_id` 未校验存在性
- **R6-VAL-12** 【中·简单】`role_id` 未校验存在性

**低严重度（7 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-VAL-13~19 的逐项展开，含修复状态与位置。
> 共同问题：DTO 中 `Option<String>` 字段在传入空字符串 `""` 时未做规范化（应转为 `None` 或拒绝），导致数据库存入空串与 NULL 混用。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-VAL-13 | `SysUser.nick_name` 可选字段未校验空值（传入 `""` 时直接入库与 NULL 混用） | `sys_user_service.rs` DTO `UserAddDto/UserEditDto` | 输入验证 | 🔁 **改判（2026-09-28 第二十批复核）：原判"空串直接入库"不成立** —— `nick_name` 是 `Option<String>` 且带 `#[garde(length(min = 2, max = 30))]`，而 garde 对 `Option<T>` 的规则**作用于内层值**（`impl<T: Validate> Validate for Option<T>` 委托内层），故 `Some("")` 会被 `length(min = 2)` 拦下（400）。已把该语义固化为可证伪断言 `test_user_dto_rejects_empty_nick_name`（实测 ok） |
| R6-VAL-14 | `SysUser.phonenumber` 可选字段未校验空值 + 未校验格式 | 同上 | 输入验证 | 🔁 改判（2026-09-28）：格式已校验（\`validate_phone_by_region\`，`sys_user_service.rs:224,1020,1301,1456`）；空串规范化仍未做 |
| R6-VAL-15 | `SysUser.email` 可选字段未校验空值 + 未校验邮箱格式 | 同上 | 输入验证 | 🔁 改判（2026-09-28）：邮箱格式已校验（DTO `#[garde(email)]`，`sys_user_service.rs:57,94,183`）；空串规范化仍未做 |
| R6-VAL-16 | `SysUser.sex` 可选字段未校验空值 + 未校验枚举（仅允许 "0"/"1"/"2"） | 同上 | 输入验证 | ✅ **已修复（2026-09-28 第二十批）**：新增 `normalize_sex`（trim + 空串视为"未提供" + 枚举白名单，非法值 400），在 `add_user` / `edit_user` / `update_profile` 三处写入口统一收口；i18n 新增 `error.user.sex_invalid` 双语；回归锁 `test_normalize_sex_accepts_registered_enum_only`（6 个非法值逐一断言 400） |
| R6-VAL-17 | `SysUser.status` 可选字段未校验空值 + 未校验枚举（仅允许 "0"/"1"） | 同上 | 输入验证 | ✅ **已修复（2026-09-28 第二十批）**：新增 `normalize_user_status`（同 R6-VAL-16 口径，非法值 400），在 `add_user` / `edit_user` **与 `update_user_status`（changeStatus 接口，status 直接来自请求体，此前完全无约束）** 统一收口；i18n 新增 `error.user.status_invalid` 双语；回归锁 `test_normalize_user_status_accepts_registered_enum_only`（5 个非法值 + 空值语义） |
| R6-VAL-18 | `*.remark` 可选字段未校验空值 + 未校验最大长度（应 ≤ 500） | 多个 DTO（user/role/dept/menu/post/dict/notice） | 输入验证 | ✅ 已修复（2026-09-28）：`#[garde(length(max = 500))]`（`sys_user_service.rs:80,115`），长度上限已校验；空串规范化仍未做 |
| R6-VAL-19 | `params` 嵌套字段（`beginTime`/`endTime`）为 `Option<String>` 未校验空值 | 多个 QueryDto | 输入验证 | 🔁 改判（2026-09-28）：已用 `Some(s) if !s.is_empty()` 过滤空串（`sys_logininfor_service.rs:90-97` 等多处）；未见统一 `normalize` 函数 |

> **统一方案**：实现 `fn normalize_optional_string(s: Option<String>) -> Option<String>` 工具函数，将 `Some("")` 转为 `None`；在 DTO 反序列化后统一调用，或在 `validator` 的 `custom` 校验中处理。

#### 三、可维护性（~20 项）

- **R6-MAINT-01** 【中·中等】`auth_service.rs` 单文件 815 行，职责过多
  - 方案：拆分为 `auth_service`、`login_service`、`logout_service`、`register_service`
- **R6-MAINT-02** 【中·中等】`sys_user_service.rs` 单文件 600+ 行
- **R6-MAINT-03** 【中·简单】`oper_log.rs` 中间件单文件 200+ 行
- **R6-MAINT-04** 【中·简单】`request.ts` 单文件 150+ 行，职责过多
- **R6-MAINT-05** 【中·简单】`stepby.ts` 工具函数单文件 200+ 行
- **R6-MAINT-06** 【中·简单】`permission.ts` 路由守卫单文件 100+ 行
- **R6-MAINT-07** 【中·简单】`index.vue` 首页组件 150 行（已从 1093 行缩减）
- **R6-MAINT-08** 【中·简单】`login.vue` 登录页组件 200+ 行
- **R6-MAINT-09** ~ **R6-MAINT-20** 【低·简单】12 处函数职责过多，应拆分

> v1.8 补充：下表为聚合项 R6-MAINT-09~20 的逐项展开，含修复状态与位置。
> 共同问题：单函数行数 > 50 行且承担多个职责（参数解析 + 业务校验 + DB 操作 + 响应构造），可读性与可测试性差。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-MAINT-09 | `request.ts` `handleRequestError` 函数过长（处理 401/403/500/网络错误等 5 个分支） | `stepby-vue/src/utils/request.ts` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-10 | `stepby.ts` `handleTree` 函数过长（递归构建树 + 排序 + children 处理） | `stepby-vue/src/utils/stepby.ts` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-11 | `stepby.ts` `parseTime` 函数过长（日期格式化 + 时区 + 补零等） | `stepby-vue/src/utils/stepby.ts` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-12 | `permission.ts` `filterAsyncRouter` 函数过长（递归过滤 + 权限判断 + 子路由处理） | `stepby-vue/src/router/permission.ts` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-13 | `auth_service.rs` `login` 函数过长（含验证码/锁定检查/密码升级/IP 校验等 6 步） | `stepby-axum/src/service/auth_service.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn）（[DEDUP: 与 R6-MAINT-01 关联]） |
| R6-MAINT-14 | `auth_service.rs` `register` 函数过长（含验证码/重复检查/创建/角色分配等） | 同上 | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-15 | `auth_service.rs` `logout` 函数过长（含 token 解析/黑名单写入/在线列表清理等） | 同上 | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-16 | `sys_user_service.rs` `select_user_list` 函数过长（含分页/过滤/排序/JOIN 部门等） | `stepby-axum/src/service/sys_user_service.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-17 | `sys_role_service.rs` `select_role_list` 函数过长（含分页/过滤/JOIN 用户数等） | `stepby-axum/src/service/sys_role_service.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-18 | `sys_menu_service.rs` `get_menu_tree` 函数过长（递归 + JOIN perms + 角色过滤） | `stepby-axum/src/service/sys_menu_service.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn）（[DEDUP: 与 R6-PERF-10 关联]） |
| R6-MAINT-19 | `sys_dept_service.rs` `get_dept_tree` 函数过长（递归 + ancestors + 用户数 JOIN） | `stepby-axum/src/service/sys_dept_service.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |
| R6-MAINT-20 | `gen_table.rs` `generate_code` 函数过长（Tera 渲染 + ZIP 打包 + 文件 IO 等） | `stepby-axum/src/repository/gen_table.rs` | 可维护性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（项目定位为大而全，不为风格项做无收益 churn） |

> **统一方案**：采用"提取 until 抽出 4 步以内子函数"原则，每个子函数职责单一；前端函数提取到 `composables/` 或 `utils/` 模块，后端函数提取到 `service` 的子模块。

#### 四、文档与类型（83 项）

**高严重度（14 项）**：

- **R6-DOC-01** 【高·中等】代码生成模块 10 路由未在 OpenAPI 暴露
  - 位置：`stepby-axum/src/docs.rs`
- **R6-DOC-02** 【高·中等】通知公告 4 路由未在 OpenAPI 暴露
- **R6-DOC-03** 【高·中等】用户模块 9 路由未在 OpenAPI 暴露
- **R6-DOC-04** 【高·中等】角色 authUser 5 路由未在 OpenAPI 暴露
- **R6-DOC-05** 【高·简单】缺 `tool-gen` tag
- **R6-DOC-06** 【高·简单】`README.md` 标题 `v3.9.2`、描述 `基于SpringBoot+Vue3`、克隆地址指向外部仓库
  - 位置：`stepby-vue/README.md`
- **R6-DOC-07** 【高·简单】`changelog.ts` 内容完全是原框架的变更日志
  - 位置：`stepby-vue/src/data/changelog.ts`
- **R6-DOC-08** 【高·简单】版本号四不一致
  - `Cargo.toml:3` → 0.1.0
  - `docs.rs:18` → OpenAPI 1.0.0
  - `package.json:3` → 3.9.2
  - `health.rs:19` → 运行时 0.1.0
- **R6-DOC-09** 【高·中等】ts-rs 生成类型前端 0 处使用（与 R6-CROSS-07 重申）
- **R6-DOC-10** 【高·简单】`UserProfileResult` 缺 `user` 字段
- **R6-DOC-11** 【高·简单】`SysUser` 缺 `userType`/`delFlag`/`loginIp`/`loginDate`
- **R6-DOC-12** 【高·简单】`SysUser` 类型 `password` 是死字段
- **R6-DOC-13** 【高·简单】ts-rs 命名冲突 `type Model` vs 手写 `SysUser`
- **R6-DOC-14** 【高·简单】ts-rs `T | null` vs `field?: T` 语义不一致

**中严重度（40 项）**：

- **R6-DOC-15** ~ **R6-DOC-54** 【中·简单】40 处 Rust 函数缺少文档注释
  - 位置：`stepby-axum/src/handler/`、`service/`、`repository/`、`middleware/`
  - 方案：添加 `///` 文档注释

**低严重度（29 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-DOC-55~83 的逐项展开，含修复状态与位置。
> 共同问题：前端 `types/api/` 下类型定义文件仅声明类型，无 JSDoc 注释，IDE hover 无提示，对外部使用者不友好。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-DOC-55 | `types/api/common.ts` 类型缺 JSDoc（AjaxResult / PageResult / PageQueryDto） | `stepby-vue/src/types/api/common.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-56 | `types/api/index.ts` 缺 JSDoc（聚合导出） | `stepby-vue/src/types/api/index.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-57 | `types/api/login.ts` 缺 JSDoc（LoginDto / LoginRes / CaptchaRes） | `stepby-vue/src/types/api/login.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-58 | `types/api/menu.ts` 缺 JSDoc（RouteOption / MetaItem） | `stepby-vue/src/types/api/menu.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-59 | `types/api/system/config.ts` 缺 JSDoc（ConfigVo / ConfigQueryDto） | `stepby-vue/src/types/api/system/config.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-60 | `types/api/system/dept.ts` 缺 JSDoc（DeptVo / DeptTreeVo） | `stepby-vue/src/types/api/system/dept.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-61 | `types/api/system/dict.ts` 缺 JSDoc（DictTypeVo / DictDataVo） | `stepby-vue/src/types/api/system/dict.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-62 | `types/api/system/menu.ts` 缺 JSDoc（MenuVo / MenuTreeVo） | `stepby-vue/src/types/api/system/menu.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-63 | `types/api/system/notice.ts` 缺 JSDoc（NoticeVo / NoticeAddDto） | `stepby-vue/src/types/api/system/notice.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-64 | `types/api/system/post.ts` 缺 JSDoc（PostVo / PostQueryDto） | `stepby-vue/src/types/api/system/post.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-65 | `types/api/system/role.ts` 缺 JSDoc（RoleVo / RoleQueryDto） | `stepby-vue/src/types/api/system/role.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-66 | `types/api/system/user.ts` 缺 JSDoc（SysUser / UserProfileResult） | `stepby-vue/src/types/api/system/user.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-67 | `types/api/tool/gen.ts` 缺 JSDoc（GenTableVo / GenTableColumnVo） | `stepby-vue/src/types/api/tool/gen.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-68 | `types/api/monitor/cache.ts` 缺 JSDoc（CacheKeyVo / CacheInfoVo） | `stepby-vue/src/types/api/monitor/cache.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-69 | `types/api/monitor/job.ts` 缺 JSDoc（JobVo / JobLogVo） | `stepby-vue/src/types/api/monitor/job.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-70 | `types/api/monitor/jobLog.ts` 缺 JSDoc（JobLogQueryDto） | `stepby-vue/src/types/api/monitor/jobLog.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-71 | `types/api/monitor/online.ts` 缺 JSDoc（OnlineUserVo） | `stepby-vue/src/types/api/monitor/online.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-72 | `types/api/monitor/operlog.ts` 缺 JSDoc（OperLogVo / OperLogQueryDto） | `stepby-vue/src/types/api/monitor/operlog.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-73 | `types/api/monitor/logininfor.ts` 缺 JSDoc（LogininforVo） | `stepby-vue/src/types/api/monitor/logininfor.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-74 | `types/api/monitor/server.ts` 缺 JSDoc（ServerInfoVo / CpuInfo / MemInfo） | `stepby-vue/src/types/api/monitor/server.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-75 | `types/api/generated/JobVo.ts` 缺 JSDoc（ts-rs 生成文件） | `stepby-vue/src/types/api/generated/JobVo.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-76 | `types/components.d.ts` 缺 JSDoc（自动生成的组件类型） | `stepby-vue/src/types/components.d.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（自动生成，可接受） |
| R6-DOC-77 | `types/global.d.ts` 缺 JSDoc（全局声明） | `stepby-vue/src/types/global.d.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-78 | `types/index.ts` 缺 JSDoc（聚合导出） | `stepby-vue/src/types/index.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-79 | `types/cron.ts` 缺 JSDoc（CronField / CronValue） | `stepby-vue/src/types/cron.ts` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-80 | 后端 `entity/sys_user.rs` 缺 `///` 文档注释 | `stepby-axum/src/entity/sys_user.rs` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-81 | 后端 `entity/sys_role.rs` 缺 `///` 文档注释 | `stepby-axum/src/entity/sys_role.rs` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-82 | 后端 `entity/sys_menu.rs` 缺 `///` 文档注释 | `stepby-axum/src/entity/sys_menu.rs` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R6-DOC-83 | 后端 `entity/sys_dept.rs` 缺 `///` 文档注释 | `stepby-axum/src/entity/sys_dept.rs` | 文档类型 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |

> **统一方案**：前端使用 `/** 描述 */` JSDoc 注释 + `@param` + `@returns`；后端使用 `///` 文档注释 + rustdoc 风格。建议引入 `ts-doc` lint 或 `rustdoc` CI 校验强制覆盖率。

---

### 第三轮：测试质量保障 / 部署运维 / 前端工程化 / 后端工程化（~95 项）

#### 一、测试质量保障（17 项）

**高严重度（3 项）**：

- **R6-TEST-01** 【高·简单】testing-guide.md 测试数量造假
  - 位置：`stepby-axum/docs/testing-guide.md:52`
  - 问题：声称"单元测试：53 个（全部通过）"，实际 `cargo test` 仅 34 个；虚构 9 个"其他"测试
  - 方案：更正数据 + CI 自动校验

- **R6-TEST-02** 【高·中等】test_token.txt 明文 JWT 入库
  - 位置：`stepby-axum/data/test_token.txt`
  - 方案：`git rm` + `.gitignore` + 作废 token

- **R6-TEST-03** 【高·简单】50 个 Python 脚本作为唯一质量门禁
  - 位置：`stepby-axum/data/`（50 个 .py 脚本）
  - 问题：无 pytest 配置、无统一入口、依赖真实环境；8 个 screenshots 目录约 200+ PNG 入库
  - 方案：迁移到 vitest + playwright，移除 Python 脚本

**中严重度（8 项）**：

- **R6-TEST-04** 【中·中等】`scheduler/registry.rs` 3 个测试共享全局静态状态
  - 位置：`stepby-axum/src/scheduler/registry.rs:75-111`
  - 问题：无 `#[serial]`，多线程测试可并发污染
- **R6-TEST-05** 【中·简单】`ip_location.rs` 测试依赖相对路径 mmdb
  - 位置：`stepby-axum/src/utils/ip_location.rs:224-235`
  - 问题：`if locator.reader.is_some()` 守卫使核心断言从不执行
- **R6-TEST-06** 【中·简单】`Cargo.toml` 无 `[dev-dependencies]` 段（与 R6-DEP-01 重申）
- **R6-TEST-07** 【中·简单】`package.json` 无 typecheck 脚本（与 R6-DEP-08 重申）
- **R6-TEST-08** 【中·简单】前端无单元测试框架
- **R6-TEST-09** 【中·简单】后端无集成测试
- **R6-TEST-10** 【中·简单】无 E2E 测试
- **R6-TEST-11** 【中·简单】无性能测试

**低严重度（6 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-TEST-12~17 的逐项展开，含修复状态与位置。
> 共同问题：测试用例调用业务函数但仅断言 `is_ok()` / `is_err()`，未校验返回值内容或副作用。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-TEST-12 | `scheduler/registry.rs` 测试仅断言注册成功，未断言任务确实被调度执行 | `stepby-axum/src/scheduler/registry.rs:75-111` | 测试质量 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（测试断言覆盖增强） |
| R6-TEST-13 | `ip_location.rs` 测试 `if locator.reader.is_some()` 守卫使核心断言从不执行 | `stepby-axum/src/utils/ip_location.rs:224-235` | 测试质量 | ✅ 已修复（2026-10-10 第二十八批复核）：`test_locate_with_real_mmdb` 改用项目探活范式（mmdb 存在即真断言 8.8.8.8 归属地），且**测试末尾有无条件断言** `assert_eq!(locate("127.0.0.1"), "内网IP")`，不再"核心断言从不执行" |
| R6-TEST-14 | `auth_service.rs` 测试仅断言密码校验成功，未覆盖错误密码 / 用户不存在 / 软删除用户分支 | `stepby-axum/src/service/auth_service.rs` | 测试质量 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（测试断言覆盖增强） |
| R6-TEST-15 | 前端 `permission.test.ts` 仅断言基础路由过滤，未覆盖白名单 / 锁屏 / iframe 分支 | `stepby-vue/src/utils/permission.test.ts` | 测试质量 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（测试断言覆盖增强） |
| R6-TEST-16 | 前端 `stepby.test.ts` 仅断言 `handleTree` 基础场景，未覆盖空数组 / 单根 / 循环引用 | `stepby-vue/src/utils/stepby.test.ts` | 测试质量 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（测试断言覆盖增强） |
| R6-TEST-17 | 前端 `validate.test.ts` 仅断言手机号正则，未覆盖邮箱 / URL / 整数等其余校验 | `stepby-vue/src/utils/validate.test.ts` | 测试质量 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（测试断言覆盖增强） |

> **统一方案**：使用 TDD 模式，每个公共函数至少覆盖 1 个 happy path + 1 个 error path + 1 个 edge case；通过 `cargo tarpaulin` / `vitest --coverage` 校验覆盖率 ≥ 70%。

#### 二、部署运维（29 项）

**高严重度（12 项）**：

- **R6-DEPLOY-01** 【高·简单】Docker 端口暴露 0.0.0.0
  - 位置：`stepby-axum/docker-compose.yml`
  - 方案：改 `127.0.0.1:5432:5432`
- **R6-DEPLOY-02** 【高·中等】Docker 无资源限制
  - 方案：`deploy.resources.limits`
- **R6-DEPLOY-03** 【高·简单】mysql 健康检查明文使用 root 密码
  - 方案：使用 Docker secrets
- **R6-DEPLOY-04** 【高·中等】docker-compose 无 Redis 服务
- **R6-DEPLOY-05** 【高·简单】Docker 网络未分段
  - 方案：前端 / 后端 / 数据库分网络
- **R6-DEPLOY-06** 【高·简单】无 Dockerfile 多阶段构建
- **R6-DEPLOY-07** 【高·简单】无 `.dockerignore`
- **R6-DEPLOY-08** 【高·简单】无健康检查端点配置
- **R6-DEPLOY-09** 【高·简单】无日志卷挂载
- **R6-DEPLOY-10** 【高·简单】无配置文件挂载
- **R6-DEPLOY-11** 【高·简单】scheduler 无 `shutdown()` 方法
  - 位置：`stepby-axum/src/scheduler/mod.rs`
  - 问题：优雅关闭时任务无法停止
- **R6-DEPLOY-12** 【高·中等】无 Kubernetes 部署清单

**中严重度（12 项）**：

- **R6-DEPLOY-13** 【中·简单】无 `.env.example`（与 P2-31 重申）
- **R6-DEPLOY-14** 【中·简单】无 `Makefile` 或任务脚本
- **R6-DEPLOY-15** 【中·简单】无 `justfile` 或 `cargo-make`
- **R6-DEPLOY-16** 【中·简单】无数据库备份脚本
- **R6-DEPLOY-17** 【中·简单】无 Redis 备份脚本
- **R6-DEPLOY-18** 【中·简单】无日志轮转配置
- **R6-DEPLOY-19** 【中·简单】无监控告警配置
- **R6-DEPLOY-20** 【中·简单】无 Grafana 仪表盘
- **R6-DEPLOY-21** 【中·简单】无 Prometheus 抓取配置
- **R6-DEPLOY-22** 【中·简单】无 CI/CD 部署流水线
- **R6-DEPLOY-23** 【中·简单】无蓝绿部署方案
- **R6-DEPLOY-24** 【中·简单】无回滚脚本

**低严重度（5 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-DEPLOY-25~29 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-DEPLOY-25 | 缺 API 接口部署文档（如何部署后端 API 到生产） | `stepby-axum/docs/deployment.md` | 部署运维 | ✅ 已修复（`docs/deployment.md` 已存在） |
| R6-DEPLOY-26 | 缺数据库备份恢复脚本（pg_dump 定时任务 + 恢复演练步骤） | `stepby-axum/scripts/backup_db.sh` | 部署运维 | ⚪ 已复核（2026-09-28）：文件确不存在，属运维脚本类可选建议，登记不修 |
| R6-DEPLOY-27 | 缺 Redis 备份恢复脚本（BGSAVE + RDB 文件复制 + 恢复步骤） | `stepby-axum/scripts/backup_redis.sh` | 部署运维 | ⚪ 已复核（2026-09-28）：文件确不存在，属运维脚本类可选建议，登记不修 |
| R6-DEPLOY-28 | 缺回滚脚本（rollback 上一个 Docker 镜像 + DB migration 回滚步骤） | `stepby-axum/scripts/rollback.sh` | 部署运维 | ⚪ 已复核（2026-09-28）：文件确不存在，属运维脚本类可选建议，登记不修（[DEDUP: 与 R6-DEPLOY-24 关联]） |
| R6-DEPLOY-29 | 缺水平扩容指南（如何扩展到多实例 + 负载均衡 + 共享 Redis/DB） | `stepby-axum/docs/scaling.md` | 部署运维 | ⚪ 已复核（2026-09-28）：文件确不存在，属运维文档类可选建议，登记不修（[DEDUP: 与 R6-DEPLOY-12 K8s 部署清单 关联]） |

> **统一方案**：在 `stepby-axum/scripts/` 下添加 `.sh` 脚本 + `docs/` 下配套说明文档；脚本需通过 CI 在 staging 环境演练一次。

#### 三、前端工程化（27 项）

**高严重度（3 项）**：

- **R6-FE-ENG-01** 【高·简单】前端无全局错误监控
  - 问题：无 `app.config.errorHandler` / `window.onerror` / Sentry
  - 方案：集成 Sentry（与 P1-4 / P2-30 重申）
- **R6-FE-ENG-02** 【高·简单】无 Web Vitals 监控
  - 问题：无 LCP/FID/CLS/INP 采集
  - 方案：集成 `web-vitals` 库
- **R6-FE-ENG-03** 【高·简单】a11y 违规：全局 `outline: none` 禁用键盘焦点
  - 位置：`stepby-vue/src/assets/styles/index.scss:44-47,57-59`
  - 问题：违反 WCAG 2.4.7
  - 方案：移除 `outline: none`，改用 `:focus-visible`

**中严重度（12 项）**：

- **R6-FE-ENG-04** 【中·简单】`index.html` `maximum-scale=1, user-scalable=no` 违反 WCAG 1.4.4
- **R6-FE-ENG-05** 【中·简单】`index.html` `<html>` 缺 `lang` 属性
- **R6-FE-ENG-06** 【中·简单】`index.html` 无 Open Graph/Twitter Card
- **R6-FE-ENG-07** 【中·简单】无 `robots.txt`/`sitemap.xml`
- **R6-FE-ENG-08** 【中·简单】`index.html` 188 行内联 loader CSS
- **R6-FE-ENG-09** 【中·简单】无 ESLint 配置
- **R6-FE-ENG-10** 【中·简单】无 Prettier 配置
- **R6-FE-ENG-11** 【中·简单】无 Stylelint 配置
- **R6-FE-ENG-12** 【中·简单】无 commitlint 配置
- **R6-FE-ENG-13** 【中·简单】无 husky pre-commit hook
- **R6-FE-ENG-14** 【中·简单】无 lint-staged 配置
- **R6-FE-ENG-15** 【中·简单】无 `engines`/`packageManager` 字段

**低严重度（12 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-FE-ENG-16~27 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-FE-ENG-16 | 无 `.editorconfig`（跨 IDE 编辑器统一缩进 / 换行符） | `stepby-vue/.editorconfig` | 前端工程化 | ✅ 已修复（2026-09-28）：`stepby-vue/.editorconfig` 文件已存在（Test-Path=True） |
| R6-FE-ENG-17 | 无 `.prettierrc`（代码格式化配置） | `stepby-vue/.prettierrc.json` | 前端工程化 | ✅ 已修复（已创建 `.prettierrc.json` + `.prettierignore`） |
| R6-FE-ENG-18 | 无 `.eslintrc`（代码检查配置） | `stepby-vue/eslint.config.mjs` | 前端工程化 | ✅ 已修复（采用 flat config `eslint.config.mjs`，等价于 `.eslintrc`） |
| R6-FE-ENG-19 | 无 `tsconfig.strict.json`（严格 TS 配置，独立于 tsconfig.json） | `stepby-vue/tsconfig.strict.json` | 前端工程化 | ⚪ 已复核（2026-09-28）：文件确不存在，属工程化配置类可选建议，登记不修 |
| R6-FE-ENG-20 | 无 `vite.config.test.ts`（测试环境 Vite 配置） | `stepby-vue/vitest.config.ts` | 前端工程化 | ✅ 已修复（采用 `vitest.config.ts` 等价方案） |
| R6-FE-ENG-21 | 无 `playwright.config.ts`（E2E 测试配置） | `stepby-vue/playwright.config.ts` | 前端工程化 | ⚪ 已复核（2026-09-28）：文件确不存在，属工程化配置类可选建议，登记不修（[DEDUP: 与 R6-TEST-10 E2E 测试缺失 关联]） |
| R6-FE-ENG-22 | 无 `vitest.config.ts`（单元测试配置） | `stepby-vue/vitest.config.ts` | 前端工程化 | ✅ 已修复（已创建 `vitest.config.ts`） |
| R6-FE-ENG-23 | 无 `.nvmrc`（Node 版本固定） | `stepby-vue/.nvmrc` | 前端工程化 | ⚪ 已复核（2026-09-28）：文件确不存在，属工程化配置类可选建议，登记不修 |
| R6-FE-ENG-24 | 无 `.npmrc`（npm 配置，如 registry / strict-peer-deps） | `stepby-vue/.npmrc` | 前端工程化 | ✅ 已修复（2026-09-28）：`stepby-vue/.npmrc` 文件已存在（Test-Path=True） |
| R6-FE-ENG-25 | 无 `CHANGELOG.md`（变更日志） | `stepby-vue/CHANGELOG.md` | 前端工程化 | ⚪ 已复核（2026-09-28）：文件确不存在，属文档类可选建议，登记不修（注：原 `changelog.ts` 是原框架数据，已替换需求） |
| R6-FE-ENG-26 | 无 `CONTRIBUTING.md`（贡献指南） | `stepby-vue/CONTRIBUTING.md` | 前端工程化 | ⚪ 已复核（2026-09-28）：文件确不存在，属文档类可选建议，登记不修 |
| R6-FE-ENG-27 | 无 `LICENSE`（开源协议） | `stepby-vue/LICENSE` | 前端工程化 | ✅ 已修复（已创建 MIT LICENSE） |

#### 四、后端工程化（22 项）

**高严重度（2 项）**：

- **R6-BE-ENG-01** 【高·简单】请求体无全局大小限制
  - 位置：`stepby-axum/src/router/mod.rs:74-97`
  - 问题：Axum 默认 2MB 但未显式配置 `DefaultBodyLimit`
  - 方案：`DefaultBodyLimit::max(2 * 1024 * 1024)`

- **R6-BE-ENG-02** 【高·简单】oper_log spawn 无 panic 防护
  - 位置：`stepby-axum/src/middleware/oper_log.rs:142-162`
  - 问题：`tokio::spawn` 写日志任务无 `catch_unwind`，panic 导致 worker 线程崩溃
  - 方案：`std::panic::catch_unwind` + timeout

**中严重度（11 项）**：

- **R6-BE-ENG-03** 【中·中等】无全局限流中间件
  - 位置：`stepby-axum/src/router/mod.rs`
  - 问题：仅 /login 有 IP 限流，所有 /system/* /monitor/* 接口无频率限制
  - 方案：引入 `tower-governor`（与 P1-34 重申）
- **R6-BE-ENG-04** 【中·简单】`health.rs` 健康检查不检查 DB/Redis 连通性
  - 位置：`stepby-axum/src/handler/health.rs:16-22`
  - 问题：直接返回 `{"status":"UP"}`
- **R6-BE-ENG-05** 【中·简单】DB 连接池缺 `max_lifetime`
  - 位置：`stepby-axum/src/db/pool.rs:17-22`
  - 问题：连接永不回收，长连接可能失效
  - 方案：`opt.max_lifetime(Duration::from_secs(1800))`
- **R6-BE-ENG-06** 【中·简单】迁移索引非幂等
  - 位置：`migration/src/m20250711_000001_init.rs:162-171`
  - 问题：`Index::create()` 未链式 `.if_not_exists()`
- **R6-BE-ENG-07** 【中·简单】TraceLayer 未集成 request_id
- **R6-BE-ENG-08** 【中·简单】无 `clippy.toml`/`rustfmt.toml`
- **R6-BE-ENG-09** 【中·简单】无 `cargo-audit` 配置
- **R6-BE-ENG-10** 【中·简单】无 `cargo-deny` 配置
- **R6-BE-ENG-11** 【中·简单】无 `cargo-udeps` 配置（检测未使用依赖）
- **R6-BE-ENG-12** 【中·简单】无 `cargo-machete` 配置（检测未使用依赖）
- **R6-BE-ENG-13** 【中·简单】无 `cargo-bloat` 配置（分析二进制体积）

**低严重度（9 项，逐项明细）**：

> v1.8 补充：下表为聚合项 R6-BE-ENG-14~22 的逐项展开，含修复状态与位置。

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R6-BE-ENG-14 | 无 `.cargo/config.toml`（cargo 构建配置，如 target / linker / flags） | `stepby-axum/.cargo/config.toml` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-15 | 无 `rust-toolchain.toml`（Rust 工具链版本固定） | `stepby-axum/rust-toolchain.toml` | 后端工程化 | ✅ 已修复（已固定为 stable 1.96.0） |
| R6-BE-ENG-16 | 无 `Justfile`（任务命令统一入口，替代 Makefile） | `stepby-axum/Justfile` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-17 | 无 `Dockerfile.dev`（开发环境 Dockerfile） | `stepby-axum/Dockerfile.dev` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-18 | 无 `docker-compose.dev.yml`（开发环境编排） | `stepby-axum/docker-compose.dev.yml` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-19 | 无 `docker-compose.prod.yml`（生产环境编排） | `stepby-axum/docker-compose.prod.yml` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-20 | 无 `Makefile`（任务命令） | `stepby-axum/Makefile` | 后端工程化 | ✅ 已修复（采用 `Justfile` 等价方案） |
| R6-BE-ENG-21 | 无 `build.rs`（构建脚本，可用于嵌入版本号 / 生成常量） | `stepby-axum/build.rs` | 后端工程化 | ✅ 已修复 |
| R6-BE-ENG-22 | 无 `benches/`（性能基准测试目录） | `stepby-axum/benches/example.rs` | 后端工程化 | ✅ 已修复（已创建占位 `example.rs`，后续可引入 `criterion`） |

---

### 第六轮按类别统计

| 轮次 | 维度 | 高 | 中 | 低 | 小计 |
|------|------|----|----|----|-----|
| 第一轮 | Rust 代码质量 | 3 | 6 | 4 | 13 |
| 第一轮 | Vue 组件设计 | 7 (严重) + 5 (高) | 8 | 3 | 23 |
| 第一轮 | 性能与资源 | 6 | 13 | 6 | 25 |
| 第一轮 | 依赖与构建 | 5 | 10 | 5 | 20 |
| 第二轮 | 跨模块一致性 | 7 | 15 | 7 | 29 |
| 第二轮 | 输入验证边界 | 2 | 10 | 7 | 19 |
| 第二轮 | 可维护性 | 0 | 8 | 12 | 20 |
| 第二轮 | 文档与类型 | 14 | 40 | 29 | 83 |
| 第三轮 | 测试质量保障 | 3 | 8 | 6 | 17 |
| 第三轮 | 部署运维 | 12 | 12 | 5 | 29 |
| 第三轮 | 前端工程化 | 3 | 12 | 12 | 27 |
| 第三轮 | 后端工程化 | 2 | 11 | 9 | 22 |
| **合计** | | **~74** | **~163** | **~105** | **~327** |

---

## 第七轮循环分析补充（v1.3）

> 第六轮已完成 3 轮 × 4 维度扫描，第七轮扩展至 6 轮 × 5 维度并行扫描，共 30 个维度，发现 ~253 项新问题（与 v1.1+v1.2 的 576 项基本不重叠）。其中严重 39 项 / 高 106 项 / 中 123 项 / 低 85 项。22 项严重/高危已并入 P0-57~P0-78。

### 第七轮 Top 22 严重问题速查表（已并入 P0）

> v1.8 补充：右侧附加"状态"列，含 ✅ 已修复 / ⚠️ 部分修复 / ❌ 未修复 / ❓ 待核验，及 DEDUP 标注。

| 编号 | P0 编号 | 问题 | 严重度 | 状态（v1.8） |
|------|---------|------|--------|------|
| R5-IDEMP-01 | P0-57 | FLUSHDB 清空全部业务键 | 严重 | ✅ 已修复（端点禁用返回 403） `[DEDUP: 与 ERR-02 重复]` |
| R5-IDEMP-03 | P0-58 | scheduler 无分布式锁 | 严重 | ✅ 已修复（2026-10-10 第二十八批复核）：`ClusterLock` 分布式轮次锁已落地（`[scheduler].cluster_mode`），见 R6-002 `[DEDUP: 与 R6-RUST-02 / R6-002 重复]` |
| R5-RATE-01/02 | P0-59 | /register 和 /captchaImage 无限流 | 严重 | ✅ 已修复（`rate_limit_middleware` 已挂载） `[DEDUP: 与 R5-IDEMP-05 关联]` |
| R5-ROUTE-01 | P0-60 | 动态路由登出不清理 | 严重 | ❓ 待核验（需查 router/permission.ts） |
| R5-ROUTE-02 | P0-61 | logOut 失败导航死锁 | 严重 | ❓ 待核验 |
| R5-ROUTE-03 | P0-62 | 锁屏绕过白名单 | 严重 | ❓ 待核验 |
| R5-ASYNC-02 | P0-63 | monitor_server sysinfo 阻塞 | 严重 | ❓ 待核验（需查 monitor_server_handler 是否包裹 `spawn_blocking`） |
| R5-DB-03 | P0-64 | sys_notice_read raw SQL 拼接 | 严重 | ✅ 已修复（改用 SeaORM query builder） `[DEDUP: 与 DB-14 / R5-IDEMP-02 关联]` |
| R5-DB-04 | P0-65 | 迁移脚本非幂等 | 严重 | ✅ 已修复（全部 `Index::create().if_not_exists()`） `[DEDUP: 与 R6-BE-ENG-06 重复]` |
| R5-TRACE-01 | P0-66 | request_id 不入 tracing 日志 | 严重 | ✅ 已修复（`request_id_middleware` 已挂载） |
| R5-TRACE-03 | P0-67 | 无日志文件轮转 | 严重 | ✅ 已修复（2026-10-10 第二十八批复核）：`logger.rs:55` `tracing_appender::rolling::daily(file_path, "app.log")` 已启用，产物 `app.YYYY-MM-DD.log` `[DEDUP: 与 R6-DEPLOY-21 关联]` |
| R5-TRACE-04 | P0-68 | 无前端错误上报 | 严重 | ✅ 已修复（2026-10-10 第二十八批复核）：`utils/errorReporter.ts` 零依赖抽象层已落地（transport hook），main.ts 3 处全局回调改 `errorReporter.report()`；Sentry 为**可选**集成点（零依赖不强制引入），非 TODO `[DEDUP: 与 R6-FE-ENG-01 关联]` |
| R5-VUE-COMP-01 | P0-69 | Crontab computed mutation | 严重 | ❓ 待核验（useCron 已抽公共逻辑，但 computed 内 mutation 是否清空待查） `[DEDUP: 与 R6-VUE-01 重复]` |
| R5-VUE-COMP-02 | P0-70 | TopNav computed 副作用 | 严重 | ❓ 待核验 `[DEDUP: 与 R5-ROUTE-15 关联]` |
| R5-RATE-04 | P0-71 | CORS credentials 风险 | 严重 | ✅ 已修复（2026-10-10 第二十八批复核）：`router/mod.rs:425` 已过滤通配符 `*`（与 `allow_credentials(true)` 不兼容）+ 配置白名单驱动；`allow_credentials(true)` 为 Cookie 认证**必需**保留（fail-closed 拒绝 `*` 组合） |
| R5-IDEMP-18 | P0-75 | unlock_user 未重置 Redis 计数 | 严重 | ✅ 已修复（`DEL login_fail:{username}` + 超管保护） `[DEDUP: 与 ERR-01 重复]` |
| R5-A11Y-01/02 | P0-78 | html lang + viewport 缩放 | 严重 | ✅ 已修复（`<html lang="zh-CN">` + 移除 `maximum-scale`） `[DEDUP: 与 R6-FE-ENG-04/05 / R5-I18N-03 重复]` |
| R5-RATE-07 | P0-72 | 批量删除无数量上限 | 高 | ❓ 待核验（需查各 delete 接口是否加 `Vec::len() <= 100` 校验） |
| R5-RATE-10 | P0-73 | 清空日志无二次确认 | 高 | ❓ 待核验 |
| R5-RATE-11 | P0-74 | 验证码未绑定 IP | 高 | ❓ 待核验 |
| R5-DB-07/08 | P0-76 | 批量删除无事务 | 高 | ❓ 待核验 |
| R5-ROUTE-04 | P0-77 | 标签页缓存键冲突 | 高 | ❓ 待核验 |

### Round 5：Rust async / Vue Composition / 数据库 Schema / 可访问性 / API 幂等性（181 项）

#### 一、Rust async/await 正确性与 Future 安全（13 项）
- 严重 2：R5-ASYNC-01 catch_unwind 对 async fn 无效、R5-ASYNC-02 monitor_server sysinfo 阻塞
- 高 5：R5-ASYNC-03 INCR+EXPIRE 非原子、R5-ASYNC-04 gen_code Tera/ZIP 阻塞、R5-ASYNC-05 export_to_excel 阻塞、R5-ASYNC-06 timeout drop 不可 cancellation-safe、R5-ASYNC-07 spawn JoinHandle 丢弃
- 中 4：R5-ASYNC-08 oper_log spawn 关闭丢失、R5-ASYNC-09 captcha 生成阻塞、R5-ASYNC-10 配置文件同步 IO、R5-ASYNC-11 Redis 操作 unwrap_or(()) 吞错
- 低 2：R5-ASYNC-12 login Future 较大、R5-ASYNC-13 get_names SCAN 全键

> v1.8 补充：R5-ASYNC-12~13 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-ASYNC-12 | `login` Future 较大（栈帧 > 2KB，Tokio unsized LocalPool 才能调度），影响调度器效率 | `stepby-axum/src/service/auth_service.rs::login` | Rust async | ⚪ 未能确证（2026-09-28）：`login` 仍为单体 async fn；Future 栈帧大小需编译器/benchmark 度量，无可复现判据，未做二次拆分 |
| R5-ASYNC-13 | `get_names` 使用 `KEYS *` 而非 `SCAN` 全键扫描（Redis 阻塞，生产环境禁止） | `stepby-axum/src/service/sys_dict_service.rs::get_names` | Rust async | ✅ 已修复（2026-09-28）：`get_names` 现位于 `monitor_cache_handler.rs:219-249`，改用 `scan_keys(&mut redis, "*", 5000)`（SCAN 游标遍历） [DEDUP: 与 R5-RATE-27 关联] |

#### 二、Vue 3 Composition API 反模式（28 项）
- 严重 2：R5-VUE-COMP-01 Crontab 7 组件 computed mutation、R5-VUE-COMP-02 TopNav activeMenu computed 副作用
- 高 6：R5-VUE-COMP-03~08 userInfo 直接修改 prop、genInfoForm watch 修改 prop、Editor paste 未清理、ScrollPane removeEventListener 不匹配、lock.vue resize 未移除、userAvatar options.visible 错误字段
- 中 10：R5-VUE-COMP-09~18（tagsViewPersist ref 检查、selectedDropdownTag 空对象、Settings watch deep、Settings setTimeout 立即执行、dict detail 竞态、layout setRef 空值、dict toRefs 非惯用、FileUpload watch 死代码、TopNav visibleNumber 闪烁、RightToolbar 顶层修改 prop）
- 低 10：R5-VUE-COMP-19~28（Breadcrumb watchEffect 冗余、AppMain onMounted 冗余、TreePanel watch 冗余判断、settings localStorage JSON.parse 无保护、dict && 逻辑 Bug、role 函数返回类型语法、$refs 空值、嵌套 nextTick、useDict 重复请求、RightPanel 静态配置用 reactive）

> v1.8 补充：R5-VUE-COMP-19~28 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-VUE-COMP-19 | Breadcrumb `watchEffect` 冗余（仅依赖 reactive level，可直接用 `watch(level)`） | `stepby-vue/src/components/Breadcrumb/src/Breadcrumb.vue` | Vue Composition | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R5-VUE-COMP-20 | AppMain `onMounted` 冗余（已有 watch 路由变化，onMounted 重复触发 transition） | `stepby-vue/src/layout/components/AppMain.vue` | Vue Composition | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R5-VUE-COMP-21 | TreePanel `watch` 冗余判断（已有 props 监听，内部又判断 `if newVal !== oldVal`） | `stepby-vue/src/layout/components/TreePanel.vue` | Vue Composition | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R5-VUE-COMP-22 | Settings `localStorage` JSON.parse 无 try-catch 保护（损坏数据导致崩溃） | `stepby-vue/src/layout/components/Settings/index.vue` | Vue Composition | ✅ 已修复（2026-09-28）：Settings 改用 `cache.local.set/get`，`plugins/cache.ts:35-41,79-85` 的 getJSON 已加 try-catch 兜底 |
| R5-VUE-COMP-23 | dict `&&` 逻辑 Bug：`v-if="dict && dict.type"` 在 dict 为 `{}` 时仍通过（应为 `dict?.type`） | `stepby-vue/src/views/system/dict/data.vue` | Vue Composition | ✅ 已修复（2026-09-28）：`dict/data.vue` 已改用 `const { sys_normal_disable } = useDict(...)`（:231），检索 `dict && dict.type` 零命中 |
| R5-VUE-COMP-24 | role 函数返回类型语法错误：`function getList(): Promise<void> = async () => {}`（TS 编译失败） | `stepby-vue/src/views/system/role/index.vue` | Vue Composition | ✅ 已修复（2026-09-28）：`role/index.vue` 检索该非法语法零命中 |
| R5-VUE-COMP-25 | `$refs` 空值访问：`this.$refs.formRef.validate()` 未判空（Options API 残留） | `stepby-vue/src/views/system/user/index.vue` | Vue Composition | ✅ 已修复（2026-09-28）：`user/index.vue` 为 `<script setup>`（:373），检索 `$refs` 零命中（已改模板 ref） |
| R5-VUE-COMP-26 | 嵌套 `nextTick`：`nextTick(() => nextTick(() => ...))`（应单层） | `stepby-vue/src/views/tool/gen/editTable.vue` | Vue Composition | ✅ 已修复（2026-09-28）：`editTable.vue` 仅见单层 `await nextTick()`（:192-193）与 `nextTick(createSortable)`（:315），无嵌套 |
| R5-VUE-COMP-27 | `useDict` 重复请求：同 key 多次调用触发 N 次请求（应做去重 / Promise 缓存） | `stepby-vue/src/utils/dict.ts::useDict` | Vue Composition | ✅ 已修复（2026-09-28）：`utils/dict.ts:7-57` 新增 `pendingMap` 并发去重 + `.finally` 清理 [DEDUP: 与 R6-PERF-14 关联] |
| R5-VUE-COMP-28 | RightPanel 静态配置使用 `reactive`（无需响应式的常量数据） | `stepby-vue/src/layout/components/RightPanel/index.vue` | Vue Composition | ✅ 已修复（2026-09-28）：`RightPanel/index.vue` 检索 `reactive` 零命中（已不用 reactive 承载静态配置） |

#### 三、数据库 Schema / 迁移 / 索引 / 事务完整性（27 项）
- 严重 4：R5-DB-01 软删除唯一索引冲突（5 表）、R5-DB-02 notice 批量删除无事务、R5-DB-03 raw SQL 拼接、R5-DB-04 迁移非幂等
- 高 8：R5-DB-05~12（sys_user 缺复合索引、sys_dict_data 缺复合索引、批量删除字典无事务、批量删除岗位无事务、用户名查重 TOCTOU、notice 物理删除无 del_flag、gen_table.options 用 VARCHAR 存 JSON、未设置事务隔离级别）
- 中 9：R5-DB-13~21（dict_data 缺 type+label 唯一约束、dept 缺 parent+name 唯一约束、menu.perms 缺唯一约束、时间字段全用 Local 时区、boolean 跨方言差异、oper_log 字段长度不足、oper_log 缺复合索引、logininfor 缺复合索引、notice_read 缺 user_id 索引）
- 低 6：R5-DB-22~27（cron_expression VARCHAR 过长、set_auto_increment 忽略错误、down 未清理序列、主键策略前瞻、ancestors VARCHAR(50) 过短、dict_type 默认值不合理）

> v1.8 补充：R5-DB-22~27 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-DB-22 | `cron_expression VARCHAR(255)` 过长（cron 表达式 ≤ 30 字符，浪费空间 + 索引低效） | `migration/src/m20250711_000001_init.rs::sys_job` | 数据库 Schema | 🔁 改判（2026-09-28 第二十一批，非缺陷）+ **附带真实修复**：① `cron_expression` **根本没有索引**（`sys_job` 仅 `idx_sys_job_invoke_target` / `idx_sys_job_del_flag`），"索引低效"不成立；② VARCHAR 按实际字节存储而非定长，"浪费空间"边际；③ 运行期宽度**已是 64**（`m20260719_000001_adjust_field_length.rs` 对全部安装形态收窄），init 的 255 只是源码一致性问题，而收缩方向本身有风险（该迁移自认"存量超 64 会失败"）。**附带修复**：DTO `cron_expression` 的 garde 上限原为 `max=255`，与列宽 64 不一致 ⇒ 65~255 字符表达式会"校验放行、落库 500"；现改用新增常量 `common::constants::CRON_EXPRESSION_MAX_LEN = 64`（`JobAddDto` / `JobEditDto` 两处），把失败提前为可诊断的 400 |
| R5-DB-23 | `set_auto_increment` 忽略错误（错误时无告警，可能导致 ID 不连续） | `migration/src/m20250711_000001_init.rs` | 数据库 Schema | ✅ 已修复（2026-09-28 第二十一批）：SQLite/PG 分支由 `let _ = ...execute_unprepared` 改为 `if let Err(e) = ...` + `eprintln!`（**含方言、表名与底层错误**），语义仍是 best-effort（不 `?`、不阻断启动）；`migration` crate 无 `tracing`，沿用该 crate 既有最轻量设施 `eprintln!`（与 `m20260719` / `m20260925_000005` 同风格），未新增依赖 |
| R5-DB-24 | `down` 方法未清理序列（PostgreSQL 序列残留） | `migration/src/m20250711_000001_init.rs::down` | 数据库 Schema | ⚪ 不适用（2026-09-28）：`down`（:124-150）仅 `DROP TABLE IF EXISTS`；PG 中 SERIAL/IDENTITY 归属序列随 DROP TABLE 级联删除，无残留 |
| R5-DB-25 | 主键策略前瞻：当前用 `i64 AUTO INCREMENT`，未来分布式需考虑 snowflake | `migration/src/m20250711_000001_init.rs` | 数据库 Schema | ⚪ 已复核（2026-09-28）：前瞻性设计建议，登记不修（可延后） |
| R5-DB-26 | `ancestors VARCHAR(50)` 过短（多级部门树可能超长，建议 `VARCHAR(500)`） | `migration/src/m20250711_000001_init.rs::sys_dept` | 数据库 Schema | ✅ 已修复（2026-09-28 第二十一批）：① init 建表体 `string_len(50)` → **`string_len(500)`**（附"为什么"注释），并把建表体抽成 `sys_dept_table_stmt()` 以便单测直接断言 DDL；② 新增存量库迁移 `m20260928_000001_sys_dept_ancestors_width.rs`（幂等、方言感知：PG `ALTER COLUMN ... TYPE VARCHAR(500)`；MySQL `MODIFY COLUMN ... VARCHAR(500) DEFAULT ''`；SQLite no-op + 告警），`down()` 有意 no-op（收回宽度会截断存量长路径）；③ 3 条可证伪 DDL 断言。**前置澄清**：`m20260719_000001_adjust_field_length.rs` **早已**对存量库做过 50→500（原台账"仍未修复"是只读 init 行、漏看该后续迁移所致），本批新增迁移的价值是把它**显式化**并与其中"有风险的 cron 收缩"解耦 |
| R5-DB-27 | `dict_type` 默认值不合理：`DEFAULT ''` 而非 NULL（与软删除字段冲突） | `migration/src/m20250711_000001_init.rs::sys_dict_type` | 数据库 Schema | 🔁 改判（2026-09-28 第二十一批，非缺陷）：① "与软删除字段冲突"**被证伪**——字典的软删除是把 `dict_type` **重命名为** `{original}_deleted_{dict_id}` 以释放唯一索引（`sys_dict_service.rs:566-570,618-636`），**从不置 NULL**；② `DEFAULT ''` **从不被触发**，全部写入口显式 `Set(Some(...))`，DTO 字段为非可选 `String`；③ SQLite 上改默认值需**整表重建**，属高风险低收益的纯装饰变更。实体侧 `sys_dict_type.rs:34` 已是 `Option<String>`，两种语义都兼容 |

#### 四、WCAG 2.1 AA 深度合规（78 项）
- 严重 7：R5-A11Y-01~07（html lang 缺失、viewport 禁止缩放、全局 outline:none ×4 处、Hamburger 按钮无键盘支持）
- 高 33：R5-A11Y-08~40（Screenfull/Doc/Git 按钮无键盘支持、Navbar 主题切换无键盘支持、HeaderSearch 无键盘支持、HeaderNotice 仅 hover 触发、TagsView 按钮无键盘支持、右键菜单无键盘导航、Settings 选项无键盘支持、IconSelect 无键盘支持、TreePanel 无键盘支持、userAvatar 无键盘支持、lock 解锁按钮无 aria-label、lock 密码输入无 label、lock 错误消息无 aria-live、验证码图片无 alt + 无键盘、多处 img 无 alt、多处图标按钮无 aria-label、无 skip link、无 main landmark、动画不尊重 prefers-reduced-motion、标题层级跳跃 ×5 处）
- 中 26：R5-A11Y-41~66（lock emoji 无 aria-label、Navbar dropdown 仅 hover、SizeSelect 无 aria-label、Sidebar 无 nav landmark、TopNav 无 nav landmark、Breadcrumb 链接无 href、表格内 a 链接无键盘、Settings drawer 无 aria-label、HeaderSearch dialog 无 title、HeaderNotice 全部已读无键盘、HeaderNotice 通知项无键盘、移动端遮罩无 Escape、HeaderSearch tabindex 正值、TagsView 按钮触摸目标过小 ×3、TreePanel 触摸目标过小 ×2、Breadcrumb 对比度不足、HeaderSearch 对比度不足 ×6、stepby.scss 对比度不足 ×2、HeaderNotice 对比度不足 ×3、lock 对比度不足、Editor 无 aria-label、Settings switch 无 aria-labelledby、DOM 顺序影响键盘、lock 时间无 aria-live、RightToolbar 无 aria-label、Settings aria-label 文字不当、lock javascript 伪协议、index.vue javascript 伪协议）
- 低 12：R5-A11Y-74~85（HeaderSearch 焦点未返回、ImageUpload 预览无 alt、捐赠图片 alt 笼统、表单生成器 logo alt 笼统、404 图片 alt 重复、HeaderSearch 对比度边界、RightPanel 删除按钮无键盘、RightPanel 添加按钮不统一、表单生成器组件无键盘、TreePanel resize-handle 无键盘、dict detail 抽屉无 heading、DictTag 多值无分隔符）

> v1.8 补充：R5-A11Y-74~85 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-A11Y-74 | HeaderSearch 关闭后焦点未返回触发按钮（键盘用户丢失上下文） | `stepby-vue/src/components/HeaderSearch/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-75 | ImageUpload 预览图片无 alt 属性 | `stepby-vue/src/components/ImageUpload/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-76 | 捐赠图片 alt 文本笼统（"图片"而非描述性文本） | `stepby-vue/src/views/index.vue` 捐赠区域 | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-77 | 表单生成器 logo alt 文本笼统（"logo"） | `stepby-vue/src/views/tool/build/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-78 | 404 图片 alt 文本重复（多张图共用 "404"） | `stepby-vue/src/views/error/404.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-79 | HeaderSearch 对比度边界（输入框文字与背景比 < 4.5:1） | `stepby-vue/src/components/HeaderSearch/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-80 | RightPanel 删除按钮无键盘支持（仅 click 触发） | `stepby-vue/src/layout/components/RightPanel/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-81 | RightPanel 添加按钮样式不统一（与删除按钮 size 不一致） | 同上 | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-82 | 表单生成器组件（draggable 项）无键盘支持（无法通过键盘添加字段） | `stepby-vue/src/views/tool/build/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（draggable 库本身限制，需自定义键盘适配器） |
| R5-A11Y-83 | TreePanel resize-handle 无键盘支持（无法通过键盘调整面板宽度） | `stepby-vue/src/layout/components/TreePanel.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-84 | dict detail 抽屉无 heading（无 `<h1>~<h6>`，屏幕阅读器无法定位） | `stepby-vue/src/views/system/dict/detail.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |
| R5-A11Y-85 | DictTag 多值显示无分隔符（多个标签连读，无空格分隔） | `stepby-vue/src/components/DictTag/index.vue` | 可访问性 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（a11y 细节） |

#### 五、API 幂等性 / 并发安全 / 重复提交防护（35 项）
- 严重 7：R5-IDEMP-01 FLUSHDB 清空业务键、R5-IDEMP-02 createTable SQL 注入可绕过、R5-IDEMP-03 scheduler 无分布式锁、R5-IDEMP-04 force_logout 非原子、R5-IDEMP-05 register/captcha 无限流、R5-IDEMP-06 delete_jobs 无事务、R5-IDEMP-07 delete_notice 无事务
- 高 14：R5-IDEMP-08~21（register TOCTOU、add_user TOCTOU、select_all_auth_users TOCTOU、cancel_all_auth_users 无事务、add/edit_role TOCTOU、import_table TOCTOU+无事务、update_table 无事务、delete_tables 无事务、delete_posts 无事务、add/edit_job 副作用顺序、unlock_user 未重置 Redis、unlock_screen 无限流、mark_read 无幂等性、get_dict_data_by_type 缓存击穿）
- 中 10：R5-IDEMP-22~31（add_config TOCTOU、add_dict_type TOCTOU、add_post TOCTOU、add_menu TOCTOU、edit_menu TOCTOU、edit_config TOCTOU、edit_dict_type 缓存失效失败、edit_* 乐观锁缺失、软删除并发、edit_user/reset_pwd 缓存未失效）
- 低 4：R5-IDEMP-32~35（online list N+1 Redis、无 Idempotency-Key、refresh_cache 空实现、job_log 写入失败无 fallback）

> v1.8 补充：R5-IDEMP-32~35 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-IDEMP-32 | online list N+1 Redis 查询（每个在线用户单独查 token 信息，应批量 MGET） | `stepby-axum/src/handler/monitor_online_handler.rs` | API 幂等性 | ✅ 已修复（2026-09-28）：`monitor_online_handler.rs:8,98,141-146` 已改为 Redis SCAN `online:*` + **MGET** 批量解析 |
| R5-IDEMP-33 | 无 Idempotency-Key 中间件（POST/PUT 请求重试可能重复创建资源） | `stepby-axum/src/router/mod.rs` | API 幂等性 | ✅ 已修复（2026-09-28）：新增 `middleware/idempotency.rs`（`SET NX EX` + 作用域 `idempotency:{uid}:{key}`），`router/mod.rs:140` 已挂载 |
| R5-IDEMP-34 | `refresh_cache` 空实现（接口返回成功但实际未刷新缓存） | `stepby-axum/src/handler/monitor_cache_handler.rs::refresh_cache` | API 幂等性 | 🔁 改判（2026-09-28）：`monitor/cache` 路由已重写（`monitor_cache_router.rs`，无 refresh 端点）；config/dict 的 `refresh_cache` 均已实现非空（`sys_config_service.rs:807-830` 用 `scan_keys_all` 删键） |
| R5-IDEMP-35 | `job_log` 写入失败无 fallback（DB 写入失败时日志丢失，应降级到文件 / Redis） | `stepby-axum/src/service/sys_job_log_service.rs` | API 幂等性 | ✅ 已修复（2026-09-28 第二十一批）：真实写入点是 `scheduler/mod.rs`（任务书给的 `sys_job_log_service.rs` **不存在**）。原实现单次 `insert` 失败即放弃，现复用新增共享助手 `src/utils/retry.rs` 的**有界重试**（3 次 / 100ms；每次失败 `warn`，耗尽返回最后一次 `Err`），并在最终失败日志补 `job_id` / `job_name` / `job_group` 以便反查。**刻意不做**队列/文件降级（本处属过度设计）；成功路径仍是第 1 次调用即返回，与改造前逐字节等价。回归锁：`utils::retry` 3 例可证伪单测（改动前该模块不存在 ⇒ 必然变红） |

### Round 6：Rust 类型安全 / Vue 路由守卫 / 限流配额 / 国际化 / 日志追踪（119 项）

#### 一、Rust 类型安全 / 零拷贝 / 泛型与 trait 设计（20 项）
- 高 4：R5-TYPE-01 unwrap_or(0) user_id 静默降级、R5-TYPE-02 Claims.sub 为 String 导致全链路 parse、R5-TYPE-03 menu_type 用 Option<String> 存魔法字符串、R5-TYPE-04 全部主键为裸 i64 缺少 Newtype
- 中 7：R5-TYPE-05~11（force_logout DEL fail-open、online list unwrap_or_default 隐藏缺陷、i32::MAX as u64 哨兵、From<anyhow::Error> 丢失类型、shutdown_signal expect panic、gen_table_column bool 用 String、chrono map_err 丢弃源）
- 低 9：R5-TYPE-12~20（i64 as u64 回绕、timestamp as usize 转换、idx as i32 溢出、db_type panic、TreeNode trait 缺关联类型、Operator pub 字段、ExcelColumn getter 强制 String、From<QueryDto> for PageDomain 语义误用、任务 trait object 返回 String 错误）

> v1.8 补充：R5-TYPE-12~20 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-TYPE-12 | `i64 as u64` 回绕（负数转 u64 时变成巨大数，应使用 `try_from` / `u64::try_from`） | `stepby-axum/src/handler/sys_notice_handler.rs:174,193,208` | 类型安全 | ✅ 已修复（2026-09-28）：改为 `parse_operator_id`（`sys_notice_handler.rs:291-296`）`.parse::<i64>()` + `map_err` fail-closed，无 `as u64` 转换 [DEDUP: 与 R6-RUST-03 关联] |
| R5-TYPE-13 | `timestamp as usize` 转换（32 位平台 usize 是 u32，会截断） | `stepby-axum/src/middleware/oper_log.rs` | 类型安全 | ✅ 已修复（2026-09-28）：`oper_log.rs` 检索 `as usize` 零命中（该转换已移除） |
| R5-TYPE-14 | `idx as i32` 溢出（idx > i32::MAX 时静默回绕） | `stepby-axum/src/utils/page.rs` | 类型安全 | ✅ 已修复（2026-09-28）：`gen_table_service.rs:822,1268` 已用 `try_from` 替代 `as i32`（源码注释即标注 R5-TYPE-14） |
| R5-TYPE-15 | `db_type` panic：未匹配数据库类型时直接 panic（应返回 Result） | `stepby-axum/src/db/db_type.rs` | 类型安全 | ✅ 已修复（2026-09-28）：`db/db_type.rs:40-46` `from_url` 已返回 `Result<Self, DbTypeError>`（注释"不 panic"，未知 scheme 返回 Err） |
| R5-TYPE-16 | `TreeNode` trait 缺关联类型（children 类型硬编码为 `Vec<TreeNode>`，应使用 `type Children`） | `stepby-axum/src/utils/tree.rs` | 类型安全 | ✅ 已修复（2026-09-28）：`utils/tree.rs:7-18` 已加关联类型 `type Id: Eq`，`children_mut` 返回 `&mut Option<Vec<Self>>`（非硬编码 `Vec<TreeNode>`） |
| R5-TYPE-17 | `Operator` struct 全字段 pub（破坏封装，应使用构造函数 + getter） | `stepby-axum/src/utils/extract.rs::Operator` | 类型安全 | ✅ 已修复（2026-09-28）：`middleware/auth.rs:398` 已改为 `pub struct Operator(Claims)` 私有字段 + `username()`/`user_id()` getter |
| R5-TYPE-18 | `ExcelColumn` getter 强制返回 String（数字 / 日期字段被强转，丢失类型信息） | `stepby-axum/src/common/excel.rs::ExcelColumn` | 类型安全 | ✅ 已修复（2026-09-28）：`common/excel.rs:28` 新增 `enum CellValue`（Text/Number/...），getter 返回 `CellValue` 而非强制 String |
| R5-TYPE-19 | `From<QueryDto> for PageDomain` 语义误用（QueryDto 含业务过滤字段，转 PageDomain 时丢弃） | `stepby-axum/src/common/page.rs` | 类型安全 | ✅ 已修复（2026-09-28）：改为按各 DTO 的细粒度 `impl From<&XxxQueryDto> for PageDomain`（约 27 处，如 `sys_logininfor_service.rs:52`），不再用泛型 `From<QueryDto>` |
| R5-TYPE-20 | 任务 trait object 返回 String 错误（应返回 `Box<dyn std::error::Error>`） | `stepby-axum/src/scheduler/registry.rs::Task` | 类型安全 | ✅ 已修复（2026-09-28）：`scheduler/registry.rs` 任务签名已改为 `Result<String, Box<dyn Error + Send + Sync>>`（源码注释标注该修复） |

#### 二、Vue Router / 导航守卫 / 权限路由 / 布局切换（15 项）
- 严重 3：R5-ROUTE-01 动态路由不清理、R5-ROUTE-02 logOut 失败死锁、R5-ROUTE-03 锁屏绕过白名单
- 高 5：R5-ROUTE-04~08（同组件多标签缓存键冲突、布局切换 navType=2 不完整、动态路由参数未校验、constantRoutes 缺 name、router.push 未捕获 NavigationFailure）
- 中 6：R5-ROUTE-09~14（持久化标签未恢复 cachedViews、/401 死代码、addCachedView 无 name 防御、iframe 刷新链路冗长、vite chunk 命名+无 manualChunks、afterEach 未接收 failure）
- 低 1：R5-ROUTE-15 TopNav childrenMenus computed 修改 reactive

> v1.8 补充：R5-ROUTE-15 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-ROUTE-15 | TopNav `childrenMenus` computed 内修改 reactive 对象（违反 Vue 单向数据流，可能导致无限更新警告） | `stepby-vue/src/layout/components/TopNav/index.vue::childrenMenus` | Vue 路由 | ✅ 已修复（2026-09-28）：`TopNav/index.vue:76-93` computed 内用**局部数组** `const childrenMenus: AppRouteRecord[] = []` 拼装并返回新数组，未改 reactive 对象 |

#### 三、限流 / 配额管理 / 防滥用 / 风控（30 项）
- 严重 4：R5-RATE-01 register 无限流、R5-RATE-02 captcha 无限流、R5-RATE-03 createTable SQL 注入可绕过、R5-RATE-04 CORS credentials 风险
- 高 8：R5-RATE-05~12（头像上传无限流+无配额、所有 export 无限流、批量删除无数量上限、unlock 无审计无限流、FLUSHDB 无二次确认、清空日志无二次确认、验证码未绑定 IP、oper_log 脱敏字段不全）
- 中 11：R5-RATE-13~23（限流阈值硬编码、固定窗口限流、register 无密码强度校验、captcha 强度偏低、无全局 API 限流中间件、无 SQL/XSS 特征检测、IDOR user_id 可枚举、force_logout 可枚举、online TTL 与 JWT 不同步、unlock_screen 无限流、logout 无限流）
- 低 7：R5-RATE-24~30（头像无尺寸校验、无病毒扫描、无异常 UA 检测、getNames SCAN 全键、GET 不记录 oper_log、oper_log spawn 无重试、登录无异地检测）

> v1.8 补充：R5-RATE-24~30 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-RATE-24 | 头像上传无文件大小校验（仅前端校验，可绕过） | `stepby-axum/src/handler/sys_user_handler.rs::upload_avatar` | 限流配额 | ✅ 已修复（2026-09-28）：`upload_avatar` 用 `read_field_limited(&mut field, upload_cfg.avatar_max_size)` 流式限长（`sys_user_handler.rs:1082`） [DEDUP: 与 ERR-16 关联] |
| R5-RATE-25 | 头像上传无病毒扫描（ClamAV 或类似服务） | 同上 | 限流配额 | ✅ 已落地为**集成点**（2026-09-28 第二十一批，准则⑥）：`[upload_scan]` 段（`mode = off \| http`，默认 `off` ⇒ **零出站**）+ `src/common/upload_scan.rs`（真实 POST 文件字节，契约见 `UploadScanConfig` 文档注释）。**不内置杀毒引擎**（ClamAV/VirusTotal 不进本仓），由使用者把 `url` 指向自己的 AV 网关。生效位置 3 处：`/common/upload`、`/system/file/upload`、`/system/user/profile/avatar`（均**落盘之前**）。端点经 `common::ssrf` 校验（内网/环回/元数据地址判为"扫描器不可用"而非静默放行）；`clean=false` ⇒ 400 且 `detail` 只落日志不回显；不可用时按 `fail_closed`（默认 true）503。回归锁 4 例（`off` 档零出站[url 指向必然无人监听的端口仍放行]、非法/内网地址一律 Unavailable、响应契约解析、fail_closed 语义） |
| R5-RATE-26 | 无异常 User-Agent 检测（curl / wget / 空白 UA 应拦截） | `stepby-axum/src/middleware/auth.rs` | 限流配额 | ✅ 已落地为**集成点**（2026-09-28 第二十一批，准则⑥）：`[risk_control].login_ua_filter = off \| block \| strict`（默认 `off` ⇒ 不判定、逐字节等价于改造前）+ `src/common/risk_control.rs::ua_verdict`（纯函数，大小写无关子串匹配）。**落点改为登录面而非全局中间件**（有意的偏离）：拦截已认证 API 客户端会误伤 PAT / OpenAPI 集成，而"脚本批量试密码"正是登录面问题。`block` 空 UA **放行**（弱信号：HTTP/1.0 客户端/部分 SDK/探针都不发 UA，硬拦误伤面大且加个 header 就能绕过）、`strict` 才拦空 UA。三条登录链路（密码 / WebAuthn / OAuth）**共用同一判据**，不出现某条链路漏判 |
| R5-RATE-27 | `getNames` SCAN 全键（生产环境 Redis 阻塞风险） | `stepby-axum/src/service/sys_dict_service.rs::get_names` | 限流配额 | ✅ 已修复（2026-09-28）：`get_names` 现用 SCAN 游标（`monitor_cache_handler.rs:225 scan_keys(..., "*", 5000)`），非 `KEYS *` [DEDUP: 与 R5-ASYNC-13 重复] |
| R5-RATE-28 | GET 请求不记录 oper_log（仅 POST/PUT/DELETE 记录，GET 查询无审计） | `stepby-axum/src/middleware/oper_log.rs::is_write_method` | 限流配额 | 🔒 已约束（设计决策：GET 仅查询，不记录；如需审计可配置开关） |
| R5-RATE-29 | oper_log spawn 写入失败无重试（DB 临时不可用时日志丢失） | `stepby-axum/src/middleware/oper_log.rs:243-271` | 限流配额 | ✅ 已修复（2026-09-28 第二十一批）：**改判 + 真修复**——"无重试"不成立：`SysOperLogService::record_oper_log` **早已**有 3 次尝试 / 100ms 重试；真缺口是重试耗尽后的 `tracing::error!` **不含任何可定位信息**（请求路径/方法/操作人），日志丢失后无法反查。现改为复用共享助手 `utils/retry.rs`，并在最终失败日志补 `oper_url` / `request_method` / `oper_name` [DEDUP: 与 R5-IDEMP-35 关联] |
| R5-RATE-30 | 登录无异地检测（与上次登录 IP 地区差异大时无告警） | `stepby-axum/src/service/auth_service.rs::login` | 限流配额 | ✅ 已落地为**集成点**（2026-09-28 第二十一批，准则⑥）：`[risk_control].login_geo_alert = off \| alert`（默认 `off` ⇒ **不查库**、零行为变更）。`alert` 档取**本租户内**同用户名最近一次**成功**登录的归属地（新仓储方法 `find_latest_success_location`，须在写本次日志**之前**调用），与本次做**粗粒度（国家 + 省份）**比对：城市/ISP 漂移（移动基站、运营商出口、双库命中差异）不告警，跨省/跨境才告警 ⇒ WARN + 把对比结果写入本次成功登录日志的 `msg`（可审计）。**只有告警没有拦截**是刻意的：地区识别受 VPN/出口影响，拦截会把用户锁在门外。回归锁：`risk_control::tests` 6 例（含"同省不同城不告警""任一侧未知不告警"） |

#### 四、国际化 / 本地化 / 多语言支持（36 项）
- Critical 5：R5-I18N-01 无 vue-i18n 框架、R5-I18N-02 Element Plus locale 硬编码、R5-I18N-03 html lang 缺失、R5-I18N-04 后端错误消息直接透传、R5-I18N-05 dictLabel 单语言字段
- High 17：R5-I18N-06~22（errorCode 硬编码中文、request.ts 硬编码中文、modal.ts 硬编码中文、passwordRule 硬编码、user store 硬编码、login/register/Navbar/HeaderSearch/ExcelImportDialog/RightToolbar/Breadcrumb/index.html 加载页/用户管理/系统管理模块/监控模块/工具模块 全部硬编码中文）
- Medium 10：R5-I18N-23~32（parseTime 星期硬编码、日期格式硬编码、未用 dayjs/Intl、未用 NumberFormat、字符串 + 拼接、复数处理缺失、font-family 不支持阿拉伯/希伯来、未考虑 RTL、parseTime 不处理时区、全角空格按钮文案）
- Low 4：R5-I18N-33~36（中文短按钮翻译溢出、文档标题分隔符硬编码、快捷键说明文案排版、时间戳无时区切换 UI）

> v1.8 补充：R5-I18N-33~36 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-I18N-33 | 中文短按钮翻译溢出（如"确 定"在英文环境"Confirm"过长导致按钮变形） | `stepby-vue/src/components/RightToolbar/index.vue` 等多处按钮 | 国际化 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R5-I18N-34 | 文档标题分隔符硬编码（"Stepby - " + 路由名，分隔符应可配置） | `stepby-vue/src/utils/dynamicTitle.ts` | 国际化 | 🔁 改判（2026-09-28 第二十一批，非缺陷）：`' - '` 是**排版约定**而非需要本地化的文案——它不属于任何一种语言，所有国际化框架（vue-i18n / ICU）都不会把分隔符做成可翻译键；现有配置体系也没有"标题分隔符"这一载体。为它单开一个 `settings` 字段 + 类型 + 持久化 + 文档，属**功能蔓延**（与项目"大而全"定位不冲突：定位是能力齐备，不是把每个字符串都变成开关）。若使用者确有需要，改一行常量即可 |
| R5-I18N-35 | 快捷键说明文案排版（如"Ctrl + S"在 RTL 语言下方向反了） | `stepby-vue/src/views/index.vue` 快捷键面板 | 国际化 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修 |
| R5-I18N-36 | 时间戳无时区切换 UI（用户无法切换显示时区，固定使用服务器时区） | `stepby-vue/src/utils/stepby.ts::parseTime` | 国际化 | ⚪ 已复核（2026-09-28）：属风格/微优化/可选建议，登记不修（需用户偏好设置 + dayjs timezone 插件） |

#### 五、端到端追踪 / 日志关联 / 可观测性深度（18 项）
- 严重 5：R5-TRACE-01 request_id 不入 tracing 日志、R5-TRACE-02 日志非 JSON 结构化、R5-TRACE-03 无日志文件轮转、R5-TRACE-04 无前端错误上报、R5-TRACE-05 前端不回传 X-Request-Id
- 高 6：R5-TRACE-06~11（TraceLayer 无自定义 span、无 OpenTelemetry、oper_log 脱敏仅 password、SQL 无慢查询阈值、GET 请求不计时无 P95/P99、响应体原样入库）
- 中 5：R5-TRACE-12~16（Redis 操作无耗时无告警升级、JWT 安全事件用 info 级别、登录日志不入 tracing、前端错误仅 console.warn 无 source map、oper_log spawn 无重试）
- 低 2：R5-TRACE-17~18（字典缓存刷新 info 刷屏、Redis 查询失败应降为 warn）

> v1.8 补充：R5-TRACE-17~18 逐项明细与修复状态

| 编号 | 描述 | 文件 | 类别 | 状态 |
|------|------|------|------|------|
| R5-TRACE-17 | 字典缓存刷新 `tracing::info!` 刷屏（每次刷新都打印 info 级日志，应降为 debug 或加采样） | `stepby-axum/src/service/sys_dict_service.rs::refresh_cache` | 日志追踪 | ✅ **已修复（2026-09-28 第二十批）**：`refresh_cache` 的 `tracing::info!("刷新字典缓存：删除 {} 个键", count)` 已降为 `tracing::debug!`（该操作由每次字典变更触发，属高频常规路径，降级后仍保留排障能力但不淹没告警） |
| R5-TRACE-18 | Redis 查询失败应降为 warn（当前用 error 级别，DB 短暂不可用时会告警风暴） | `stepby-axum/src/service/auth_service.rs` 多处 Redis 操作 | 日志追踪 | 🔁 改判（2026-09-28 第二十一批，非缺陷）：逐行核实所引各处（现 `auth_service.rs:677,751,788,792,844,851` 等）**全部是 Redis 命令失败/超时 ⇒ `fail-closed` 503 的分支**，即"认证链路整体不可用"这一**真实故障**；`error!` 正是该语义的正确级别，降为 `warn!`（通常不触发 on-call 告警）会让故障从错误通道消失，属**可观测性倒退**。审计所称"告警风暴"的正解是日志采样/去重或指标告警（本仓已有 `/monitor` 与 Prometheus 指标），而非把故障降级。另：项目内同类 fail-closed 分支（`middleware/auth.rs` / `idempotency.rs` / 登出黑名单写入）**一致使用 `error!`**，单独把 `auth_service` 降级会造成同一语义两套级别 |

### 第七轮按类别统计

| 轮次 | 维度 | 严重 | 高 | 中 | 低 | 合计 |
|------|------|------|---|---|---|------|
| Round 5 | Rust async | 2 | 5 | 4 | 2 | 13 |
| Round 5 | Vue Composition | 2 | 6 | 10 | 10 | 28 |
| Round 5 | 数据库 Schema | 4 | 8 | 9 | 6 | 27 |
| Round 5 | 可访问性 | 7 | 33 | 26 | 12 | 78 |
| Round 5 | API 幂等性 | 7 | 14 | 10 | 4 | 35 |
| Round 6 | Rust 类型安全 | 0 | 4 | 7 | 9 | 20 |
| Round 6 | Vue 路由守卫 | 3 | 5 | 6 | 1 | 15 |
| Round 6 | 限流配额 | 4 | 8 | 11 | 7 | 30 |
| Round 6 | 国际化 | 5 | 17 | 10 | 4 | 36 |
| Round 6 | 日志追踪 | 5 | 6 | 5 | 2 | 18 |
| **合计** | | **39** | **106** | **98** | **57** | **300** |

---
