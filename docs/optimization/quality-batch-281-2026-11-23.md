# 质量批次 b281（2026-11-23）

- **轮次**：第 54 轮·变化面轮（b280 全量轮后一轮，按"每十轮一次全量"规则本轮只测变化面 + 共享工具全量级联）。
- **起点**：根仓 `03685c0` / axum `ab18c0e` / vue `33cf8ab`，三仓干净；悬挂 22 枚全在基线、零新增。
- **扫描方式**：四路并行深审（后端共享态/租户/原子性、前端上传/UX/a11y、门禁判据假绿、部署配置/回滚/清理），产出 8 个候选；主审逐条回码坐实后全部立项，另连带修复 2 个同族漏网点。
- **证据纪律**：四路结论一律回读源码坐实；b280 曾把候选 A 判为"b251 已修"，本轮逐行回码确认 **b251 只把两处 `set_members` 改成 `.await?`，逐成员 EXISTS/DEL 的吞错原样保留** ⇒ 上轮排除结论作废，本轮立项并补形状锁。

## 1. 落地项

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| B1 | `RedisStore::revoke_all_for_user` 的 6 个错误出口（AT/RT 各自 EXISTS、绑定 DEL、索引 DEL）只 `failed += 1` 后 `Ok(count)` 收口：管理员停用/删除用户被告知"撤权成功"，而 `sso:at:{hash}` 绑定仍在 Redis；`/sso/userinfo` 公开端点只验绑定、不查 `status`/`pwd_ver`，已停用用户的 SSO 令牌 TTL 内仍可取身份声明。 | 6 处一律 `return Err(StoreError::backend(&e))`；索引键失败时保留供重试（吊销幂等）；移除无消费点的 `failed` 计数。新增形状锁 `redis_revocation_failures_propagate_instead_of_returning_ok`——按 6 个出口建立动作定位 + 变异实证（任一处改回计数即红）。 | P1（安全） |
| B2 | local 档 `set_add` 用 JSON 数组 get→append→set_ex 承载令牌索引，同用户并发双签发会后写覆盖前写丢成员；原注释声称"全量吊销有 `sso:at:*` SCAN 兜底"，全仓 grep 证明该兜底**生产代码中不存在** ⇒ 丢成员的令牌躲过撤权。local 是默认档。 | 新增两档共享的 `binding_hashes_for_user`（按绑定 JSON `user_id` 全量扫描，`Err` 三态不折叠、`scan/get` 失败 `?` 上抛、解析失败跳过），两档 `revoke_all_for_user` 均调用（AT/RT 双侧），索引退化为加速结构；`set_add` 注释里的虚假前提改为事实。形状锁 `both_stores_scan_bindings_when_revoking_all_user_tokens`（两档各 2 支 + 摘掉一支即红）；新增 local 丢成员实证：索引外同用户 AT 被撤、`online:` 同生共死、他 `user_id` 绑定不误撤。 | P2（安全） |
| B3（B2 同类连带） | `revoke_user_client_tokens` 按客户端撤权同样只读 `sso:user_at/user_rt` 索引，丢成员时"撤掉某客户端授权"后那枚 AT/RT 仍能 `userinfo`。 | AT/RT 两侧各接同一 `binding_hashes_for_user` 兜底；读失败按 b156 既有契约 `index_read_failed` 留痕不抛（与该函数的失败语义一致，不与 B1 的全量撤权契约混同）。 | P2（安全） |
| D1b（部署同族连带） | `stepby-axum/docker-compose.prod.yml` 与 `.env.example` 同样只有 `CONFIG_ENC_KEY`，缺 Helm 侧已有的 5 项 env，属 D1 的第二个交付载体。 | 两文件补齐 `TRUSTED_PROXIES`/`SSO_ENABLED`/`SSO_ISSUER`/`SSO_ACCESS_TOKEN_TTL_SECS`/`CONFIG_ENC_KEY_PREVIOUS`，与 `deploy/` 侧同口径。 | P1（配置） |

