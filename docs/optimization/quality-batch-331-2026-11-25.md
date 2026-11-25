# 质量优化台账 b331（2026-11-25）

## 1 起点与基线

- 起点：根仓 `446c6ec` / axum `b5a8c38` / vue `0ff311d`（b330 终态，三仓干净、gitlink 一致）。
- 本轮性质：**变化面轮**（全量断面 b327 第 100 轮）+ 三路深审（后端授权/投递可靠性、前端交互态、门禁 CI 判据）+ 主审独立回码 15+ 方向。
- 悬挂：23 枚全在基线，无新增，red=[]。
- 门禁数 124（`run-gates.py --count` 唯一事实源，AGENTS.md 同步）。
- 深审产出：后端 3 候选（2 成立 + 1 挂账）、前端 2 候选（2 成立）、门禁 5 候选（4 成立 + 1 证伪）；主审 15+ 方向全 0。

## 2 复核方法（深审项一律回码坐实）

- 三路共 10 候选，逐条回码后 6 成立、1 挂账（需真库）、1 证伪（深审把"登记/讨论标题"误判为落地证据）、2 连带。
- 每项均带：可证伪守卫 + 变异实证（精确转红并核对字面量）+ 四维度横查（同一判据/入口/渲染分支/共享工具调用方）。

## 3 逐项落地与四维度横查

### P1　SCIM 组变更不失效权限缓存 → 撤权后最长 5 分钟仍持旧权限

**缺陷**：`scim_group_service.rs` 的成员增删（revoke_member/grant_member_targets）、绑定 diff、删组、deprovision 全部改写 `sys_user_role`/`sys_user_dept`，但全文件 0 处 `invalidate_perm_cache`。权限缓存 `PermCacheValue` 含 roles+permissions、TTL 300s（`sys_menu_service.rs:39`）⇒ IdP 把用户移出管理员组后，其现存会话在 5 分钟内仍能执行管理操作。原 `perm_cache.rs` 接线锁把站点硬编码为三文件（菜单/角色/租户），SCIM 结构上不在采集面。

**修法**：`ScimGroupService` 注入 `store`，定义私有 `invalidate_perms()` 委托 `common::perm_cache::invalidate_all_perm_cache` 唯一实现，在**全部 7 个写事务 `.await?` 之后**调用（放事务内会被回滚吞掉）。state.rs 构造点同步。

**判据**：形状守卫 `every_group_write_invalidates_perm_cache_after_commit` 取"写事务数 == 失效数"等式（下限 7 防采集面塌缩）+ helper 必须委托单一实现且不自 SCAN。变异实证：删一处失效 → 精确转红 `left: 7 / right: 6`。

**四维度横查**：① 同一判据：全仓 `perm:user:*` 失效统一走 `common::perm_cache`，新增 SCIM 站点后四路同源；② 同一入口：SCIM 的 PUT/PATCH/管理端改绑定/删组/批量删/deprovision 七条写路全部覆盖；③ 渲染分支：无；④ 共享工具：`invalidate_all_perm_cache` 全部调用点（菜单/角色/租户/SCIM）与 perm_cache 4 单测全跑绿。**额外发现**：`sys_user_service::delete_users` 批量删用户也删 role 行但不失效——判定为**不同族**（用户已物理删除，缓存键无人消费且鉴权在 find_by_id 处失败，不会越权；单条 delete_user:2590 已有 invalidate），不连带。`sys_role_field_perm_service:651` 的 sys_user_role 写在 `#[cfg(test)]` 夹具内，非生产。

### P1　消息重试 CAS 跨快照二次认领 → 重复外部投递 + 结局覆盖

**缺陷**：`claim_retry(log_id, expected)` 只把 retry_count CAS +1，status 保持 '2'、dispatch 在途期间新快照（retry_count+1）可被第二次重试（手动双点 / 与调度器并发）再次认领 ⇒ 同一短信/邮件投两次（外部事实不可撤回），且成功/失败结局按主键覆盖互相冲掉。调度器的 `MSG_RETRY_LOCK_KEY` 只挡调度器自己，手动入口无锁。

**修法**：与 WebHook 重试（b232）同构——`SysMsgService` 注入 store，新增 `write_guard::msg_retry_key(log_id)`（独立键空间），用 `with_write_guard` 覆盖"认领→dispatch→回写"整窗，抢不到闸（409）= 另一路正在重试本行 ⇒ 跳过该行。CAS 认领保留（挡同快照）。TTL 120s 仅作崩溃止损（正常路径 HeldLock CAS 显式释放）。9 个构造点全改（含 4 个生产 + 集成测试 + scheduler + 两个内部服务），无"可选注入漏挂"的假绿。

**判据**：形状守卫 `retry_dispatch_runs_inside_a_per_log_write_guard` 钉 key/guard/claim/dispatch 顺序 + 409 跳过分支 + 键空间独立；`msg_retry_key_is_per_log_and_separate_from_webhook` 钉分片。变异实证：把 msg_retry_key 换成 webhook_retry_key → 精确转红。

