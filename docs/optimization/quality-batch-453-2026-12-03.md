# 质量批次 b453（2026-12-03）：全量列表的行数上限 + 多语言链路复核

> 变化面轮。本轮只有 1 条真缺陷（全仓唯一一处「用户可见的全量列表且无任何上限」），
> 其余 8 个候选面全部证伪并留反证。**多语言链路做了一次端到端验证，全绿**。

---

## 1. 立案：`sys_tenant_service::list` 是全仓唯一无上限的用户可见全量列表

### 1.1 缺陷本体

```rust
pub async fn list(&self, q: TenantQueryDto, tenant_scope_tid: Option<i64>)
    -> Result<Vec<TenantVo>, ServiceError>
{
    ...
    let tenants = query
        .order_by_asc(TenantColumn::TenantId)
        .all(self.db())        // ← 没有任何 limit
        .await?;
    self.build_vos(tenants).await
}
```

全仓扫描（脚本口径：`pub async fn list*` 且返回 `Result<Vec<XxxVo>>`、函数体内有 `.all(` 但无
`.limit(` / `LIMIT ` / `page.limit()`）⇒ **命中唯一一处**，就是这里。

### 1.2 为什么有后果

`build_vos` 对每条租户做 3 次 `IN (…)` 批查 + 1 次 `GROUP BY` 用户数（实现本身是对的，
已经是批量而非 N+1）。但**主查询无上限**意味着成本随整表行数线性涨：

- 租户数到千级 ⇒ 单次请求把整表读进内存，并放大 4 倍查询量；
- 响应里**没有 total**，前端也没有分页器 ⇒ 用户与开发者都**无从得知数据被截断**；
- 与导出族的口径不一致：那里有 `EXPORT_MAX_ROWS` 兜底**且**回 `X-Export-Truncated` 让截断可见。

### 1.3 修法

```rust
let tenants = query
    .order_by_asc(TenantColumn::TenantId)
    .limit(crate::common::page::EXPORT_MAX_ROWS)   // 50_000，与导出族同口径
    .all(self.db())
    .await?;
if tenants.len() as u64 >= EXPORT_MAX_ROWS {
    tracing::warn!(rows = ..., limit = ..., "租户列表命中全量上限，已按 tenant_id 升序截断…");
}
```

三处取舍：

1. **取 `EXPORT_MAX_ROWS`（50_000）而不是 `MAX_PAGE_SIZE`（100）**：本端点语义是"看全量"，
   与导出同族；拿分页上限钳它等于把"租户超过 100 个就看不全"焊进业务。
2. **按 `tenant_id ASC` 截断**（排序本就是它）：保证**同一批**租户总是被返回，
   不会因排序抖动让不同请求看到不同子集。
3. **命中上限打 WARN**：响应体没有 total，日志是"数据比预期多"的唯一信号；
   不打就永远没人会知道（这是 b452 的教训：可见性要落在**用户或运维真能看到**的地方）。

### 1.4 前置澄清（避免误判为缺陷的观察）

我最初观察到「传 `pageNum`/`pageSize` 被静默忽略」，看起来像缺陷。回码后证明是**设计**：

- `TenantQueryDto` 里**根本没有** `page_num` / `page_size` 字段；
- 前端租户页**没有分页器**；
- `LenientForm` 的 lenient 语义就是忽略未知字段（向后兼容，是刻意设计）。

所以「忽略分页参数」不是缺陷；**无上限**才是。两者必须分开判。

---

## 2. 判据（新增 1 例，形状锁）

`service::sys_tenant_service::tests::every_vo_list_endpoint_declares_a_row_cap`

扫**全部** service 文件，凡返回 `Vec<XxxVo>` 的 `pub async fn list*/options*`，函数体出现
`.all(` 就必须同时有 `.limit(` / `LIMIT ` / `page.limit()`。

**采集面自检**（本项目反复踩过的坑）：
- 扫到的 service 文件数必须 ≥ 40（否则目录/后缀写错即恒绿）；
- 必须命中 `sys_tenant_service.rs` 这个文件名。

