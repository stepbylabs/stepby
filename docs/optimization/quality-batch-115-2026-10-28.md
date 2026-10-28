# 批一百一十五（b115）——客户端持久缓存必须与会话同生共灭（Service Worker 跨会话缓存）

- **轮次档位**：**增量轮**（下一次全量 = b120）。本轮只跑受影响链路与静态/文档/数据面判据；
  未整跑 main / deep / a11y / 80 把电池中的非受影响项，理由与文件集合证据见 §4.3。
- **范围**：`stepby-vue`（1 个新 util + 1 个新构建期插件文件 + 2 个新判据文件 + 3 处接线 + 5 个 `.env.*` 档位声明
  + 1 个新 e2e 模块 M96 + 主套件 console 分诊抽成单一实现）；`stepby-axum` **零改动**（未重建、未重启）。
- **主题**：**浏览器里的"持久缓存"是会话边界之外的第二个数据面**。内存层的纪律早就立过
  （`utils/apiCache.ts` 30 秒 TTL + `logOut` 里 `clearAllApiCache()`，注释写着"防止切换账号后看到上一个账号
  权限范围内的数据"），但 Service Worker 的 Cache Storage 住在浏览器进程里、跨刷新跨登出存活，
  而旧运行时缓存规则把**服务端显式标了 `no-store` 的 API 响应**与**受鉴权的 `/uploads/**` 预览图**
  一起写进了磁盘，全仓 `caches.delete` **一处都没有** ⇒ 同一台机器换账号后，上一个账号的响应仍可读回。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | 新增 `src/utils/swCache.ts` | 缓存名、档位、回收动作散落在构建配置与"根本没写"的调用点之间；`stepby-api` / `stepby-static` 两个历史档无人清理 | 该层唯一事实源：`LEGACY_SW_CACHES` / `PUBLIC_STATIC_CACHE` / `API_CACHE` + 档位归一（值域外 ⇒ `off`）+ 三个回收出口（`purgeCaches` 永不抛错、`purgeLegacySwCaches`、`purgeSessionSwCaches`） |
| T2 | 新增 `vite/plugins/pwaRuntimeCaching.ts` | 旧 `pwa.ts` 内联两条规则：API 前缀 NetworkFirst（TTL 1h）+ **扩展名正则** StaleWhileRevalidate（TTL 7d）——后者按 `.png/.jpg/…` 命中受鉴权的 `/uploads/{tid}/{kind}/{file}` | 规则抽成**纯函数** `buildRuntimeCaching(mode)` 供判据直接调用：默认只有一条"公共静态目录"SWR（仅 200、100 条、7 天）；API NetworkFirst **只在显式 opt-in 档生成**（仅 GET、仅 200、TTL 60 秒）；`/uploads/**` 两档都不匹配 |
| T3 | `vite/plugins/pwa.ts` / `index.ts` | `createPwaPlugin()` 不接任何档位输入 | `createPwaPlugin(viteEnv)`，`runtimeCaching: buildRuntimeCaching(viteEnv.VITE_PWA_API_CACHE)` |
| T4 | `src/main.ts` | 启动从不回收历史缓存（老用户浏览器里装过旧 SW，光改配置等于没修） | 启动 `void purgeLegacySwCaches()`：只删两个历史档、不碰 opt-in 档 |
| T5 | `src/store/modules/user.ts` | 会话边界只清了内存层；SW 层没有任何清理点 | `applyLoginToken` 与 `logOut` 各 `void purgeSessionSwCaches()`（历史档 + opt-in API 档） |
| T6 | 5 个 `.env.*` + `global.d.ts` | 档位没有声明面，运维不知道有这个能力位 | 每个档显式写 `VITE_PWA_API_CACHE = 'off'` 并注释三档语义；`ImportMetaEnv` 补类型 |
| T7 | `src/utils/swCache.test.ts`（7 例）/ `src/utils/pwaApiCachePolicy.guard.test.ts`（9 例） | 上述"默认关、opt-in 才开、两档都不碰上传件"是**承诺**，无判据；且第一版判据喂的是**相对 URL**（见 §2.1） | 单测覆盖归一/名字不相交/回收语义/失败不阻断；守卫测试直接调用 `buildRuntimeCaching()` 并把**绝对 URL** 喂给真实 `urlPattern` |
| T8 | `tests/e2e/modules/swCacheBoundary.mjs`（M96） | 缺陷只在真浏览器 + 真 SW 里成立（jsdom 没有 Cache Storage、没有 workbox 路由） | 自建 `serviceWorkers: 'allow'` 独立 context，七条判据两向都判（含"断网必须失败"与"公共静态仍可断网命中"的对照组） |
| T9 | `deep-e2e.mjs` 的 console 分诊 | 主套件的 console 豁免口径内联在 `createPage` 里，M96 第一版自己写了一份裸 listener ⇒ 把浏览器扩展注入的 CSP 字体噪声判成产品红 | 抽成 `attachConsoleCollector(page, consoleErrors, pageErrors)`（纯搬移），主套件与 M96 共用同一份口径 |

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 两条真机读数（修复前）

