# 质量批次 b547 — Redis 键数解析、日志尾读符号链接、OAuth 协议信任与共享 watcher/图表定时器生命周期

- 日期：2026-12-16
- 起点：根 `f3886738dfc8c6cf61684994c31c9d555b65292c` / 后端 `5cf90a4f0d8674ccf9b08472624b609238af1bf6` / 前端 `3225e0851276e570a9e9dc8986cd775787c0375b`（三仓 clean，b546 终态）
- 性质：Redis 观测接口的 `db_size` 因解析键名谓词写错恒为空串；日志尾读路径跟随符号链接，与文件列表的不跟随语义不一致并可绕过文件名白名单读取目录外文件；OAuth 第三方登录回调/授权生成无条件采信客户端可伪造的 `X-Forwarded-Proto` 且不校验协议值；菜单收藏与最近访问的模块级用户 watcher 绑定到首个调用组件作用域，布局卸载后停摆并残留旧账号数据；`useChart` 显式释放未清理逐容器 fallback 定时器，重建容器后旧定时器迟到 resize 新实例。P2 正确性/安全/可靠性/隐私

## 1. 扫描取证

本轮扫描后端监控解析、日志读取、代理头信任边界与前端共享状态/图表生命周期链路，并复核既有统一实现：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/handler/monitor_observability_handler.rs::redis_stats` | INFO 行 `db0:keys=10,...` 经 `split_once(':')` 后 map 键名为 `db0`（不含冒号），旧提取条件却要求 `k.starts_with("db") && k.contains(":")`，恒为 false ⇒ `db_size` 永远空串；同仓 `monitor_cache_handler.rs` 已用 `dbN` 纯数字键名判据，但两份解析各写一套 | 确认真实缺陷（P2 正确性/UX） |
| `stepby-axum/src/handler/monitor_log_handler.rs::tail` | `path.exists()` / `path.is_file()` / `std::fs::metadata` / `File::open` 均跟随符号链接；文件列表 `common/log_file.rs` 用 `entry.file_type().is_file()` 不跟随，目录内放入 `app.log.YYYY-MM-DD` 符号链接可通过白名单文件名并读取日志目录外文件 | 确认真实缺陷（P2 安全一致性） |
| `stepby-axum/src/handler/sys_oauth_handler.rs::base_host_scheme` | 无条件读取 `X-Forwarded-Proto` 首段并原样拼进回调 URL / 授权 `redirect_uri`，不校验直连对端是否可信代理，也不校验协议是否 http/https；同仓 `sso_handler.rs::base_url` 已按 `trusted_proxies` 采信 | 确认真实缺陷（P2 安全） |
| `stepby-vue/src/composables/useMenuFavorites.ts`、`useRecentViews.ts` | 模块级共享 watcher 在首次 `use*()` 调用中创建；组件 setup 内 `watch()` 绑定到该组件 effectScope，首个宿主（布局/Navbar/工作台）卸载后 watcher 被停掉，而哨兵字段仍非空不会重建；已有单测在组件作用域外调用，未覆盖该生命周期 | 确认真实缺陷（P2 可靠性/隐私） |
| `stepby-vue/src/composables/useChart.ts::dispose` | `dispose(el)` 只清实例/observer/fit 防抖，未清 `fallbackTimers`；`dispose()` 全量分支也未清 `fitTimers`/`fallbackTimers`。500ms fallback 回调到点时重新 `instances.get(el)`，若同容器已重建图表会对新实例清内联样式并 `resize()` | 确认真实缺陷（P2 生命周期/可靠性） |
| 已核查未定案的相邻候选 | `common/redact.rs` 动态正则仅内部模式拼装、`common/breaker.rs` URL host 解析先去路径再按 `@` 取主机、`storage/s3.rs` 签名解析与环境变量解析保持稳定；`useVisibilityPause`/`useWindowResize` 的 watch/监听均在组件作用域内且卸载钩子成对 | 无新增缺陷 |

## 2. 缺陷取证

- Redis 键数恒空：`redis_stats` 先把 INFO 行按首个冒号拆成 `(db0, keys=10,expires=0,avg_ttl=0)` 存入 map，随后又要求键名包含冒号，导致任何真实 Redis INFO 都选不中数据库行；`monitor_cache_handler` 的同类提取早已按 `dbN` 纯数字键名取值，因此两个监控接口对同一 Redis 实例的键数展示不一致（一个正常数值、一个恒空）。此外旧实现用 `HashMap::iter().find` 在多库实例下结果依赖随机哈希顺序。
- 日志符号链接绕过：`log_file.rs` 的 `list_log_files` 明确用 `DirEntry::file_type()`（不跟随符号链接，符号链接在列表中直接跳过）；`tail` 却用 `Path::is_file()`（跟随符号链接）再 `File::open`，只要日志目录出现名为 `app.log.2026-12-16` 的符号链接指向任意可读文件，白名单正则与目录前缀检查都放行，接口会读取并回显目标文件尾部。
- OAuth 协议头伪造：`base_host_scheme` 的 scheme 直接取请求头第一段，任何直连客户端发送 `X-Forwarded-Proto: https`（甚至畸形值）都会被拼进 `resolve_redirect_uri` 的动态 `redirect_uri` 和回调成功后的前端落地地址；`state` 与 provider 配置均不校验 scheme。仓内 SSO `base_url` 已有可信代理闸门（v3 P1'-2），OAuth 这条链路是遗漏的第二处入口。
- 共享账号列表 watcher 随首个组件卸载失效：`ensureSharedFavorites`/`ensureSharedRecentViews` 在首次调用时执行 `watch(() => useUserStore().id, ...)`；当首次调用发生在布局组件 setup 中时，Vue 会把 watcher 归入该组件 effectScope，布局卸载（如登出后回登录页）自动 stop 该 watcher。此时模块变量 `stopUserWatcher` 仍是函数（非空），下一次进入布局调用 `ensure...` 不会重建 watcher；若同一布局生命周期内账号 id 改变，已握有共享 ref 的 Navbar/工作台不会刷新，甚至在新账号存储键下继续展示旧账号收藏/最近访问。
- 图表 fallback 定时器跨释放存活：零尺寸容器走 fallback 时 `getChart` 会排一个 500ms 定时器；`dispose(el)` 之后若容器变为可用并重新 `getChart(el)`，旧定时器仍会触发，先把新实例容器内联宽高清空再 `c.resize()`，在真实浏览器可能把刚渲染的新图尺寸打回 0 或做无意义重排；`dispose()` 全量释放也有同样残留。`fitTimers` 同理在显式 `dispose()` 后残留到点空跑。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. Redis 两个 handler 各自修谓词并复制解析 | 两处各写 `dbN` 数字判断与 `keys=` 解析 | 不采用：已经因一处置漏导致不一致，继续保留两份实现会再次漂移 |
| B. 仅在 observability 复制 monitor_cache 的 `.find` 逻辑 | 修好当前缺陷但保留 HashMap 遍历顺序 | 不采用：多库 Redis 使用不同 db 时，两个接口和多次请求结果仍可能随哈希种子变化 |
| C. 提取 `shared_store::info_db_size` 共享解析（采用） | 统一校验 `db` + 纯数字键名、取最小数字库编号、严格解析首段 `keys=<非负整数>`；两处 handler 共用，cache 无值回退 0、observability 无值保留空串以兼容既有响应契约 | **采用**：一处规则同时修掉空串与多库顺序漂移，畸形行忽略且不引入 panic |
| D. 日志尾读依赖文件名白名单与目录边界检查 | 保持 `is_file()` 跟随符号链接 | 不采用：白名单只约束目录项名字，不约束链接目标，和列表页“符号链接不展示”语义也矛盾 |
| E. 尾读改用 `symlink_metadata().file_type().is_file()` 并从句柄读大小（采用） | 新增 `open_regular_log_file`：先 `symlink_metadata` 拒绝符号链接/目录/设备，再打开并用 `file.metadata()` 取读取上界，尾读统一走该入口 | **采用**：与列表的 `DirEntry::file_type` 口径一致，普通文件和目录错误均映射既有 NotFound/400；不新增依赖 |
| F. OAuth 单处复制 SSO 的 trusted_proxies 判断 | 在 `base_host_scheme` 内写 if 判断 | 不采用：两处协议判断再次分叉，且旧实现仍未校验协议白名单 |
| G. 提取 `utils::ip::trusted_forwarded_proto` 共享助手（采用） | 仅可信对端采信 `X-Forwarded-Proto` 首段，大小写不敏感只接受 `http`/`https`，其余回退 `http`；SSO `base_url` 与 OAuth `base_host_scheme` 同源调用，Host 头同步 trim 空值回退 peer | **采用**：与 `extract_client_ip` 复用同一代理信任边界，覆盖伪造与畸形协议两类输入 |
| H. 共享 watcher 每次调用都重新创建/在卸载时重建 | 各组件卸载钩子清理并重置哨兵 | 不采用：组件挂载顺序复杂，重入与重复 watch 容易产生多监听；模块级共享状态生命周期本应独立于任一组件 |
| I. 分离 `effectScope(true)` 托管共享 watcher（采用） | 首次调用时在 detached scope 中注册账号 id watcher，测试重置接口停止 scope；`ensure...` 仍按当前 id 懒刷新 | **采用**：布局/Navbar/工作台任意卸载不影响后续账号切换刷新，两个同构 composable 同步修复 |
| J. 图表定时回调内再判实例是否同源 | 给定时器记录 chart 引用并与当前实例比对 | 不采用：仍留下无意义定时器与地图条目；定时器生命周期应归属实例释放本身 |
| K. 两个 dispose 分支同步清理定时器（采用） | `dispose(el)` 清该容器 fallback 定时器并删除条目；`dispose()` 清空全部 fit/fallback 定时器；卸载钩子继续统一收口 | **采用**：释放后不再有迟到 DOM/画布操作，重启容器也不会被旧定时器命中 |

## 4. 落地

### F1 后端 Redis 键数与缓存概览共用解析（`shared_store/mod.rs`、`handler/monitor_observability_handler.rs`、`handler/monitor_cache_handler.rs`）

- `shared_store/mod.rs`：新增公开纯函数 `info_db_size(&HashMap<String, String>) -> Option<i64>`，要求键名为 `db` 后接纯数字，值首段为 `keys=<非负整数>`，多库按数字编号升序取最小库编号；附 2 条单测覆盖 `db0=12/db2=7/db10=999` 选最小库、去掉 `db0` 后按数字选 `db2` 而非字典序 `db10`，以及 `db`/`db-two`/`database`/缺 keys/非数字/负数/空 map 全部返回 `None`。
- `monitor_observability_handler.rs::redis_stats`：删除恒 false 的 `k.contains(":")` 提取链，改用 `info_db_size(&map).map(|n| n.to_string()).unwrap_or_default()`，保留 local 档 `kv_entries` 原逻辑与 redis 档其余字段读取。
- `monitor_cache_handler.rs::get_cache`：redis 档 db_size 改用同一个 `info_db_size(&info).unwrap_or(0)`，消除重复解析与多库随机结果。

### F2 后端日志尾读拒绝符号链接（`handler/monitor_log_handler.rs`）

- 新增私有助手 `open_regular_log_file(path)`：先 `std::fs::symlink_metadata(path)` 并要求 `file_type().is_file()`（符号链接返回 false），再 `File::open` 后读句柄 `metadata().is_file()` 与 `len()`，将非普通文件统一映射为 `NotFound`（接口既有 `error.log.file_not_found` 400）。
- `tail` 的 `spawn_blocking` 内删除 `path.exists()`/`path.is_file()`/独立 `std::fs::metadata`，改为调用助手并拿到 `(file, size)` 后再执行尾读截断与过滤逻辑；读取上限与文本行处理语义不变。
- 单测新增常规文件大小读取、目录与缺失路径拒绝的跨平台用例；另附 `#[cfg(unix)]` 符号链接指向目录外文件必须 NotFound 的回归用例。

