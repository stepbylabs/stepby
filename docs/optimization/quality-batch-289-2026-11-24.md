# 质量优化台账 b289（2026-11-24）

## 1 起点与基线

- 起点：根仓 `6614f53` / axum `6fbf41e` / vue `931e99a`（b288 终态，三仓干净、gitlink 一致）。
- 本轮性质：**三路限时深审（15 tool turns）+ 主审独立回码 + 2 项落地**（缓存失败响应 / CI 依赖锁）。
- 全量断面 b286（第 59 轮），本轮第 60 个质量轮、变化面轮，只测变化面。
- 悬挂：22 枚全在基线，无新增。
- 深审回读：三路均限时回；后端 1 高置信成立（404 immutable）+ 2 证伪；前端 3 全证伪；
  门禁 1 高置信成立（Cargo.lock 无锁）+ 2 不立项。主审独立回码 8 方向（b288 落地/error mapping/
  配额语义/SSRF/HTTP 缓存/定时任务/变异实证/CI artifact）全干净。

## 2 复核方法（深审项一律回码坐实）

- 四路候选逐条回码，2 成立、其余证伪/不立项；两处成立项均带四维度横查 + 变异实证。
- 本轮深审夸大再次实证：
  - 门禁「变异夹具同源假绿」——真码 `doc_baseline` 的 Δ 由期望值反推且有 `avoid` 避让逻辑，
    描述与真码不符；
  - 门禁「CI 产物传递断裂」——真树 2 处 upload-artifact 都是 `if: always()` 报告留存，
    全仓 0 download-artifact，各 job 自带 checkout+build，无跨 job 消费，不构成断裂。

## 3 逐项落地与四维度横查

### 3.1 静态资源 404 被注入 immutable 缓存（P2，后端深审）

**缺陷**：`security_headers.rs` 的 `is_static` 在 :76 只按 URI 判带 hash 的 `/static/*.js|css|woff`，
不看响应状态；:139-144 用 `insert_if_absent` 给这类路径补 `public, max-age=31536000, immutable`。
而 `embedded_assets.rs:69/89/100` 对不存在的 hash 资源返回 `StatusCode::NOT_FOUND`（无 Cache-Control 头）。
结果 404 被打上一年 immutable——用户开着旧版页面（缓存旧 index.html）引用旧 hash 文件，
部署新版后文件已不存在，浏览器/CDN 把"资源不存在"钉死一年，用户无法自行刷新 ⇒ 永久缺 JS/CSS。

**修法**（判据收紧，非特判 404）：响应状态先取快照 `is_successful = status.is_success()`（在
`headers_mut()` 之前，避免借用冲突），缓存判据收紧为 `is_static && is_successful`；
所有非成功响应（404/410/5xx）一律走 no-store。新增任何错误状态自动被覆盖。

**四维度横查**：
- ①同一判据（按路径注入缓存头）：`docs.rs`/`embedded_assets.rs`/`common_handler`/`flow`/`sso`
  的缓存头各按资源类型直接设 `no-cache`/`no-store`，不依赖 hash 路径判定，不同族 ✓
- ②同一入口：`security_headers` 中间件在 `router/mod.rs:441` 一处接线，覆盖全响应 ✓
- ③同一渲染分支：前端 `pwaApiCachePolicy` 只对 API 走 NetworkFirst，static 走浏览器 HTTP 缓存，
  本修复正好对齐 ✓
- ④共享工具调用方：`is_hashed_static_asset` 唯一消费者即本中间件，无散落副本 ✓

**证伪测试**：`test_missing_hashed_static_asset_404_is_not_immutable`（404 静态路径必须 no-store
且不含 immutable），原 immutable 测试保持绿。**变异实证**：判据退回只看 URI → 精确转红
（404 拿到 `public, max-age=31536000, immutable`），还原绿。

### 3.2 CI cargo 命令无依赖锁（P2，门禁深审）

**缺陷**：CI 的 cargo 命令全裸跑（`cargo fetch`/`clippy --workspace`/`test --workspace`/`build`/
`run -p migration`），而前端两处已 `pnpm install --frozen-lockfile`。PR 同时改 Cargo.toml 与源码
但漏提 Cargo.lock 时，CI 静默重解析依赖并用新版本跑绿，而仓库 Cargo.lock 仍是旧版——
CI 测的版本与实际交付版本分叉（Cargo.lock 属发布链，见 `docs/RELEASE-PACKAGING.md:70`）。

**修法**（两层闭合）：
1. `ci.yml` 8 处受管 cargo 命令（fetch/clippy×1/test×2/build/run×3）全部加 `--locked`
   （`cargo metadata --locked` 实测 EXIT=0，当前 lock 一致，不会让 CI 立刻红）。
