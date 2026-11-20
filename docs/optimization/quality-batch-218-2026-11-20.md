# 质量批次 b218 台账（2026-11-20）— 跨会话半成品收口 + 日期查询契约断裂 + 门禁采集面假绿根治

> **起点**：b217 完整收口（根仓 `9fc64be`，axum `4548a73` / vue `01a2cd3` gitlink 一致），
> 三仓 tracked 干净、无 stash、悬挂 red=[]。十轮全量断面在 b204 跑过（全绿），
> b205–b217 为增量轮；本轮 b218 增量轮（按用户约定只测变化面）。
>
> **⚠️ 会话起点状态**：本会话开场时工作区里存在一个**跨会话遗留的 b218 半成品**——
> 5 项改动（后端 `datetime.rs`、前端 EditableCell/config/notice-center、门禁
> `tenant-audit.mjs`）已落盘但**未验证、未写台账、未提交**，且三仓处于"tracked 有改动、
> gitlink 未更新"的中间态。本轮首要工作 = 逐项回码取证确认半成品正确性 → 补齐验证 →
> 修复半成品引入的回归 → 收口提交。
>
> **方案分析纪律**：每项先确认根因真实（回码 + 实证），再判断修法是否为更优方案；
> 落地项带可证伪测试 + 同类横向检索四维度收口；半成品引入的新回归一并修复。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 半成品 | 后端 `parse_query_date` 只认纯日期，完整时刻 400 | 真缺陷（前端 8+1 视图传完整时刻、后端 66 处调用），修法正确，保留 |
| 半成品 | EditableCell commit 用实时 props 当 oldVal（脏基线） | 真缺陷，快照基线修法正确，保留 |
| 半成品 | config 行内编辑无并发闸（last-write-wins） | 真缺陷，useRowActionGuard 修法正确，保留 |
| 半成品 | notice-center 批量已读/全部已读选中态两处 clear 漂移 | 真缺陷，抽公共函数正确，保留 |
| 半成品 | tenant-audit stripTests 函数形 cfg(test) 误砍整段 | 真缺陷（实证 permission.rs 丢生产函数），配平修法正确，保留 |
| **本轮新发现** | b218 注释 `[parse_flexible]` 触发 docgate 私有链接告警 | 半成品引入回归，已修（改普通代码标记） |
| **本轮新发现** | config `inlineEditLoadingIds` 未使用 lint warning | 半成品引入回归，已修（解构只取 guarded） |
| **本轮新发现** | `windowOpenNoopener.guard.test.ts:95` `'m' is possibly 'null'` 类型债 | 既有类型债（b217 引入），一并修（局部常量固定 siteIndex） |

## 1 后端 P1：日期查询参数契约断裂（完整时刻 400）

### 1.1 根因（回码坐实）
- 前端两类日期选择器：`value-format="YYYY-MM-DD"`（user/dict/config/backup/task/role/gen）
  回传纯日期；`value-format="YYYY-MM-DD HH:mm:ss"`（operlog/logininfor/MyLoginPanel/
  frontendError/auditChange/message log/tenant/webHook log 共 8+1 处）回传完整时刻。
- `parse_query_date` 旧实现只 `NaiveDate::parse_from_str(s,"%Y-%m-%d")`，对尾部完整时刻报
  `TOO_LONG`（chrono 0.4.45）⇒ 这些视图只要按时间范围筛选/导出就 400。
- 后端 **66 处**调用 `parse_query_date`（gen_table / audit_change / backup / config / dict /
  frontend_error / job … service），是"所有 time 范围过滤的唯一入口"，一处断裂全链受影响。
- e2e 只校验搜索表单存在、从未提交日期范围 ⇒ 18 轮门禁全绿而缺陷一直在。

### 1.2 修法
- 抽出 `local_naive_to_utc_naive`（本地 NaiveDateTime → UTC，与 `parse_local_date_to_utc_naive`
  同一 `and_local_timezone(Local).single()` 口径）作单一换算支。
- `parse_query_date` 依次尝试三种**用户本地**形态：`%Y-%m-%d`(日起点) /
  `%Y-%m-%d %H:%M:%S` / `%Y-%m-%dT%H:%M:%S`，统一走本地→UTC 换算。
