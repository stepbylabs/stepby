# 质量批次 405（2026-11-30）

## 一、立案与结论

### B405-1 `encrypt_bytes` 非原地——备份加密窗口峰值 2×（b404-3 解密侧的对称面）

- **取证**：`encrypt_backup_file_if_enabled` = `tokio::fs::read` 明文整读（1×）+ `encrypt_bytes(&plaintext)` 产出第二份密文 Vec（再 +1×）→ 写盘。GB 级备份的**加密窗口** RSS ≈ 2× 文件大小（resource_gate `backup:create` 1 permit 下无并发放大，但峰值仍在）。
- **修法**：
  - `encrypt_bytes_in_place(plaintext: Vec<u8>)`：明文 buffer 原地变密文（`AeadInOut::encrypt_in_place`——原地加密 + **tag 自动追加尾部**，Postfix 组合格式与 `encrypt` 的 Standard 输出一致）；备份钩子 move `tokio::fs::read` 产物进去，峰值 1×。
  - **单源重构**：copy 版 `encrypt_bytes` / `encrypt_bytes_with_key_id` 重构为 in-place 版薄包装——SBEN1 头部拼接从两份实现收敛为一份（`encrypt_bytes_with_key_id` 生产代码零调用点 ⇒ `#[cfg(test)]`，轮换测试专用）。
  - deprecated 的 `encrypt_in_place_detached` 旧名绝迹（形状锁钉住）。
- **判据**：互通测试（in-place 产物可解 + 字节语义一致 + 随机 nonce 密文必不同——相同 = Nonce 重用 GCM 灾难）+ 形状锁 `crypto_encrypt_is_single_sourced_in_place_and_backup_moves_plaintext`（实现单源 + 头部拼接计数 1 + 钩子 move 形态禁 `&plaintext`；**采集面用 `prod_scan`**——item 级 `#[cfg(test)]` 会把 split 之后的实现整段切掉，本轮自踩被锁当场抓出，见四）。

### B405-2 AI 历史存量窗口收敛缺失——b404 写入裁剪对不再写入的用户是空头支票

- **取证**：b404 的写入路径裁剪只在该用户**下次写入**时生效——离职/停用用户的存量历史永不清理。横向检索确认它是最后一类高频写入且无运行期收敛通道的表（b397 七类 + b398 推送记录之后）。
- **修法**：
  - 裁剪 SQL 抽出**单源** `trim_history_window_for(db, tid, uid, max) -> u64`（写入路径 `save_history` 与存量收敛共用同一实现——两份 SQL 是漂移温床，形状锁钉 `ORDER BY id DESC LIMIT ?) t)` 恰 1 处）。
  - `trim_all_history_windows(db, max, group_cap=500)`：GROUP BY 找超窗组 → 逐组复用单源裁剪；组数帽防单轮拖爆（清理轮整体 600s 超时），超出的组下轮渐进收敛；返回 `(组数, 删除行数)` 可归因。
  - 挂每日保留期清理轮（**第十类**子清理）：`[ai].history_max_per_user = 0`（窗口禁用）时整类跳过不记失败（与管理端"保留无限历史"意图一致）；`failures.push` 登记 → **计数锁同批 9 → 10**（b400 教训）。
- **判据**：行为 2 测（两个超窗组收敛 + 未超窗组零触碰 + 删除行数归因；group_cap 渐进 + 幂等）+ 形状锁扩展（单源计数 + 存量入口在位 + scheduler 读同一配置键）+ 计数锁升级。**夹具教训**：首版用 `save_history` 插数据——写入裁剪把夹具裁到窗口内 ⇒ `groups=0` 意外（行为正确、夹具错），改直插 SQL。

## 二、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（加密窗口峰值） | `encrypt_bytes_in_place` 生产调用唯一（备份加密钩子）；`encrypt_config_value`（enc3 信封值，KB 级）不适用 | 单点收口 ✓ |
| 同一判据（存量收敛缺失） | 保留期清理轮十类子清理全清单：oper/logininfor/job_log/frontend_error/audit_change/msg_send/web_hook_log/**ai_history**/日志文件 2 臂——每类都有运行期通道 | 补齐后闭环 |
| 同一入口（裁剪 SQL） | `save_history`（写入路径）与 `trim_all_history_windows`（存量）→ 共用 `trim_history_window_for` | 单源化 ✓，形状锁钉计数 |
| 共享工具全部调用方 | `encrypt_bytes` 调用方（钩子 + 测试）同批迁移；`trim_history_window_for` 新函数双调用点 | 全量复验 ✓ |
| 渲染分支（前端） | 无前端面 | 不适用 |

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| b405 全族 + b404/b403 既有锁 | `cargo test --lib -- binary_file crypto:: trim_all ai_history save_history cleanup_inner backup_download b395 temp_plain backup_tmp backup_writes` | **50 passed / 0 failed** |
| fmt / clippy(-D warnings) / doc | 四门禁 | 全绿 |

**变异实证（两向）**：

1. 加密钩子退回 `encrypt_bytes(&plaintext, &key)` ⇒ **形状锁红**（`加密钩子不得退回 copy 版引用形态`）。
2. 摘 scheduler AI 历史接线 ⇒ **计数锁精确红**（`十臂登记…实际 9 处`）。

## 四、锁抓真人实录（本轮两次）

1. **item 级 `#[cfg(test)]` 截断**（b368 同款自踩）：给 `encrypt_bytes_with_key_id` 加 `#[cfg(test)]` 后，形状锁的 `split("#[cfg(test)]").next()` 采集面把**其后的全部生产实现切掉** ⇒ 锁恒红（`加密实现必须走 encrypt_in_place` 找不到）。修法：采集面改 `prod_scan::prod_file`（正确处理 item 级 cfg）——AGENTS 工作记忆里的教训再次验证，形状锁的采集面必须问"它扫得到吗"。
2. **fmt 重排打中 contains 判据**：`encrypt_in_place(nonce, ...)` 被 fmt 折行后带前导 `.`——判据补上调用点前缀并声明"不含缩进/换行"的稳定性理由。

## 五、五维之外（本轮不立项项，按实登记）

- **SBEN1 v2 分帧流式加密/解密**（b404 已登记）：AEAD 单帧认证的结构边界，改动面 = 格式 + 双读兼容 + 三调用方；本轮原地把双侧峰值压到 1×，分帧收益只剩"恒定内存"，性价比进一步降低——维持登记。
- **AI 历史裁剪的批量删除并发**：单组 DELETE 扫描 ≤ 窗口+存量行数，SQLite 单写者串行无竞态；组间独立无共享状态——无需 write_guard（b129 三判据过）。

## 六、终态

- 提交：`stepby-axum`（B405-1/2 + 形状锁升级 + 计数锁 10 臂）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 前端：无改动。
