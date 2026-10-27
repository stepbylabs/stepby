# 批一百零一（b101）质量收口 —— 拒发判据的打开名归一、产物同步失败安全、WS 到期统一登出（2026-10-27）

> 本批是 **增量轮**（按 2026-10-27 固化的轮次节奏：十的倍数轮跑全量，其余轮只跑
> ① 变化链路 ② 影响面 ③ 收口静态/数据面）。三个立项都在 b100 的交付面上做"闭合"，
> 全部有实测取证；另登记两条在取证过程中抓到的**既有判据缺陷**（不属本批改动引入）；
> N-101-6 则是本批自己引入、被收口门禁当场抓回的缺陷（记录修法，不含豁免）。

## 0. 结论表

| 编号 | 等级 | 问题（一句话） | 落法 | 凭证 |
|---|---|---|---|---|
| N-101-1 | 高 | `.map` 拒发按 URL 字符串后缀判定，而 **Windows 打开名会归一**：`.map.` / `.map..` / `.map␠` / `.map::$DATA` / `.map:zone` 都能打开同一个 map 文件 ⇒ b100 的"匿名可下载完整前端源码"仍有一条旁路（同一缺陷在开发/ServeDir 模式 100% 可复现） | `is_denied_public_asset` = 原名判定 ∪ **一次百分号解码后**判定；名字归一：截 NTFS 流后缀 → 去尾随点/空格 → 小写 → 判 `.map`。解码结果只用于拒绝集合、绝不用于拼路径 | Rust `std::fs::read` 探针：`base` / `base.` / `base..` / `base␠` / `base::$DATA` 均 `OPEN_OK len=57`（与 `tokio::fs::read` 同底层）；运行中 :8080 逐条探针见 §1.1；对照 `.js` 仍 200 |
| N-101-2 | 中 | `sync-embedded.mjs` 的失败路径是"**先破坏、后报错**"：源 `dist` 残缺时先 `rm` 清空目标再失败（可服务的旧产物被删掉）；入口 chunk 被 index 引用但文件不存在时只会在复制后才暴露；复制途中丢文件仅校验 index+entry 两个点，其余文件不可见 | 清单在清空目标**之前**算好；新增"源入口 chunk 必须真实存在"；复制后做**文件集合对账**（排序后逐项相等，报缺/多各前 5）；`fail()` 抛 `SyncError` 供单测覆盖，CLI 统一打印 `[FATAL]` 并退出 1 | `embeddedSync.test.ts` 8 例：残缺源/多入口/入口缺失三支都断言**目标目录原样**（`sentinel.txt` 仍在）；镜像语义断言旧 chunk 被清、`.map` 跳过计数、集合一致 |
| N-101-3 | 中 | 服务端在 WS 上判会话到期后只"停止重连"，页面仍显示已登录，用户下一次点按钮才被 401 拦住——与强制下线/401 的结局不一致；且到期幂等闸没有**生产侧复位点**（登录是 SPA 跳转不刷新页面 ⇒ 同一标签页第二次到期会被静默吞掉） | ① `websocket.ts` 在 `kind=sessionExpired` 时派发语义事件（禁止按文案判定）；② 新增 `utils/sessionExpiry.ts`：提示 + `isRelogin.show=true` + `logOut()`（失败不逸出）+ `goLogin({redirect, reason})`，`handling` 保证同一轮只执行一次；③ 布局层订阅/退订；④ **复位点接在 `permission.ts` 的 `isRelogin.show = false` 同一处**（"新一轮认证会话已建立"的单一事实点） | `sessionExpiry.test.ts` 5 例（含幂等、logOut 抛错仍跳转、复位后可再次执行、布局与 permission 两侧接线静态反查）；`websocket.test.ts` 在同一用例内加"`connected` 不得触发、`sessionExpired` 恰好 1 次"；`permission.test.ts` 17 例仍全绿 |
| N-101-4 | 低（既有判据缺陷） | 主套件的**非连续** `--feature` 选择会继承 F13 留下的 `stepby`（common 角色）会话：`--feature=13,35` 时 F35 的 `activeCount` 稳定判红，而 `--feature=35` 单跑 11/11、连续分段 `25-48` 223/223。F13 按设计把会话留在 stepby（F14 依赖它），所以这是"夹具会话状态"而非产品缺陷 | 本批不改判据（改动面在 `main.mjs` 之外）；登记为限制：受影响区段一律用**连续分段**跑，并在台账写明原因。修复方向（下一批）：F35 先断言自身会话身份（或等 `/monitor/my-session/*` 数据到齐）再读角色相关内容，不得靠固定 `sleep` + 全页文本 | `_logs/b101_main_affected.log`（组合跑 ❌）↔ `_logs/b101_main_13_35.log`（只 `13,35` 也 ❌）↔ `_logs/b101_main_f35.log`（单跑 ✅）↔ `_logs/b101_main_25_48.log`（连续分段 ✅） |
| N-101-5 | 低（既有判据缺陷） | F35 的 `bundle` 诊断值恒为 `false`：它找 `performance` 里的 `router-*.js`，而本仓 Vite 产物**只有一个入口 chunk**（`frontend-dist/static/js/` 实为 `index-*.js` 单文件；`dist/static/js` 同样无 `router-*`）⇒ 该字段永远 false，但**不参与**通过条件，只在凭证里误导人 | 本批不改（避免把测试改动与本批主题混在一起）；登记：要么删掉该字段，要么改判"入口 chunk 已加载" | b100/b99/b101 三份日志该字段均为 `bundle=false`，而同轮其余项 `true`；产物目录实测单入口 |
| N-101-6 | 中（本批引入、收口门禁抓到） | 新测试用 `fs.readFileSync('src/layout/index.vue')` 等**字面相对路径**读源文件：vitest 的 cwd 是 `stepby-vue` 所以测试是绿的，但根仓 `recovery_gap.py` 的代码级悬挂判据按**仓根**解析同一字面量 ⇒ 两处"文件不在"，`--gate` EXIT=1（"测试绿着、门禁红着"） | 按 `webStorage.guard.test.ts` 既有惯例改为 `VUE_ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..')` 再 `resolve(VUE_ROOT, 'src/…')`；判据强度不变（5 条仍全绿），不登记豁免、不改扫描器 | 修复前 `recovery_gap --gate --strict-docs`：代码级悬挂 2 处 / EXIT=1；修复后：代码级悬挂 0 / EXIT=0；`vitest src/utils/sessionExpiry.test.ts` 5/5；补记提交 `e1213ae`（树哈希 `93e9c3d1…`） |

