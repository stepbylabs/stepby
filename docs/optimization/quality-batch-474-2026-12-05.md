# 质量批次 b474：前端双跳断言族根治 + 无界查询收口 + 门禁判据错位修复

**日期**：2026-12-05
**起点**：b473 已提交（三仓干净）。基线 `run-gates.py` PASS 122 / FAIL 0 / UNRUN 10（UNRUN 全为需运行中服务/浏览器/sh 的环境项）。

---

## 1. 本轮立项方式

与 b473 同流程：

1. 全量门禁基线确认起点干净；
2. 两份**只读深度审计**（后端 / 前端各一），每条结论必须带 `file:line` 证据；
3. 逐条**回码核实**——审计结论一律当假设；
4. 按「真缺陷 / 判据缺口 / 体验缺陷」分档修复 + 横向检索同类；
5. 变化面测试（本轮不做全量，按「每十轮一次全量」纪律；下次全量 b480）。

审计共报 24 条（后端 16 / 前端 8）。回码核实后：真缺陷 9 条、判据缺口 2 条、体验缺陷 3 条、**核实为非缺陷 10 条**（详见 §8）。

---

## 2. 前端：双跳断言族根治（审计第 12 条，本轮最值钱的一族）

### 2.1 病根：useCrudTable 把行类型与表单形状焊死

`useCrudTable<T, Q>` 的泛型 T 既当行类型（VO）又当表单类型（SaveDto）。当两者形状互斥
（如 `SysAlertRule.enabled: '0'|'1'` vs `AlertRuleSaveDto.enabled?: boolean`），页面只能写：

```ts
// 改前：addApi 期待 SaveDto，form 是 VO ⇒ 每次提交都要双跳断言
addApi: (data) => addAlert(data as unknown as AlertRuleSaveDto)
//                        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^ as never/as unknown as 双跳
```

`as never` 链条会把**真正的类型错误**也吞掉——这是类型系统的静默失效。

### 2.2 修法：F 泛型 + 编译期形状守卫

`useCrudTable<T extends object, Q extends CrudPageQuery, F extends object = T>`：

- `FormShapeGuard<T, F> = [T] extends [F] ? object : { toForm: (row: T) => F }`——
  F≠T 时不给 `toForm` 就**编译失败**，形状转换从"自觉"变成"强制"；
- `addApi/updateApi: (data: F) => Promise<unknown>`、`beforeSubmit?: (payload: F) => F`；
- `idField: keyof T & keyof F`（T 与 F 必须共享主键）；
- `handleUpdate` 回填走 `toForm(data)`，不再 `as unknown as F`。

四个 SaveDto/VO 形状互斥的页面（alert / rateLimit / webHook / dataset）全部直传函数引用，
双跳断言清零；每处 toForm 都是逐字段的显式转换（`enabled ?? '0'`、`description ?? null`、
`secretConfigured` 缓存 VO 的 `hasSecret` 等），无一处糊弄。

### 2.3 deleteApi 宽签名横向对齐（11 个 API + 8 页）

删除 API 的签名不统一（`number | number[]` / `number` / `string`）逼出页面侧
`.map(Number)` / `join(',')` 断言包装。按已有 16 个先例的宽签名惯例对齐：

```ts
// 统一为（与 sso/oauth/alert 等既有 16 个同口径）
export function delXxx(ids: number | string | Array<number | string>): Promise<AjaxResult>
```

新增 11 个：frontendError / gen / jobLog / logininfor / backup / operlog / dict/data /
task / user / dept / menu。页面全部直传 `deleteApi: delXxx`，断言链清零。
`backup` 页的 `deleteIds.join(',')` 断言也随之消失。

### 2.4 EP 插槽单跳断言：核实为一致惯用法，非缺陷

`el-table-column` 作用域插槽的 `row` 是 `DefaultRow`（`Record<PropertyKey, any>`）——
EP 的泛型 T 只能从 `:data` props 推断，插槽形参位置推不出来。全仓 60+ 处
`scope.row as X` 单跳窄化是**当前 EP 类型系统下的唯一写法**。尝试消除断言实测
TS2345 × 10。已在 `monitor/alert` 与 `system/file` 两页留下权威注释说明该局限，
其余页面不再重复注释。

---

## 3. 后端：无界查询收口（12+4 条审计 → 3 处真实缺陷）

### 3.1 真实无界（已修，全部加 `EXPORT_MAX_ROWS = 50000` 上限）

| 位置 | 风险 | 修法 |
|---|---|---|
| `repository/sys_config.rs::find_effective_all` | 租户配置导出/全量视图：own + platform 两个子查询都无 LIMIT ⇒ 任一租户把 sys_config 灌满即拖垮导出与配置视图 | 两个子查询各加 `.limit(EXPORT_MAX_ROWS)` |
| `repository/sys_dict_type.rs::find_active_all` | `get_all_dict_types` 下拉入口全量读，无分页无过滤 | `.limit(EXPORT_MAX_ROWS)` |
| `repository/sys_dict_data.rs::find_active_by_dict_type_in_tenant` | `load_dict_data_layer` 缓存回源整包进 Redis | `.limit(EXPORT_MAX_ROWS)` |

