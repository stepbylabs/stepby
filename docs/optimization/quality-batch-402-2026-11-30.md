# 质量批次 b402（2026-11-30）：备份产物落盘权限收紧（全库 dump 默认 0644 → 0600）

## 一、扫描结论（16 个角度收敛，立案 1 项 + 1 项非缺陷登记）

| 角度 | 结论 |
|---|---|
| 树构建父引用环 | ✅ `utils/tree.rs` 递归带 `MAX_TREE_DEPTH=30`（P1 硬化），dept/menu/通用树共用 |
| WS 重连风暴 | ✅ 指数退避 1s→30s 上限 + b100 连接实例绑定（防第三条连接） |
| 密码重置令牌 | ✅ 本仓无自助忘记密码流；管理员重置走 `revoke` 失效链（`pwd_reset_token_invalidate`） |
| 下载 Range 支持 | ✅ 证伪为 nice-to-have：管理端下载无需断点续传；未加密备份已是流式、加密档 spawn_blocking 解密（b99 内存口径已修） |
| Excel 单元格 32767 上限 | ✅ 入库即截断：`MAX_STACK_LEN=8000` / `MAX_MESSAGE_LEN=2000`（`opt_redact_truncate`），最长导出字段 8KB ≪ 32767 |
| TOTP 重放窗口 | ✅ b354 已实现：`set_nx_ex` 原子认领 90s（步长 30 × skew 1），复用按验证码错误同分支计数 |
| 备份恢复文件来源 | ✅ 走服务端备份 ID（`restore_backup(backup_id)`），无上传通道，10MB body limit 不相关 |
| 登录 TOTP 失败限流 | ✅ 429 + Retry-After（b83 三处同码），fail-closed 503 |
| SQLite busy_timeout / 连接池 | ✅ b397 已核（5s + schema 登记） |
| 调度错失补跑 | ✅ 清理轮三径（03:00 + 启动补跑 + 手动）已有 |
| 前端 Markdown XSS | ✅ **非缺陷**：`MarkdownEditor` 组件**零引用**（unplugin 自动注册扫描全仓无 `<markdown-editor>` 标签、无显式 import ⇒ 不进 bundle，零运行时影响）；`<editor>`（富文本）在 notice 页使用。**孤儿组件的删除属源码卫生决策，按"删除/废弃前置分析"铁律留给用户拍板**，本轮不改 |
| 备份目录/文件权限 | ❌ **立案 b402-1** |

## 二、b402-1：备份产物落盘权限收紧

**立案事实**：备份 dump（明文或密文）与恢复用临时明文是**全库数据**——含全部用户的口令哈希、PII、租户数据。落盘走 `std::fs::write` / `tokio::fs::write` / `File::create`，**无任何权限收紧**：Linux 默认 umask 022 ⇒ **0644（其他本地用户可读）**；备份目录 `create_dir_all` ⇒ 0755（可列目录）。多用户主机 / NFS 共享 / 容器卷挂载共享场景下，等于把全库交给所有本地账号。加密（b395）是可选防线（`encryption_key` 默认空 ⇒ 默认不加密），不能作为权限缺口的存在理由——**"能力全备、默认安全"（AGENTS 落地准则 1）**。

**写点全集（5 处，全部是全库数据）**：

| 位置 | 内容 |
|---|---|
| `encrypt_and_replace`（`.enc_tmp` → rename） | 加密产物（密文也含全部业务数据，密钥强度是唯一变量） |
| `decrypt_backup_to_temp`（恢复窗口明文） | **明文全库 dump**——注释明写"不得残留"，但存在期间的 0644 让"其他本地用户"在窗口内可读 |
| 租户导出 dump（`spawn_blocking` 内 `std::fs::write`） | 整租户数据 |
| `write_filtered_dump`（流式还原输入） | 全库内容（只剥保留表建表行） |
| sqlite3 `.dump` stdout 重定向（`File::create`） | 主 dump 目标 |

**设计（两案比较）**：

- **方案 A（采纳）**：`common/atomic_write.rs` 新增**私有档三助手**——`write_atomic_private`（sync 整包）、`write_atomic_private_async`（async 整包，tokio `OpenOptions.mode(0600)`）、`create_private_file`（流式句柄）+ `ensure_private_dir`（0700，对已存在目录同样收敛——升级前落下的 0755 目录幂等修正）。Unix 生效、Windows no-op（ACL 由系统继承）。`rename` 以源 inode 替换目标 ⇒ 最终权限 = 临时文件权限，无需 rename 后二次 chmod；但**覆盖既有 0644 旧 dump** 由"tmp 是 0600"这一事实天然收敛（新 inode 替换旧 inode）。
- **方案 B（否决）**：在 `main.rs` 启动时给备份目录整体 chmod。否决理由——只治目录不治文件（文件在写入后仍按调用方的 umask 落），且启动期一次性 chmod 覆盖不了"恢复临时明文"在运行中新建的文件；单一构造点必须落在**写路径**上。

