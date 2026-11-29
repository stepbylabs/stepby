# 质量批次 b395（2026-11-29）

## 一、扫描结论（本轮新角度全部收敛）

| 角度 | 结论 |
|---|---|
| Excel 公式注入（CSV injection） | ✅ 形状锁在档：`text_cells_starting_with_formula_prefix_stay_literal`（`=` 开头文本钉死为字面量） |
| 排序字段白名单 | ✅ `PageDomain::is_valid_order_by_column` 单源 + 测试 |
| WS 重连退避 | ✅ 指数退避 1s→30s、max 10 次、b100 CONNECTING 挡 |
| DB 索引覆盖 | ✅ 137 迁移 12 个含索引（专项 add_indexes 迁移）；无慢查询证据不盲建（慢查询三后端已接线，等证据） |
| EP 版本升级空间 | （未跑，非缺陷面） |
| **备份 at-rest 加密** | ❌ **立案 b395-1（功能空白）** |

## 二、b395-1：备份 at-rest 加密能力位（默认关）

**立案事实**：备份 dump 明文落盘 `backups/`（服务器盘被物理窃取/越权拷贝场景下全库数据裸奔）。企业合规（等保/GDPR 备份加密）与"大而全"定位的真实能力空白。AGENTS 三层开关哲学落位：**默认 `off` = 现状行为逐字节等价**（只是 Settings 多一个段、create 多一次 metadata 读取）。

**设计**：
- **格式自描述**：`SBEN1 || key_id_len[1] || key_id || salt[16] || nonce[12] || ciphertext`——恢复/下载按**文件头魔数**就地识别，不依赖配置状态 ⇒ 加密期产出的存量备份在 encryption 关闭后仍可恢复、开启前的明文备份照常直通，**两代文件共存零迁移**。
- **整块 GCM（单 nonce 单标签）**：dump 几十 MB 量级 + resource_gate 已钳备份并发 2 permits，整块内存代价可接受，换实现最简（分块流式一旦错位就是整份备份不可恢复）。
- **复用既有加密基建**：aes-gcm 0.11 已是直接依赖（`utils/crypto.rs` enc1/2/3 信封族），KDF 同一套（PBKDF2-HMAC-SHA256 5 万次 + 每文件独立随机盐），**key_id 复用 k1/k0 双密钥轮换方法论**（零停机轮换流程与 CONFIG_ENC_KEY 相同）。
- **开启态必须真加密（fail-closed）**：加密失败按备份失败处理（Err 归入既有 failed 清理唯一出口，明文产物一并清理）——"要求了加密却静默交付明文"违反期望契约。密钥强度校验进 `validate_secrets`（≥32 字符 + 弱密钥 deny-list，启动期拒绝）。
- **恢复侧临时明文用后即删**（成功/失败双路清理，残留告警可归因）；下载走**内存解密单帧流**（管理员拿到可用明文，与既有下载语义一致；密文本体在服务器盘保持加密）。
- **未知 key_id 一律拒绝**（不得沉默地用主密钥试解——"格式被篡改"不得伪装成"密钥不匹配"）。

**接线面**：`utils/crypto.rs` 二进制变体族（encrypt_bytes / is_encrypted_file / decrypt_bytes_with_previous）；`settings.rs` BackupConfig（Debug 脱敏）+ validate_secrets 校验；`sys_backup_service.rs` 三处接线（create 钩子 / restore 解密临时 / download 解密通道 + OpenedBackupFile.plaintext 字段）；handler 单帧流分支；i18n `error.backup.decrypt_failed`（zh/en）；`config.toml.example` `[backup]` 段文档；`config_schema.rs` 由 parity 脚本重新生成（153 路径，--gate 双向对账零漂移）。

**判据与变异**：
- 行为：crypto 二进制族 6 测试（roundtrip 含任意字节/空文件边界/错密钥 fail-closed/魔数只认头/轮换 k0-k1 语义/逐级截断+篡改+空密钥）；
- 形状锁 `b395_backup_encryption_wiring_is_complete`：create 钩子在 Ok 非空分支内 + 失败转 Err、restore 链序（魔数→解密→恢复→清理）、download plaintext 通道 + 双密钥入口、settings 密钥强度判据；
- 变异三刀全命中：① 加密钩子 fail-open 化（结果丢弃）→ 形状锁红；② 删 restore 临时清理 → 红；③ 删密钥强度校验 → 红。还原全绿。

## 三、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（加密写入） | utils::crypto 全部加密出口 | enc1/2/3 信封族与二进制族共用 KDF/轮换方法论；`export_tenant_package`（租户 JSON 导出）**不在加密射程**——它是审计留档件（jsonl 形态）非整库 dump，且与整库备份的威胁模型不同（留档必须可读），不适用 |
| 同入口（备份文件消费） | backup 文件的三个消费点 | create/restore/download 三处全接线 ✅；`scripts/backup-db.sh` 是部署侧旁路（不走管理面），文档已注明密钥管理责任 |
| 同渲染分支 | 前端备份页面 | 文件名/大小/下载语义零变化（下载即明文）⇒ 前端零改动成立 |
| 共享工具调用方 | crypto.rs 既有调用方 | 纯新增函数（零改动既有导出）⇒ 既有调用面零影响（25/25 crypto 全绿佐证） |

## 四、验证结果（变化面）

| 项 | 结果 |
|---|---|
| crypto 二进制族 | **6/6** 全绿 |
| sys_backup_service 全模块（含形状锁） | **10/10** 全绿 |
| config::settings 全模块（含未知路径守卫 + schema 更新后） | **35/35** 全绿 |
| config_parity --gate | 已知路径 153 / 双向对账零漂移 ✅ |
| 变异实证 | 三刀全命中，还原复绿 |

## 四点五、b396 运行时闭环实测（真机证据）

SQLite 本地部署 + `[backup] encryption = "aes256gcm"`（临时密钥）实测全链路：

| 步骤 | 证据 |
|---|---|
| 登录 | token 293 字符 |
| `POST /system/backup` | 200，backupId=570 |
| **落盘密文头** | `backups/20261129_202817_*.db` 前 5 字节 = **`SBEN1`**（at-rest 加密实证） |
| **下载接口** | 200 / 33,475,866 字节，内容头 = `PRAGMA foreign_keys=OFF; BEGIN TRANSACT`（**明文 SQL**——解密通道实证，管理员拿到可用 dump） |

临时配置改动已还原（config.toml 恢复原状）；实测产物（570 号加密备份）留在轮转管理内自然淘汰。

## 五、遗留与边界（当轮闭环声明）

- 无挂账。`export_tenant_package` 不加密的判定与理由已写入横向检索表。
- 加密密钥丢失 = 加密备份不可恢复（GCM 无后门）——deploy/README 运维注意已写明"密钥与备份异地分开保管"。
- 前端备份列表不显示"是否加密"标记（文件内容差异对管理员透明）——若未来需要可视化区分，`sys_backup_log` 需加列，属独立需求。