### 前端（stepby-vue）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| F1 | `uploadViaRequest` 在 `await request` 后自行调 `options.onSuccess(res)`/`onError(...)`；4 个消费方的 `async handleHttpRequest` 返回已 resolve 的 Promise，EP `upload-content.vue:106` 无条件 `request.then(options.onSuccess, options.onError)` ⇒ 同一次上传回调两次，第二次入参 `undefined`。实证后果：导入失败先报"失败"再弹"全部导入成功（0）"；部分成功的 `errorList` 被抹空、弹窗关闭，用户看不到失败行无法修正（b201 修复被架空）；FileUpload/ImageUpload/Editor 每次上传抛 `TypeError` 落 unhandledrejection。 | 回调驱动权单一归 EP：`uploadViaRequest` 退化为纯请求包装，返回 `{failed, sessionExpired, response, error}`；4 个消费方 `return outcome.response` / `throw outcome.error`（`:on-error` 只做收尾，不会双 toast）。新增守卫 `uploadCallbackWiring.guard.test.ts`：形状锁（工具体不得出现 `options.onSuccess/onError`、4 消费方必须交回真实值、采集面下限 4）+ EP 接线行为夹具（成功恰好一次真实入参、失败 onError 一次且 onSuccess 零次）+ **变异实证**（消费方多驱动一次时夹具必须红）。原 `uploadRequest.test.ts` 契约同步更新。 | P1（数据诚信） |

### 根仓：门禁 / 部署链路

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| G1 | `helm_values_audit.py` 的 `chart_envs()`/`chart_scalar_values()` 各自硬编码 3 个模板文件名，而同脚本 `template_refs()` 是全目录。在 `templates/` 新建 `zz_worker_deployment.yaml` 注入未知 env ⇒ E 判据一条不报；把合法 env 站点迁到新文件 ⇒ V 判据假红。 | 抽取共享全目录遍历生成器，两函数共用；模板数为 0 时无法核对（fail-closed）；selftest 双向夹具（新文件 bogus env 必命中 / 合法迁移不得假红）。 | P1（假绿/假红） |
| G2 | `unhandledPromise.guard.test.ts` 用 `lines.slice(i, i+15)`、`formValidate.guard.test.ts` 用 `lines.slice(idx, idx+3)` 找 `.catch(`：在孤儿链/裸 validate 下一行放一个无关 `other().catch()` 即洗绿。与 b280 G1 固定窗同族。 | 改为链感知判定（括号配平找调用闭合，只认紧随本链的 `.catch`/`.finally`，跨语句不算）；`functionBodyHasCatch` 加词法掩码防注释括号改 depth；各加双向夹具（无关 catch 必报 / 本链 catch 不报）。 | P1（假绿） |
| D2 | `rollback.sh` 用恒 200 的 `/health` 做就绪判定（b278 建立的 `/ready` DB DOWN ⇒ 503 未落地到回滚链路）：恢复失败仍打印"回滚完成"并 exit 0，不触发 `revert_to_previous`。 | 默认端点改 `/prod-api/ready`，头注释/错误文案/日志词同步；`probe_path_audit.py` 增判据（定位到 `HEALTH_URL` 设置动作，不得固定窗滑进别处）+ 反例（换回 `/health` 必红）。`bash -n` 与门禁全绿。 | P1（可靠性） |
| D3 | `cleanup-orphan-uploads --apply` 无时间窗时命中目录全部文件并无备份 `unlinkSync`，可把生产 `uploads/<tenant>/` 真实附件删光。 | `--apply` 且三个时间窗全空时 fail-closed（EXIT=1 + 明确中文错误）；dry-run 与带窗正控不受影响；加 8 例 `--selftest`。按载体纪律登记 `cleanupsynth` 并把脚本写入 `SELFTEST_ONLY`（本体是真实删除 CLI，不能进电池），门禁电池 **119 → 120 把**，AGENTS.md/TESTING.md 计数同步。 | P2（数据安全） |

## 2. 同类横向检索（四维度铁律，逐项）