- 明确**不**接受带 Z/偏移的 RFC3339 查询参数（那是带时区语义的绝对时刻，契约不同；
  实体字段反序列化走 `parse_flexible`）。解析失败仍返回 400 `error.common.time_format_invalid`。

### 1.3 更优方案判定
- `.single()` 在夏令时歧义时刻（不存在/重复）会返回 None ⇒ 400：这是既有
  `parse_local_date_to_utc_naive` 的同款口径（单区域部署假设），非本轮新引入；
  改动它须动 66 处调用的共同语义，超出增量轮范围，**不采纳**（登记为观察项）。
- 保留当前三类形态枚举，不用宽松 `parse_flexible`（会误收 RFC3339，破坏筛选契约）。

### 1.4 验证
- `cargo test common::datetime::tests` 19/19 通过，含新增 `test_b218_query_date_accepts_full_datetime`
  （三类形态成功、完整时刻与同日起点不同瞬间、非法时刻仍 400）。
- 注释修改后 `cargo doc --no-deps`（docgate）PASS。

## 2 前端 EditableCell：编辑中父级刷新的脏基线

- **根因**：`commit()` 用实时 `props.modelValue` 当 `oldVal`。编辑中父级列表刷新把
  modelValue 推成服务端新值时，`watch` 因 `editing` 刻意不同步 localValue，但 commit 再读
  实时 props ⇒ oldVal 错位（回滚会覆盖服务端新值）。
- **修法**：`startEdit()` 时快照 `editBaseline`，commit/cancel/校验失败回滚统一用它——
  快照才是用户实际替换掉的值。
- **验证**：新增测试"b218 脏基线"场景，`EditableCell/index.test.ts` 5/5 通过。
- **同类横查**：全前端 `oldVal|oldValue|editBaseline` 命中 18 文件，其余（TreePanel/
  flow designer/alert/job/…）均为各自不同数据流、非"props 编辑快照"同判据，无同类点。

## 3 前端 config：行内编辑并发闸

- **根因**：`onConfigValueCommit` 无并发闸，用户在首个 `updateConfig` 在途时再次编辑同一行
  提交，两次 PUT 终态由网络到达顺序决定（last-write-wins）⇒ UI 显示 B、库里落 A。
- **修法**：独立 `useRowActionGuard<string>()` 行内编辑闸（与 refreshCache 固定键闸分离），
  `guardInlineEdit(String(row.configId), async()=>{}, async()=>{ 乐观写 + 请求 + 回滚 })`。
  签名核对：`guarded(key, confirmed, action)`，无确认步骤传空 `async()=>{}`（同步闸判定由
  composable 内部完成），与既有调用点一致。
- **验证**：eslint 0（修复半成品遗留的 `inlineEditLoadingIds` 未使用 warning：解构只取 guarded）。
- **同类横查**：全前端 `useRowActionGuard` 30 处调用，config 是唯一 EditableCell 行内编辑
  提交页（tool/build 的 onCommit 是不同数据流）；锁已覆盖承诺面。

## 4 前端 notice-center：标记已读选中态收敛

- **根因**：`handleBatchRead` 与 `handleMarkAllRead` 各自清 `selectedIds.value = []`，两处漂移；
  且 `noticeList` 整体替换（map 生成新对象）后 el-table 依 row-key 重渲染会清勾选，但
  `selectedIds` 是独立 ref，必须显式清空，否则"批量已读 (N)"按钮计数残留、可再点。
- **修法**：抽 `clearSelectionAfterRead()`，两处统一调用。
- **同类横查**：全前端 `selectedIds.value = []` 仅本页命中；user 页 `clearSelection()` 是
  el-table 实例的 clearSelection（不同机制），非同类。

## 5 门禁 S1（真假绿）：tenant-audit stripTests 函数形 cfg(test) 误砍整段

### 5.1 根因（变异实证坐实）
- b217 修过"声明形 `#[cfg(test)] mod X;` 只砍两行"，但**函数形属性**
  `#[cfg(test)] pub(crate) fn xxx() {...}` 之后的首个非注释行以 `{` 结尾 ⇒ 旧实现走
  "块形砍到 EOF"分支，把函数后全部生产码砍出采集面。