### F3 后端转发协议信任边界共享（`utils/ip.rs`、`handler/sso_handler.rs`、`handler/sys_oauth_handler.rs`）

- `utils/ip.rs`：新增 `pub(crate) fn trusted_forwarded_proto(headers, peer_ip, trusted_proxies) -> &'static str`，不可信对端或空信任列表直接回退 `http`；可信代理下取 `X-Forwarded-Proto` 逗号首段 trim 后大小写不敏感匹配 `http`/`https`，其余统一回退 `http`；新增覆盖不可信来源伪造、空白名单、可信 https、未知协议与空白值的单测。
- `handler/sso_handler.rs::base_url`：改为调用 `trusted_forwarded_proto`，Host 头 trim 后空串回退 `peer` 地址；既有“不可信来源忽略 X-Forwarded-Proto、可信代理采信 https”单测继续通过。
- `handler/sys_oauth_handler.rs`：`base_host_scheme` 新签名接收 `trusted_proxies`，`begin_oauth` 与 `callback` 均传 `&state.config.server.trusted_proxies`；scheme 走共享助手，Host 头 trim 空值回退 `peer_addr`；新增单测覆盖不可信对端伪造 https、可信代理 https、畸形协议回退 http 与缺 Host 回退 peer。

### F4 前端共享菜单状态 watcher 脱离组件作用域（`composables/useMenuFavorites.ts`、`composables/useRecentViews.ts`）

