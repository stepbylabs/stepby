# 质量批次 428（2026-12-01）— 时间渲染判据 / 测试残留判据面派生

> 变化面轮。全量 libtest 排在 b427（2973 passed / 0 failed / 1 ignored），本轮按影响面跑。
> 本轮立项方式是**继续做跨栈/跨判据对账**，并把 b427 那种"逐个维度证伪"推进到
> "**判据自身采集面与另一份实现是否对齐**"——找的不是业务码的错，而是**守护它的判据的漏**。

## 一、结论摘要

| 项 | 类型 | 结论 |
|---|---|---|
| ① `system/user/view.vue:129` 的 `info.loginDate` 裸渲染 | 真缺陷（用户可见） | 已修（`parseTime` 包装）+ 新增前端守卫 `timeColumn.guard.test.ts` |
| ② `sys_job` / `sys_scim_group` 不在软删判据面 | 判据采集面缺口 | 已修（进面）+ 结构规则：清理脚本删软删行的表 ⊆ 判据面 |
| ③ 软删判据把删除标记值写死 `'2'` | 判据写死常量（假绿） | 已修（参数化）+ 纳入 `flow_definition` / `flow_graph_doc`（其值为 `'1'`） |
| ④ `it` 前缀不是任何信号族 | 采集面缺族 | 已修（`^it[_-]` / `^it`+非 ASCII，英文同前缀词不误捞） |
| ⑤ 运行库残留 `sys_job.job_id=101` | 真实残留（批五十九起） | 已清理（`job_softdel_it` 步骤） |
| ⑥ `flow_definition.del_flag` 用 `'1'` 而 sys_* 用 `'2'` | **不是缺陷，但是地雷** | 不改语义；在三处写清"不要统一"及联动清单 |

## 二、① 时间列裸渲染（真缺陷）

### 取证

后端时间列一律发 UTC 的 ISO 8601 串。真机读 `GET /system/user/1`：

```
createTime  = '2026-09-30T21:58:02Z'
updateTime  = '2026-11-30T21:28:41Z'
loginDate   = '2026-12-01T04:10:53Z'
pwdUpdateTime = None
```

`views/system/user/view.vue` 同一个 `el-row` 里三个同类字段：

```
:101  {{ parseTime(info.createTime) }}   ✅
:115  {{ parseTime(info.updateTime) }}   ✅
:129  {{ info.loginDate }}               ❌ 界面上直接显示 2026-12-01T04:10:53Z
```

`T` 与 `Z` 都留在屏幕上，且时刻是 UTC 而非用户时区（UTC+8 下差 8 小时）。
这是 AGENTS "时间列前端必须 `parseTime`" 那条纪律的**首个可执行判据缺口**——
纪律写了很多轮，一直没有守护，于是每个新页面都可能重犯一次。

### 修法

`parseTime(info.loginDate)`。

### 判据（`src/utils/timeColumn.guard.test.ts`，4 例）

两条腿 + 六条反脆弱：

- **L1 插值腿**：模板 `{{ }}` 里"数据对象字段名以 `Time`/`Date`/`At` 结尾"且无 `parseTime(`/`formatTime(` ⇒ 红。
  只认属性访问（`row.` / `info.` / `form.` / `scope.row.` …），裸标识符 `currentDate`（页面自己格式化过的串）不进面。
- **L2 表格列腿**：`<el-table-column prop="xxxTime">` 既无 `formatter=`、元素体内也无 `parseTime` ⇒ 红。
- 反脆弱：`t('x.createTime')` 标签先剥掉（否则每个表头都判红）；HTML/JS 注释置空；
  时长与 JS 方法进白名单（`costTime` / `charAt` / `currentDate` / `currentTime`）；
  合规样本带**体量下限**（< 10 处 ⇒ 判据坏，不是真绿）；两条腿各带合成反例；`.test.ts`/`.d.ts` 不进面。

白名单是**穷举**不是前缀通配——`\w*Time\s*\(` 这种写法等于放弃判据（随便一个同名函数就能把裸串吐回界面）。
目前只放三个，准入条件是"消费数值/Date 而不是后端原串"：`parseTime`、`formatTime`、
`formatRelativeTime`（`views/workbench/index.vue`，入参是 `useRecentViews` 里 `Date.now()` 写的毫秒数）。

**变异验证**：把 `:129` 改回裸渲染 ⇒ 判据 FAILED 并精确点名
`/views/system/user/view.vue:129 插值 {{ info.loginDate }} 的 loginDate`；还原后 4/4 绿。