- 实证对比（本次探针）：permission.rs 旧采集面 994 行 → 新 1127 行（多保留 133 行），
  找回生产函数 `fn is_login_only_path`、`fn all_required_perm_keys`；breaker.rs 多保留 52 行。
  这些正是 R1/R2/R5/R8 判据依赖的生产码 ⇒ 真假绿。

### 5.2 修法与方案取舍
- b217 曾"弃花括号配平"，因原文配平被字面量花括号提前闭合致误报。b218 改用
  **剥注释 + 剥普通字符串后的代码视图配平**，块形砍到闭合行（而非 EOF）；
  函数形/其它非 mod 属性只砍属性行本身（方向=多算，不误伤生产码）；声明形 mod 砍两行。
- **实证安全**：6 个真实文件（含 permission.rs 44 个测试函数、features.rs 18 个）
  测试函数漏进采集面均为 0；tenant-audit 全量候选数不变（8 条，R6=1/R8=7）。
  raw string（`r#"..."#`）花括号虽未被普通字符串正则剥离，但实测未致提前闭合泄漏
  （面对面覆盖检查），故不额外引入 raw 词法库（避免扩大改动面）。

### 5.3 验证
- `tenant-audit.mjs --selftest` 65 条全过；`--full --gate` PASS（567 文件/8 候选/无新增）。
- run-gates tenant 门禁 2/2 PASS；门禁脚本自检（run-gates selftest）82 条全过。

## 6 同类横向检索汇总（全局铁律四维度）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `parse_query_date` 调用点 | 66 处全走唯一入口，修入口即全覆盖；`.single()` 口径与既有同源，非新缺陷 |
| ① 同一判据 | `#[cfg(test)]` 截断点 / stripTests | JS 侧唯一入口已修；Python 侧 prod_face 用 `_TEST_MOD_DECL` 只认 mod 声明（同源但不同层，无需改） |
| ② 同一入口 | `oldVal` 编辑基线 | 18 文件命中，其余为不同数据流，无同判据副本 |
| ② 同一入口 | 日期选择器 value-format | 8+1 处完整时刻视图全部由后端唯一入口兜底，前端无需逐个改 |
| ③ 同一渲染分支 | 标记已读清选中 | 仅 notice-center 两处，已统一；user 页不同机制 |
| ③ 同一渲染分支 | `useRowActionGuard` 行内编辑 | 30 处调用，config 唯一行内编辑提交页，已接闸 |
| ④ 共享工具调用方 | `local_naive_to_utc_naive` / `parse_local_date_to_utc_naive` | 共用单一换算支，67 处经 `parse_query_date` 汇聚 |
| ④ 共享工具调用方 | `hasExplicitOpenerClear`（b217 站点级） | 类型债修复后 7/7 测试过，逻辑未变 |

## 7 验证与终态

| 项 | 结果 |
|---|---|
| 后端 datetime 单测 | 19/19（含 b218 新增回归锁），注释修复后重跑仍绿 |
| docgate（RUSTDOCFLAGS=-D warnings） | PASS（修复 b218 私有 intra-doc link 后） |
| tenant-audit selftest / full gate | 65 条 / PASS（8 候选无新增） |
| 前端 vitest | EditableCell 5/5 + windowOpenNoopener 7/7 |
| vue-tsc / eslint | 0 类型债 / 0 warning（修复 TS 类型债 + 未使用变量后） |
| eol 门禁 | eolsynth / eolcheck PASS |
| 门禁自检 | run-gates selftest 82 条、tenant 2/2 PASS |
| 悬挂审计 | red=[]（无新增悬挂） |

**提交**：三仓按文件 add、UTF-8 无 BOM、避免悬挂提交。

```
stepby-axum：7da814b  fix(b218): 日期查询参数接受完整时刻 + doc 私有链接修复
stepby-vue ：3f74bcc  fix(b218): snapshot editable baseline, guard inline config save, clear notice selection, fix TS debt
根仓       ：cbfb64b  fix(gates,b218): stripTests 函数形假绿根治 + 台账（修复提交）
```

**悬挂归档**：vue 3 枚 lint-staged WIP（`c11e81e`/`c4e32fb`/`2ce4a92`，树哈希均=HEAD 树
`0523166`、diff 空）经树哈希尺定性后由归档包装 `b3801aa` 并入
`refs/archive/lint-staged-backups`；基线 dispositions 164→167、archived 142→145，
登记后 red=[]。