- 两个 composable 均引入 `effectScope`，将模块级 `stopUserWatcher` 替换为 `sharedScope = effectScope(true)`，在独立作用域内注册 `watch(() => useUserStore().id, ...)`；`__reset*ForTest` 改为 `sharedScope?.stop()` 并清空，确保生产单例不随宿主卸载而停止、测试可完整回收。
- 两个测试文件均新增真实组件挂载/卸载回归：在宿主 setup 内取到共享 ref 后卸载组件，再切换 `useUserStore().id` 并 `nextTick()`，断言已持有的收藏/最近访问 ref 仍刷新为新用户数据（旧实现下 watcher 已被组件作用域停掉，断言必然失败）。

### F5 前端图表释放清理逐容器定时器（`composables/useChart.ts`）

- `dispose(el)` 增加清理 `fallbackTimers.get(el)` 并移除条目，继续保留 `cancelFit(el)`、observer disconnect 与实例 dispose。
- `dispose()` 全量分支在清实例/observer 后同步 `clearTimeout` 并 `clear()` `fitTimers` 与 `fallbackTimers`；组件卸载钩子仍先清 `resizeTimer`/各定时器再调用 `dispose()`。
- `useChart.test.ts` 新增 2 条回归：零尺寸容器 fallback 定时器排入后 `dispose(el)` 并让容器可测、重新 `getChart(el)` 得到新实例，推进 600ms 断言新旧实例 `resize` 均未被调用；`dispose()` 全量分支同样断言。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `shared_store::tests` | 5 passed，0 failed（含新增 2 条 `info_db_size` 用例） |
| 后端 `handler::monitor_log_handler::tests` | 4 passed，0 failed（Windows 本机执行常规文件/目录/缺失/既有级别与文件名用例；符号链接用例由 `cfg(unix)` 在 Unix 平台启用） |
| 后端 `handler::monitor_cache_handler::tests` | 15 passed，0 failed |
| 后端 `utils::ip::tests` | 7 passed，0 failed（含新增转发协议用例） |
| 后端 `handler::sys_oauth_handler::tests` | 1 passed，0 failed（新增 `base_host_scheme` 信任边界用例） |
| 后端 `handler::sso_handler::tests::base_url` | 1 passed，0 failed（既有不可信/可信代理断言） |
| 后端 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面测试 `src/composables/useMenuFavorites.test.ts`、`useRecentViews.test.ts`、`useChart.test.ts` | 3 文件 74 passed，0 failed（19 + 14 + 41；含新增 1 + 1 + 2 条回归） |
| 前端 `npm run typecheck`、`npm run lint`、改动 6 文件 `prettier --check` | 全部 EXIT=0（测试文件先经 Prettier 修正后复检全通过） |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| Redis INFO 数据库键数解析 | `starts_with("db")`、`db_size`、`keys=` 全仓检索 | 生产解析仅 `monitor_cache_handler` 与 `monitor_observability_handler` 两处，均已改为 `shared_store::info_db_size`；`integration_tests/monitor_extra.rs` 仅断言字段存在且注释说明可能空串，无硬编码解析副本；local 档 `kv_entries` 路径未受影响 |
| 日志/文件读取的符号链接跟随 | `.is_file()`、`path.exists()`、`std::fs::metadata`、`File::open` 全仓检索 | 文件列表 `common/log_file.rs:142` 本就使用 `entry.file_type().is_file()` 不跟随；`monitor_log_handler::tail` 已对齐。`storage/local.rs::read` 与 `upload_chunk` 清理使用服务端生成/校验过的上传目录键，不提供任意目录项白名单读取面；备份/配置路径为运维可信路径，均不属本缺陷族 |
| 转发协议头 `X-Forwarded-Proto` | `x-forwarded-proto`、`trusted_forwarded_proto`、`base_host_scheme` 全仓检索 | 仅 SSO 与 OAuth 两处读取该头，现都经 `utils::ip::trusted_forwarded_proto` 共用信任列表与 http/https 白名单；其余 IP 提取点均走既有 `extract_client_ip` 的 `trusted_proxies`，无第三处直读 |
| 前端模块级账号共享状态 watcher | `stopUserWatcher`、`sharedScope`、`effectScope(` 检索 | 仅 `useMenuFavorites` 与 `useRecentViews` 两个模块级账号列表使用一次性 watcher 哨兵，均已改为 detached scope；其它 watch 均在组件 setup 或显式测试 scope 内，由 Vue 自动回收 |
| 图表/定时器释放生命周期 | `.dispose(`、`useChart.ts`、`fallbackTimers`、`fitTimers` 检索 | 生产代码仅 `useChart` 内部与 `CodeEditor` 模型释放直接调用 dispose；`ChartCard`/`useEchartsWidget` 复用 `useChart`，无第二套图表定时器实现；`useChart` 的 resize/fit/fallback 定时器现均在实例释放与卸载路径成对清理 |