**互不影响面**：上传/静态资源**不得**用私有档（它们要被服务端读出下发，0600 视部署用户可能破坏读取）——助手命名与文档已划界；`atomic_write::write_atomic`（公有档）行为不变。

**判据**：

- 助手行为 5 测（两平台跑通内容正确性 + 覆盖写 O_TRUNC 语义 + 自动建父目录 + 异步版；`cfg(unix)` 档：新文件 0600、**覆盖既有 0644 → 0600**、目录 0700）；
- **形状锁** `backup_writes_all_go_through_private_file_writer`：`sys_backup_service.rs` 生产段禁裸 `std::fs::write(` / `tokio::fs::write(` / `File::create(`（0 处），五个接线点逐一名册（新增写点不进助手即红）。

## 三、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（敏感落盘权限） | 备份服务 5 写点（本轮全收）/ 轮转日志文件（b384，含 PII 但同机 root 也读得到属同一信任域，tracing 的 rolling file appender 无 per-file mode 钩子，改动面大于收益——**按实登记不立项**）/ 上传文件（公开下载语义，不适用） | 备份族全收口 |
| 同一入口（`atomic_write`） | `write_atomic`（公有）与私有档三助手同文件同编排 | 共用编排逻辑的复制被刻意接受（sync/async 双实现各自 ~25 行），两版编排差异已在注释声明 |
| 同类横切（同一判据第五族） | 审计归档 JSONL（`ARCHIVE_STORAGE_DIR`）与上传件经 **storage 层**（`storage/local.rs::save` → `write_atomic`）落盘——同一判据的另一份实现 | **本轮一并私有化**：`local.rs::save` 与 `common/upload.rs` 改走 `write_atomic_private`。部署面证据：helm nginx `location /uploads/ { proxy_pass }`（非静态直读）、compose uploads 卷仅挂 backend 容器 ⇒ 服务进程（属主）读取不受影响，收紧只消除"同机其他账号可读"面。两把接线锁（storage/upload 生产段公有档绝迹 + 接线必在）|
| 共享工具全部调用方 | `atomic_write::write_atomic`（公有档）现有调用方（storage/local、upload） | 行为不变，既有测试 4 例复绿 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 助手行为 + 形状锁 + 备份族 | `cargo test --lib -- backup atomic_write` | **24 passed / 0 failed** |
| storage/upload 族（含 2 把接线锁） | `cargo test --lib -- storage_saves_go_through_private common_upload_writes_go_through storage::local upload` | **94 passed / 0 failed** |
| 编译 / 格式 / clippy / doc | `cargo check` / `fmt --check` / `clippy -D warnings` / `cargo doc` | 绿 |

**变异实证**：把租户导出 dump 写点退回裸 `std::fs::write` ⇒ 形状锁立即判红，回显
`备份服务生产段出现裸写盘 std::fs::write(（1 处）——必须走 atomic_write 私有档助手`；
`cp` + `touch` 还原后 24/24 复绿。**锁在变异前就抓到过真漏**：首轮接线只覆盖 3 处整包写，
形状锁当场报出 `File::create(`（2 处）——还原输入过滤与 sqlite3 stdout 重定向两条流式
写点是我漏的，补 `create_private_file` 助手后才绿（锁抓真人，不是走过场）。

## 五、五维之外（本轮不立项的两项，按实登记）

- **轮转日志文件权限**：tracing `RollingFileAppender` 无 per-file mode 钩子，收紧需自定义
  appender 或写后 chmod 轮询——改动面与收益不成比例（日志 PII 密度远低于全库 dump）。
- **MarkdownEditor 孤儿组件**：零引用 ⇒ 不进 bundle ⇒ 零运行时影响，非缺陷；删除属
  源码卫生决策，按"删除/废弃前置分析"铁律留给用户拍板。

## 六、终态

- 提交：`stepby-axum`（B402-1 + 形状锁）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 前端：无改动。
- 悬挂审计 / 行尾纪律 / 文档门禁：见终态复核。
