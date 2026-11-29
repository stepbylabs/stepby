# 质量批次 b386（2026-11-29）—— 启动日志默认凭据条件化（泄露面收口）

## 一、扫描面与结论

| 面 | 结论 |
|---|---|
| 前端并发 401 刷新竞态 | 已收口：U19 Promise 队列 + b186 traceId 逐项挂回 + b138 直连通道 ✓ |
| 备份完整性校验 | 已收口：integrity_check + 核心表齐全 + SQLite Backup API ✓ |
| 响应压缩 | 已收口：CompressionLayer + T-02 谓词（xlsx/zip 跳过二次压缩）✓ |
| MySQL utf8mb4 | 官方部署栈 PostgreSQL 17（原生 UTF-8）；doctor 检查 MySQL ≥8（默认 utf8mb4）✓ |
| 通知 WS 断线补偿 | 通知落库 + /system/notice REST 回拉双通道 ✓ |
| 日志敏感信息脱敏 | `common/redact.rs` 身份日志判据 + 形状锁；日志仅定性消息无敏感值 ✓ |
| 下载响应头注入 | 文件名清洗 + RFC 5987 + download-filename 同源锁（b139/b365）✓ |
| 字典缓存一致性 | 单/批量失效 + 延迟二次 DEL 防回填竞态 + 击穿防护 ✓ |
| 强制首登改密机制 | **已完整闭环**（此前注释声称"强制改密"但实际不存在——实为 b347 时代已建：m20261004 迁移加列 + admin 标记回填 + 总闸 `sys.user.forceFirstLoginChangePwd` + 登录响应 must_change_password + 前端强跳 + pwd_gate 拦截；总闸默认关是产品口径"默认不打扰"）✓ |
| **启动日志默认凭据** | **缺陷（本轮立案）**：无条件打印 `admin / admin123` |

## 二、立案与修复

### b386-1：启动日志无条件打印默认凭据

**缺陷定性**（`initialize/mod.rs:884`）：每次启动打印"默认账号 admin / admin123"——
1. **已改密部署**：日志长期留存一条**与事实相反**的凭据提示（b384 后日志文件有保留期清理，泄露窗口 = 整个保留期而非进程生命周期）；拿到日志只读权限的攻击者会去试这条过期提示
2. **未改密部署**（总闸默认关 + 无强制改密触发时）：直接把生产超管口令写进日志
3. 公网部署 + 公开源码的默认口令 = 常见入侵入口组合

**机制核实（避免重复造轮子）**：强制改密链路已存在（迁移回填 admin `must_change_pwd='1'`、管理员设初始密码/重置置 '1'、个人中心改密置 '0'、登录响应判定、pwd_gate 服务端拦截）——本修复不重建机制，只收口日志泄露面。

**修法（三件套）**：
1. **判据单源** `utils/password.rs`：`INITIAL_ADMIN_PASSWORD_HASH` 常量（种子哈希使用方副本）+ `is_initial_admin_hash` 精确等值判定（改密后的 Argon2 PHC 串与 32-hex 完全异形，等值 = 密码从未修改）
2. **双源一致性锁**：`initial_admin_hash_matches_migration_seed` 读 migration 种子源码断言包含该字面量（改种子不改编译期常量 ⇒ 判定失真，漂移即红）
3. **条件化打印** `log_startup_access_hint`：等值 ⇒ 打印默认凭据 + "初始凭据尚未修改：公网部署必须先登录改密"强提示；不等 ⇒ "管理员凭据已自定义"（零凭据）；查询失败/账号不存在 ⇒ 只打印访问地址（宁可不提示也不凭空印出与事实不符的口令）

### 四维同类检索（铁律 3）

| 维度 | 命中点 | 判定 |
|---|---|---|
| ① 同一判据 | `ba976d23...` 字面量副本 | migration 种子（admin/stepby 两行 + demo_seed 演示用户批量）× password.rs 常量——常量与 admin 种子行已由一致性锁钉住；demo_seed 是显式演示数据集（独立治理语义）不扩案 |
| ② 同一入口 | 启动提示唯一打印点 | :884 已条件化 ✓ |
| ③ 同一渲染分支 | 前端默认凭据文案 | 前端 0 处 admin123 文案 ✓ |
| ④ 共享工具调用方 | `is_initial_admin_hash` | 仅 initialize 消费 ✓ |

**同族排除**：`password.rs` 黑名单含 admin123（弱口令拦截语义，非等值判定）；`s3.rs` minioadmin123（RustFS 自身默认凭据，不同物）。

## 三、验证

- 新增单测 2（一致性锁 + 精确等值语义）；utils 15/15、initialize 70/70、utils:: 117/117 全绿
- **变异实证**：常量漂移一位 hex ⇒ 一致性锁红（点名漂移值与同步指引），还原 15/15 复绿
- fmt / clippy 全 workspace 零警告；启动路径行为测试（查询失败退化）随 initialize 全绿覆盖

## 四、提交

- stepby-axum：`utils/password.rs` + `initialize/mod.rs`
- 根仓：台账 + CHANGELOG + 子仓指针
