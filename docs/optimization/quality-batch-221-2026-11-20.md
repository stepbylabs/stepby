# 质量批次 b221 台账（2026-11-20）— 清理区间 end 边界单源化根治 + 方言审计 cfg(test) 假绿

> **起点**：b220 完整收口（根仓 `69cc0ca`，axum `7da814b` / vue `354a1a9` gitlink 一致），
> 三仓 tracked 干净、无 stash。悬挂审计判红 1 枚（vue `63f5e81`，已确认 b219 中途 stash）。
> 十轮全量断面在 b204 跑过（全绿），b205–b220 增量轮；本轮 b221 增量轮（只测变化面）。
>
> **方案分析纪律**：每项先回码 + 可运行反例坐实根因，与候选修法对拍（b214 D6 / b220 教训：
> 不盲目单源替换，需真树零漂移证明），选最小侵入且结构根治的方案；每项落地即触发
> 四维度同类横向检索并连带修复所有同类点。凡 agent 结论必主审亲验，不采信描述。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 后端深审 | P1 数据破坏：operlog 区间清理无条件 `+1day`，b218 放宽入参后完整时刻 end 多删一整天（物理删 + 锚点，不可逆）；且 frontendError/logininfor 两个同类入口纯日期 end 漏删全天 | **真缺陷**（三处口径各自为政），收敛到 `parse_cleanup_end` 单一事实源，已落地 |
| 门禁深审 | P2 潜伏假绿：`dialect_audit.in_cfg_test` 把 raw 串内假 `#[cfg(test)]` 当真属性，吞掉生产 SQL 判测试豁免（反例 findings 1→0） | **真缺陷**（真树 0 victim），mask 视图判据根治，已落地 |
| 门禁深审 | P2 潜伏：`lib.rust_lex._scan` 把生命周期 `'a` 当字符字面量起点吞掉中间代码 | **维持挂账**：反例坐实但真树 0 victim；修法需重写共享词法核心，无法低成本证明真树零漂移（b214/b220 字符字面量语义差异教训），增量轮不冒险 |
| 后端深审 | 报表数据集 SQL 跨租读（b217 挂账，b220 定稿路径 C） | **维持挂账**：真 P1 但需 SQL 执行链重构 + 全量 e2e（全局表豁免/参数保留/存量迁移），增量轮违反"保证链路跑通"更高铁律 |
| 前端深审 | QuickEntryPanel `checkPermi` 非响应式 / 超管判定 | **证伪**：`checkPermi` 内部已正确处理 `*:*:*`（`permission.ts:22-24`），额外 `roles.includes('admin')` 冗余但无害，非缺陷 |

## 1 后端 P1（数据破坏）：清理区间 end 边界三处口径分裂 → 单源化根治

### 1.1 根因（主审回码 + 变异实证）

- **operlog**（`sys_oper_log_service.rs:655-656`）：`parse_query_date(end_raw)? + Duration::days(1)`。
  b218 前 `parse_query_date` 只认纯日期 `YYYY-MM-DD`，`+1day` 表达"含 end 全天"正确；
  **b218 把它放宽为接受完整时刻后**（`datetime.rs:104-114`，前端 operlog 等 8 视图
  `value-format="YYYY-MM-DD HH:mm:ss"`），end=`2026-10-04 23:59:59` 会被加成一整天，
  物理删除 + 防篡改锚点登记到次日 23:59:59——**多删一整天且不可逆**。
  handler 文档（`sys_oper_log_handler.rs:115/118/128`）写 `%Y-%m-%d`，但 DTO 是裸
  `Option<String>` 无格式校验，b218 后完整时刻可直接透传。
- **frontendError**（`sys_frontend_error_service.rs:474-478`）、**logininfor**
  （`sys_logininfor_service.rs:281-285`）：同类 range 清理入口，**没有** `+1day`，
  直接 `parse_query_date(s)` 喂 `delete_by_time_range`（`lte(end)`）。纯日期 end 解析成
  当日 00:00:00，只删零点一瞬、**漏删当天其余行却返回"成功清理"**。
- 三个清理入口的 end 语义各自为政：`+1day` / 直接 lte / 直接 lte，
  同一业务概念"清理到某日"在三条链上三种行为。这是"改共享入口（b218）未横查所有调用方旧假设"的典型。

### 1.2 修法（更优方案判定：单源化 > 三处补丁）

- 在 `datetime.rs` 新增 `parse_cleanup_end(s) -> Result<NaiveDateTime>`：
  纯日期 → 次日零点 − 1ns（含当天全天）；完整时刻 → 该秒 +1s − 1ns（含该秒），
  返回可直接喂 `lte()` 的上界。判据复用 `parse_local_date_to_utc_naive`（只认 `%Y-%m-%d`
  的纯日期解析），不新增"是否纯日期"的形状判据副本。