探针 `tests/e2e/_tmp/probe-b115-sw-cache.mjs` / `probe-b115-sw-uploads.mjs`（Playwright + 真实构建产物，
`serviceWorkers: 'allow'`，自行清理上传夹具）：

| 判据 | 修复前实测 |
|---|---|
| 受鉴权 `GET /prod-api/getInfo`（响应头 `Cache-Control: no-store, no-cache, must-revalidate, private`）是否进 `stepby-api` | **是**；断网回放 **200 / 744 字节 / 3ms** |
| 受鉴权上传预览 `GET /uploads/0/file/<uuid>.png`（未带凭据 401）是否进 `stepby-static` | **是**（第二次请求 `cached=200`）；断网回放 **200 / 70 字节 / 4ms** |
| 全仓 `caches.delete` / `caches.keys` 的清理通道 | **0 处**（`git grep` HEAD 口径） |
| 规则来源 | `vite/plugins/pwa.ts`：API 前缀（dev/prod/stage 三选一）→ NetworkFirst TTL 1h；**扩展名正则** `\.(png\|jpg\|jpeg\|gif\|webp\|svg\|woff2?)$` → StaleWhileRevalidate TTL 7d |

### 1.2 服务端其实早就声明过边界（这不是"要不要缓存"的取舍，而是"无视了服务端的声明"）

- `middleware/security_headers.rs` 给 API 响应加 `Cache-Control: no-store, no-cache, must-revalidate, private`，
  注释写着"防止敏感数据通过缓存泄漏"。
- `/uploads/{tid}/{kind}/{file}` 是 `router/mod.rs::uploads_routes` 下的**受鉴权**路由（未带凭据 401）。
- **Workbox 不看响应头**：`runtimeCaching` 的 `cacheableResponse` 只检查你配的状态码/头，
  服务端的 `no-store` 对它没有任何约束力 —— 这正是旧规则能"合法地"把敏感响应写盘的原因。

### 1.3 为什么这一层此前完全在视野之外

`utils/apiCache.ts` 的 30 秒 TTL 是**内存层**（Pinia/JS 对象）；`logOut` 里那句 `clearAllApiCache()` 也清不到
Cache Storage —— 后者由浏览器的 SW 持有、跨刷新与登出存活。两层的"谁负责清"从未被写下来过，
于是"换账号看不到上一账号数据"这条既有纪律在 SW 层实际上是空的。

## 2. 实现与两处自曝（都是判据先红、不是我先想到）

### 2.1 自曝一：公共静态规则曾经是**死代码**（workbox 的 `RegExpRoute` 拿绝对 URL 匹配）

第一版把公共静态规则写成 `^\/(?:static|assets|pwa)\//`（**路径形态**），单测也喂相对路径 ⇒ 全绿。
M96 第一次真跑：7✅ / 2❌，其中一条是"公共静态资源仍进缓存"——`stepby-public-static` **从未被创建**。
根因两条，缺一都不会红：

1. workbox 把 `urlPattern` 交给 `RegExpRoute`，它拿 `request.url`（`http://host/static/...`）去 `.test()`，
   `^/` 锚点永远不会命中 ⇒ **规则从来没生效过**；
2. 判据当时喂的是相对 URL（`/static/js/index-abc123.js`），**夹具形状不等于生产码真实产出的形状**（前言 ㉓）。