## 7. 已知边界

- Redis 多库实例的下拉指标按最小数字库编号取值（与单库部署等价），不汇总所有 db 键数，也不返回 db 列表；local 档无 INFO 结构，仍仅以 `kv_entries` 填 `db_size`；OAuth 的 `Host` 头仍按 HTTP 语义作为 host 来源（与 SSO 一致），本轮只收紧协议头信任边界与协议值白名单，反代部署仍需配置 `server.trusted_proxies`。
- 日志尾读静态符号链接被拒绝；若攻击者已拥有日志目录的本地写权限，理论上仍存在检查与打开之间的 TOCTOU 窗口（当前依赖进程权限与目录权限隔离，未为此引入额外 libc 依赖）；`#[cfg(unix)]` 符号链接单测在本机 Windows 未执行，由 Unix CI/部署机运行。
- `useMenuFavorites`/`useRecentViews` 的 detached scope 在整个应用生命周期存活（单例共享状态所需），仅测试重置接口调用 stop；账号状态 watcher 仍依赖 Pinia `useUserStore().id` 响应式变化。
- `useChart` 显式 `dispose(el)` 会取消已排入的定时器与 observer，但不取消尚未完成 `waitForContainerReady` 的在途 `getChart(el)`（组件卸载路径有 `scopeDisposed` 拦截）；当前生产调用点只在卸载钩子触发 dispose，测试与未来扩展若需取消在途等待应配合 scope 销毁。
- 本轮按每十轮一次约定未跑全量测试；改动面无路由/权限/数据库迁移，影响面集中在后端两个监控 handler、SSO/OAuth 协议头解析与前端两个共享列表 composable、`useChart` 生命周期。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `f3886738dfc8c6cf61684994c31c9d555b65292c`、后端 `5cf90a4f0d8674ccf9b08472624b609238af1bf6`、前端 `3225e0851276e570a9e9dc8986cd775787c0375b`。
- 代码提交已完成：
  - 后端 `b2c14b1091517dccff564bcc8c400efc949baebf` `fix(backend,b547): harden log tail and share redis db size and forwarded proto trust`（7 文件 +257/−48，树 `419eb652b06b205ba17e1756b8e480057fa75c14`）。
  - 前端 `d216de62d663180e78bdbedc70becac49c6f3e16` `fix(frontend,b547): detach account watchers and clear chart fallback timers`（6 文件 +123/−21，树 `2f80cc21dc609dba6d076084172388ffa9409226`）。
