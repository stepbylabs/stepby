# 质量批次 b554 — 密钥轮换回退/回填、多行转发头与路径日志脱敏、路由拼接与命令强制刷新

- 日期：2026-12-16
- 起点：根 `5fd700cfe031d5177a8efaa87bc67aa102cdf145` / 后端 `22b809c4f0eeaf9dae82a46a42136aac840304cb` / 前端 `b81ab5c2ecdb3db001ae66f4aca8b7498a40d35c`（三仓 clean，b553 终态）
- 性质：密钥轮换窗口内旧密钥写入的 `enc3:k1`/legacy 密文与备份无法回退解密，回填逻辑又与文档不一致导致清空旧密钥后数据不可读；多行同名 `X-Forwarded-For`/`X-Forwarded-Proto` 只取首行可被伪造；日志直接打印绝对数据文件路径；日志脱敏未先 trim 可绕过短串整值掩码；前端 ParentView/TopNav 路由拼接会生成双斜杠或破坏绝对子路径；录音命令 store 在途时强制刷新被吞。P1 密钥轮换可靠性、P2 安全/隐私/UX 与正确性

## 1. 扫描取证

本轮继续扫描后端 `utils`、`initialize` 与前端 `store/modules`、布局导航链路，重点核对密钥轮换读写闭环、代理转发头多值语义、日志敏感字段边界、前端路由拍平与异步加载排队：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/utils/crypto.rs` | 文档声明轮换可零停机且 v5-E6 会把旧信封重写为 `enc3:k1`，但 `decrypt_config_value_with_previous` 对 `enc3:k1` 只试当前主密钥，对 `enc2:`/`enc:` 同样只试当前主密钥；轮换前旧写侧恒写 `enc3:k1`，轮换后新主密钥解不开旧 k1，旧密钥又从不回退，全部读失败；二进制备份同样只按 key_id 选钥匙，旧 k1 备份轮换后恢复失败 | 确认真实缺陷（P1 密钥轮换可靠性：清空旧密钥前即全量解密失败） |
| `stepby-axum/src/initialize/oauth_sso.rs` | `ensure_runtime_secrets_encrypted` 遇到 `enc3:` 直接 continue，既不会重写 `enc3:k0` 也不会重写旧密钥加密的 `enc3:k1`；手写敏感字段（`sys_config` 四个键、`sys_oauth_client.id_token_secret`/`rsa_private_key`、`sys_pat.secret_key`）和 Redis `totp:enabled:*` 完全不在回填面，仅靠读回退会在清空 PREVIOUS 后永久失效 | 确认真实缺陷（P1 密钥轮换数据可恢复性：轮换闭环不完整） |
| `stepby-axum/src/utils/ip.rs` | `extract_client_ip` 与 `trusted_forwarded_proto` 只用 `headers.get(...)` 取第一条同名头；RFC 语义下同名头等价逗号拼接，客户端伪造第一行、可信代理把真实客户端追加到后续行时，旧实现忽略后续行并采信伪造值 | 确认真实缺陷（P2 安全/隐私：真实客户端 IP 与 HTTPS 判定可被多行头干扰） |
| `stepby-axum/src/utils/xdb_reader.rs`、`utils/ip_location.rs` | `XdbReader::from_file` 四条 tracing 打印完整 `path`，`IpLocator::reload` 错误与成功日志打印完整 `mmdb_path`，绝对目录随日志/管理端错误外泄 | 确认真实缺陷（P2 隐私：敏感部署路径进日志与响应文本） |
| `stepby-axum/src/utils/masking.rs` | 四个 `log_mask_*` 直接按原始字符数做短串整值掩码阈值判定；首尾空白把短串撑过阈值后按保留首尾规则拼回全部数字，如 7 位手机号加空格绕过 `***` 并泄露号码 | 确认真实缺陷（P2 隐私：日志脱敏 fail-closed 被空白绕过） |
| `stepby-vue/src/store/modules/permission.ts` | `filterChildren` 对 ParentView 子路径无条件 `lastRouter.path + '/' + el.path`，绝对子路径被拼成 `parent//absolute`；`noRedirect` 的 redirect 也有父尾斜杠双斜杠风险 | 确认真实缺陷（P2 路由正确性：菜单拍平后跳转 404） |
| `stepby-vue/src/layout/components/TopNav/index.vue` | 横向检索发现同类拼接：`r.path + '/' + child.path` 与根路径 `'/' + child.path` 同样产生双斜杠/破坏绝对子路径，http 外链在根路径下还会被拼成 `/https://...` | 确认真实缺陷（P2 路由正确性：顶部菜单联动路径与 query 丢失） |
| `stepby-vue/src/store/modules/recordingCommand.ts` | `load(force)` 在 `loading` 时直接 return；保存/删除后的 `load(true)` 在首轮在途时被吞掉，旧响应落地后覆盖新状态，调用方 `await load(true)` 也拿不到刷新结果 | 确认真实缺陷（P2 一致性/UX：强制刷新丢失与旧数据回写） |
| 已核查未定案的相邻候选 | 后端 `utils/tree.rs`、`utils/password.rs`、`utils/sanitize.rs`、`text_norm.rs`、`retry.rs`、`captcha.rs`、`dns_txt.rs`、`common/batch_ids.rs`、`page.rs`、`sort.rs`、`token_binding.rs`、`middleware/response_cache.rs`、`idempotency.rs`、`page_num_notice.rs`、`query_normalize.rs`、`tenant_host.rs`、`oper_log.rs`；前端 `utils/webStorage.ts`、`sessionToken.ts`、`retryAfter.ts`、`blobRequest.ts`、`saveHttpBlob.ts`、`mime.ts`、`requestAbort.ts`、`validate.ts`、`phone.ts`、`emailRecipients.ts`、`dataRuleRules.ts`、`formValidate.ts`、`useSearchPersistence.ts`、`useColumnPreferences.ts`、`useTableColumns.ts`、`latestRequest.ts`、`useWidgetLoad.ts`、`useMobileFilter.ts`、`useVisiblePolling.ts`、`useAutoRefresh.ts`、`useNetworkStatus.ts`、`useRetryAfterLock.ts`、`useSessionTimeout.ts`、`useUptimeClock.ts`、`useDialogDirtyGuard.ts`、`theme.ts`、`userPrefs.ts`、`apiCache.ts`、`sessions.ts`、`slugFilename.ts`、`deptTree.ts`、`fieldPerm.ts`、`reportBoard.ts`、`cronPreview.ts`、`printTable.ts`、`saveBlob.ts`、`csv.ts`、`queryUrl.ts`、`oauth.ts`、`redirect.ts`、`backupExport.ts`、`layoutSnapshot.ts`、`notice.ts`、`app.ts`、`tagsView.ts`、`dict.ts` 等 | 均已核对；未发现同轮必须修复的确定缺陷，crypto TOTP 重放保护与 `totp:used:*` 已有实现不属于缺陷 |