**四维度横查**：① 同一判据：不可回滚出站投递的整窗互斥——WebHook（webhook_retry_key + with_write_guard）与消息重试现同构；② 同一入口：手动 `retry_logs` + 调度 `retry_pending` 两路都汇入 `retry_loaded_logs`，一处覆盖；③ 渲染分支：无；④ 共享工具：`with_write_guard`/`HeldLock`/`lock_acquire` 全部调用点 + `common::write_guard` 20 单测全绿；9 个构造点编译期强制（签名三参）。

### P1　SCIM 组映射类型切换 → 绑定目标 ID 跨域残留（写侧事故）

**缺陷**：编辑抽屉 role/dept 两个 `v-if/v-else` 分支共用 `v-model="bindingTargetIds"`，`setMappingType` 只做宽联合值域收窄不清空 ⇒ 选角色 5 后切到 dept，ID [5] 残留（界面显示部门 5），保存时后端按 `effective_type='dept'` 校验：部门 5 不存在报误导错误，存在则**静默绑定到错误部门**并经 `grant_member_targets` 落成全组成员错误授权。

**修法**：新增纯函数 `scimGroup/mappingType.ts::applyMappingType`，类型真切换时清空 `bindingTargetIds`（原地赋新数组），重复点击幂等、越界值丢弃；组件接 EP radio 写回。

**判据**：`mappingType.test.ts` 5 例（正向/反向/幂等/越界/不 mutate 旧引用）。变异实证：删清空行 → 3 例精确转红。

**四维度横查**：① 同一判据：`writeReactiveField` 的全部调用方——它只管单字段值域、不管跨字段联动，本站点是唯一"同一字段承载两种业务主键"，不改公共函数（避免影响其它调用方）；② 同一入口：openEdit 初始化/保存提交两处口径一致（openEdit 已有 createLatestGuard 防并发覆盖）；③ 渲染分支：role/dept 两个 v-if 分支都绑同一 v-model，切换清空后两分支都不残留；④ 共享工具：`applyMappingType` 新函数仅本组件消费，5 例全绿。

### P1（CI 假绿）　cold-start `/login` 断言死代码

**缺陷**：`.github/workflows/ci.yml` cold-start job 的 `run: |` 无 `set -e`，`/login` 的 `curl | grep -q '"msg"'` 退出码既不进 if 也无 `|| exit` ⇒ /login 返回 500/空体时照常打印"冷启动冒烟全过"，job 判绿。

**修法**：块首 `set -euo pipefail`，login 改 `LOGIN=$(curl -fsS ...) || { ::error; tail; exit 1; }` + `echo "$LOGIN" | grep -q '"msg"' || { ...; exit 1; }`。shell 语法 `bash -n` 通过。

**四维度横查**：① 同一判据：ci.yml 其余冷启动/探活块（117/227/371/432）均有 `set -e`，本块唯一缺失；② 同一入口：无；③ 渲染分支：无；④ 共享工具：无。fuzz.yml:135-143 纯展示不需。

### P1（CI 假绿）　两把 CI 结构守卫自身未接入 CI

**缺陷**：`ci_checkout_guard.py`（子仓 checkout 配对 + 零容忍本体接线）与 `ci_lockfile_guard.py`（cargo --locked）只在 `run-gates.py` 电池里，CI 的 doc-gates job 完全不跑 ⇒ PR 改坏 ci.yml（删子仓 checkout / 去 --locked）时 CI 自身全绿合并。"守住别人、没人守它"自指盲区。

**修法**：doc-gates job 加两步（两守卫各 selftest + 本体）；`ci_checkout_guard.py` 的 L5 清单从 4 把扩到 6 把（含两守卫自身），selftest 加 b331 双向夹具（缺任一须红）。

**判据**：`CI_CHECKOUT_GUARD SELFTEST_OK` + 本体"六把都已在 CI 接线"；缺 cicheckout/cilock 夹具精确报红。

**四维度横查**：① 同一判据：L5"零容忍门禁本体必须在 CI run 块接线"清单扩员，好夹具同步 6 把；② 同一入口：两守卫的 `run-gates.py` 电池接线保留（本地门禁仍可用），CI 新增接线；③ 渲染分支：无；④ 共享工具：`scan_gate_bodies` 未改判据本体，仅清单扩员，selftest+本体全绿。

### P2（连带）　通知中心 4 处 catch 重复弹通用错误

`notice-center/index.vue` 的 markRead/batchRead/markAllRead/viewDetail 四处 catch 在 request 层 errorHub 已弹带理由+traceId 的 toast 后再弹 `msgError(t('common.failed'))` ⇒ 同一次失败两条提示。四处改 DEV console（保留 `e !== 'cancel'` 取消分支）。守卫 `noDoubleToast.guard.test.ts` 钉"catch 块内不得有通用失败文案"（含合成正控）。同类横查另三处 `msgError(t('common.failed'))`：TenantDomainPanel:385（剪贴板降级，非 HTTP）、editTable:257（本地 structuredClone 校验异常，非 HTTP）、user/index.vue:1156（getConfigKey 走 request，属同类但为"初始化密码配置失败"独立业务提示，本轮不扩面，登记）。

