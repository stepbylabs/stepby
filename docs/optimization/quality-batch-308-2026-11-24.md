# 质量轮 b308（2026-11-24）：依赖 CVE 修复轮（29→0）

## 1 本轮定位

连续两轮扫描收敛后，按"转向可测量实证"计划执行依赖健康面：cargo audit + pnpm audit 双侧实测，
**坐实 29 个 Rust 漏洞（error 级）+ 39 个前端建议**，本轮全部处置完毕：Rust 侧 **29→0**，
前端侧逐条判定（无 runtime 可利用项，全部缓解或有判据）。

## 2 Rust 侧升级清单（实测 cargo audit 复核）

| crate | 升级 | 修复的漏洞 | 相关性 |
|---|---|---|---|
| ammonia | 4.2.3→4.2.5 | RUSTSEC-2026-0373（CSS url 大小写）/ **0533 变异 XSS** | **后端消毒器**（utils/sanitize.rs，通知内容净化）——消毒器自身可绕过属最高优先 |
| lettre | 0.11.23→0.11.24 | 0560-0565 共 6 个（STARTTLS 注入/dot-stuffing/DoS×2/地址错投/无界缓冲） | 邮件链路 |
| url | 2.5.8→2.5.9 | 0592（嵌套 blob: 栈溢出） | 直接依赖 |
| libsqlite3-sys | 0.37.0→0.39.0 | 0459（C SQLite CVE-2026-119375） | **连带修复**：sqlx 0.9.1 放宽范围后 `--precise` 成功 |
| sqlx | 0.9.0→0.9.1 | （范围前置）+ 面上补丁 | 六件套全升 |
| rustls-webpki / webpki-roots / webpki-root-certs | →0.103.17 / 1.0.12 | 0382 证书校验接受不受信中间证书 / 0381/0383 | TLS 链 |
| zstd / zstd-safe / zstd-sys | →0.13.5 / 7.4.1 / 2.1.3 | 0391/0395-0405（unsound 族） | 传递依赖 |
| ctutils | 0.4.3→0.4.8 | 0385 | 传递依赖 |
| crypto-bigint | 0.7.5→0.7.11 | 0387（0.7 副本） | 传递依赖 |
| **calamine** | **0.36.1→0.38.x**（Cargo.toml 0.36→0.38） | 0436（CFB/OLE2 恶意输入 panic/OOM） | Excel 导入面 |
| **zip** | **8.6.0→9.8.2**（Cargo.toml 8→9） | **0367/0368/0369/0429/0545/0546/0547/0548 共 8 个**（SUID 保留/符号链接逃逸/越界写/进程中止/AES 未校验/Shrink 解码器等） | 代码生成下载 |
| **rust_xlsxwriter** | **0.99.1→0.104.0**（Cargo.toml 0.99→0.104，连带 zip 9） | zip 8.6.0 钉住来源 | Excel 导出 |

### API 适配（2 处）

- `common/excel.rs`：rust_xlsxwriter 0.104 `add_worksheet_with_constant_memory()` 改返回 `Result`（普通 `add_worksheet()` 仍 `&mut`）——首次修复时两分支签名方向搞反，返工一次（教训记 §6）。
- `integration_tests/tool_gen.rs`：zip 9 `ZipFile::name()` 改返回 `Result<Cow<str>>`。

## 3 剩余 15 个 warning 级（全部维持允许，逐条判定）

unmaintained：atomic-polyfill/chrono/chrono-tz（chrono"unmaintained"为 advisory-db 标注，生态事实标准，替代面 jiff/time 迁移属独立大轮次）；unsound：heapless×8/arrow-data/rustix/tokio 0386/zstd-safe 残余——均传递依赖无补丁版本。

**error 级遗留 1 项入豁免**：RUSTSEC-2026-0387 crypto-bigint@0.5.5（经 rsa 0.9 引入，0.5 线无补丁）——仅 RS256 签名方向使用（与既有 RUSTSEC-2023-0071 同一风险面），`.cargo/audit.toml` 与 `audit.toml` 双登记带触发条件（rsa 升级时删除复扫）。

## 4 前端侧判定（pnpm audit --registry=官方源，39 建议）

| 项 | 判定 |
|---|---|
| quill 2.0.2（XSS via HTML export，**上游无补丁**） | **双端消毒缓解**：渲染面全部过前端 sanitizeHtml（notice-center/DetailView）+ 后端 ammonia（本轮已升级修消毒器自身漏洞）；Editor 出口 getHTML() 落库后无裸渲染路径 |
| vue-i18n/@intlify escapeParameter（high/low） | **不可利用**：项目未启用 `escapeParameterHtml`（i18n/index.ts 无该配置，默认关闭=普通文本插值由 Vue 转义）；补丁仅在 v11 线，v10 无 backport——升级属独立批次 |
| follow-redirects（axios Node 侧）/ decode-uri-component（source-map-resolve）/ postcss/braces/micromatch/undici/markdown-it/@vitest/mocker 等 | **dev-only 暴露**：生产构建不含（浏览器 axios 不走 follow-redirects；其余为 vite/vitest/构建工具链）——不为此引入 pnpm overrides 锁文件搅动（改语义面零收益、破坏面真实） |