处置两侧同时做：规则改成绝对 URL 形态 `/^https?:\/\/[^/]+\/(?:static|assets|pwa)\//`（`[^/]+` 不写死主机，
SW 本就是 origin 作用域），判据把样本全部改成绝对 URL 并新增一条**形状锁**：
"真实规则的匹配器必须命中绝对 URL"，且配一条反证（同一条规则写成路径形态时一条都不命中）。
构建产物可作证：修复前 `registerRoute(/^\/(?:static|assets|pwa)\//…`，修复后
`registerRoute(/^https?:\/\/[^/]+\/(?:static|assets|pwa)\//…`。

### 2.2 自曝二：对照组不能用 precache 覆盖、也没人请求的资源

第一版对照组取 `/pwa/icon.svg`。两条独立理由让它**恒假**：它既在 precache 清单里
（`globPatterns: '**/*.{js,html,css,svg,ico,png,woff2,eot,ttf}'` ⇒ 由 precache 路由直接服务，
永远走不到运行时规则），页面也从不去取它（图标只在安装 PWA 时才被浏览器拉）。
现在对照组从**页面真实加载过的资源**里派生：命中公共静态目录、且**不在 precache 面上**的
（`webp/gif` 不在 glob 里，只能靠运行时规则）——实测派生到 `/static/webp/profile-<hash>.webp`
（默认头像，`sys_user.avatar` 为空时走 `@/assets/images/profile.webp`）。
刻意不写死哈希：写死等于每次重建都让判据红一次（"判据变旧"而不是"产品坏了"）。

### 2.3 三个出口各自有边界

| 出口 | 删什么 | 何时 | 为什么不删别的 |
|---|---|---|---|
| `purgeLegacySwCaches()` | `stepby-api` / `stepby-static` | 应用启动 | 历史档内容来源不可信（可能已有他人数据），新策略用新名字、一个字节都不继承；**刻意不删** `stepby-api-v2`——opt-in 档的离线数据要能跨刷新存活 |
| `purgeSessionSwCaches()` | 历史档 + `stepby-api-v2` | 登录成功、登出 | 这两处是**真正的会话边界**；刷新不是（Cookie 还在，人没换） |
| `purgeCaches(names)` | 指定名字 | 上两者调用 | **永不抛错**：`caches` 不存在（非浏览器环境）返回空数组，单个名字失败只留痕不阻断——清理是卫生不是判据 |

### 2.4 档位是**构建期**开关，不是运行时热键（C.7 归类）

`VITE_PWA_API_CACHE` 在 `.env.*` 里声明、由 vite 在构建时注入，改档必须重建；
它不会出现在 `sys_config` 里，也不打算做成热键——一个"管理端显示开、SW 里还是旧档"的分裂面
比"改档要重建"坏得多（同 A.2 里 `permits` 刻意不读热键的取向）。
opt-in 档的残留边界也写清了：`ExpirationPlugin.maxAgeSeconds = 60`，即便运维把档位关回 `off`，
老客户端里最多残留 60 秒且只在下次读时被清（不值得为它加一条启动期额外清理通道）。

## 3. 判据与变异

| 判据 | 断言什么 | 变异证伪（盘上） |
|---|---|---|
| `swCache.test.ts`（7 例） | 档位归一（`''`/`'  '`/`networkfirst`/`true`/`1`/`{}`/`[]`/`null` 全落 `off`）；三档名字互不相交；`purgeCaches` 只删点名的、单个失败不阻断、无 `caches` 时返回 `[]`；两个会话出口删该删的、不删公共静态档；`afterEach` 还原 `globalThis.caches` 并**断言已还原**（㊺(c)） | —（纯函数分支覆盖） |
| `pwaApiCachePolicy.guard.test.ts`（9 例） | **形状锁**：真实规则必须命中绝对 URL（路径形态必红）；默认档对 5 个 `.env.*` 派生出的每个基址**零命中**；`/uploads/**` 两档零命中（配"旧扩展名规则确实会命中"的反证）；公共静态目录命中且只认 200；opt-in 档必须命中 API（TTL ≤ 60s）；接线反查收窄到函数体（`createPwaPlugin` 调 `buildRuntimeCaching(` 且读 `viteEnv.VITE_PWA_API_CACHE`、`main.ts` 调 `purgeLegacySwCaches()`、`applyLoginToken`/`logOut` 各调 `purgeSessionSwCaches(`） | **A**：把公共静态正则改回路径形态 ⇒ 恰红 2 条（形状锁 + 公共资源必须命中）；**B**：删掉 `applyLoginToken` 里那句清理 ⇒ 恰红 1 条（"登录成功必须清一次"）。两条腿互不顶班；`cp` 还原后 md5 逐字节一致、`touch -d` 复原 mtime、`build-freshness` 复跑通过 |
| deep M96（9 条记录） | 96.0 独立 context 登录；96.1 SW 已激活且已接管（没有 controller ⇒ 直接返回，防后面六条"什么都没发生地绿"）；96.2 令牌；96.3 受鉴权 API 不进任何缓存；96.4 受鉴权上传预览不进任何缓存；96.5 **断网两 URL 都必须失败**；96.6 手工塞回两个历史档 ⇒ 刷新 ⇒ 启动回收必须删掉；96.7 对照组两向（在线进 `stepby-public-static` + **断网仍命中 200**）；末尾 `checkConsoleErrors`（唯一豁免是模块自己制造的 `ERR_INTERNET_DISCONNECTED`，窄匹配） | 由 M96 自己第一轮抓到死规则（§2.1）与恒假对照组（§2.2）——这两条都是**先红后修**，不是写完就绿 |

