# 质量批次 b372（2026-11-28）：看得见的操作与后端的契约对齐

> 前四轮（b368–b371）修的是"同一判据的不同实现形态"（garde 属性 → 手写校验 → 归一化 → 敏感键分类）。
> 本轮换一个维度：**界面上看得见的动作，后端/构造点有没有接住**。四项立案全部是
> "控件在、参数发了/值填了，但链路上某一环把它丢掉了"——用户看到的是成功，结果却没发生。

## 一、立案（回码取证）

### 1.1 角色「创建时间」筛选被后端静默丢弃（列表 + 导出）

| 环节 | 事实 |
| --- | --- |
| 前端 | `views/system/role/index.vue:37` 有 `role.search.createTime` 的 `el-date-picker`，`listApi` 用 `addDateRange` 合并成 `params[beginTime]`/`params[endTime]` |
| 传输 | axios 把嵌套键编码为 `params%5BbeginTime%5D=…`（后端 `Query` 解码后是 `params[beginTime]`） |
| 后端 DTO | `RoleQueryDto`（b372 前）只有 `pageNum/pageSize/orderByColumn/isAsc/roleName/roleKey/status`，**没有时间字段**；serde 默认忽略未知键 ⇒ 参数被静默丢弃 |
| 仓储 | `SysRoleRepository::find_page_with_data_scope` 早就接受 `begin_time`/`end_time` 并生成 `CreateTime >= / <=`，但两个调用点（列表、导出）都硬编码传 `None, None` |
| 结果 | 选 11-01~11-02 与不选日期得到同一份列表；导出更是拿到全量文件 |

同类对照：`ConfigQueryDto` / `DictTypeQueryDto` 都有 `#[serde(alias = "params[beginTime]")]` 并在 service 里
`parse_query_date` / `parse_query_end`——**角色是这条路上的唯一漏网者**（前端同样的控件、同样的发送方式）。

### 1.2 通用导出忽略日期区间（角色 / 参数 / 字典）

`useCrudTable.handleExport` 只发 `{ ...queryParams.value }`，而这三个页面的日期区间放在**独立 `dateRange` ref** 里，
只在 `listApi` 包装里 `addDateRange` 合并。于是：

```
屏幕：日期筛出 3 行 → 点导出 → 请求体无日期 → 后端返回全量 200 行
```

用户拿到的文件与屏幕上那一屏对不上，且没有任何提示。`useExport.ts` 的页面（登录日志、操作日志、
审计变更、WebHook 日志）自己显式传了 `addDateRange`，所以只有走组合子的三个页面中招。

### 1.3 详情 200 + `data: null` 被写进表单 ⇒ 整页崩

后端详情端点在记录被并发删除时返回 **HTTP 200 + `data: null`**（不是 404）。四处手写页把它直接赋给表单：

| 文件 | 旧代码 | 后果 |
| --- | --- | --- |
| `views/monitor/job/index.vue` | `form.value = response.data!` | `form` 变 null，模板读 `form.jobId` 抛错 → ErrorBoundary 接管整页 |
| `views/system/dict/data.vue` | 同上 | 同上 |
| `views/system/menu/index.vue` | 同上 | 同上 |
| `views/monitor/cache/CacheKeys.vue` | `cacheForm.value = response.data!` | 模板 `v-else-if="cacheForm.cacheKey"` 抛错 |
| `views/system/role/index.vue` | `form.value = roleRes.data!` ×2 | 下一行 `form.roleSort` 抛错被 catch 吞掉，`form` 留成 null；**之后任意一次 `reset()`（`Object.assign(form.value, …)`）在点击处理器里直接崩** |
| `views/monitor/job/log.vue` | `response.data!.jobName` | 抛 TypeError 落到 catch，靠巧合表现为"加载失败" |

`!` 只是 TypeScript 的**编译期**断言，运行时不做任何检查。`useCrudTable` 与
`rateLimit` 页面早就有这条判空（`if (!data || typeof data !== 'object')`），手写页漏了。

### 1.4 租户编辑页无法清空联系人（后端能力已备、入口未接）

后端 `TenantEditDto` 实现了 `ClearFieldsDto`，白名单含 `contactName/contactPhone/contactEmail`，
但前端编辑提交是：

