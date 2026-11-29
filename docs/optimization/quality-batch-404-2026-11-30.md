# 质量批次 404（2026-11-30）

## 一、立案与结论

### B404-1 `ai_chat_history` 无任何运行期清理——提问原文无限增长（b397/b398 同族）

- **取证**：`ai_chat_history` 只有用户自删（`ai/service.rs` delete）与删除用户 purge（b400）；保留期清理轮（scheduler 五类日志 + b398 推送记录）不含它。`question`/`sql_text` 是无上限 TEXT、含人名/订单号等业务语义，高频使用一年数万行。
- **修法（写入后滑动窗口裁剪，非日期保留期）**：历史是"个人查询记录"语义——窗口封顶对任何用户都够用且预算可估（500 条 × ~2KB = 1MB/用户）；日期保留期会把低频用户的历史清掉（违背资产预期）。
  - `[ai].history_max_per_user`（serde 缺省 = `DEFAULT_HISTORY_MAX_PER_USER` = 500，单一事实源）；`0` = 不裁剪（现状等价逃生口）。
  - `save_history` INSERT 成功后裁剪：`DELETE ... WHERE tenant_id=? AND user_id=? AND id NOT IN (SELECT id FROM (SELECT id ... ORDER BY id DESC LIMIT ?) t)`——派生表包装（SQLite 禁 DELETE 子查询直引同表）；与写入同一"失败仅 error 日志不阻塞响应"语义。
  - **并发写无 write_guard**（b129 三判据逐条）：裁剪幂等收敛（下次写入再裁）、无用户不可修复的副作用。
  - `config_service.rs` 的热更组装同步透传（同 `max_concurrency` 口径：无对应热键，恒为启动配置）。
- **判据**：行为 2 测（窗口 3 条保留最近 q5/q4/q3 且**跨用户/跨租户零误删**；`0` = 不裁）+ 形状锁 `ai_history_window_trim_is_wired`（裁剪 SQL 三要素/逃生口/配置读点/缺省单源，service+settings 双文件）。

### B404-2 加密备份下载整块解密进内存——RSS 峰值 ≈ 3×文件大小，b99 流式修复被整块绕过

- **取证**：`open_backup_file` 加密分支 = `tokio::fs::read` 整读密文 + `decrypt_bytes_with_previous` 整块解密产出明文 Vec + handler `stream::once` 单帧响应体。3.3GB dump（b60 实测峰值）下载时 RSS ≈ 密文 + 明文 + 持有期 ≈ 6-10GB，resource_gate 2 permits 并发两路更甚；未加密备份 b99 起已是 64KB 分块流式，加密通道把该修复整块绕过。
- **修法（复用 b403 三件套）**：
  - 加密分支改走 `decrypt_backup_to_temp`（解密落同目录 `.enc_tmp_*.plain` 临时明文文件）→ open 句柄 → **guard move 进 handler 的 `try_unfold` state**——流正常走完（EOF ⇒ state drop）与客户端中断（axum drop body ⇒ stream drop）都触发守卫删临时明文；
  - `OpenedBackupFile.plaintext: Option<Vec<u8>>`（内存单帧通道）删除 → `plain_tmp: Option<TempPlainFileGuard>`；`TempPlainFileGuard` 升 `pub(crate)`；
  - `size` 语义改为**明文大小**（Content-Length 与 egress 审计的"带走了多少数据"同口径；旧实现回密文大小与 body 不一致）。
  - **峰值账目**：改造前常驻 2×（密文 + 明文 Vec 存活整个响应）→ 改造后解密窗口短暂 2×（`decrypt_backup_to_temp` 整块解密）→ **B404-3 之后 1×**。
- **判据**：e2e `test_encrypted_backup_download_streams_tmp_plain_file`（造密文 → 200 + body == 明文 + Content-Length == 明文大小 + **目录零残留**）+ 形状锁 `backup_download_streams_decrypted_tmp_file`（解密接线恰 2 处 restore/download、guard 恰 2 处接线、`decrypt_bytes_with_previous` 单点收口、handler 禁 `plaintext`/`stream::once`/`None::<` 占位、`(file, plain_tmp)` 进 state）。

### B404-3 解密器非原地——签名收所有权 + `decrypt_in_place`，解密窗口峰值 2× → 1×