pnpm audit 环境注记：npmmirror 镜像不支持 audit 端点（ERR_PNPM_AUDIT_ENDPOINT_NOT_EXISTS），需 `--registry=https://registry.npmjs.org/`。`pnpm why` 对锁文件传递依赖查询输出为空，改用锁文件直查定位父依赖。

## 5 验证（依赖面改动 ⇒ 全量）

| 项 | 结果 |
|---|---|
| cargo check --workspace | EXIT 0（libsqlite3-sys 0.39/calamine 0.38/zip 9/rust_xlsxwriter 0.104） |
| cargo audit --no-fetch --stale | **error 0**（自 29）；warning 15（全部 warning 级无补丁） |
| cargo clippy -j 4 --workspace --all-targets -D warnings | EXIT 0 |
| cargo test --workspace --lib（全量） | 见提交前回填 |
| vue | 无代码改动（pnpm-lock.yaml 未动） |

## 6 实验记录（如实）

- rust_xlsxwriter 0.104 适配时两分支 Result 签名方向搞反（先给普通 `add_worksheet` 加了 map_err，
  实际是 `_with_constant_memory` 返回 Result）——同一错误连出两次后定向修复。教训：API 迁移先查
  迁移说明/签名，编译错误信息里的 `expected ... found ...` 指向的分支要读准。
- `cargo audit` 不支持 `--manifest-path`，必须在仓目录内跑。
- `.cargo/audit.toml`（cargo-audit 0.22 schema，真正被读取）与根 `audit.toml` 是**双文件**，豁免必须双登记。

## 8 依赖升级连带回归：url 2.5.9 收紧 SQLite 连接串解析（本轮最重要的发现）

**现象**：升级后 libtest 全量 **505 条失败**（此前全绿），统一报 `Conn(Internal("The connection string 'sqlite://C:\Users\…?mode=rwc' cannot be parsed."))`。

**根因链**（逐层取证）：
1. sqlx-sqlite 0.9.1 的 `FromStr` 宽松（trim 前缀 + `?` 切分 + percent-decode）——不是它；
2. sea-orm 2.0.4 `Database::connect` 入口先跑 `url::Url::parse` 才分发——报错就在这；
3. url 2.5.8→2.5.9（本轮为修 RUSTSEC-2026-0592 栈溢出升级）收紧解析：`sqlite://C:\Users\…` 中
   `C:` 被按 **host:port** 解析、`\` 后非数字端口 ⇒ `invalid port number`；
4. **最小实验证实**（examples/url_probe.rs，验证后删除）：raw 形态 ERR、opaque 形态
   `sqlite:C:\…` OK、正斜杠形态 OK 但 path 变形、相对默认形态 OK。

**修复**（opaque 形态，`sqlite:{path}` 不带 `//`——路径原样保留，sqlx `trim_start_matches("sqlite:")`
后按 PathBuf 打开，sea-orm 路由判定 scheme=="sqlite" 兼容）：
- `repository/test_support.rs::migrated_db`（505 失败的共同工厂）；
- `initialize/tests.rs:821`（schema 锁测试库）；
- `integration_tests/mod.rs:416`（集成 TestContext 设置）；
- **连带二轮**（首轮修复后仍有 428 失败才暴露的第二层判据）：`db/db_type.rs::from_url` 只认
  `sqlite://` 前缀——pool 的 `init_database` 生产链路经它检测方言，opaque 形态被拒。改双前缀判定
  （`sqlite://` ‖ `sqlite:`，与 sys_backup_service.rs:169 既有先例同形状）+ 新增 opaque 钉住测试；
  `initialize/schema.rs::ensure_sqlite_parent_dir` 同步双前缀（保持非 sqlite 前缀早退语义）。

**最终验证**：libtest 全量 governance 24 + migration 15 + 主 crate **2558 全部通过**（0 失败）、
clippy --workspace --all-targets -D warnings EXIT 0、cargo audit **error 0**。

**横查不冲突面**：local_store.rs:1088 既有 `.replace('\\',"/")` 形态 parse OK 不动；migration/main.rs:95
与 settings.rs:3252 相对默认形态 OK 不动；`DbType::from_url` 生产调用方为 0；`sys_backup.rs::sqlite_file_from_url`
已双前缀兼容；it_hygiene 形状锁断言的是"旧缺陷形态不存在"，新形态不触发。
**教训**：给 url 这类底层解析库打补丁升级时，凡字符串进 `Url::parse` 的调用点都在爆炸半径内——
本项目 505 个测试的连接串构造恰好全是坏形态，升级当日即红（门禁体系按设计工作）。

## 7 改动面

- axum 9 文件：Cargo.toml（calamine/zip/rust_xlsxwriter 三版本行）、Cargo.lock（12+ 直接/传递升级）、
  common/excel.rs（rust_xlsxwriter API 适配）、integration_tests/tool_gen.rs（zip 9 API 适配）、
  .cargo/audit.toml + audit.toml（豁免登记）、repository/test_support.rs + initialize/tests.rs +
  integration_tests/mod.rs（sqlite opaque 连接串形态）、db/db_type.rs + initialize/schema.rs（双前缀判定）。
- vue 0 文件；根仓台账 + CHANGELOG + gitlink。提交序：axum → 根仓。