### 同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | 模板 `{{ }}` 里的 `*Time`/`*Date`/`*At` | 19 处 | 18 处是 `t('...createTime')` 标签，1 处是真缺陷（已修） |
| 同一判据 | `el-table-column prop="*Time"` 无 formatter/体内 parseTime | 1 处（`tool/gen/importTable.vue:62`） | **假阳**：`#default` 槽在子节点里（我第一版只看开标签属性），实测体内有 `parseTime` |
| 同一渲染分支 | `.ts` 里的对象式列定义 `{ key: 'xxxTime' }` | 14 处 | 全是**列偏好/顺序**的键列表（`COLUMN_LABELS`），实际渲染仍走模板 `parseTime`，逐个抽查 2 处确认 |
| 同一渲染分支 | `operlog/detail.vue`、`job/detail.vue`、`frontendError/detail.vue` | 6 处 | 全部 `parseTime`，含空值兜底 `\|\| '-'` |
| 共享工具的全部调用方 | `toLocaleString` / `toLocaleDateString` / `toLocaleTimeString` | 6 处 | 全部作用于**本地** Date（`new Date()` / 毫秒数），无 UTC 串直解 |
| 共享工具的全部调用方 | `v-html` 里的时间 | 0 处 | — |

## 三、②③④⑤ 测试残留判据面（判据自身的漏）

### 起因

用 `PRAGMA table_info` 扫"有 `del_flag` 但不在软删判据面内"的表，命中 **20 张**；
再与 `residue-cleanup.mjs` 里"顶层 WHERE 含 `del_flag`"的 DELETE 取交集，
真正的缺口是 **`sys_job`** 与 **`sys_scim_group`**。

### ② 判据面缺口（结构规则）

`residue-cleanup.mjs` 有两条步骤会删这两张表的软删行：

```js
['job_softdel_e2e',  "DELETE FROM sys_job WHERE lower(job_name) LIKE 'e2e%' AND del_flag = '2'"]
['scim_group_softdel_e2e', "DELETE FROM sys_scim_group WHERE lower(display_name) LIKE 'e2e%' AND del_flag = '2'"]
```

但审计的 `SOFT_DELETE_CHECKS` 里没有它们。后果是**两个判据同时沉默**：

- ①（清理盲区）说"这行**确实**被某条谓词覆盖了" ⇒ 不报；
- ②（软删残留）**不认识这张表** ⇒ 不查。

而 ② 存在的理由恰恰就是"有谓词但没跑掉"。**规则**（写进注释与台账）：
**清理脚本会删软删行的每一张表，都必须出现在判据面内。**

### ③ 删除标记值写死 `'2'`（假绿）

`SOFT_DELETE_CHECKS` 的谓词把 `del_flag = '2'` 写死。而 flow 域的已删除值是 **`'1'`**：

```rust
// src/service/flow_definition_service.rs:454
FlowDefColumn::DelFlag, Expr::value(Some("1".to_string()))
```

⇒ 即使把 flow 表加进面也永远查出 0。修法：条目支持第三项 `delValue`，默认 `'2'`。
**变异验证**：把 `delValue` 改回写死 `'2'` ⇒ 自检 `2/114` 不通过，正好是那两条 flow 断言。

### ④ `it` 信号族缺族

`SIGNAL_RE` 原有族：`e2e` / `probe` / `smoke` / `测试菜单改` / `^test[_-]`。
Rust 集成测试的命名约定是 **`it_`**（`integration_tests/` 里 `it_ak_pat` / `it_cap` / `it_cap_role_N`），
此前不在任何族内。集成测试跑隔离内存库，但**人工真机验证**造的临时行会落进运行库。

新增：`^it[_-]` 与 `^it` + 非 ASCII。第三字符**只认分隔符或非 ASCII**——
`item` / `iter` / `its` 这类英文同前缀词不得被误捞（自检里专门有一条反向断言钉它）。

### ⑤ 真实残留（已清理）

```
sys_job.job_id     101
sys_job.job_name   it手动触发保留期清理_deleted_101
invoke_target      cleanup_expired_logs
status             '1'
del_flag           '2'
remark             批五十九真实验证用临时任务
```

批五十九留下，`del_flag='2'` 在列表里看不见，但库里一直是那一行。新增清理步骤
`job_softdel_it`（只碰 `del_flag='2'` 且第三字符为分隔符/非 ASCII 的 `it` 族），
实测清理 `job_softdel_it=1`，随后 `--gate` 回到"全部判据 0"。

### 修前修后的读数

```
修前：✅ 数据终态：全部判据为 0          ← 假绿（残留就在库里）
修后（未清理）：✗ 转删残留：sys_job.job_name = 1   EXIT=1
清理后：✅ 数据终态：全部判据为 0          EXIT=0
```

自检 97（b152 记）→ 112 → **114** 条双向。

## 四、⑥ `del_flag` 两套取值（不改，但要标注）

`flow_definition` 软删写 `"1"`，`sys_*` 表写 `"2"`。核实结果：**功能上等价**——
全仓读侧一律 `Column::DelFlag.eq("0")`（非 `"0"` 即已删），
`sys_flow_service` 的 `.eq("2")` 判定对象是 `sys_user` / `sys_role` 行（本就用 `"2"`），不是 flow 行。
前端也没有 `delFlag === '2'` 判 flow 的地方。