夹具自带回收：上传的 PNG 在 `finally` 里 `DELETE /system/file/delete`；断网、独立 context 一并恢复。

## 4. 验证（增量轮证据）

### 4.1 单测与静态

| 项 | 结果 |
|---|---|
| `vitest run`（全量，最终字节） | **173 文件 / 1764 例全通过**，EXIT=0，34.26s（门禁电池内 36.7s 同数） |
| `vue-tsc --noEmit` | EXIT=0 |
| `eslint .`（全仓，非只改文件） | PASS（门禁电池 10.9s） |
| `prettier --check`（本轮 10 个改/新文件） | 先红后 `--write`（4 个文件），再 `eslint --fix`；格式化后**重建产物**并在最终字节上重跑判据（㊲） |
| `mdtable` / `heading` / `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaim` / `pcdisc` | 13 项全 PASS（`/tmp/b115_gates_static.log`） |
| `perfthrottlesynth` / `freshsynth` / `flagsynth` / `assertscan` | 全 PASS（`/tmp/b115_gates_run2.log`） |
| `check:budget` | 6/6 通过：JS gzip 1703.9/1800KB、CSS 79.6/85KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0 |
| `deps:check` | 68 个依赖声明、四段互不重叠、无重复依赖 |
| `build-freshness`（构建产物新鲜度 + 服务即产物） | ✅ 入口 `/static/js/index-BRh68xl1.js` / 5,847,769 字节 |

### 4.2 浏览器面（真构建 + 真浏览器）

| 套件 | 结果 |
|---|---|
| deep **M96**（本轮新增） | **9✅ / ❌0**，EXIT=0，23.2s，SKIP 0（`/tmp/b115_m96d.log`） |
| deep **M5 / M9 / M25**（console 分诊抽成单一实现后的代表面：工作台取数、清会话后的 401 豁免、`page.route` 造骨架屏） | 27✅ / 12✅ / 18✅，全 ❌0 |
| deep **M94**（WS 到期统一登出，登出链路会走到本轮新增的 SW 清理） | 10✅ / ❌0 |
| main **F40 + F51**（会话超时登出 / 登出态 SSO 全链路，均经真实登录-登出） | **25 / 25**，EXIT=0 |

M96 的逐条读数（最终字节）：`96.1 state=activated / controller=true`；`96.3 缓存名=workbox-precache-v2|stepby-public-static / 命中=null`；
`96.4 <url> → 200 / 70B / 命中=null`；`96.5 API=失败 / 图片=失败`；`96.6 残留=[] / 落定 90ms`；
`96.7 /static/webp/profile-BqRZkExE.webp → 首次=200 / 缓存命中=200 / 断网=命中 200`。

### 4.3 未跑面与理由（按文件集合，不是"上次是绿的"）

- **后端的全部门禁**（fmt / clippy / libtest / migtest / docgate / seed 族 / backendlog / operlog）：
  本批 `stepby-axum`、`migration`、`governance` **零改动**（`git status` 无相关文件），无重建无重启。