## 1. 立项取证（实测）

### 1.1 `.map` 拒发的旁路（本机 :8080，b101 构建）

先在产物目录放**真实**探针文件（`b101probe.js` 26B / `b101probe.js.map` 57B），逐条请求：

```
200 26  <= /static/js/b101probe.js          # 对照组
404  9  <= /static/js/b101probe.js.map
404  9  <= /static/js/b101probe.js.map.
404  9  <= /static/js/b101probe.js.map%20
404  9  <= /static/js/b101probe.js.map%2e
404  9  <= /static/js/b101probe.js.map%3A%3A%24DATA
404  9  <= /static/js/b101probe.js.map::$DATA
404  9  <= /static/js/b101probe.js%2Emap
404  9  <= /static/js/b101probe.js.map:zone.Identifier
404  9  <= /static/js/b101probe.js.MAP
```

（字面尾随空格的 URL 是非法请求行，curl 直接拒绝 ⇒ 用 `%20` 覆盖同一语义。）

"改造前会 200"的证据链不是推断，是两段事实的合成：

- 旧判据 `path.to_ascii_lowercase().ends_with(".map")` 对 `…map.` / `…map::$DATA` 均为 **false**；
- Rust 侧打开语义用 `std::fs::read` 实测（`tokio::fs::read` 就是它的 `spawn_blocking` 包装）：
  `OPEN_OK len=57` for `base` / `base.` / `base..` / `base␠` / `base::$DATA`，只有不存在的
  `base:zone.Identifier` 是 `NotFound`。

⇒ 旧判据放行 + 文件系统能打开别名 = 同一份 map 正文被下发。修复后两者都不再成立。