- 三个清理入口共用此函数：operlog 移除内联 `+1day`、frontendError/logininfor
  从 `parse_query_date` 改为 `parse_cleanup_end`。**单一事实源**，杜绝再次漂移。
- 为何优于三处各自打补丁：补丁法要在 operlog 加"是否完整时刻"判断、在另两处加 `+1day`，
  等于把同一语义复制三份，下次入参形态再变必然再漏一处（正是 b218 的成因）。

### 1.3 验证（变异实证 + 单测）

- **新增单测** `range_cleanup_full_datetime_end_does_not_delete_extra_day`：end=`23:59:59`，
  放 4 行（end 前 1 秒 / end 那秒 / 同日 end 后 / 次日同刻），断言只删 2 行、其余幸存。
- **变异实证**：把修复回退成无条件 `+1day` ⇒ 该测试 `affected=3`（次日行被吞）FAILED；
  恢复修复后 `affected=2` PASS。判据活性坐实。
- **datetime 单测** `test_parse_cleanup_end_two_shapes`：纯日期上界=次日−1ns、
  完整时刻上界=该秒末、非法格式仍 400。两种形态互不越界。
- 回归：原 `range_cleanup_includes_the_whole_end_day`（纯日期含全天）、
  `range_cleanup_rejects_partial_bounds`、`tenant_range_cleanup_anchors_each_deleted_chain_run`
  全过。cargo clippy --all-targets 0 警告、cargo fmt --check 0。

## 2 门禁 P2（潜伏假绿）：`dialect_audit.in_cfg_test` raw 内假 cfg(test)

### 2.1 根因（可运行反例坐实）

- b220 给 `strip_comments` 补了 raw string 识别：raw 串内容**原样保留**（供 SQL token 检出）。
  但 `in_cfg_test(code, pos)` 在这个保留 raw 的视图上 `head.rfind("#[cfg(test)]")`，
  raw 串里的假 `r#"#[cfg(test)]\nfn fake()"#` 被当真属性；随后 `head.find("{", last)`
  找到的是 raw 闭合之后**生产函数**的 `{`，`_match_brace` 配平后判定生产 SQL
  "在 cfg(test) 模块内" ⇒ 豁免 ⇒ **victim 0 finding**（control 把假属性改掉则正确报）。
- 这是 b220 修法的残留传导：一处改视图语义（raw 保留），下游消费者未同步换视图。

### 2.2 修法（收敛到共享词法视图）

- `in_cfg_test` 内部先用 `rust_mask_noise(code)`（lib.rust_lex 单一事实源，抹掉字符串/raw/
  字符/注释但等长、保留真代码花括号），再在 mask 视图上判 cfg(test) 属性与花括号配平。
  `code_view` 系列同一套语义，避免再造手写副本。
- 真 `#[cfg(test)] mod tests { … }` 的判定不变（属性本身不在字符串里，mask 后保留）。

### 2.3 验证

- selftest 加双向夹具：`raw_fake_cfg_test.rs`（期望 1 finding，修前 0）、
  `real_cfg_test_still_exempt.rs`（真测试块仍豁免）。DIALECT SELFTEST **21 类**全过。
- **变异实证**：把 `view = rust_mask_noise(code)` 改回 `view = code` ⇒
  `raw_fake_cfg_test` findings=0（BAD）；恢复 ⇒ 1（OK）。判据活性坐实。
- **真树零漂移**：656 个 .rs 文件，合规 287 / 豁免 50 / finding 0，与 b220 基线逐项一致。
  run-gates `--only dialect`：dialectsynth + dialect 2/2 PASS。

## 3 挂账与证伪

- **报表 SQL 跨租读（维持挂账）**：b217/b219/b220 已充分论证——执行面收敛到
  `preview_dataset:527` 单点，路径 C 方案已定稿，但改 SQL 执行链需全量 e2e 证伪
  （TENANT_FILTER_MATRIX 全局表豁免的多表别名/视图处理、`tenant_id = :tid` 参数保留语义
  需同时改校验器与 bind_named_params、存量租户模板无自动迁移）。本轮增量轮只测变化面，
  强行改违反"保证每个业务流程和链路都能跑通"更高铁律。维持挂账。
- **rust_lex 生命周期 `'a` 误吞（维持挂账）**：可运行反例坐实
  （`fn g<'a>(a: &'a str, b: &'a str)` 的 `<'a>(a: &` 被 `rust_mask_noise` 吞成空格）。
  但真树扫描：含生命周期的 182 文件中，无"两个 `'` 之间含判据关键字"的实际 victim（0 枚）。
  修法需在 `_scan` 的字符字面量分支引入"合法字符字面量形态"判据（`x` / `\n` / `\'`，
  而 `'a>(x: &` 多字符形态判为生命周期），属改写共享词法核心；对拍显示字符串内单引号
  会干扰简单判据（需完整状态机），无法低成本证明真树零漂移（b214 D6 / b220 教训）。
  增量轮不冒险，登记为"可运行反例坐实但真树 0 victim"的潜伏项。