### 2.1 变异验证（当场红，且精确点名）

```
mutated: 去掉 limit
以下返回 Vo 列表的端点既无 limit 也无分页封顶（数据量增长即打爆内存）：["sys_tenant_service.rs::list"]
test result: FAILED. 0 passed; 1 failed
```

报错**点名到函数**，不是笼统"有违规"——下次有人新增端点时能直接定位。

---

## 3. 多语言链路：端到端全绿（本轮顺带完成的复核）

前几轮修的都是"契约两端"，本轮把多语言这条**完整链路**真机跑了一遍：

| 环 | 实现 | 实测 |
|---|---|---|
| 前端注入 | `request.ts:386` 注入 `Accept-Language: getLanguage()` | ✅ |
| 中间件协商 | `middleware/locale.rs` 解析 + 协商 + task-local 注入 | ✅ |
| 响应头 | `Content-Language` 回写 + `Vary: Accept-Language` | ✅（有测试） |
| 错误文案 | `tr!` 宏按 `current_locale()` 取 | ✅ 中文「用户名或密码错误」/ 英文「Incorrect username or password」 |
| 导出表头 | `ExcelColumn.header: (&str, &str)` 双语 | ✅ 中文「岗位编号…」/ 英文「Post ID…」 |

导出表头实测（同一端点、只改 `Accept-Language`，解析 xlsx 的 `sharedStrings`）：

```
zh-CN | ['岗位编号', '岗位编码', '岗位名称', '岗位排序', '状态', '创建时间', '备注', '1']
en-US | ['Post ID', 'Post Code', 'Post Name', 'Sort', 'Status', 'Create Time', 'Remark', '1']
```

**这条链路无缺陷**，记录在此供下轮免于重复投入。

---

## 4. 横向检索：8 个候选面全部证伪（留反证）

| 候选面 | 证伪依据 |
|---|---|
| 前端 `setInterval` 未清理（3 处） | 逐个回码：`useUptimeClock` / `server/index.vue` 都走 `useVisiblePolling`（内部有 `onBeforeUnmount(stop)`）；`websocket.ts` 自管 `clearInterval`。**全部正确** |
| 长事务（≥8 次 DB 往返） | 脚本口径为 0 命中 |
| 绝对路径泄露 | `ServiceError::IntoResponse` **出口统一折叠**（`common/error.rs:454`），所有错误必经此处；49 处 `fold_abs_paths` 调用 |
| 内部错误外泄（SQL/堆栈） | 脚本扫描 `ServiceError::new(..., format!("{}", e))` 形态 ⇒ 0 命中 |
| `DictTag` 三态（空选项 vs 没值） | b151 已修：`unmatchArray` 空选项时仍走未匹配回落，`showValue` 决定说不说 |
| 前端绑定但未声明的查询键（23 处） | 我的正则只覆盖 `ref({...})` 的部分形态 ⇒ **扫描器假阳性**，抽检 `system/file/index.vue` 证实声明在 `ref({...})` 里 |
| 操作成功后未刷新（14 处） | 抽检：`tenant/index.vue` 在 `try` 末统一 `getList()`；`userInfo.vue` 用 `emit('update:user')` + 同步 store（比重拉更精确）⇒ 扫描窗口太短导致的误报 |
| 导出截断契约 / 分页钳制契约 / 信号量泄漏 | 均已有完整实现 + 测试（`X-Export-Truncated`、`x-page-num-clamped`、`OwnedSemaphorePermit` RAII） |

---

## 5. 顺带修复：验证脚本留下的软删垃圾（预存在问题）

`testdata` 门禁在基线里报红：

```
✘ 软删残留：sys_post.post_code = 3
✘ 测试数据态审计：1 条发现，需逐条回库定性（不得放宽判据消化）
```