2. 新建 `scripts/ci_lockfile_guard.py`：扫全部 workflow 的受管 cargo 子命令
   （fetch/clippy/test/build/run）必须带 `--locked`/`--frozen`；排除 `cargo install`（工具安装）、
   `fmt`（不解析依赖）、`audit`/`deny`（只读 lock）、`+nightly fuzz`（不同 lock 语境）、
   注释/echo 文案。合成双向 selftest + 真树采集面自证（≥6 条）。
3. `run-gates.py` 注册 `cilocksynth`/`cilock` 两把门禁（120→122，同步 AGENTS/TESTING 现行数）。

**四维度横查**：
- ①同一判据（依赖锁消费点）：全部 workflow 的 cargo/pnpm 命令枚举——受管 8 处全带 --locked、
  pnpm install 2 处带 --frozen-lockfile、`cargo install` 3 处各自带 --locked、
  fmt/audit/deny/fuzz 是不同语义（不写项目 lock），无漏网 ✓
- ②同一入口：CI job 的 cargo 构建入口全在 workflow run 行，守卫扫全部 *.yml ✓
- ③同一渲染分支：无（CI 配置）。
- ④共享工具调用方：`ci_checkout_guard` 只管 checkout 完整性，新守卫只管 lock，职责不重叠 ✓

**证伪测试**：守卫 selftest 好/坏/排除三态 + 真树 8 条；**变异实证**：真树临时删一处
`--locked` → 守卫精确点名 `ci.yml: 第 85 行`，还原绿。

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| keep-alive 详情页 id 变化显示旧数据 | 前端深审 | 证伪 | 路由用 `route.path` 做 key，id 在 path 里，id 变化即组件重建 |
| 异步 validator 竞态 | 前端深审 | 证伪 | 全仓validator均同步、无HTTP，无异步回包写旧值 |
| 打印/PDF iframe 生命周期 | 前端深审 | 证伪 | 打印走 window.open，PDF 预览早有 revoke + 票据 + 双通道回收 |
| HTTP 缓存/条件请求跨租户串 | 后端深审 | 证伪 | security_headers 统一 no-store/immutable，SSO/flow 单独 no-store，下载 private,no-store |
| 文件内容类型（魔数校验） | 后端深审 | 证伪 | 上传扫描走 ssrf 单一源 + 类型白名单，无伪装 HTML/SVG 落同源 |
| 定时任务重叠重复副作用 | 后端深审 | 证伪 | msg_send_retry 用 CAS 认领 + 分钟边界用例已覆盖，cron 重叠注释明确 |
| 变异夹具同源假绿 | 门禁深审 | 证伪 | doc_baseline 的 Δ 由期望值反推且有 avoid 避让，描述与真码不符 |
| CI 产物传递断裂 | 门禁深审 | 不立项 | 2 处 upload 均 if:always 报告留存、0 download、各 job 自带 checkout+build |
| 锁文件 CI 不锁版本 | 门禁深审 | **坐实并修复**（见 3.2） | 前端锁而后端不锁的不对称，真实版本分叉风险 |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 后端格式/clippy | `cargo fmt --all --check` / `cargo clippy --lib -- -D warnings` | 0 / 0 |
| 安全响应头测试 | `cargo test --lib middleware::security_headers` | 13/13 PASS |
| 404 缓存守卫变异 | 判据退回只看 URI | 精确转红（404 拿到 immutable），还原绿 |
| CI 锁守卫 | `--selftest` + 真树 | SELFTEST_OK + PASS（8 条受管命令） |
| CI 锁守卫变异 | 真树删一处 --locked | 精确点名第 85 行，还原绿 |
| 门禁数/结构 | `--count` + `--selftest` + 变化面 7 把 | 122、87 条、7/7 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / doc_baseline | 6 把全 PASS |
| eol | `python scripts/eol_discipline.py` | 归一 ci.yml CRLF→LF 后 OK |

## 6 终态回填

- **落地 2 项**：① 静态资源 404 不再吃 immutable（security_headers.rs + 1 测试）；
  ② CI cargo 全部 --locked + 新守卫 ci_lockfile_guard.py + run-gates 两把门禁 + 门禁数同步。
- **未跑全量**：变化面轮，全量断面仍 b286。
- **提交**：stepby-axum `68b3778` → 根仓（台账 + ci.yml + 2 门禁接线 + 新脚本 + 门禁数文档 + gitlink）。vue 零改动。
- **悬挂**：22 枚 red=[] 无新增；eol 合规；门禁数 122 三处一致。