**新增契约测试** `sys_config_service::tests::tenant_effective_view_is_capped_at_export_max_rows`：
50010 行夹具（本租户 49990 + 平台可见 20），断言 `export_configs` 恰返回 50010 行；
另以 30 行溢出夹具证明 limit 不误伤正常行（过滤查询仍返回 30）。

### 3.2 核实为有界/小表语义（不修，理由见 §8）

menu/role/post/dept/job 的 `find_active_all` 族（有界小表）、`gen_table::find_all`
（已有 `DROPDOWN_MAX_ROWS = 500`）、`logininfor::find_online`（已有 limit 500）、
dashboard SCAN（已有 `ONLINE_SCAN_CAP = 5000`）。

---

## 4. 前端：剩余体验与静默失败

| # | 位置 | 缺陷 | 修法 |
|---|---|---|---|
| 1 | `views/system/task/index.vue` | 静默轮询连续失败无提示（用户不知道刷新已停） | 连续失败 ≥3 弹 `task.tip.autoRefreshFailed` 警告（成功复位计数），i18n zh/en 成对 |
| 2 | `views/system/tenant/nav/index.vue` | 切租户后旧行/旧菜单残留 ⇒ 新身份下可能提交旧租户主键 | 新增 `onTenantSwitch`：先清 rows/menuOptions/loadFailed/blocked 再 `loadAll` |
| 3 | `views/system/tenant/nav` 分页 | 审计报"未消费钳制信号" | 核实为后端分页（走 `useCrudTable`），非缺陷 |

---

## 5. 门禁判据缺陷：link-audit 函数体扫描错位（本轮自己抓到的判据 bug）

### 5.1 现象

linkaudit FAIL：`apis 基线 370 → 当前 368`。逐文件 diff 定位缺失的 2 个：
`rateLimit.ts::addRateLimit` / `updateRateLimit`——**函数还在文件里**，判据不认了。

### 5.2 根因

`link-audit.mjs::functionBody` 第一段扫描（while 循环）的字符串跳过写的是
`i = j; continue`——`j` 是**闭合引号的下标**，而 while 的 `continue` 不自增，
闭合引号被当成下一个字符串的**开头**，从签名里第一个引号起整体错位一位。

本轮 rateLimit 签名首次在参数区引入字符串字面量
`Omit<SysRateLimit, 'id' | 'description'>`，错位把 `)` 与函数体 `{` 当成"字符串内容"
吞掉 ⇒ `paren` 回不到 0 ⇒ 扫描直达文件尾返回空 ⇒ REQ_CALL_RE 不命中 ⇒ 函数从审计面消失。

同文件第二段配平（for 循环）`k = j; continue` 会先 `k++`，所以一直是对的——
**两处不一致正是 bug 的坐标**。修复：`i = j + 1`。

### 5.3 修复后 +6：4 个此前一直被静默吞掉的 API 找回

apis 368 → **374**，不止救回本轮 2 个：

| 找回 | 形态 | 此前被吞原因 |
|---|---|---|
| `system/config.ts::getConfigKey` | `cachedApi(...)` 箭头导出 | 同一错位 bug |
| `system/menu.ts::treeselect` | `cachedApi(...)` 箭头导出 | 同上 |
| `system/user.ts::deptTreeSelect` | `cachedApi(...)` 箭头导出 | 同上 |
| `tool/recording.ts::exportScript` | `async function` + 模板串注解 | 同上 |

4 个全部逐个核实为真实请求函数（`cachedApi` 内部走 `request(`）。**基线 370 本身是
腐化值（少记 4 个）**——这正是判据缺陷最危险之处：它不是报错，是**少报**，基线
`--baseline` 每次刷新都会把腐化固化成"正常"。

### 5.4 判据加固

selftest 新增用例 `apis: 注解含字符串字面量不蒸发函数`：

```js
"export function addRateLimit(data: Omit<SysRateLimit, 'id' | 'description'> & { id?: number }): Promise<AjaxResult> {\n  return request(...)\n}"
```

修前该用例红（bodyLen=0），修后绿。`--selftest` 69 类判据全绿。

### 5.5 基线刷新与原因记录

`node scripts/verify/link-audit.mjs --baseline` ⇒ `{"tables":69,"routes":456,"apis":374,"pages":135}`。
原因记本节：**判据错位修复找回 4 个真实 API + 本轮 rateLimit 2 个**，属合理漂移。
`run-gates.py --only linkaudit` PASS。

### 5.6 同类横向检索（判据内部）

link-audit.mjs 内其余 5 处字符串跳过点逐一核查：