- 后端 amend 旧提交处置：首次提交 `d2ea16d3b5cc43a1ecd17551341aeebf069d0aa0`（树 `0610a895d3dc68a6c0fcb3a27c98a171e618d1fb`）仅含 3 个 handler 文件，随后 `git commit --amend` 补入 `shared_store/mod.rs`、`utils/ip.rs`、`monitor_cache_handler.rs`、`monitor_observability_handler.rs` 4 个文件形成最终提交 `b2c14b1`；两提交间已含 3 文件逐字相同（diff names 不含），差异仅 4 文件新增（133 insertions / 11 deletions），旧提交零独有内容，已在 `docs/optimization/dangling-audit-baseline.json` dispositions 写入证据。
- 前端 pre-commit 备份合并：lint-staged 留下备份 `92842e9d4f4b7f450eff9a3b0c9c20facd9cab3f`（WIP on main: 3225e08），两父为提交前 HEAD `3225e0851276e570a9e9dc8986cd775787c0375b` 与 index `62cb2900a11f3ffb1ba57b5b256b27df4c88bc47`；其树 `2f80cc21dc609dba6d076084172388ffa9409226` 与提交后前端 HEAD `d216de62d663180e78bdbedc70becac49c6f3e16` 树逐字符相同，`git diff --name-only 92842e9 d216de62` 输出为空（0 文件）。已以旧归档 tip `4b6a75f4c2181cc14232cb7d12b5d4951395f3a3` 与备份为父生成归档包装 `5f8b2060983320366ff9757c99a20f22baba1a49`（树=HEAD 树），前移前端 `refs/archive/lint-staged-backups`，`merge-base --is-ancestor` 核对旧 tip 与备份均可达；写入 dispositions 并运行 `python scripts\dangling_audit.py --update-baseline`（EXIT=0），archived 段从 360 枚更新为 361 枚。
- 悬挂提交审计：首次只读审计 42 枚（根 11 / 后端 5 / 前端 26）EXIT=0；归档与 amend 处置登记后复跑 `python scripts\dangling_audit.py` 为 43 枚（根 11 / 后端 6 / 前端 26），EXIT=0，无新增未处置不可达提交，归档引用逐枚覆盖 archived 段登记的 361 枚提交。
- graphify 已执行 `graphify update . *> _b547_graphify.log`（EXIT=0）：增量重提取 26/2739 个扫描文件，重建 45544 nodes / 95004 edges / 1684 communities（b546 为 45515 / 94926 / 1765）；保留 412 saved labels，284 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b547_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，146s）**；docgate 134.8s、dupdoc 0.9s、docdeltasynth 7.8s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.4s、docnum 0.2s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首提交 `1f37d6740a167b5a71d18c369a72fe31c1fc406e` `docs(b547): record redis, log tail, oauth trust and UI lifecycle fixes`（5 文件 +170/−4，树 `ef17fb701128eb9297e8669568ad9cb49ef76bc5`），含本台账、`CHANGELOG.md`、悬挂审计基线更新与后端子模块/前端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b547_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，14s）**；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/shared_store/mod.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 修改：`stepby-axum/src/handler/monitor_observability_handler.rs`
- 修改：`stepby-axum/src/handler/monitor_cache_handler.rs`
- 修改：`stepby-axum/src/handler/monitor_log_handler.rs`
- 修改：`stepby-axum/src/handler/sso_handler.rs`
- 修改：`stepby-axum/src/handler/sys_oauth_handler.rs`
- 修改：`stepby-vue/src/composables/useChart.ts`
- 修改：`stepby-vue/src/composables/useChart.test.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.test.ts`
- 修改：`stepby-vue/src/composables/useRecentViews.ts`
- 修改：`stepby-vue/src/composables/useRecentViews.test.ts`
- 新增：`docs/optimization/quality-batch-547-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`