```ts
contactName: form.contactName || undefined        // 清空输入框 ⇒ undefined
```

而联系人字段是**部分更新**语义——`undefined` 被读作"这次不改"，后端保留旧值。用户删掉联系人、
点保存、看到"保存成功"，重新打开发现值原样还在。整仓只有消息渠道页接了这个契约
（`clearFields: ['configJson']`），租户页从未接过。

## 二、落地

### B372-1：角色时间窗（后端）

- `RoleQueryDto` 增 `begin_time` / `end_time`，`#[serde(alias = "params[beginTime]" / "params[endTime]")]`，
  与 config/dict 逐字同口径。
- 新增模块级 `parse_role_window(&RoleQueryDto)`，**列表与导出共用一份**（b371 教训：同一语义两份副本必然漂移）；
  空白串 = 不限，非法日期 → 400 `error.common.time_format_invalid`。
- 两个调用点把 `None, None` 改为 `begin, end`。

### B372-2：`useCrudTable.exportParams`（前端）

- 新选项 `exportParams?: () => Record<string, unknown>`，缺省 = 当前 `queryParams`（存量页面行为零变化）。
- **参数在置 `exportLoading` 之前计算**：`exportParams` 同步抛错时不留一个永远转圈、且因在途态而被入口守卫
  挡死的按钮。
- 角色 / 参数 / 字典三页接上 `exportParams: () => addDateRange({ ...queryParams.value }, dateRange.value)`。

### B372-3：详情载荷判空（前端）

- 六处（含角色两处）改为「局部量 + 判空 + 明确失败提示/失败态」：`const data = response.data; if (!data || typeof data !== 'object') …`。
  - 表单弹窗：不打开 + `common.loadDetailFailed`；
  - 缓存面板：`valueError = true`（复用该面板已有的失败 UI，不额外弹 toast）；
  - 任务日志：落 `loadError` 失败态（与 b110 的"不拿无过滤列表冒充"同一条）。
- 顺带清掉视图层所有 `response.data!` 非空断言（17 处），列表族改成 `?? []` / `?.rows ?? []`。

### B372-4：租户「显式清空」接线（前端）

- 新增纯函数 `utils/clearFields::collectClearedFields(current, original, fields)`：
  判据是「**原来有值、现在空**」——原来就空不发声明（避免无意义清空审计），改成新值不发声明。
- 租户编辑：`openEdit` 记录联系人快照；保存时把清空项写进 `TenantEditDto.clearFields`。
- API 类型补 `clearFields?: string[]`（与后端白名单同名）。

## 三、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `params[beginTime]` | 19 个文件含该 alias（config/dict/post/user/operlog/logininfor/msg/webhook/task/gen/auditChange/backup…） | 角色是唯一"前端有控件、后端没字段"的组合 ⇒ 已修 |
| 同一判据 | `exportUrl:` | 7 页（alert/job/config/dict/post/role/webHook） | 其中只有 config/dict/role 带独立 `dateRange` ⇒ 三页接 `exportParams`；其余四页参数在 queryParams 内，无缺陷 |
| 同一入口 | 列表 vs 导出 | 角色/参数/字典各 2 条入口 | 后端导出与列表同 DTO（`Form<RoleQueryDto>`），前端同 `exportParams` ⇒ 四条入口全部对齐 |
| 同一渲染分支 | 详情弹窗开框 | job/dict/menu/role(×2)/cacheKeys/jobLog | 六处全部判空；`rateLimit` 原本已有，改为同形（局部量）以便统一判据 |
| 共享工具调用方 | `handleExport` / `collectClearedFields` | `useCrudTable` 30+ 消费页；租户页 | 101 项组合子/新增测试全绿；`useCrudTable` 全部既有导出用例不回归 |
| 共享工具调用方 | `parse_query_date` / `parse_query_end` | 18 个 service | 角色复用同一入口，未新增第三方解析（`parse_role_window` 只做"空白 = 不限"归一） |

补充证伪（本轮检查过、判定**不是**缺陷）：

- `parse_query_date` **不接受** RFC3339 带 `Z` 的查询参数——这是有意契约（查询语义是"用户本地日 → UTC"），
  实体字段反序列化另有 `parse_flexible`；不改为兼容。