- **取证**：`decrypt_bytes_with_previous` 用 `cipher.decrypt(nonce, ciphertext)` 产出第二份明文 Vec——GB 级备份解密窗口内存 = 密文 + 明文。生产调用点唯一（`decrypt_backup_to_temp`；restore 与 b404-2 的下载同源）。
- **修法**：签名 `blob: &[u8]` → `mut blob: Vec<u8>`（所有权），内部 `decrypt_in_place`（新版 aes-gcm 的 `AeadInOut` API）+ 显式 `truncate(pt_len)`（新 API 只解密不剥 tag——roundtrip 测试当场抓出，见验证节）；契约不变（返回纯明文，头段丢弃）。
- **判据**：roundtrip/空文件/单字节/错密钥/截断逐级/篡改 tag/轮换双密钥 7 测全绿；**退回 `&blob` 引用形态 = E0308 编译错**（签名所有权比锁更硬，见变异 3）。

## 二、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（无限增长表） | b397 五类日志 / b398 推送记录 / 本轮 `ai_chat_history` / `sys_backup_log`（低频：10 份轮转 + 手动触发，行数有界）/ `sys_notice`（管理端手动管理） | AI 历史是最后一类高频写入且无人管的表；其余已有界或有管理通道 |
| 同一入口（解密） | `decrypt_bytes_with_previous` 生产调用**唯一**（`decrypt_backup_to_temp`）——restore 与 download 同源收口；`decrypt_config_value`（enc2/enc3 信封值解密）是 String 级独立路径、尺寸 KB 级 | 单点收口 ✓；值级路径不适用大文件优化 |
| 同一形态（stream::once 单帧） | handler 全仓扫描 | 仅备份下载一处（其余下载均为分块/文件流） |
| 加密侧 encrypt_bytes | 备份加密钩子仍是 2×（明文 dump + 密文 Vec）——生成路径历史行为，b395 引入时即如此 | 不属本轮立案面，登记后续项 |
| SBEN1 分帧流式解密 | AEAD 单帧认证结构性要求全量密文 + tag 同时在手；分帧（每 64MB 自认证）可流式但改加密格式需 v2 双读兼容 | **登记后续项**（改动面：格式 + 解密器 + 三调用方 + 兼容），本轮 in-place 已把峰值压到 1× |
| 渲染分支（前端） | 无前端面（备份页/历史页零改动） | 不适用 |
| 共享工具全部调用方 | `decrypt_bytes(_with_previous)` 全部调用方（crypto 测试 10 处 + service 1 处）同批迁移；`AiService::new` 调用方经 `AiConfig::default()`/config_service 组装自动获得新字段 | 全量复验 ✓ |

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| b404 全族（crypto + AI 历史 + 备份下载 + 形状锁 + e2e） | `cargo test --lib -- binary_file crypto:: backup_download b395 backup_tmp temp_plain backup_writes save_history ai_history list_my_history list_admin_history` | **43 passed / 0 failed** |
| fmt / clippy(-D warnings) / doc | `cargo fmt --check` / `cargo clippy --lib --tests` / `cargo doc` | 绿 |

**变异实证（三向）**：

1. 删 `if max > 0` 逃生口 ⇒ **形状锁 + 行为测试双红**（`逃生口缺失` / `0 = 不裁剪，5 条必须全在`）；`cp`+`touch` 还原复绿。
2. handler guard 挂局部 + state 塞 `None::<Guard>` ⇒ **首轮双绿（锁被绕过）**——闭包参数名 `(file, plain_tmp)` 恒命中 contains。升级锁（补 `None::<` 禁字面）后 **e2e 绿但锁红** ✓。**变异实录入档**：`_held` 形态本身不构成行为缺陷（Windows 的 POSIX 兼容删除 + unlink 后开句柄仍可读，文件仍被删）——真正被防的是 state 无 guard 形态；锁从"参数名 contains"升级为"state 无 None 占位"。
3. 调用点退回 `&blob` ⇒ **E0308 编译错**（签名所有权设计使退步形态无法编译——比锁更硬的防线）。

**锁在实现期抓过真错**：`decrypt_in_place` 新 API 不剥 tag（旧 `Aead::decrypt` 语义）——roundtrip 双测当场红，补显式 `truncate(pt_len)` 后绿。

## 四、五维之外（本轮不立项项，按实登记）

- **encrypt_bytes 侧 2× 峰值**：备份生成路径历史行为，见横向检索表——登记后续项。
- **SBEN1 v2 分帧**：见横向检索表——登记后续项。
- **`backups/` 目录 401MB 本地测试产物**：gitignore 已忽略（根仓 `/backups/`），不进版本库；清理属"删除前置分析"范畴留用户拍板。
- **前端大 blob 下载内存**：b403 已登记（浏览器 blob 存储可落盘缓冲，改造面大于收益）。

## 五、终态

- 提交：`stepby-axum`（B404-1/2/3 + 两把新形状锁 + b395/b403 锁同步）、根仓（本台账 + CHANGELOG + deploy/README + 子仓指针）。
- 前端：无改动。