## 2. 缺陷取证

- 密钥轮换不闭环：旧写侧 `encrypt_config_value` 恒输出 `enc3:k1:<b64>`。轮换后 `master_key` 换成新密钥、`previous` 提供旧密钥；旧记录的 key_id 仍为 `k1`，`decrypt_config_value_with_previous` 只在 `k1` 分支使用 `master_key`，新钥匙解不开旧密文且永不尝试 `previous`；`enc2:`/`enc:` 历史信封同样只用 `master_key`，旧密钥数据全部变成不可读。二进制备份 `SBEN1` 也是 `k1` 前缀，旧备份恢复同样失败。
- 回填与文档分叉：`ensure_runtime_secrets_encrypted` 仅处理不带 `enc3:` 前缀的 v1/v2 格式；`enc3:k0` 与旧密钥写入的 `enc3:k1` 被跳过。`sys_config.config_value` 的 `sys.ai.api_key`/`sys.upload.s3.secret_key`/`ip_location.maxmind_account_id`/`ip_location.maxmind_license_key`、`sys_oauth_client.id_token_secret` 与可空 `rsa_private_key`、`sys_pat.secret_key` 不是 `EncryptedString` 实体列，不在回填 TARGETS 中；Redis `totp:enabled:{user_id}`（10 年 TTL）同样不在回填面。若只补读回退而不在轮换窗口重写，清空 PREVIOUS 后这些数据再也解不开。
- 多行转发头：`HeaderMap::get` 只返回第一行同名头。攻击者直连可信代理时发送第一行 `X-Forwarded-For: 1.2.3.4`，代理把真实客户端 `203.0.113.5, 10.0.0.2` 追加到第二行；旧实现只解析第一行，跳过 `10.0.0.2` 后把伪造的 `1.2.3.4` 当真实客户端用于限流/审计/地域。`X-Forwarded-Proto` 同样忽略后续非 UTF-8 行的整体拒绝语义。
- 路径泄漏：`XdbReader::from_file` 的“文件太小/header 无效/索引区长度非倍数/加载成功”四条日志都带完整路径；`IpLocator::reload` 失败错误串 `加载 mmdb 文件 {} 失败` 直接回显绝对路径，管理端触发热加载即可泄漏部署目录。
- 日志脱敏空白绕过：`log_mask_phone(" 1234567 ")` 旧实现字符数 9 超过 7，进入保留前 3 后 4 分支输出 `" 12****567 "`，号码 7 位全部可见；身份证/银行卡/邮箱同源问题。先 trim 后短串走整值 `***`，长串再按保留位脱敏。
- 前端路由拼接：ParentView 拍平时 `lastRouter.path + '/' + el.path` 遇到 `el.path='/monitor/online'` 生成 `/parent//monitor/online`；`noRedirect` 遇父路径尾斜杠也出现双斜杠。TopNav `childrenMenus` 用 `r.path + '/' + child.path`，且根路径分支用 `'/' + child.path`，绝对子路径变成 `//absolute`、http 外链被加前缀，`handleSelect` 查不到菜单条目而丢失 query。
- 命令强制刷新丢失：`useRecordingCommandStore.load(force)` 在 `loading` 为 true 时直接返回；保存/删除通知触发的 `load(true)` 被吞掉，在途旧请求返回后覆盖刚保存的状态。并发普通 `load()` 也会在首次请求尚未完成时提前返回，调用方读到尚未加载的旧列表。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 轮换时要求一次性迁移全部数据再切主密钥 | 运维先停服跑脚本重写所有密文 | 不采用：停机窗口不可接受，且备份文件、Redis 键与手动字段分散，脚本容易漏项 |
| B. 读写两侧统一“当前密钥优先、旧密钥回退”并补全启动回填（采用） | 文本密文所有信封格式与二进制备份统一经双密钥回退；新增重写助手幂等判定；启动回填覆盖 EncryptedString、手动字段与 Redis TOTP | **采用**：零停机窗口可读旧数据，回填把数据迁到新密钥，清空 PREVIOUS 安全；测试可证伪 |
| C. 只把 `enc3:k0` 旧逻辑扩展到 `k1` 回退，不做重写 | 读取时能解旧数据即可 | 不采用：清空旧密钥后所有存量密文永久失效；违反既有轮换文档承诺 |
| D. 用前缀把旧 k1 改名区分 key_id | 迁移时改写前缀 | 不采用：旧版本写侧无钥匙标识能力，存量数据无法追溯，且二进制备份已固化 |
| E. 多行头按 HTTP 语义合并后用原链校验逻辑（采用） | `get_all` 收集所有同名头按逗号拼接，任一非 UTF-8 或任一 token 非法整链 fail-closed | **采用**：与 RFC 等价、与既有“整链校验”安全模型一致；不改变可信代理回退 peer 行为 |
| F. 任取最后一行的 IP 作为真实客户端 | 只读最后一行 | 不采用：多层代理链仍可能伪造，且与 RFC 多行等价单行逗号链不一致 |
| G. 日志只输出文件名/结构化 file 标签（采用） | `xdb_reader::file_label` 与 `IpLocator::file_label` 提取 basename，错误与日志只带文件名 | **采用**：保留排障所需的文件名信息，不泄露目录；路径解析失败回退 `<unreadable>` |
| H. 直接不打印任何文件字段 | 全部删除路径信息 | 不采用：多文件配置下无法定位故障文件，文件名足够非敏感 |
| I. 脱敏前统一 trim（采用） | 四个 `log_mask_*` 先 trim 再长度阈值与保留位计算 | **采用**：与业务展示 `mask_*` 的既有 trim 语义一致，最小改动覆盖全部绕过 |
| J. 路由拼接抽公共纯函数并让两处共用（采用） | `joinRoutePath(parentPath, childPath)`：绝对子路径原样返回、相对路径拼并去父尾斜杠；permission 与 TopNav 共用并补测试 | **采用**：一处口径同时修拍平/重定向/顶部导航，避免再次分叉 |
| K. 命令加载用“共享在途 Promise + 强制刷新排队”（采用） | `inFlight` 去重共享；在途收到 `force` 置 `reloadQueued`，当前轮结束后补拉一轮，所有调用方 await 同一含补拉的 Promise；`clearLocal` 递增 epoch 作废旧响应 | **采用**：单请求并发去重保留，强制刷新不再被吞，换号不串数据 |