- 其余四个有 `exportUrl` 的页面没有独立日期状态，`queryParams` 即完整筛选 ⇒ 不需要 `exportParams`。
- `RoleQueryDto` 无 `garde` 校验、`order_by_column` 走 `sanitize_order_fields` + 列白名单，时间窗只增两个字符串字段，
  不放宽任何注入面（SQL 由 SeaORM 参数化生成）。
- 消息渠道页 `clearFields: ['configJson']` 的实现是正确的（值被清空时显式声明），不属同一缺陷。

## 四、验证

| 项 | 结果 |
| --- | --- |
| `cargo check --lib` | 通过 |
| `cargo fmt --all -- --check` | 通过（本轮只格式化两个改动文件） |
| `cargo clippy --all-targets --all-features -- -D warnings` | 通过（6m04s，无告警） |
| `cargo test --lib role_window_tests` | **4 passed / 0 failed**（线上键名反序列化、纯日期上界含当天、空白=不限、非法日期 400） |
| `cargo test --lib integration_tests::sys_role::test_role_list_create_time_filter` | **1 passed**（真实 HTTP：创建日窗口命中 1 行；2000 年窗口 0 行；非法日期 HTTP 400；**导出服务同窗口 0 行、无窗口 1 行**） |
| `cargo test --lib integration_tests::sys_role::` | **7 passed / 0 failed**（角色模块全链路：CRUD、数据权限、授权用户、跨租户拒绝、时间窗） |
| `cargo test --lib integration_tests::clear_fields::` | **3 passed**（租户 `contactName` 保持/清空两态——前端本轮新发的 `clearFields` 正是这条契约） |
| 前端定向 vitest（`clearFields` / 两把新守卫 / `useCrudTable`） | **4 文件 / 101 例全绿** |
| `vue-tsc --noEmit` / `eslint`（18 个改动文件） / `prettier --check` | 全绿 |
| `vite build --mode production` | 成功（14.29s，无 template 编译错误） |
| 静态/文档门禁子集（`run-gates.py --only doc/md/link/heading/ncite/flag/eol/dang/tenant`） | **PASS 25 / FAIL 0 / UNRUN 0** |
| 变异实证（前端） | 删角色页 `exportParams` ⇒ 守卫红；任务页恢复 `data!` ⇒ 判空守卫红（命中 2 处）；`collectClearedFields` 判据恒假 ⇒ 2 例红 |
| 变异实证（后端） | 去掉 `params[beginTime]`/`params[endTime]` 的 alias ⇒ `wire_keys_are_accepted_by_the_dto` 红（`left: None`）；`cp` 还原 + `touch` 后复绿 |

> 本轮按「变化面测试」口径执行（全量 `cargo test --lib` / 全量门禁电池不在本会话——
> 每十轮会话做一次全量）。改动文件的既有用例全部跑到：`useCrudTable` 91 例零回归。

## 五、悬挂提交

- 根仓 4 枚不可达提交：`scripts/dialect_audit.py`、`scripts/ci_checkout_guard.py`、`scripts/run-gates.py`
  与 HEAD **逐字节相同**（`git diff --stat HEAD <sha> -- <file>` 空输出）；`57c01b3` 只含 CHANGELOG + 台账，
  其内容已由 `d75a3f4`/`de9ac6b` 覆盖（HEAD 的 CHANGELOG 比它多 52 行）。⇒ 无需合并。
- stepby-vue 23 枚：全部是 `lint-staged` 的 WIP 备份 / 归档包装，已由
  `refs/archive/lint-staged-backups` 覆盖 238 枚的基线核对；本轮无前端提交产生的 WIP。
- `dangling_audit.py`：`合计 27 枚；基线=有` / `✅ 无新增不可达提交`。

## 六、提交

- axum：`260b6ab`（主修，2 文件 / +213−4）+ `c42501d`（导出侧判据）
- vue：`ae9eed4`（19 文件；lint-staged 备份 `2d6f5a5` 树哈希尺 = HEAD 整树，已并入
  `refs/archive/lint-staged-backups`（归档 `692edf0`），dispositions 逐枚证据后基线归档 238 → 239）
- 根仓：`f68466b`（台账 + CHANGELOG + 租户审计产物回填 + 指针）、`42d5a5a`（补终态哈希）、
  本收尾提交（导出侧判据 + axum 指针 `c42501d`）