- **QuickEntryPanel 权限（证伪）**：`checkPermi`（`utils/permission.ts:8-30`）内部已用
  `permissions.some(p => '*:*:*'===p || value.includes(p))` 正确处理超管，非裸 includes；
  组件额外 `roles.includes('admin')` 是冗余短路但无害。不立项。

## 4 同类横向检索汇总（全局铁律四维度）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `Duration::days(1)` 清理上界 | 唯一副本 `sys_oper_log_service.rs:656`（已替换为单源函数）；其它 `days(1)` 命中（sys_tenant_service 过期计算）非清理边界，不同语义 |
| ② 同一入口 | `clean_*_by_range` 三处（operlog/frontendError/logininfor） | 三处 end 语义分裂全部收敛到 `parse_cleanup_end`；handler 三处透传裸 String 无格式校验，由 service 单源兜底 |
| ② 同一入口 | `parse_query_date` 全部 66 处调用 | 其余均列表过滤（gte/lte 精确边界），完整时刻本就该精确到秒，不需"含全天"扩展，不改；仅 3 处清理入口改 |
| ③ 同一渲染分支 | 前端清理调用（operlog/frontendError/logininfor） | operlog `cleanOperlog()` 无参、logininfor `cleanLogininfor()` 无参（走保留期/全量，不触发 range）；frontendError `cleanFrontendError(params)` 传 `HH:mm:ss` 完整时刻（单源函数对完整时刻精确处理，正确）。前端无改动 |
| ④ 共享工具调用方 | `parse_local_date_to_utc_naive` / `rust_mask_noise` | 前者既有纯日期判据被 `parse_cleanup_end` 复用（未改函数本身）；后者既有词法单源被 `in_cfg_test` 复用（未改函数本身）——两者均只读复用，无级联 |
| ④ 共享工具调用方 | `in_cfg_test` 传导面 | 唯一调用点 `dialect_audit.audit_file:473`，已覆盖 |

## 5 悬挂提交归档

- 判红枚：vue `63f5e81`（b219 中途 stash，父 3f74bcc）。逐字回查：4 文件改动即 b219
  工作内容，全部着落正式提交 354a1a9（守卫 isDark 判据 6 处 / 两页 isDark watch /
  测试桩 mock 均在 HEAD）；`git diff 63f5e81 354a1a9` 仅 2 文件 17+/9- 纯 prettier 折行。
- 树哈希尺归档：包装 commit `810d9c6`（tree=HEAD `a2436a9`，父=旧 tip `b3801aa` + 本枚）
  并入 `refs/archive/lint-staged-backups`；disposition 逐枚证据写入基线，
  `--update-baseline` 自动并集 archived 段（145→146）。悬挂审计回绿（17 枚均基线内），
  eol 门禁三仓 [OK]。

## 6 验证与终态

| 项 | 结果 |
|---|---|
| 后端单测 | `test_parse_cleanup_end_two_shapes` 1/1、`range_cleanup` 4/4（含新增完整时刻反例） |
| 变异实证 | 回退 +1day ⇒ 新测试 FAILED（affected 3≠2）；回退 in_cfg_test mask ⇒ 假绿夹具 BAD |
| 门禁 | dialect selftest 21/21、真树 0 finding/合规 287/豁免 50 零漂移、run-gates dialect 2/2 PASS |
| 悬挂/eol | 悬挂审计 red=[]（17 枚基线内）、eol 三仓 [OK] |
| 编译质量 | cargo check --all-targets 0/0、cargo clippy --all-targets 0 警告、cargo fmt --check 0 |
| 增量轮 | 本轮只测变化面（后端 datetime/operlog/frontendError/logininfor + 门禁 dialect）；十轮全量断面在 b204，按用户约定本轮不跑全量 |

**终态提交**（三仓按文件 add、UTF-8 无 BOM、无悬挂提交）：
```
stepby-axum：866fe8d  fix(b221): 清理区间 end 边界单源化根治多删/漏删
stepby-vue ：无改动（QuickEntryPanel 权限疑点经 checkPermi 契约证伪）
根仓（修复）：db07dbb  fix(gates,b221): cfg(test) raw假绿根治 + 悬挂归档 + gitlink
根仓（台账）：660adf1  docs(b221): 台账
```

**悬挂核查**：归档 `63f5e81` 后 `git fsck --no-reflogs --unreachable` 三仓无未登记新增，审计 red=[]。