> 方法论备注：同一组路径用 Node 的 `fs.statSync` 探会得到 `ENOENT`——libuv 会把路径转成
> `\\?\` 前缀，**关掉了 Win32 的尾随点/空格归一**。用错探针会把"能打开"读成"打不开"，
> 从而把这条缺陷判成不存在。

### 1.2 `sync-embedded` 的失败路径

旧实现的顺序是 `readdir(dist)` → **清空目标** → 逐文件复制 → 校验目标。三处缺口：

- 源 `index.html` 缺失时，`fail()` 在清空**之后**（复制阶段）才发现 ⇒ 目标里可服务的旧产物已消失；
- 入口 chunk 的名字由 index 解析出来，但**不检查该文件是否存在** ⇒ 复制完才发现白屏；
- 校验只看 `index.html` + 入口 chunk，复制过程中丢掉任何 css/字体都不影响结论。

### 1.3 WS 到期只停重连

`ws_handler` 会在到期时先发 `system{kind:"sessionExpired"}` 再 Close（b100 已落地）；
前端 b100 只做了 `isManualClose = true`（不拿过期令牌重连）。于是**用户停在看似登录、
实际已失效的页面**，直到下一次请求才被 401 拦住——强制下线有提示+跳转，到期没有。

### 1.4 幂等闸的复位点（本批内自曝）

`sessionExpiry` 初版用模块级 `handling` 去重，但登录成功走的是 **SPA `router.push`**
（`views/login.vue::afterLoginSuccess`），不刷新页面 ⇒ `handling` 永不复位，同一标签页的
**第二次**到期会被直接 `return` 吞掉。单测里那个 `_resetSessionExpiryGuard`（"生产代码不得调用"）
恰好证明复位只能靠测试，是"状态没有生效路径"的典型形状。修法见 §2.3。

## 2. 落地

### 2.1 拒发判据（stepby-axum）

- `src/embedded_assets.rs`：`is_denied_public_asset` 改为 `is_map_asset(path) || is_map_asset(&percent_decode(path))`；
  - `is_map_asset`：`split(':').next()` 截 NTFS 流 → `trim_end_matches(['.',' '])` → `to_ascii_lowercase()` → `ends_with(".map")`；
  - `percent_decode`：只处理 `%XX`，坏转义按原文保留（不吞字符），**结果绝不用于拼路径**；
  - 生产/开发两模式共用同一函数，且都在**读文件之前**调用。
- 单测 `sourcemap_denial_follows_windows_open_identity`（8 个必须拒 + 5 个不得误伤：
  `.map.png` / `vendor-map.js` / `map` / `index.html.` 等）与 `percent_decode_is_lossless_for_valid_escapes_and_tolerates_garbage`。

### 2.2 产物同步（stepby-vue/scripts）

- `SyncError` 替代 `process.exit`；CLI 入口 `try/catch` 只把 `SyncError` 打成 `[FATAL]`；
- 先 `walk(source)` 得到 `files`（排除 `.map`，计数 `skippedMaps`），**再**清空目标；
- 新增"源入口 chunk 文件存在"前置；
- 复制后 `walk(target)` 与 `files` 排序逐项对账（缺/多各报前 5），再做 `checkTarget`。

### 2.3 到期结局（stepby-vue）

- `utils/websocket.ts`：`Events` 增加 `sessionExpired: void`，收到 `kind=sessionExpired` 时置
  `isManualClose` 并 `emitter.emit('sessionExpired')`；
- `utils/sessionExpiry.ts`（新）：`handleSessionExpired()` 提示 + `isRelogin.show=true` + `logOut()` + `goLogin({redirect, reason:'session-expired'})`；
  `resetSessionExpiry()` 是**生产用复位点**（与 `_reset…` 的"测试专用"语义相反，文档写明调用点）；
- `permission.ts`：在 `isRelogin.show = false` 同一 `finally` 里调用 `resetSessionExpiry()`（单一事实点）；
- `layout/index.vue`：`onMounted` 订阅、`onBeforeUnmount` 退订（与 `forceLogout` 同构）。

## 3. 控制组与变异
| 对象 | 正向控制 | 反向控制 / 变异 |
|---|---|---|
| `.map` 拒发 | 同名 `.js` 200 / 26B；`.map.png`、`vendor-map.js`、`map`、`index.html.` 不误伤 | 真实写入 `.map` 后：`.map.` / `..` / `%20` / `%2E` / `::$DATA` / `:zone` / `.MAP` 全部 404；Rust `std::fs` 探针证明这些名字确实能打开同一文件 |
| 同步失败安全 | 正常镜像后入口/集合/`.map=0` 全对（`sync:embedded` + `--check` 实跑 20 文件） | 源缺 index / 无唯一入口 / 入口文件缺失 / 目标名不对 ⇒ 抛 `SyncError` 且目标 `sentinel` 原样 |
| 到期结局 | `sessionExpired` ⇒ 提示 + logOut + goLogin(redirect) 各 1 次 | `connected` 等其它子类型不得触发；并发/重复推送只执行 1 次；logOut 抛错仍跳转；复位后第二次可执行 |
| 接线 | 布局订阅/退订、permission 复位调用都在 | 静态断言：`permission.ts` 里 `resetSessionExpiry()` 恰好 1 处且紧随 `isRelogin.show = false`（≤400 字符窗口） |
| 源文件路径引用（收口门禁抓到） | 改按 `import.meta.url` 反推 `VUE_ROOT` 后 `recovery_gap --gate --strict-docs` EXIT=0（代码级悬挂 0） | 原写法 `fs.readFileSync('src/layout/index.vue')` / `('src/permission.ts')` 被 `recovery_gap.py` 按**仓根**解析 ⇒ 两处代码级悬挂、`--gate` EXIT=1；修的是测试的取根方式，判据强度不变（5 条仍全绿） |

## 4. 权威轮数字（**增量轮**）

> 轮次档位：**增量**（b101 不是十的倍数）。未跑全量 main/deep，未整跑 80 把电池。
> 依据见 §5"未跑项与理由"；受影响链路全部实跑。

- **产物**：`build:embedded → sync:embedded → build:prod` 全 EXIT=0，入口
  `index-CiGxyHr1.js`（5,826,989 字节），`sync:embedded --check` 入口存在 / `.map=0` / 20 个文件；
  `build-freshness` 自检 **23 组双向** EXIT=0，真跑 **EXIT=0**（"产物新鲜且服务即产物"）。
- **后端**：`cargo fmt --check` EXIT=0；`clippy -j 4 --lib -- -D warnings` EXIT=0；
  `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` EXIT=0；
  `cargo test -j 4 --lib` **1793 passed / 1 ignored / 0 failed**（134.92s；`--list` 1794；
  `integration_tests::` 唯一名 354；本批 +2 = 两条 embedded_assets 单测，消失 0）；
  `-p migration` 12 / `-p governance` 24 EXIT=0。
- **前端静态**：`vue-tsc --noEmit` EXIT=0；`eslint .` EXIT=0；`prettier --check`（全部改动文件）通过；
  `vitest run` **135 文件 / 1514 例** EXIT=0（23.42s；+2 文件 / +13 例）；
  `check-perf-budget` 6/6（JS gzip 1698.8KB / 1800KB）。
- **浏览器面（受影响区段）**：
  - main `--feature=1-24`：**190/190，SKIP 1，❌0**（`_logs/b101_main_1_24.log`）；
    `--feature=25-48`：**223/223，❌0**（`_logs/b101_main_25_48.log`）。两段段首预检均为
    "入口 `/static/js/index-CiGxyHr1.js` / 5,826,989 字节 — 新鲜且与服务一致"。
  - deep 受影响模块：M9 权限隔离 12、M12 CRUD 重登录 11、M23 用户流程（含**真登出**：
    跳 `/login` + 旧 token 401）13、M28 实时通信 16、M32 错误边界（401 冷加载落 `/login`、死令牌已清）22
    ⇒ **74 条 ✅ / ❌0**。
  - a11y 全站：56 路由 / `PASS=560 FAIL=0 RECORDS=560`（17:24:18–17:29:05Z，同一入口 chunk）。
- **数据面**（`logs/b101_union.log` = b100 进程日志 08:06–14:46Z + b101 进程日志 14:47–17:35Z；
  窗口 08:06–17:36Z 覆盖 b100 全量轮与 b101 全部浏览器流量）：
  - backendlog：**5509 条**（INFO 5390 + WARN 117 + ERROR 2）/ 扫描 119 / 已登记 119 /
    **未登记 0 / 非 tracing 0 / 未命中允许表 0 / 条件型未触发但生产者仍在 5 / 整机停顿 0**（允许表 25 条）。
  - operlog：**1212 条操作 / 失败 208 / 已登记 208 / 未登记 0 / 未命中 0**（允许表 83 条）。
  - testdata：全部判据 0（最近写入距审计 8 分钟，时序前置成立）。
- **静态 / 卫生**：`md_table_guard`、`doc_heading_guard`、`py_console_discipline`（28 脚本）、
  `e2e_flag_discipline`（92 文件）、`e2e_assertion_scan --strict --baseline`（0 处，0→0）、
  `placeholder_flag_scan --gate`（0 处）、`rust_hygiene_scan`（395 文件）、`iflet_ok_scan`（0 站）、
  `tenant-audit --full --gate`（**534 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0**）、
  `doc_baseline_check --gate`（12 项 + 派生 1 组）全部 EXIT=0。

## 5. 未跑项与理由（增量轮）

| 未跑项 | 为什么它不受本批影响 |
|---|---|
| main/deep **全量** | 本批改动面 = 应用壳（layout）、路由守卫（permission）、WS 工具、构建脚本、后端静态资源拒发。受影响链路已用**连续分段**（1-24 / 25-48）与 5 个 deep 模块覆盖；其余功能不经过这些代码路径。全量数字沿用 b100（AGENTS 行与 `current-baselines.json` 明确标注本批未重跑，不拿分段数顶替 144/1265 与 93/1366） |
| 80 把电池整跑 | 增量轮不整跑电池；本批已逐把跑受影响/静态判据（fmt/clippy/docgate/libtest/vitest/vuetsc/eslint/mdtable/heading/pcdisc/flagdisc/assertscan/placeholderbg/rusthyg/iflet/tenant/testdata/perf-budget/freshsynth/backendlog/operlog）。电池条数未变（80 把） |
| actgate / clickfail / consolexempt / endpcov / storm / perfthrottle | 这些判据的输入要求**全量单轮数据集**（`full=true`）。本批只跑了分段/单模块 ⇒ 各自数据集不是全量轮，按设计应判 UNRUN。**不动它们的基线**（拿局部分段刷新基线 = 换判据，AGENTS ⑩） |
| seed_diff / dbstate / viewreach | 本批未改种子、迁移、视图文件与运行库数据面（testdata 已判 0）；seed_diff 要第二实例，属"每批必须复跑"的是**改了种子/迁移**的轮次 |
| ts_export_audit / cfgparity | 未改 DTO/导出类型、未改配置结构与模板 |
| recovery_gap | 已在收口实跑：`--gate --strict-docs` 首轮抓到本批新增测试的两处字面路径引用（按仓根解析成悬挂）⇒ 改走 `import.meta.url` 后复跑 EXIT=0；正文见 §3 末行与 §6 |
| dangling_audit | 已在收口实跑（含本批两枚 lint-staged 备份的归档与逐枚证据），见 §6 |

## 6. 提交面（树哈希与悬挂）

三仓按 `stepby-axum → stepby-vue → 根仓` 顺序提交，均不 push（根仓无 remote）。

| 仓 | 提交 | 树哈希（提交前 `git write-tree` / 提交后 `HEAD^{tree}`） |
|---|---|---|
| stepby-axum | `57fcb39` | `581eba890e57b208c852e066b60a0105c339ebc2` / 同（1 文件 +84/−1；无钩子改写） |
| stepby-vue | `106c5e9` | `fa73565b72d620bb9dc287eee43eefe54da0cbb4` / 同（8 文件 +382/−19；lint-staged 跑过 eslint --fix + prettier --write **零改动**，树哈希逐字符相同） |
| stepby-vue（补记） | `e1213ae` | `93e9c3d1726ecf6f3783271f775c836c41ddc78c` / 同（1 文件 +9/−3；`sessionExpiry.test.ts` 改走 `import.meta.url` 反推仓根，为 `recovery_gap --gate` 抓到的两处代码级悬挂而修；钩子零改写） |
| 根仓 | `c134d36` | `59195700c9d64f55f198839ebb2f0d3f28b1a4b7` / 同（6 文件 +179/−11；`git write-tree` 与提交后 `HEAD^{tree}` 逐字符相同） |

- lint-staged 备份：本批新增 **2 枚**不可达提交，均 `^{tree}` 与各自提交后 `HEAD^{tree}` 逐字符相同、
  `git diff --name-only <sha> HEAD` 0 文件 ⇒ 结构上不可能携带未提交内容：
  - `fae5f172349b71193dfd284e8cc7b508d298f078`（`106c5e9` 时，tree `fa73565b…`）⇒ 以旧归档 tip
    `cdff006` 与本枚为父生成 **`9a55f196`**；
  - `aa6ab056e6131b6d9cd4163b23a01d41451720c7`（补记 `e1213ae` 时，tree `93e9c3d1…`）⇒ 以
    `9a55f196` 与本枚为父生成 **`a6957b4f`**；
  `refs/archive/lint-staged-backups` 前移两次，`archived` **33 → 35 枚**逐枚 `rev-list` 核对；
  逐枚证据写进 `dispositions`（35 条），`--update-baseline` 落盘后本体复跑
  `✅ 无新增不可达提交`，`--selftest` 保持 **30 条双向**。
- 提交后三仓悬挂复跑：根仓 0 / stepby-axum 0 / stepby-vue 0 枚不可达提交。
- 未做任何不可逆清理（`git gc --prune` 一律禁止，清理留人工裁定）。
