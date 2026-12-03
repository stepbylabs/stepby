# b460：`sys_oauth_client` 审计空白（SSO 客户端凭据零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 本轮只测变化面

## 1. 立案（b459 挂账清单里风险最高的一项）

`sys_oauth_client` 是 **SSO 客户端凭据表**：

| 列 | 作用 | 控制它能做什么 |
|---|---|---|
| `client_secret_hash` | OAuth client 鉴权 | 新建客户端拿明文 secret ⇒ 以该 client 身份向 IdP 换 token |
| `id_token_secret` + `rsa_private_key` | 签发 ID Token | 伪造 ID Token |
| `redirect_uris` | 授权码回调地址 | **改成本方地址 ⇒ 授权码拦截** |
| `sector_identifier_uri` / `subject_type` | subject 口径 | 让 pairwise 的同 sector 聚合失效（身份串味） |

而这张表**零审计**：

```
grep -c "audit_" src/service/sso_service.rs → 0
SELECT COUNT(*) FROM sys_audit_change WHERE table_name='sys_oauth_client' → 0
```

`delete_clients` 的旧注释甚至写着「历史审计可走操作日志」——那只是 `oper_log`
的请求级记录（"谁调了 DELETE /system/oauth/client"），答不出"**这一行的哪个字段
被谁改成了什么**"。而"改 redirect_uris"这种动作在 oper_log 里与"改了 remark"
长得完全一样。

## 2. 修法：6 个写方法，全部同事务

| 方法 | 审计 | 说明 |
|---|---|---|
| `add_client` | INSERT | 签发凭据 |
| `edit_client` | UPDATE | 改 redirect_uris / subject_type 等 |
| `delete_clients` | DELETE（逐行） | 批量；快照必须取**删除前**的行 |
| `toggle_client` | UPDATE | 停用会级联吊销该 client 名下全部用户的 AT |
| `rotate_client_secret` | UPDATE | 换发：旧密钥移入双密钥过渡期 |
| `clear_previous_client_secret` | UPDATE | 结束过渡期 ⇒ **旧密钥立即失效** |

### 2.1 三处各自的坑

**① `delete_clients` 的快照时机**：它是"先软删、再收集待吊销"两阶段。
审计的 DELETE 快照必须用事务里已经取回的 `found`，**不能删完再查**——那时已查不到。

**② `rotate` / `clear` 的 CAS 必须挪进事务**：两者用
`update_client_if_secret_unchanged(db, ...)` 做 CAS，而它直接 `exec(db)` ——
在事务里调用会**另开连接**（b459 立过的同族缺陷）。已把签名泛化到
`C: ConnectionTrait`，调用方传 `txn`。

**③ CAS 落败（`res == 0`）不留痕**：并发的另一次轮换/清空已经赢了，本次什么都没改。
为它留痕会产生描述"无动作"的记录（b459 立过的同一条理由）。

### 2.2 after 快照必须是真值，不是占位符

`rotate` 的 after 需要"新摘要"。初版我写成 `after.client_secret_hash = "<rotated>"` ——
那是**占位符**，会让审计变成"说了有个变化但说不出变成什么"。改为写真实的
`new_hash`（SHA-256 摘要，非明文；`audit_snapshot` 还会再脱敏一层）。

## 3. 判据

### 3.1 形状锁

`every_oauth_client_write_audits_inside_its_transaction`：
扫 `sso_service.rs` 的 6 个写方法，每个都必须有 `audit_*`，且调用点在
`transaction::<` / `.begin()` **之后**；采集面自检 ≥6。

### 3.2 变异（`stepby-axum/scripts/verify_b460_mutations.py`）

```
OK   M1 toggle_client 删掉 audit_update        → 红
     捕获: toggle_client: ... 没有调用 audit_*（凭据变更无人归因）
OK   M2 rotate_client_secret 删掉 audit_update → 红
     捕获: rotate_client_secret: ... 没有调用 audit_*
```

**修正了一条自欺的变异**：初版 M2 想做"把审计挪到事务外"，但闭包内没有 `db`
（捕获的是 `db_owned` 且要求 `'static`），改完是**编译错误**。
而"编译失败"与"判据变红"在退出码上同形（都是非 0）——会被误当成判据生效。
改用"删掉 audit 调用"这种不破坏编译的变异，并**额外断言判据自己的失败消息
出现过**（`judge_fired`），只非 0 退出不算通过。

> 这是判据工程里最容易自欺的形态：**变异让代码编译不过，脚本报"红 ✅"，
> 而实际上判据一行都没执行**。

### 3.3 真机（`stepby-axum/scripts/verify_b460_sso_audit.py`）

```
OK    D1 新增留痕    pk=530 INSERT=1
OK    D4 可归因      operator_name='admin'
OK    D5 无明文密钥   after 长度=2973（摘要允许，明文不允许）
OK    D2 启停留痕    HTTP 200 UPDATE=1
OK    D3 删除留痕    HTTP 200 DELETE=1
清理后残留：0
```

D5 值得单列：审计快照里**不得出现明文 client_secret**。这条在没有 D5 时是
"看代码觉得脱敏了"，现在有真机度量。

## 4. 这三轮的共同结构（b459/b460）

| 轮次 | 表 | 零审计的后果 |
|---|---|---|
| b459 | `sys_tenant_domain` | 可把任意域名绑成登录入口，查不到谁绑的 |
| b459 | `sys_pat` | 可给自己开长期 token（绕过 2FA），查不到谁开的 |
| b460 | `sys_oauth_client` | 可改 redirect_uris 拦授权码，查不到谁改的 |

三张表的共同点：**都是"改一行就换掉一个信任关系"的表，而它们的行级变更历史是空的**。

## 5. 验证

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 3134 passed / 0 failed / 1 ignored（+2 例） |
| SSO 相关测试 | 85 passed / 0 failed |
| 变异 | 2 处红（且 `judge_fired` 为真） |
| 真机 | D1–D5 全绿，残留 0 |

## 6. 有意挂账（§7）

1. **其余 16 张治理表**：`sys_user_credential`（passkey/2FA）/
   `sys_oauth_provider` / `sys_oauth_consent` / `sys_oauth_user` / `sys_scim_group` /
   `sys_data_rule` / `sys_report*` / `sys_msg_*` / `sys_rate_limit` /
   `sys_tenant_package` / `sys_task` / `sys_backup_log` / `sys_flow_task` /
   `sys_op_recording` / `sys_recording_command`。
   下一轮优先 `sys_user_credential`（与 `sys_oauth_client` 同级风险）。
2. **仍然没有集中台账**：三轮都是**逐文件**形状锁（`include_str!` + 方法名清单）。
   防不住"新增一张治理表忘了审计"。需要 `AUDITED_TABLES` + 全仓双向对账锁，
   前提是先定"治理面"口径。

## 7. 落地清单

| 文件 | 改动 |
|---|---|
| `src/service/sso_service.rs` | 6 个写方法补审计；CAS 泛化到 `ConnectionTrait`；+1 形状锁 |
| `stepby-axum/scripts/verify_b460_mutations.py` | 2 处变异（含 `judge_fired` 双向） |
| `stepby-axum/scripts/verify_b460_sso_audit.py` | 真机 D1–D5 |