- **a11y（560）与 action-inventory（56 页动作面）**：`src/views/**`、`src/router/**`、`src/layout/**`
  及任何模板/可访问名**零改动**；本批改的是构建期插件、`main.ts` 启动钩子、user store 的清理调用与新增 util。
  没有新增/删除控件，也没有改变任何可访问名 ⇒ 两把判据的输入面不变。
- **main 全量**：只跑受影响的两条链路（登录-登出、登出态 SSO）。其余 142 个功能依赖的
  `src/views/**` 与 API 层零改动，且它们各自的判据不接受本轮文件的影响。
- **battery 整跑**：按轮次节奏（每十轮一次全量），本轮为增量轮；受影响/静态/数据面判据已逐把实跑（见 §4.1）。

## 5. 负结论与边界

1. **"扩展名规则只是误伤、影响有限"被证伪**：`/uploads/**` 恰恰是**受鉴权**路由，且旧规则是
   StaleWhileRevalidate（先给缓存、后台再校验）⇒ 换账号后连"后台校验"都救不了首屏那张图。
2. **`caches.open(name)` 会创建缓存**：第一轮排查时读到"`stepby-public-static` 已存在"，
   实际是判据自己的读取动作把空缓存建出来了（`cache.match` 为空）。只读探针改用
   `caches.match(url)` / `caches.has(name)`，或读 `caches.keys()` 而不 `open`。
3. **不做的事**：不给 SW 加"按用户分桶"的多缓存（`caches` 名字是 origin 级、SW 拿不到可信的用户身份，
   一旦身份来自页面就会被伪造）；不做"登出后立刻删公共静态档"（其中没有用户数据，
   删了只会让下一次首屏重新下载）。这两条都是"能力不做"而不是"能力砍掉"。
4. **边界写清**：`Cache Storage` 是 origin 作用域，同一 origin 下的另一个 tab 在本模块清理时
   也会一起被清（这正是要的：越彻底越好）；`opt-in` 档的 60 秒残留在 §2.4 已说明。

## 6. 收口

提交、树哈希、归档与审计终值见 §7（收口期补记）。

## 7. 提交面（树哈希与悬挂）

三仓按 `stepby-vue → 根仓` 顺序提交，均不 push（根仓无 remote）。本批 `stepby-axum` 零改动，无提交。

| 仓 | 提交 | 树哈希（提交后 `HEAD^{tree}`） |
|---|---|---|
| stepby-vue | `772ed56` | `37d1abce0036c0dbdf8301aa62a87d58c1670992` |
| stepby-axum | —（本批零改动，最近提交仍为 `d1f65d5`） | — |
| 根仓 | `7e870aa` | `1ffa08efe17e3777c8784839cb622304863642b4` |

- 提交后三仓工作树均为 clean（`git status --short` 空）⇒ 提交的字节就是当前磁盘上的字节。
  **如实说明**：两枚收口提交当时的 `git write-tree` 没有单独留档，本表记录的是提交事实值；
  本次补记提交按 AGENTS ㊲ 全程留档——提交前的 `git write-tree` 值写进提交信息，
  提交后用 `git rev-parse HEAD^{tree}` 逐字符比对相同。
- 悬挂审计（补记前后各一次）：根仓 0 / stepby-axum 0 / stepby-vue 0 枚不可达提交；
  归档引用 `refs/archive/lint-staged-backups` 覆盖 `archived` 段 **50 枚**（逐枚 `rev-list` 核对），
  本轮提交未产生新的 lint-staged 备份。未做任何不可逆清理（`git gc --prune` 一律禁止）。
- **收口后复验（当前 HEAD 实测，2026-10-28）**：
  - `.map` 拒发族：`.map` / `.map.` / `.map..` / `.map%20` / `.map::$DATA` / `%2Emap` / `.MAP`
    全部 **404**，同目录入口 chunk 仍 200（b101 的 Windows 打开名归一在当前构建上仍然生效）；
  - WS 会话到期整链（真实登录 claims + 短 TTL 自签令牌 + Playwright）：收到真实
    `sessionExpired` 帧 → Toast「无效的会话，或者会话已过期，请重新登录。」→ cookie 清空 →
    落到 `/login?redirect=/index&reason=session-expired`（11.7s），未出现重复「重新登录？」对话框；
  - `deep --module 9` **12✅ / ❌0**（51.9s）；`vitest` 全量 **173 文件 / 1764 例** EXIT=0。