### P2（连带）　security.yml pnpm 顺序 + CI 明文口令

- `security.yml` 的 `Setup Node.js(cache: pnpm)` 在 `Install pnpm` **之前**，且 job 级 `continue-on-error: true` ⇒ 缓存步失败时审计"绿着没跑"。Install pnpm 移到前面（对齐 ci.yml）。
- `ci.yml` MySQL healthcheck 的 `-proot123` 明文口令进 argv → 改 `MYSQL_PWD=root123 mysqladmin ping ...`。
- 守卫连带：`secret_argv_guard.py` 的 FACE_GLOBS 加 `.github/workflows` 一支、`bad_mysql_argv` 纳入 mysqladmin（原注释判"需独立判据"是漏网）、selftest 补合规+违禁双向（6/11）；夹具补建 workflows 支避免 UNRUN 误判。

## 4 证伪与不立项

| 候选 | 来源 | 结论 | 依据 |
|---|---|---|---|
| 报表列元数据 TEMP VIEW 跨池化连接失效 | 后端深审 P2 | 挂账 | 机制基于 sea-orm 池语义推断，未真库复现；本轮 SQLite 单连接环境无法证伪。翻案条件：MySQL/PG 多连接池真库实测 `SELECT *` 预览列全错。 |
| `n_claim_check.py` 落地正则漏无冒号标题 | 门禁深审 中 | **证伪并撤销** | 深审举的"真实落地反例"b85:305/314 `### N-2 参数值域校验的结构缺口` 实为"登记，暂不立案"讨论标题，非落地证据；放宽正则后 b87:474/b88:268 的"N-6 改形讨论/N-6b 未开工"被折叠成假矛盾。已回退文件，selftest 21 条 + 真树全绿。与 b321/b324 同类（深审机制/语义失准）。 |
| 模板 role=button 仅 Enter 无 Space | 主审 | 不立项 | a11y 守卫判据为"enter 或 space 任一"，FlowTodoWidget 的 `@keyup.enter` 合规；收紧判据会让全仓多处假红，属能力增强非缺陷。 |

主审独立回码 15+ 方向全 0：分页 clamp 统一 `page_args_capped`、animal 祖先链 REPLACE 已修无同类、三处重库静态引入已收编、sys_user 读侧 tenant_allowed 已齐、个人改密/头像走 operator、异步组件错误边界、本地存储带 uid、分页尺寸变更、v-html 全转义、SSRF 双层防护、出站客户端全收口、定时器走 useVisiblePolling、权限判定全走 checkPermi、请求重试仅 GET、启动只读配置锁、备份恢复原子性。

## 5 验证与终态

- axum：fmt 0、clippy 0 warning、check 0、变化面单测 write_guard 20 + msg 守卫 1 + scim 守卫 1 + perm_cache 4 全绿。
- vue：vue-tsc 0、变化面 vitest 15 例全绿（含两新测试 + a11y 静态守卫）。
- root：secretargv/cicheckout/cilock/eol/docnum 门禁全 PASS；ci.yml + security.yml YAML 解析通过；cold-start shell `bash -n` 通过。
- 变异实证 3 项：SCIM 失效删一处（7→6 红）、msg 键换族（守卫红）、SCIM 切换不清空（3 例红），全部还原。
- 悬挂 23 枚无新增、red=[]、gitlink 一致（两枚 lint-staged WIP 备份 58730aa/4b98aab 已归档并登记）。
- 终态：axum `d122cf1` / vue `78f54f8` / 根仓 `56fbc97`（台账与 CI 守卫）+ `ff1544e`（悬挂归档）。

## 6 经验

- ㊵ **缓存失效与授权写必须同事务后收口**：CAS/事务只保证 DB 一致，旁路缓存不会随事务回滚；"写事务数 == 失效数"等式守卫比逐点 contains 更能防新增写路漏挂。
- ㊶ **不可回滚出站事实的二次认领要区分"同快照"与"跨快照在途"**：版本号 CAS 只挡前者，后者必须整窗互斥闸（claim→dispatch→回写）；测试里"新快照仍可认领"是仓储原语语义、不是服务层可跳过闸的许可。
- ㊷ **宽联合写回工具（writeReactiveField）管值域、不管跨字段联动**：同一 v-model 承载两种业务主键时，切换必须清空，否则同号异域静默错绑。
- ㊸ **CI 结构守卫自己也要接线**："守别人不守自己"是自指盲区；L5 清单把守卫自身纳入，PR 删它的 CI 步即红。
- ㊹ **深审的"真实反例"必须逐字读上下文**：b331 门禁项把"登记，暂不立案"讨论标题判为落地证据，按字面放宽正则反而制造假矛盾——方向与结论可能对，证据性质必须回码核实（b321/b324 之后第三次同类）。