## 4. 落地

### F1 后端密钥轮换回退与聚簇重写（`src/utils/crypto.rs`）

- 新增 `decrypt_with_rotation_fallback(master_key, previous, decrypt)`：先用当前密钥、失败且 `previous` 非空且不同于当前密钥时再试旧密钥，双失败返回当前错误并附带旧密钥失败上下文（不含密钥内容）。
- `decrypt_config_value_with_previous` 的 `enc3:k1`、`enc2:`、`enc:` 三个分支统一接入回退；`enc3:k0` 仍只使用 `previous` 并保留 `CONFIG_ENC_KEY_PREVIOUS` 指引错误。
- 新增公开 `rewrap_encrypted_value_with_previous`：当前密钥可解的 `enc3:k1` 幂等返回 `Ok(None)`；旧密钥 k1、`enc3:k0`、v1/v2 与旧密钥 v2/v1 均回退解密后重写为当前密钥的 `enc3:k1`；损坏信封返回 `Err`。
- 二进制备份 `decrypt_bytes_with_previous`：`k1` 在配置了不同旧密钥时保留一份密文副本做双钥匙回退（当前密钥失败后用 `previous` 重试），单密钥路径仍单缓冲原地解密；`k0` 空旧密钥错误串保留。新增旧 k1 备份回退、legacy v1/v2 回退、重写助手幂等/损坏/各格式单测。