- **B1 族（撤权失败上抛）**
  - ① 同一判据：local 档 `revoke_all_for_user` 每步用 `?`（已 fail-closed，无需改，是 B1 的镜像证据）；`fail_closed_guard.rs::credential_revocation_must_be_single_entry_and_fail_closed` 对 `src/shared_store/` 整目录 `continue`，只看调用方不看实现体 ⇒ B1 长期隐形，本轮用实现体内部形状锁补盲，未放宽原锁。
  - ② 同一入口：`revoke_credentials`（trait 默认出口）→ `revoke_user_sso_tokens` → 用户 handler/service、SCIM、user_erasure 等 6+ 入口全部依赖 `Err` 才阻断，一次修复全链路受益；`sso_service::RevokeTally` 是按客户端的**不同契约**（b156 明确失败留痕不上抛），已注明为何不改。
  - ③ 同一渲染分支：不适用（后端）。
  - ④ 共享工具：`utils::redis::cmd_timeout` 的其它错误分支逐一回读，`bootstrap_from_db` 自有形状锁 6 例不冲突；全量 `cargo test --lib shared_store` + `sso` 复跑。
- **B2/B3 族（索引残缺漏吊销）**
  - ① 同一判据：`set_rem` 也是读改写，但丢一次移除只留悬空成员，由 `revoke_all_for_user` 的 `EXISTS` 悬空自愈兜住，危害不同，台账注明不误改。
  - ② 同一入口：写侧 `sso_service.rs:1316/1354/2123` 三处 `set_add`；读侧两档 `revoke_all_for_user`、`revoke_user_client_tokens`、签发后的会话可见性——后者已本轮连带修（B3）。
  - ③ 共享工具：`get/set_ex/upsert_kv/set_members` 的调用方全量复跑 `shared_store` 39 例；新 helper 两档 + 按客户端共 6 处调用点。
  - ④ 测试：原 `set_add_rem_members_and_revoke_all_for_user` 是串行用例，构造不出并发窗口；新增丢成员夹具 + 他用户不误撤夹具。
- **F1 族（EP 回调双驱动）**
  - ① 同一判据：EP `.then(options.onSuccess, options.onError)` 的契约只在 `uploadRequest.ts` 注释里被"读到一半"，本轮补形状锁。
  - ② 同一入口：全仓 6 处 `:http-request`，其中 4 处绑 `:on-success`（ExcelImportDialog/FileUpload/ImageUpload/Editor）全部同缺陷、已连带修；`system/file/index.vue`、`userAvatar.vue` 未绑 `:on-success`（EP 默认 noop）逐点判定不受影响。
  - ③ 同一渲染分支：4 个组件的 `handleHttpRequest` 同构，一次性改齐；Editor 的 `uploadImage` 是另一条直接 `request` 路径（不经过 `uploadViaRequest`、不绑 EP 回调），判定不同、不改。
  - ④ 共享工具：改了 `uploadViaRequest` 语义 ⇒ 4 个调用方 + 全部相关测试 + **全量 vitest** 复跑（铁律：改共享工具不能只测变化面）。
- **G1/G2 族（采集面/窗口假绿）**
  - ① 同一判据：`chart_envs` 与 `chart_scalar_values` 两份相同的 3 文件名清单已合并为一份生成器；固定行窗另在 `flowEdgeForm.guard.test.ts:47`、`tenantStatusConfirm.guard.test.ts:49/60` 有 `slice(start, start+N)`，逐把回读后判定其窗口用于**查找函数起始边界**而非判定"链上是否有 catch"，形态与本族不同，不立项（本轮只回读、未擅改）。
  - ② 同一门禁：`cleanupsynth` 新载体使电池 119→120，AGENTS.md/TESTING.md 计数同步；`run-gates.py --count` 为唯一事实源，实测 120。
  - ③ 采集面同源参照：`template_refs()` 全目录写法、`asyncApiRejection.guard.test.ts:365-380` 链感知写法均为本仓已有的正确样本，复用而非另造。
  - ④ 改判据后复跑：`helmvalues`/`helmvaluessynth`/`probesynth`/`probe`/`docnum`/`docnumsynth`/`eolcheck`/`cleanupsynth` 8 把全绿；相关 vitest 文件全绿。