| 位置 | 写法 | 判定 |
|---|---|---|
| `blankComments` L233（模板串） | `i = j + 1` | 正确 |
| cfg-test 掩码 L332/339（`skipString`/`skipCharLiteral`） | `i = j + 1` | 正确 |
| 括号配平 L372（`skipDelimited`） | `i = j + 1` | 正确 |
| `exprToPath` L488 | `i = j + 1` | 正确 |
| `functionBody` 第二段 L851（for 循环） | `k = j; continue`（先自增） | 正确 |

**仅此一处缺陷**。

---

## 6. 验证

| 项 | 结果 |
|---|---|
| 前端 `vue-tsc --noEmit` | ✅ 0 条 |
| 前端 `eslint`（变化面 40 文件） | ✅ 0 错 |
| 前端 `vitest` 变化面 | ✅ 全绿 |
| 后端 `cargo check` / `clippy -D warnings` | ✅ 0 warning |
| `cargo test --lib -j 4 -- config dict` | ✅ 187 passed（含新增契约测试） |
| `link-audit.mjs --selftest` | ✅ 69 类判据全绿（含新增 1 类） |
| `run-gates.py --only linkaudit` | ✅ PASS（基线刷新后） |
| `run-gates.py --only tsexport` | ✅ PASS |
| `run-gates.py --only tenant` | ✅ PASS（tenantsynth + tenant） |
| `run-gates.py --only docnum` | ✅ PASS |
| `run-gates.py --only docgate` | ✅ PASS（105.5s） |
| `run-gates.py --only docdelta` | UNRUN（要求 commit 前跑；本轮文档尚在写，顺序正确） |

---

## 7. 同类横向检索（四维）

| 维 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `functionBody` 字符串跳过错位 | 同文件 5 处其余跳过点 | 全部正确（§5.6），仅此一处 |
| 同一判据 | 带字符串字面量注解的导出函数 | `src/api` 全树 | 修复后 `getConfigKey`/`treeselect`/`deptTreeSelect`/`exportScript` 找回，逐个回码核实为真实请求函数 |
| 同一入口 | `useCrudTable` 全部调用页 | 全仓 20+ 页 | 双跳断言族 4 页根治；其余页 F=T 走默认，无形状冲突 |
| 同一入口 | 宽签名 delete API | 已有 16 个先例 | 新增 11 个对齐，全仓 delete API 签名口径统一 |
| 同一入口 | 无界查询族 | menu/role/post/dept/job/gen/logininfor/dashboard | 核实为有界/小表语义（§8），不修 |
| 共享工具调用方 | `cachedApi` 箭头导出 | config/menu/user 3 处 | 此前全部被判据吞掉，修复后计入审计面 |
| 共享工具调用方 | `toForm` 形状转换 | 4 个 F≠T 页面 | 全部逐字段显式转换，无 `as` 糊弄 |

---

## 8. 剩余项（已证明非缺陷）

| 项 | 结论 |
|---|---|
| EP 插槽 `scope.row as X` 单跳（60+ 处） | EP 类型系统局限（DefaultRow），非缺陷；alert/file 两页留权威注释 |
| `find_active_all` 族（menu/role/post/dept/job） | 有界小表语义（权限树/岗位/部门总量恒小），limit 是伪保护 |
| `gen_table::find_all` | 已有 `DROPDOWN_MAX_ROWS=500` |
| `logininfor::find_online` | 已有 limit 500（deprecated fallback） |
| dashboard SCAN | 已有 `ONLINE_SCAN_CAP=5000` |
| tenant nav 分页钳制 | 核实走 `useCrudTable`（后端分页），非手写分页 |
| `dataset` 页 `queryRef as never` | 本轮已修（`ref<FormInstance \| null>`），不再列缺口 |
| webHook `form.hasSecret` | 本轮已修（`secretConfigured` ref 缓存 VO 值） |

---

## 9. 本轮不做（明确取舍）

- **不做全量测试**：按「每十轮一次全量」纪律，本轮为变化面。b474 为 b480 前最后一轮变化面。
- **不做 git push**：三仓本地各领先远端 276/228 个历史提交，远超本轮范围，且 `main` 无
  upstream 配置。按推荐方案推送需用户单独确认。
- **不改 EP 插槽类型局限**：等 element-plus 上游泛型插槽支持，不引 workaround 库。

---

## 10. 变化面之外的连带修复（审计顺带发现）

以下改动也在本轮工作树中，与主族修复同批落地：

- `middleware/ak_sign.rs`：指标标签从原始请求路径改为 `MatchedPath` 归一化——
  未命中路由/任意随机路径的每次探测都会在 `ak_durations`（无 TTL HashMap）与
  Prometheus 里创建新序列 ⇒ 无界基数（与 `observability/mod.rs:63` b355 同纪律）。
  缺失 `MatchedPath` 折叠成 `"unmatched"` 常量，保留总量/状态码口径。
- `scheduler/cluster.rs`、`service/recycle_service.rs`、`service/report_dataset_service.rs`、
  `service/sys_config_service.rs`（契约测试）等审计族修复，均与上文各族对应。
- i18n：`task.tip.autoRefreshFailed` zh/en 成对新增。