### F2 后端启动回填覆盖手动字段与 TOTP Redis（`src/initialize/oauth_sso.rs`、`initialize/mod.rs`、`handler/totp_handler.rs`）

- `ensure_runtime_secrets_encrypted` 的 TARGETS 循环改用 `rewrap_encrypted_value_with_previous`：当前密钥可解的 `enc3:k1` 跳过，其余信封回退旧密钥重写，明文 `seal_sensitive_value` 补封；日志区分首次加密与格式/密钥迁移条数。
- 新增 `rewrap_secret_column`（主键支持 i64 与 String，空/NULL 跳过，值全部参数绑定、表列名硬编码）处理不在 EncryptedString 契约清单内的敏感字段：`sys_config` 四个敏感键、`sys_oauth_client.id_token_secret`/`rsa_private_key`、`sys_pat.secret_key`。单表读取或更新失败 warn/error 不阻断启动，幂等可重试。
- 新增 `rewrap_totp_enabled_secrets`：扫描 `totp:enabled:*`，明文补封、旧信封重写为当前 `enc3:k1`、写回沿用 `TOTP_ENABLED_TTL_SECS`（改 `pub(crate)` 供复用），当前可解 k1 不重写；启动 4.3/4.3b 依次调用 DB 回填与 Redis 回填。
- 新增 `initialize::tests::b554_secret_rotation_backfill_tests` 两条集成回归：最小 SQLite schema 验证四类手动字段与 String 主键 PAT 封密、非敏感键/NULL 不动、二次运行逐字节幂等；LocalStore 验证 TOTP 明文补封、当前 k1 不动、二次幂等、空主密钥不动键。

### F3 后端多行转发头合并校验（`src/utils/ip.rs`）

- `extract_client_ip` 用 `headers.get_all("x-forwarded-for")` 收集所有同名行按逗号拼接后交给既有整链校验；任一行非 UTF-8 或任一 token 非法整链 fail-closed 回退 peer；未配置或不可信 peer 仍直接返回 peer。
- `trusted_forwarded_proto` 同样合并所有同名 `x-forwarded-proto` 行，任一行非 UTF-8 立即返回 `http`；保持首值 trim 后仅接受 https/http 口径。补充多行 XFF 伪造首行/畸形第二行/非 UTF-8 第二行与多行 XFP 非 UTF-8 单测。

### F4 后端日志路径脱敏（`src/utils/xdb_reader.rs`、`src/utils/ip_location.rs`）

