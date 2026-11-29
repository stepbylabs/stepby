# 质量批次 403（2026-11-30）

## 一、立案与结论

**B403-1 备份目录孤儿临时文件三形状无清扫——明文 dump 残留即 at-rest 加密破防**

- **取证**：
  - `sys_backup_service.rs` 三个临时文件生成点的死法「进程被杀」（发布重启 / OOM / 断电）下，语言层清理全部失效：
    - `encrypt_backup_file_if_enabled`：`{name}.enc_tmp`（`with_extension("enc_tmp")`）——写完私有档后、`rename` 前被杀即残留（密文，占盘）；
    - `decrypt_backup_to_temp`：`.enc_tmp_{uuid}.plain`（UUID 命名）——restore 窗口被杀即残留**明文全库 dump**，`[backup] encryption = aes256gcm` 的 at-rest 语义直接破防（备份目录常挂持久卷 / 云同步，残留即出域）；
    - `atomic_write` 私有档助手的隐藏中间件 `.{tag}.{pid}.{nano}.tmp`——b324 上传区清扫只扫 `upload_root`，备份目录同形状残留无人捡。
  - b395 初版 restore 清理是裸 `Option<PathBuf>` + 顺序 `remove_file`：只覆盖「语言内顺序失败路径」——`run_restore_process` 中途 panic（CatchPanicLayer 接住后清理代码永不执行）或任务 abort 时明文照样残留。
  - b324 清扫判据 `ends_with(".tmp")` 且刀口在 `upload_root`：对 `.enc_tmp`（结尾 `_tmp` 非 `.tmp`）、`.plain`（不在备份目录）双盲。
- **修法（双层防线，各管一种死法）**：
  1. **`TempPlainFileGuard`**（Drop 型）：restore 解密产物包进守卫，Drop 删文件（NotFound 臂容忍、失败 warn 留痕）——语言内所有死法（提前 return / panic unwind / abort）全覆盖；restore 结束处显式 `drop` 保持既有删除时机。
  2. **`sweep_stale_backup_tmp_files`**（启动期，挂 `initialize` 与 running 收敛并列）：备份目录形状清扫，判据只认三个内部生成形状（`.enc_tmp` 结尾 / `.enc_tmp_*` 前缀 + `.plain` 结尾 / `.tmp` 结尾），阈值 `2×BACKUP_TIMEOUT_SECS + 60s`（660s，与「卡 running 收敛」同口径——多副本共库下另一实例合法在途文件 mtime 必新于窗口，不误删）。
- **判据**：
  - 行为 8 测（guard Drop 删文件 + NotFound 容忍；清扫超龄三形状必删 + 真实备份零误删 + 幂等；窗口内必留；方向判据恰等阈值不删/超阈 1s 判删（直驱纯决策函数，无时钟竞态）；mtime_unknown 归因；形状判定与生成点一一对应）。
  - **形状锁** `backup_tmp_orphan_shapes_cover_all_generation_points`：三生成点字面在位 + 清扫判据三腿并存（删腿即红）+ restore 必须走 Drop 守卫（裸 async 清理腿绝迹）+ 启动挂点必须在 `initialize`。
  - **b395 锁同步升级**：清理腿判据从 `remove_file(&tmp)` 改为 `drop(_enc_tmp_guard)` + `TempPlainFileGuard::new` 接线断言（链序 魔数判定→解密→恢复→清理 语义不变）。

## 二、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（孤儿临时文件清扫） | b324 上传区刀（`ends_with(".tmp")`，扫 `upload_root`，scheduler 周期 24h）/ sqlite 恢复临时库刀（`sweep_stale_restore_temps`，前缀 `.stepby-restore-` + `.db/.db-wal/.db-shm/.filtered.sql`，**restore 动作触发**，阈值 2h）/ 本轮备份目录刀（三形状，启动期，660s） | 三刀判据**零重叠**（`.stepby-restore-xxx.db` 不以三形状结尾；三形状不带 `.stepby-restore-` 前缀）、各管各的生成面，无同类漏网。挂点/阈值差异各有理由（restore temps 挂 restore 前因 SQLite 恢复独占；备份刀挂启动期因生成面跨 create/restore/atomic_write 三路径） |
| 同一入口（备份三入口） | create（加密中间件）/ restore（明文 + sqlite 临时库）/ download（内存解密流，无落盘） | 三入口临时产物全数覆盖；download 无落盘面 |
| mmdb 更新 `.tmp/.bak`（`ip_location_service` 固定路径） | `{mmdb_path}.tmp` 残留被下次 `update_now` 同名覆盖写 + rename，不累积不破密 | 非缺陷，不立项 |
| tenant_export 无主文件（DB 行删除成功 + 文件删除失败） | 导出**先登记后写盘**（`tenant_export_registers_before_writing_file` 锁钉住）⇒ 登记前写盘的死法不存在；删除失败已有 warn 留痕 + 手工路径 | 卫生问题非结构缺陷，按实登记不立项 |
| 渲染分支（前端） | 无前端面（清扫纯后台；前端 blob 下载守卫体系 b125/b140 已收口） | 不适用 |
| 共享工具全部调用方 | `atomic_write` 助手调用方 b402 已全量复验；新函数（guard/sweep/判据）无既有调用方 | 不适用 |

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 行为 + 形状锁 + b395/b402 既有锁 | `cargo test --lib -- backup_tmp temp_plain backup_writes b395_backup_encryption` | **8 passed / 0 failed** |
| fmt / clippy(-D warnings) / doc | `cargo fmt --check` / `cargo clippy --lib --tests` / `cargo doc` | 绿 |

**变异实证（三向）**：

1. 删 `.plain` 判据腿 ⇒ **形状锁 + sweep 行为测试双红**（`清扫判据缺腿：file_name.starts_with(".enc_tmp_") && file_name.ends_with(".plain")` + `只有三孤儿形状命中 left: 2 right: 3`）；`cp` + `touch` 还原复绿。
2. restore 退回裸 `Some(tmp)` ⇒ **b395 锁 + b403 锁双红**（`解密产物必须包进 TempPlainFileGuard（裸 Option<PathBuf> 兜不住 panic 展开）`）；还原复绿。
3. 摘 `initialize` 启动挂点 ⇒ **形状锁红**（`启动期清扫挂点缺失`）；还原复绿。

**锁在变异前抓到过真改**：b395 既有锁钉的清理腿字面 `remove_file(&tmp)` 被本轮接线替换触碰——锁当场红，提示同步升级判据（接线变更必须连带改判据面，这正是形状锁的契约）。

## 四、五维之外（本轮不立项项，按实登记）

- **前端大文件 blob 下载内存峰值**（备份可达 3.3GB，axios blob 一次载入）：blob 存储浏览器可落盘缓冲；改流式（Service Worker / File System Access）改造面远超收益，且现有 blobTimeout/blobDownload 守卫体系已覆盖超时与生命周期。登记不立项。
- **轮转日志文件权限**（b402 已登记）：同判定不重复。

## 五、终态

- 提交：`stepby-axum`（B403-1 + 形状锁 + b395 锁升级）、根仓（本台账 + CHANGELOG + deploy/README + 子仓指针）。
- 前端：无改动。