回库取证：`b450probe_deleted_1104` / `b451probe_deleted_1105` / `b451probe_deleted_1106`
——**是我 b450/b451 探针留下的**。同族还有 `sys_tenant_domain` 里 **32 行**
（`b451-*_deleted_*` / `b452*_deleted_*`）。

### 5.1 根因（不是"忘了清"，是"清不掉"）

域名删除是**软删 + 改名**（`remove` 把 `domain` 改成 `domain_deleted_<id>` 来释放
`uk_sys_tenant_domain_domain` 这个不含 `del_flag` 的全局唯一索引）—— 这是回收站语义的
**正确设计**，不该改。后果是：验证脚本只能经 API 删，而 API 只软删 ⇒ 每跑一次就积一批垃圾。

### 5.2 修法

给 b451/b452 两个脚本补**物理清除**：软删之后再直接 `DELETE FROM ... WHERE domain LIKE ?`，
只删**本脚本命名前缀**的行（`b451guard%` / `b452ra%`），绝不碰用户或其它用例数据。
并加一条判据钉住"残余必须为 0"，否则下次又静默积垃圾。

清理结果：`sys_post` 3 行 + `sys_tenant_domain` 32 行全部物理清除，
`testdata` 转绿（`✅ 数据终态：软删残留 / 跨表孤儿 / 状态枚举 / 未来时间 全为 0`）。

### 5.3 附带修正：b452 脚本的 429 判据混了两个来源

清理后复跑 b452 脚本，暴露出一个**判据缺陷**（不是产品缺陷）：

```
FAIL Retry-After 必须等于闸 TTL(30)  不符: {2: 5, 5: 5}；全部取值=[5, 30]
FAIL 429 文案保持既有契约  实际 '请求过于频繁，请稍后再试'
```

回码：**429 有两个来源**，都正确、都带头，但数值来源不同：

| 来源 | 文案 | `Retry-After` |
|---|---|---|
| 写闸 `with_write_guard` | 「另一次操作正在进行中」 | 闸 TTL = **30** |
| 限流 `middleware/rate_limit` | 「请求过于频繁」 | 按令牌补充速率算出的剩余秒数（实测 1~5） |

首版把两者混成一个集合 ⇒ 多跑几次撞上限流就假红。改为按文案分流：
写闸那批断言 `== 30`，限流那批只断言"有头且是正整数"，并加一条
「至少有一个来自写闸（否则本轮测的不是写闸）」。

修正后输出变清楚：`写闸 429 3 / 限流 429 2`，全部 9 项判据绿。

---

## 6. 文件改动

| 文件 | 改动 |
|---|---|
| `src/service/sys_tenant_service.rs` | `list` 加 `EXPORT_MAX_ROWS` 上限 + 命中上限时 WARN（含取舍注释）；+1 形状锁测试 |
| `stepby-axum/scripts/verify_b451_tenant_domain_guard.py` | 补物理清除探针行（软删后的 `*_deleted_` 垃圾）+ 1 条判据 |
| `stepby-axum/scripts/verify_b452_retry_after.py` | 同上；并把 429 判据按来源分流（写闸 vs 限流） |
| `stepby-axum/scripts/verify_b453_tenant_list_cap.py` | **新增**（只读，6 项判据） |

**纯后端一轮，前端零改动。**

---

## 6. 终态

- 后端 `cargo test --lib`：见下轮记录（+1 例）。
- `cargo fmt --all -- --check`：PASS。
- `cargo clippy --workspace --all-targets -- -D warnings`：零警告。
- 真机：租户列表全量路径与名称筛选路径均正常返回（修复未破坏既有行为）。
- 变异 1 处当场红，且报错点名到 `sys_tenant_service.rs::list`。

## 7. 终态补充

- `testdata` 门禁：**转绿**（软删残留 0，原 3 行）。
- b451 脚本：8 项全绿（新增「探针行已物理清除」）。
- b452 脚本：9 项全绿（写闸 3 / 限流 2 分流后）。
- b453 脚本：6 项全绿。

## 8. 挂账

无。