- `XdbReader` 新增 `file_label` 仅取 basename，四条 tracing 改为结构化 `file = %label`（索引字段用 tracing 简写避免 clippy 告警）。
- `IpLocator::reload` 错误串与信息日志改用 `Self::file_label`；测试断言错误不含 `/secret/private` 且保留 `GeoLite2-City.mmdb` 文件名。

### F5 后端日志脱敏 trim（`src/utils/masking.rs`）

- `log_mask_phone`、`log_mask_idcard`、`log_mask_email`、`log_mask_bankcard` 统一先 `trim()` 再做长度阈值/保留位计算；新增 `test_log_masks_trim_whitespace_before_length_gate` 覆盖空格/制表符/换行与多字节边界。

### F6 前端路由拼接统一（`src/store/modules/permission.ts`、`src/store/modules/permission.test.ts`、`src/layout/components/TopNav/index.vue`、`src/layout/components/TopNav/index.test.ts`）

- 新增导出纯函数 `joinRoutePath(parentPath, childPath)`，`filterChildren` 的 ParentView 拍平与 `noRedirect` 默认重定向共用；TopNav `childrenMenus` 改用同一函数，去掉根路径特判并确保 http 外链在任何父路径下保持原样。
- `permission.test.ts` 补充绝对子路径/父子尾斜杠/空父路径测试；TopNav 补充绝对子路径、父尾斜杠、根路径绝对子路径与 query 保留测试，并将 permission mock 改为通过 `importActual` 复用真实 `joinRoutePath`。

### F7 前端录音命令 store 强制刷新排队（`src/store/modules/recordingCommand.ts`、`src/store/modules/recordingCommand.test.ts`）

- 状态新增 `inFlight: Promise<void> | null` 与 `reloadQueued`；并发 `load` 共享在途 Promise；在途期间 `load(true)` 置 `reloadQueued`，当前轮结束后在同一个 Promise 内补拉一轮；`finally` 仅同 `sessionEpoch` 清理状态；`clearLocal` 清空在途/排队状态并递增 `sessionEpoch`。
- 测试覆盖在途 force 排队补拉共同等待、clearLocal 后旧响应作废且新会话可加载。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib utils::crypto` | 29 passed，0 failed，3298 filtered out（含旧 k1/legacy 回退、重写助手、旧 k1 备份回退新用例） |
| 后端 `cargo test --lib utils::masking::` | 27 passed，0 failed，3302 filtered out（含 trim 绕过回归） |
| 后端 `cargo test --lib utils::ip::` | 9 passed，0 failed，3320 filtered out（含多行 XFF/XFP 回归） |
| 后端 `cargo test --lib utils::xdb_reader::` | 6 passed，0 failed，3323 filtered out |
| 后端 `cargo test --lib utils::ip_location::` | 7 passed，0 failed，3322 filtered out（含 reload 错误不泄露绝对路径断言） |
| 后端 `cargo test --lib initialize::tests::b554_` | 2 passed，0 failed，3327 filtered out（手动字段封密幂等 + TOTP 补封/幂等） |
| 后端 `cargo test --lib initialize::encrypted_backfill_contract` | 4 passed，0 failed，3325 filtered out（EncryptedString 契约双向对账） |
| 后端 `cargo fmt`、`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端 `npx vitest run src/store/modules/permission.test.ts src/store/modules/recordingCommand.test.ts` | 27 passed，0 failed（18 + 9） |
| 前端 `npx vitest run src/layout/components/TopNav/index.test.ts` | 17 passed，0 failed（含 TopNav 绝对子路径/尾斜杠/根路径新回归） |
| 前端 `npm run typecheck`、改动 6 文件 `npx eslint`、`npx prettier --check` | 均 EXIT=0，零 warning，Prettier 全部符合 |
| 前端 pre-commit lint-staged | 提交 `db8955c` 对 4 文件执行 eslint --fix/prettier --write；提交 `7ec2907` 对 TopNav 2 文件执行成功；两枚自动备份均按树哈希尺归档 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 密钥轮换读取口 | 后端检索 `decrypt_config_value`、`decrypt_config_value_with_previous`、`decrypt_bytes`、`runtime_previous_key` | 常规读取统一走 `decrypt_config_value`（内部取 runtime previous）自动获得回退；备份恢复唯一入口 `sys_backup_service::decrypt_backup_to_temp` 传 `key_prev` 自动获得二进制回退；TOTP、auth、sso、sys_pat 读取走同一函数已覆盖 |
| 回填覆盖范围 | 后端检索 `is_encrypted`、`seal_sensitive_value`、`EncryptedString`、`ensure_runtime_secrets_encrypted` | 实体 `EncryptedString` 列由 `encrypted_backfill_contract` 双向锁定；手动字段按配置/服务硬编码键名检索补全；`totp:pending:*` 600s TTL 靠回退过期不重写；`totp:used:*` 仅短 TTL 重放标记不属凭据 |
| 转发头读取口 | 后端检索 `x-forwarded-for`、`x-forwarded-proto`、`Forwarded` | 生产读取仅 `utils/ip.rs` 两处，均已改 `get_all` 合并；其余命中为测试构造请求头，无第二实现旁路 |
| 日志路径字段 | 后端检索 `{path}`、`{mmdb_path}`、`xdb 文件`、`mmdb 文件` | `xdb_reader` 四处与 `ip_location.reload` 一处已改为 basename 标签；`ip_location` 的 xdb 热加载日志已用 `file_label`；未发现其它同链绝对路径打印 |
| 日志脱敏函数 | 后端检索 `log_mask_phone`、`log_mask_idcard`、`log_mask_email`、`log_mask_bankcard` | 四个函数是日志口径唯一实现，统一 trim；业务展示 `mask_*` 已有 trim 语义保持一致，无其他旁路实现 |
| 路由父子拼接 | 前端检索 `.path + '/' +`、`lastRouter.path`、`joinRoutePath` | 命中 `permission.ts` 与 `TopNav/index.vue` 两处已统一到 `joinRoutePath`；其余未发现直接父子路径字符串拼接 |
| 强制刷新在途吞并 | 前端检索 `if (this.loading) return`、`loading = true`、`load(force` | 命中 `recordingCommand.ts` 已改共享在途 Promise + 排队；其余 store 的 `loading` 守卫形态不同（列表加载/查询取消/分页 composable）未发现同族“在途 force 被吞”缺陷 |
| 会话隔离清理 | 前端检索 `sessionEpoch`、`clearLocal`、`inFlight` | `recordingCommand` 清理已覆盖 `inFlight/reloadQueued/sessionEpoch`；关闭或换号时旧 Promise 的 finally 不会清掉新会话状态 |