**不改**。按 AGENTS 已记的同形教训（`[sys_log].*_retention_days = 0` 是删光、
`[log].file_retention_days = 0` 是禁用——同名族的"0"语义可能相反），盲目统一会复活存量已删行。
改为在三处写清"不要统一"与联动清单：

1. `entity/flow_definition.rs` 的 `del_flag` 文档注释（含三处联动清单与两侧改错的后果）；
2. `flow_definition_service::remove` 写入点；
3. `residue-cleanup.mjs` 的 flow 步骤（本就有"API 删除为软删 del_flag=1"，保留）。

## 五、本轮证伪的维度（下轮不必重扫）

| 维度 | 方法 | 结论 |
|---|---|---|
| entity × 实际 DB 列 | 69 个 entity 对 `PRAGMA table_info` | 仅 2 处差异，均设计内：`sys_menu.children` 是 `#[schema(no_recursion)]` 树字段；`sys_user.password_version` 刻意不入 Model（`local_store` 裸 SQL 读写） |
| 分页边界 | 真机 `pageNum∈{0,-1,abc,9999999}` × `pageSize∈{0,10,500,100000}` | 钳制正常（100000 → 100 行 / 62ms），非法值 400，无 5xx |
| en-US 语言包残留中文 | 后端 871 叶子 + 前端 9 个 ts | 后端 2 处是**枚举可接受值清单**（`男/女/未知` 供 Excel 粘贴），前端 0 |
| 前端 i18n 完整路径 | `t()` 双包 × 叶子集合 × 命名占位 | 三套判据齐（`i18n-keys.test.ts` 5 例），动态键 `crontab.tabs.${field}` 的 7 个取值全在包内 |
| 时间列裸渲染（全仓） | 见 §二 | 1 处真缺陷（已修） |
| `sortable="custom"` 假功能 | 72 处 × 是否有 `@sort-change` | 0 处缺处理器 |
| `<pagination>` 事件接线 | 54 处 | 全部走本仓 `pagination` 组件的 `@pagination`（组件 `emit('pagination')`），非 EP 原生事件 |
| 弹窗未保存丢失 | 有 `el-form` 但无 `before-close` / `close-on-click-modal=false` | 1 处是**只读**已读用户列表，无误 |
| `loading` 复位位置 | 16 处可疑 | 逐处核实：14 处在 `finally`/`catch`，2 处是注释/只读 |
| 字典重复与空值 | `sys_dict_data` 按 (type,value) 分组 | 0 组重复、0 处空 label/value；前端 `useDict` 的 12 个 type 全部存在且有数据 |
| 错误响应泄露 | `AppError::internal` / `From<DbErr>` / 脱敏 | `source` 只进 tracing 不进 body，绝对路径折叠，`ConnectionAcquire` → 503 不泄露 DSN |
| i64 主键精度 | 是否用 snowflake | 全部自增，`MAX` 152134 ≪ 2^53 |
| 日志保留期 | `cleanup_expired_logs` 覆盖表 | oper_log / logininfor / job_log / frontend_error / audit_change / msg_send_log / web_hook_log **全覆盖**，无需新增 |
| 导出 `fields` 漂移 | 前端 ExportDialog × 后端 `ExcelColumn.key` | logininfor/operlog 导出**不传 `fields`**（服务端全列），无漂移风险 |

## 六、验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error / 0 warning |
| `cargo fmt --all -- --check` | 0 diff |
| `cargo clippy --all-targets -D warnings` | 0 |
| `cargo test --lib "flow_definition"` | 7 passed / 0 failed |
| `npx vue-tsc --noEmit` | 0 error |
| `eslint`（4 个改动文件） | 0 |
| `vitest`（`timeColumn.guard` + `i18n-keys`） | 9 passed |
| `timeColumn.guard` 变异（还原裸渲染） | FAILED 并点名 `view.vue:129`；还原后 4/4 |
| `test-data-audit --selftest` | **114 条双向**全过 |
| `test-data-audit --gate`（真实库） | 全部判据 0，EXIT=0 |
| selftest 变异（`delValue` 写死 `'2'`） | `2/114` 不通过（正是两条 flow 断言）；还原后 114/114 |
| selftest 变异（移除 `sys_scim_group`） | `1/112` 不通过；还原后全过 |
| `doc_num_guard` / `doc_baseline_check` | 数字与基线一致 |
| `eol_discipline` / `md_table_guard` / `doc_heading_guard` / `md_fence` / `doc_dup_guard` | 全 OK |

本轮**未跑全量 libtest**（变化面轮；后端只改注释与判据，无逻辑改动）。
上一次全量是 b427：**2973 passed / 0 failed / 1 ignored**。