- **D1/D2/D3 族（部署载体与脚本）**
  - ① 同一端点/配置：`TRUSTED_PROXIES`/`SSO_ISSUER` 等 5 项在 Helm `_helpers.tpl`、`deploy/docker-compose.prod.yml`、`stepby-axum/docker-compose.prod.yml`、`deploy/README.md`、`.env.example` 五处副本全部对齐；`config.toml.example` 是声明 env 可覆盖的模板，不含具体注入值，判定不同。
  - ② 同一流程：`rollback.sh` 三处 `wait_healthy` 调用（revert 收尾 / 纯回滚 / 退库后）全部受益；`preflight-check.sh` 不探就绪、按设计保留。
  - ③ 同一渲染分支：`/health` 在 compose healthcheck、Dockerfile HEALTHCHECK、deployment.yaml livenessProbe 中是 **liveness** 语义（b278 分野），按 agent 横查逐点判定应保留，未盲改；只有"就绪判定"改用 `/ready`。
  - ④ 共享工具：`planCleanup`/`applyCleanup` 的 CLI 与 e2e 调用方逐一回读，e2e 均带窗口，新 fail-closed 不假红。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端撤权/形状锁 | `cargo test --lib shared_store` | 39/39（含新增丢成员夹具与两把形状锁 + 变异实证） |
| 后端 SSO | `cargo test --lib sso` | 80/80 |
| 后端格式 | `cargo fmt -- --check` | 归一后 EXIT=0 |
| 前端上传 | `vitest run uploadRequest.test.ts uploadCallbackWiring.guard.test.ts` | 14/14（含 3 条活性实证） |
| 前端门禁守卫 | `vitest run unhandledPromise.guard.test.ts formValidate.guard.test.ts` | 全绿（零真实违规被暴露） |
| 前端共享工具级联 | `vitest run --maxWorkers=4`（全量） | 323 文件 / 3025 例全绿（改共享工具后按铁律跑全量） |
| 前端类型/格式 | `vue-tsc --noEmit` / `prettier --check` | EXIT=0 / ALL MATCHED |
| 变化面门禁 | `run-gates.py --only cleanupsynth --only helmvalues --only probesynth --only probe --only eolcheck --only docnum` | PASS 8 / FAIL 0 / UNRUN 0 |
| 门禁计数 | `run-gates.py --count` | 120（与 AGENTS/TESTING 同步） |
| 脚本静态 | `bash -n scripts/rollback.sh` / `node --check cleanup-orphan-uploads.mjs` / `py_compile probe_path_audit.py` | 全绿 |

## 4. 终态

- 提交链：axum `6a0a650` → vue `7b00b39` → 根仓 `1998ef5`（主提交），随后是本批的悬挂基线/哈希回填提交。
- 悬挂：vue husky lint-staged 产生 2 枚 WIP（`7c28437` / `7bf1dab`，均 tree=HEAD 整树、`git diff` 零输出 ⇒ 内容已完整落地），已双父包装并入 `refs/archive/lint-staged-backups`（tip `633090d`）+ dispositions 逐枚登记（完整 40 位 sha）；复审合计 22 枚全在基线、零新增。
- 三仓工作树干净、gitlink 与子仓 HEAD 一致。

## 5. 未落地发现（诚实登记，下轮首项）

- **T1（P1 安全，跨模块契约变更）**：`revoke_tenant_sessions`（`sys_tenant_service.rs:2344`）只扫 `online:*` 与 `sso:rt:*`，**不扫 `sso:at:*`**；`/sso/userinfo` 是公开路由（`sso_router.rs:30-49`），只验 AT 绑定 + `client.enabled`，不查 `tenant_state`。租户停用/删除（`sys_tenant_service.rs:1848/1995`）仅调该函数且不禁用 OAuth client ⇒ 该租户已签发的 SSO access_token 在 TTL 内仍可取身份声明。本轮未改的原因：需新增按 `tid` 的绑定扫描（含 `tid=0` 旧绑定归属回查）、跨模块 `AccessBinding` 可见性调整与 `revoked` 计数契约变更，影响 3 处集成测试的预期值；草率修改比明确登记更危险。下轮作为首项，按 B2 的共享 helper 模式扩展为 `binding_hashes_for_tenant` 并补全链路测试。
- **P2 性能观察**：`upload_chunk_handler.rs:260/298` 在 async handler 中同步调用含 `read_dir` 的 `received_from_disk`，违背 `upload_chunk.rs:400` 的"调用方必须包 spawn_blocking"契约（scheduler 调用点遵守）。慢盘/多分片下占用 Tokio worker，不构成正确性缺陷，未列入本轮。