## 7. 已知边界

- 密钥轮换回退只覆盖本进程注入的当前/旧两代密钥；若从更早多代密钥直接跳转，需要先把旧数据迁到当前可读的唯一旧代或临时扩大多代兼容，不在本轮容量范围。
- 二进制备份不做自动重写，轮换窗口结束后旧 k1 备份仍需配置对应旧密钥才能恢复（与文档口径一致），建议在清空 PREVIOUS 前重灌或过期所有旧备份。
- Redis TOTP 回填依赖启动时共享存储可达；Redis 当时不可达会 warn 并留待下次启动重试，运维需在清空 PREVIOUS 前核对回填日志。
- 手动字段回填按已知配置键名/表列名执行，若将来新增同类手写加密字段需同步登记到此函数（不含 `EncryptedString` 契约锁的列不会被自动发现）。
- 日志路径只保留文件名，不保留目录；同一目录下存在同名 xdb/mmdb 文件时需结合启动配置定位是哪一份。
- 多行 `X-Forwarded-Proto` 仍取合并链的第一个 scheme 值（与 `Forwarded` 链首值语义一致），只增加非 UTF-8 整链拒绝；若前置代理允许客户端伪造首行，需要代理侧覆盖而非追加该头。
- 路由拼接只处理规范化斜杠与绝对子路径，不改写服务端返回的父子权限模型；若服务端将来下发带查询串的 path 仍按既有契约处理。
- 本轮按每十轮一次全量测试的约定只跑变化面/影响面测试，未跑全量测试；改动无数据库迁移、路由变更或新增依赖。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `5fd700cfe031d5177a8efaa87bc67aa102cdf145`、后端 `22b809c4f0eeaf9dae82a46a42136aac840304cb`、前端 `b81ab5c2ecdb3db001ae66f4aca8b7498a40d35c`。
- 根仓首提交 `ec1c29eb2e21116e36356c45bd62b39716d1acb2` `docs(b554): record key rotation fallback, header/redaction and route/command fixes`（本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针）。
- 后端代码提交 `979dc298e7650dcb967f63adad9658d3fd43fdfc` `fix(backend,b554): close key rotation fallback and harden IP/masking/path logs`（9 文件 +890/−116）；随后 rustdoc 门禁检出公开文档链接私有项，已改为纯文本并提交 `d5c3dec5b64fd7bd77f984cab76d87b0f3d751bd` `docs(backend,b554): avoid private intra-doc link in rotation fallback docs`（1 文件 +1/−1；仅文档注释，无行为变化）。
- 前端代码提交 `db8955c88e8f6c3a78ae7ee440b48bf01b750f22` `fix(frontend,b554): preserve absolute child routes and queue forced command reloads`（4 文件 +141/−15）。
- 前端横向补丁提交 `7ec29076c94dec42d62d953c90ab2395cf63ab3f` `fix(frontend,b554): reuse shared route path join in TopNav children menus`（2 文件 +56/−20）。
- 悬挂提交审计：首次只读审计基线 43 枚无新增；两枚 lint-staged 备份 `a78b74497bfd372b16b69ee563918e482b6fe03b` 与 `628b24d21ad402cbf2b339c0b28ba65482dc5ffb` 均按树哈希尺核对（tree 分别等于对应前端提交整树 `c4b22e996954e501fbe4dc29ccfc1479c8f10426` 与 `f92cc788f3cf5f8a7e054477dbb9b33869cc9ecf`，diff 均为空），先后以旧归档 tip 为父生成包装 `b4f80d3a650f5971a17867d29a454bb23a6defd8` 与 `5bbd4d901e4f16c2a2c75f781e8907cd6212b485` 并前移 `refs/archive/lint-staged-backups`；两枚证据已写入 dispositions，`--update-baseline` 后 archived 段由 366 增至 368，只读审计维持 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b554_graphify2.log`（EXIT=0，终态覆盖 TopNav 横向补丁）：增量重提取 12/2748 个扫描文件，重建 45758 nodes / 95459 edges / 1673 communities（b553 为 45733 / 95424 / 1691）；保留 404 saved labels，205 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁（`python scripts\run-gates.py --only doc --log _b554_docgate1.log`）：PASS 6 / FAIL 1（docgate 因 `src/utils/crypto.rs` 公开文档链接私有函数 `decrypt_with_rotation_fallback` 触发 `rustdoc::private_intra_doc_links` 失败；dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 通过）；修复该 rustdoc 链接后复跑 `_b554_docgate2.log`：**PASS 7 / FAIL 0 / UNRUN 0**（docgate 93.5s、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 合计 106s，EXIT=0）。
- 11 项手工守卫逐项运行并打印 EXIT：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 全部 EXIT=0（日志 `_b554_guard_*.log`）。
- 收尾文档门禁（`_b554_docgate3.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（20s，EXIT=0，docgate 5.3s、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；收尾 11 项手工守卫全部 EXIT=0（日志 `_b554_guard_final_*.log`）；终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/utils/crypto.rs`
- 修改：`stepby-axum/src/utils/masking.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 修改：`stepby-axum/src/utils/xdb_reader.rs`
- 修改：`stepby-axum/src/utils/ip_location.rs`
- 修改：`stepby-axum/src/initialize/oauth_sso.rs`
- 修改：`stepby-axum/src/initialize/mod.rs`
- 修改：`stepby-axum/src/initialize/tests.rs`
- 修改：`stepby-axum/src/handler/totp_handler.rs`
- 修改：`stepby-vue/src/store/modules/permission.ts`
- 修改：`stepby-vue/src/store/modules/permission.test.ts`
- 修改：`stepby-vue/src/store/modules/recordingCommand.ts`
- 修改：`stepby-vue/src/store/modules/recordingCommand.test.ts`
- 修改：`stepby-vue/src/layout/components/TopNav/index.vue`
- 修改：`stepby-vue/src/layout/components/TopNav/index.test.ts`
- 新增：`docs/optimization/quality-batch-554-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（archived 366 → 368，新增两枚备份的逐枚证据；只读审计维持 43 枚）