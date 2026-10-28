# 批一百一十七质量台账（2026-10-28）——发布更新不静默刷新、长驻 SPA 的更新检查、分片上传进度诚实化、WS 全局广播的租户边界锁

**档位：增量轮**（未整跑 80 把电池、未跑 main/deep 全量；受影响判据、静态面与新增判据逐把实跑，理由见 §5）。

## 1. 立项与取证

### 1.1 PWA 更新：库的"默认兜底"会替你做一次整页刷新

配置与接线（改造前）：

- `vite/plugins/pwa.ts`：`registerType: 'autoUpdate'`；
- `src/main.ts:204-205`：`registerSW({ immediate: true })`（未传 `onNeedReload`）；
- `node_modules/vite-plugin-pwa/dist/client/build/register.js` 的 `activated` 分支：
  ```js
  wb.addEventListener("activated", (event) => {
    if (event.isUpdate || event.isExternal) {
      if (onNeedReload) onNeedReload();
      else window.location.reload();          // ← 未传 onNeedReload 时的兜底
    }
  });
  ```

后果：后台发一次版，正在填表/跑查询的标签页会被**静默整页刷新**——未保存输入、弹窗、筛选与在途请求一起消失，屏幕上没有任何解释。API 名字里没有一个字提示"会刷新"。

同一条实现还有第二半：`registerSW` 只在页面加载时注册一次，**没有任何周期 `registration.update()`**。浏览器只在导航时做 SW 软更新检查，长驻 SPA 没有导航 ⇒ 标签页可以连续几天跑旧包。

改造前的产物形态（实测）：`stepby-axum/frontend-dist/static/js` 只有 **1 个入口 chunk**（`codeSplitting:false`，另 1 个 `.gz`），旧页的所有视图 chunk 都在内存里、不依赖后续子资源请求 ⇒ "提示后由用户决定何时刷新"是安全的（不会因为旧 chunk 404 而白屏）；这也正是静默刷新最没有借口的地方：它只是把"库的兜底"当成了设计。

### 1.2 分片上传进度：写了没接线，且计数口径是"尝试次数"

```
$ grep -rn "onProgress" src --include=*.ts --include=*.vue | grep -v test
src/api/upload.ts:147:  onProgress?: (percent: number) => void
src/api/upload.ts:179:    if (opts.onProgress) {
src/api/upload.ts:180:      opts.onProgress(...)
```
- **全仓零消费点**：>8MB 文件在慢网下只有一个固定文案的全屏遮罩（`modal.loading('正在上传文件，请稍候...')`）；
- 编排器的 `uploadOne` 在**失败片**上也 `uploadedCount++` ⇒ 3 片只成功 2 片也能报 **99%**（断点续传轮随后才补），慢网用户看到"快好了"然后失败。

### 1.3 WS 全局广播：生产码零调用，但通道对所有租户可见

- `handle_ws` 对**每条连接**都订阅 `state.ws_broadcast`（`ws_handler.rs:335`），而 `ws_handler::broadcast` 往这条通道塞消息（`ws_handler.rs:489-492`）；
- 生产码调用点实测：**0 处**（`grep "\.broadcast(" src` 只有 `state.rs:183` 的包装器转发，其余是 `broadcast_to_user` / `broadcast_to_tenant`）；
- 公告推送三条路径都已走 `broadcast_to_tenant`（`sys_notice_service.rs:485/750/829`，租户取自公告行）。

"零调用"只是今天的巧合：下一个人写一句 `state.broadcast("notice", …)` 就是一次跨租户泄漏，而且编译、单测、e2e 全绿——多租户门禁扫的是 DB 谓词，**看不见 WS 推送面**。

## 2. 实施

### 2.1 项 A：`src/utils/swUpdate.ts`（新）+ `src/components/SwUpdateNotice/index.vue`（新）

- `installSwUpdate(registerSW)` 是装配的**单一出口**：传 `immediate: true` 与 **`onNeedReload: markReady`**（只置 `ready` / `seq`，不刷新）；`onRegisteredSW` 存下 registration 供周期检查。
- `checkSwUpdate()`：注册未完成 ⇒ `false` 不发请求；`registration.update()` 失败（离线/5xx）⇒ `false` 不抛（后台尽力而为，DEV 留 warn）。
- `applySwUpdate()`：`window.location.reload()`，**只在用户点「立即刷新」时调用**；已登记进 `fullPageReload.guard.test.ts` 白名单（理由：动作语义本身是整页重载）。
- 组件：`visible = ready && seq > dismissedSeq`（「稍后」只压住本次激活，下一次发版必须重新提示）；周期检查经 **`useVisiblePolling`**（隐藏即停 / 可见补采 / 在途不叠加），间隔 `SW_UPDATE_CHECK_INTERVAL_MS = 30min`；`App.vue` 全局挂载（登录页也能看到）。
- i18n：`swUpdate.{title,desc,reload,later}` 中英同批（文案明确"未保存的修改会丢失"）。

### 2.2 项 B：`src/handler/ws_handler.rs`（测试模块）+ 文档

新增 3 条判据（生产码采集走 `common::prod_scan`，默认口径已剔注释、截 `#[cfg(test)]`、体量下限 300 文件 / 40k 行）：

1. `production_code_never_uses_the_unscoped_broadcast`：生产码里 `.broadcast(` 与 `ws_handler::broadcast(` 必须 0 处；唯一豁免是 `state.rs` 包装器转发行——登记成 `(文件, 行内 needle)` 而不是整文件豁免，**必须仍命中**（包装器被改写成别的实现 ⇒ 报撤销）。
2. `notice_pushes_stay_inside_the_tenant_boundary`：公告服务必须恰有 3 处 `broadcast_to_tenant`（发布/编辑/删除），且每处的租户参数来自 `tenant_id`（只把方法名改对、参数传 0 同样是跨租户面），并禁止公告推送回退到全局广播。
3. `unscoped_broadcast_lock_is_falsifiable`：合成双向——方法调用 / 带空格调用 / 直达模块函数必须抓到；`broadcast_to_tenant`、`broadcast_to_user`、`tokio::sync::broadcast::channel`、整行注释必须不误报（`.broadcast` 后看下一非空白字符是否为 `(`，否则 `_to_tenant` 会被子串吃掉）。

### 2.3 项 C：分片上传进度可见且诚实

- `src/api/upload.ts`：`uploadedCount++` 移入 `try` 成功分支——**只有服务端确认收下的片才计入**（失败片由续传轮补，不谎报）。
- `src/plugins/modal.ts`：`loading()` 返回实例；新增 `updateLoading(content)` 刷新**栈顶**实例文案（与 `closeLoading` 的 LIFO 同源；栈空静默跳过）。
- `src/components/FileUpload/index.vue`：分片路径传 `onProgress: (percent) => modal.updateLoading(t('fileUpload.uploadingProgress', { percent }))`。
- i18n：`fileUpload.uploadingProgress` 中英同批。

## 3. 判据与盘上变异

每条新判据都做了"改回缺陷形状 ⇒ 必须恰红自己那条 ⇒ 还原后逐字节一致"的盘上变异；后端还原按 Rust 配方（`cmp` 相同 + `touch` 到当下）。

| 变异 | 形状 | 结果 |
|---|---|---|
| A（前端） | `main.ts` 回退成裸 `registerSW({ immediate: true })` | `swUpdateWiring.guard` 恰红 2 条：未走单一出口 + 裸调用（`EXIT=1`） |
| B（前端） | `utils/swUpdate.ts` 删掉 `onNeedReload: markReady` | 恰红 1 条："必须传 onNeedReload，否则插件自己 reload" |
| C（前端） | `SwUpdateNotice` 删掉 `polling.start()` | 恰红组件轮询用例（`update` 从未被调用）；接线守卫保持绿（两层各管一件事） |
| D（前端） | 摘掉 `fullPageReload.guard` 里 `utils/swUpdate.ts` 的豁免 | 恰红 `未登记的整页刷新：[{"file":"utils/swUpdate.ts","line":90}]` |
| M1 | `uploadedCount++` 放回 `try` 外（失败片也计数） | 恰红 `expected 99 to be 66` |
| M2 | FileUpload 不再传 `onProgress` | 恰红进度接线用例（`chunkOpts.onProgress` 为 `undefined`） |
| M3 | `updateLoading` 改到 `loadingStack[0]` | 恰红"只改栈顶实例"用例；LIFO 关闭断言同步暴露 |
| F（后端） | 公告发布改走 `st.broadcast("notice", …)` | `production_code_never_uses_the_unscoped_broadcast` 与 `notice_pushes_stay_inside_the_tenant_boundary` 同红（同一缺陷的两个面），消息各自点名 |
| G（后端） | `state.rs` 包装器不再转发（`let _ = (msg_type, data);`） | **只**红"登记条目已腐化"（豁免 must-hit 腿独立成立） |
| H（后端） | 一处 `broadcast_to_tenant` 的租户参数写死 `0` | **只**红"租户参数必须取自公告行"（参数腿独立成立），其余 3 条测试绿 |

`swUpdateWiring.guard.test.ts` 的自检还包含：8 条合成违规逐条恰红一条（每条只破坏一件事）、注释与 HTML 注释不得冒充接线（文档里的字样是文档，不是调用）。

## 4. 验证（增量轮，最终字节）

| 项 | 读数 | 凭证 |
|---|---|---|
| 前端全量单测 | **178 文件 / 1796 例，EXIT=0**（34.59s）——**最终字节**（prettier 改写 5 个文件之后）；钩子前同数 29.78s | `/tmp/b117_vitest_postfmt.log`（权威轮）、`/tmp/b117_vitest_full3.log`（钩子前） |
| deep M96（SW 缓存边界） | **9✅ / ❌0 / 20.5s**，`state=activated / controller=true`，段首预检入口 `index-ClDN9Vge.js`；钩子前同数 9✅ / 16.7s（`index-2CkGYG5h.js`） | `/tmp/b117_deep96_postfmt2.log`（11:27:24–11:27:51Z）、`/tmp/b117_deep96.log`（11:06:39–11:07:01Z） |
| main 98/141（分片上传 + 文件页） | **16 / 16，❌0**，点击落地通道自证 OK（locator / page.click / handle.click 各 +1），clickfail 0 失败 / 0 未救回 / 0 形状（`main-clickfails.incremental.json`：`full=false / modulesPlanned=attempted=2 / envNetworkAbort=0 / methodsPatched=12=expected`）；钩子前同数 | `/tmp/b117_main_postfmt.log`（11:27:55–11:28:31Z，`index-ClDN9Vge.js`）、`/tmp/b117_main_subset.log`（`index-2CkGYG5h.js`） |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0 / `A11Y_EXIT=0`**，逐条 `PASS [` 行 560 = 汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`；钩子前同数 | `/tmp/b117_a11y_postfmt.log`（11:28:35–11:33:08Z，`index-ClDN9Vge.js`）、`/tmp/b117_a11y.log`（`index-2CkGYG5h.js`） |
| 嵌入产物 | 20 个文件（0 个 `.map`），入口 `static/js/index-ClDN9Vge.js` / 5,850,208 字节，构建 **11:26:58Z**（在 11:25:51Z 的格式化之后） | `npm run build:embedded` + `sync:embedded`；`/tmp/b117_freshness3.log` |
| 后端 | 重建 debug exe 并重启 `:8080`（PID 24100 / `target/debug/stepby-axum.exe`），`start-backend.mjs` 通过镜像身份核对 | `/tmp/b117_start.log` |
| 前端静态面 | **最终字节**上复跑：`vue-tsc --noEmit` **EXIT=0**；`eslint .` **EXIT=0** | `/tmp/b117_vuetsc_postfmt2.log`、`/tmp/b117_eslint_postfmt2.log` |
| 前端体积/依赖 | `check-perf-budget.mjs` **6/6 通过**（JS gzip 1704.8/1800KB、单 chunk 1704.8/1800KB、CSS 79.8/85KB、单图 126.4/140KB、字体 0/100KB、第三方跨域脚本 0）；`check-duplicate-deps.mjs` 无重复（68 个声明四段互不重叠） | `/tmp/b117_perfbudget2.log`（最终产物）、`/tmp/b117_deps.log` |
| Rust 静态面 | `cargo fmt --all -- --check` **EXIT=0**；`clippy -j 4 --all-targets -- -D warnings` **EXIT=0** | `/tmp/b117_fmt2.log`、`/tmp/b117_clippy.log` |
| Rust 形状锁族 | `docgate` **PASS**（57.9s）；`placeholderbg` / `cfgparity` / `cfgparitygate` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `rusthyg` **8 把 PASS** | `/tmp/b117_docgate.log`、`/tmp/b117_gates_rust.log` |
| Rust 全量 lib | `cargo test -j 4 --lib` **EXIT=0，1808 passed / 0 failed / 1 ignored**，176.62s；`--list` **1809** = 1808 + 1 条 `#[ignore]` 活库方言 smoke；`integration_tests::` 唯一名 **361**（不变，本批无集成用例）；本批 **+3 / 消失 0** = `handler::ws_handler::tests::{production_code_never_uses_the_unscoped_broadcast, notice_pushes_stay_inside_the_tenant_boundary, unscoped_broadcast_lock_is_falsifiable}` | `/tmp/b117_libtest_r2.log`（START 11:17:31Z / END 11:20:31Z） |
| 文档/静态门禁 | **11 把 PASS**（mdtable / headingsynth / heading / docnumsynth / docnum / recover / assertscan / flagdisc / nclaimsynth / nclaim / pcdisc），`PASS 11 / FAIL 0 / UNRUN 0`；本表与 §7 落定后整组跑一次（`_static6.log`），§7 补记行之后再跑一次（`_static7.log`）结论同 | `/tmp/b117_gates_static5.log`（§4/§7 落定轮）、`/tmp/b117_gates_static6.log`、`/tmp/b117_gates_static7.log`（最终字节上最后一跑）、`/tmp/b117_gates_static4.log`、`/tmp/b117_gates_static3.log`（前序定稿轮）、`/tmp/b117_gates_static.log` / `_static2.log`（更早轮） |
| 产物新鲜度 | `build-freshness.mjs` **EXIT=0**：`✅ 产物新鲜且服务即产物`（入口 `/static/js/index-ClDN9Vge.js` / 5,850,208 字节） | `/tmp/b117_freshness3.log`（最终字节）、`/tmp/b117_freshness2.log`（重建前 `index-2CkGYG5h.js`，作对照） |
| backendlog | **UNRUN（EXIT=2）**：窗口 11:00–11:40Z（覆盖本批全部浏览器流量 11:06–11:33Z）与最近全量轮（04:42–05:33Z）不相交；窗口内 **392** 条（INFO 386 / WARN 6，全文件 592 / 窗口外 200 不参与判定）/ WARN 扫描 6 / 已登记 6 / 未登记 0 / 非 tracing 0 / 允许表未命中 14（口径闸按设计跳过）/ 条件型豁免未触发但生产者仍在 6 / 整机停顿 0 | `/tmp/b117_backendlog2.log` |
| operlog | **UNRUN（EXIT=2）**：同一口径闸与同一窗口；窗口内 **26** 条操作 / 失败 2 / 已登记 2 / 未登记 0 / 允许表未命中 82（口径闸按设计跳过） | `/tmp/b117_operlog2.log` |

产物新鲜度同证分**两代产物**：钩子前后两个断面各自三处（deep / main / a11y）段首预检读到**同一枚入口 chunk**——钩子前 `index-2CkGYG5h.js` / 5,850,208 字节（11:06–11:12Z），格式化 + 重建后 `index-ClDN9Vge.js` / 5,850,208 字节（11:27–11:33Z），两代都判"新鲜且与服务一致"；独立 `build-freshness` 在最终字节上再证一次（`/tmp/b117_freshness3.log`）。两代 chunk 同字节数不构成"没重建"的推断——重建时刻（11:26:58Z）晚于 prettier 改写时刻（11:25:51Z），入口换名本身由 `__BUILD_TIME__` 与内容哈希共同决定（前言 ㉖/㊲）。

⚠ **本轮首跑作废（不进任何数字）**：`/tmp/b117_libtest_full.log` 那次 `cargo test -j 4 --lib` 期间本机 Docker Desktop 是停的 ⇒ Redis 不可达（`REDIS_TCP=DOWN`），105 条 `integration_tests::*` 全在同一个 Redis 连接守卫上失败、整轮没有 `test result` 行。启动 Docker 后 `docker exec stepby-redis redis-cli PING` 回 `PONG`（`REDIS_TCP=UP`），重跑才得到上表读数（1808/0/1）。判据：**同一批用例的失败数从 105 变 0，而代码在这两次之间一字未改**（只有文档改动）⇒ 失败由依赖缺位决定，不是产品缺陷；按前言 ㊵ 这是 UNRUN 的成因，但因为重跑拿到了干净断面，本行按"重跑读数"记，作废轮只作为事故记录保留。

## 5. 档位说明（为什么是增量轮）

- 未整跑 80 把电池：**未增删门禁**（仍 80 把），受影响的 `vitest` / `vuetsc` / `eslint` / `perf-budget` / 依赖重复 / 静态文档面已逐把实跑；`actgate` / `clickfail` / `endpcov` / `storm` 等依赖全量浏览器断面的判据留待下一次全量轮（本轮两路数据集都是 partial）。
- **后端这一批不是零改动**：`src/handler/ws_handler.rs` 的 `#[cfg(test)] mod tests` 加了 3 条锁、并改了两处 panic 归因文案 ⇒ `cargo test -j 4 --lib` **整跑**（1808 passed / 0 failed / 1 ignored）、`fmt` / `clippy` / `docgate` 全量复跑，`-p governance` 24 / `-p migration` 12 独立复跑。
- 未跑 main / deep 全量：改动面是 `App.vue` 全局挂载、`main.ts` SW 装配、上传进度接线、后端 `#[cfg(test)]` 锁。受影响链条分别由 **M96**（SW）、**F98/F141**（上传）、**a11y 全站**（App 级挂载）覆盖；公告/通知逻辑本批一字未动（b116 的 M25/M22 不重跑）。
- `backendlog` / `operlog` 的 UNRUN 是**口径闸的正确结局**（不是缺陷、也不是通过）：增量轮没有全量浏览器流量，允许表里那些 witness 结构上不可能出现；按前言 ㊱ 记 "本轮不作数"，不据此撤销任何登记。两把都用**覆盖本批全部浏览器流量的窗口**（11:00–11:40Z，实际流量 11:06–11:33Z）复跑过，读数见 §4 表——窗口放大后记录数从 227 → 392、操作 13 → 26，结论仍是 UNRUN。
- **提交前格式化按 ㊲ 走完整三步**：① 手跑钩子动作（`eslint --fix` + `prettier --write`，实测只改写 5 个文件：`src/api/upload.ts` / `upload.test.ts` / `components/FileUpload/chunkedProgress.test.ts` / `components/SwUpdateNotice/index.vue` / `utils/swUpdateWiring.guard.test.ts`，11:25:51Z）→ ② 重建嵌入产物（11:26:58Z，入口换名 `index-2CkGYG5h.js` → `index-ClDN9Vge.js`）并**在新产物上重跑**浏览器三路（deep M96 11:27Z / main 11:28Z / a11y 11:28–11:33Z）+ 前端全量与静态面（vitest 34.59s / vue-tsc / eslint）→ ③ 提交前后用树哈希作证（见 §7）。两代产物的入口 chunk 都是 5,850,208 字节，逐轮段首预检各自自证"新鲜且与服务一致"（换名不等于内容没变，见 ㉖/㊲ 的分辨法）。

## 6. 已知边界与未做

1. **SW 激活流程无法在本地单构建下端到端模拟**：`page.route` 拦不到 SW 脚本更新（Playwright 不拦截 Service Worker 自身请求），部署两套包又超出增量轮成本。判据取三层：模块单测（`onNeedReload` 只置信号、不刷新）、组件单测（点击 → `applySwUpdate`）、静态守卫（`main.ts` 不得回退裸 `registerSW`、`swUpdate.ts` 必须传 `onNeedReload`、整页刷新只有一处）；浏览器面由 M96 证明 SW 仍正常激活与接管。
2. **提示位置**：左下角固定卡片（移动端抬到 tabbar 之上）。CookieConsent 是底部居中的一次性横幅，两者理论上可同时出现（首次访问 + 已有旧 SW + 立刻发版），此时会短暂重叠；两者都可关闭，未额外做互斥。
3. **进度的语义是"服务端已确认收下的片数 / 总片数"**，不是字节级；断点续传轮会让进度在 66% 左右停留一段时间再跳到 99%，这是诚实读数（不是卡死）。
4. **`modal.updateLoading` 只作用于栈顶实例**：并发上传多文件时各自 `modal.loading` 会叠栈（既有行为），进度只刷新最近打开的那一个；要按文件分别显示进度需改为逐文件实例，属另立项。
5. **进程事故（已复原）**：本轮误把既有的 `src/plugins/modal.test.ts`（242 行 / 15 例）当成新文件覆盖，靠 `git show HEAD:<path>` 全量还原后把新用例追加成独立 describe（15 → 17）。教训写进 AGENTS 前言 ㊿(d)。

## 7. 收口

- **三仓提交**（按"`git write-tree` 写入提交信息 → 提交后 `HEAD^{tree}` 逐字符相同"作证）：
  - `stepby-axum` → `a839c283c3419599e16f571e0fe54e624c751290`，`HEAD^{tree}` = `c97349e3f989c423c54800ed32574372d57b6c61`（提交前 `write-tree` 同值）；
  - `stepby-vue` → `332aedd29055adee15ec58083022453da8fa71bc`，`HEAD^{tree}` = `6d95625d96fa1fab4653a802b220085799febe00`（提交前 `write-tree` 同值）；
  - 根仓 → `3bb37c1c2a2fcf3deed6c8742045b2c36843fc9d`，`HEAD^{tree}` = `9583b9bc2cb75e97e869f68185cc0bf8df004a6a`（提交前 `write-tree` 同值）。
- **pre-commit 钩子实测**：`stepby-vue` 的 lint-staged 两次运行（首次提交被 commitlint 以 `subject-case` 拒绝、改标题后成功）都跑了 `eslint --fix` + `prettier --write`，**暂存树哈希一字未变**（失败那次与成功那次 `git write-tree` 均为 `6d95625…`，与提交后 `HEAD^{tree}` 相同）⇒ 被测字节 = 提交字节；首轮标题被拒是**流程事故**（大小写规则命中 `SW` 缩写），只影响提交信息、不影响任何产物或判据，两次各留下一枚 lint-staged 备份（见下）。
- **悬挂提交审计**（`scripts/dangling_audit.py`，只读、`--branches --tags`）：提交后第一步判红 **2 枚新增**（`804084a` / `2ae7a20`，都是本轮 lint-staged 备份），逐枚定性——两枚 `^{tree}` 均等于 `332aedd` 的 `HEAD^{tree}` `6d95625…` 且 `git diff --name-only <sha> HEAD` 为 0 文件 ⇒ **结构上不可能携带未提交内容**；`git commit-tree` 依次并入 `refs/archive/lint-staged-backups`（`52a097aa` → `68eb6ffe`），`archived` 51 → **53 枚**逐枚 `rev-list` 核对，证据写进 `dispositions`（53 条）后 `--update-baseline` 走登记通道落盘，复跑三仓 **0 枚**、`✅ 无新增不可达提交`（`/tmp/b117_dang_post.log` → `_update.log` → `_final.log`）。
- 本批未做任何不可逆清理（`git gc --prune` 一律禁止）；根仓无 remote，三仓均**未 push**。
- **补记提交**：`c3facc8`（tree `f235e2e4341590284e79cb504763a9877d86c9aa`）= 本台账 §7 与 AGENTS 悬挂行、`dangling-audit-baseline.json`（archived 53 / dispositions 53）。⚠ 该提交信息里写的是 `tree=<TBD>`——我在同一条命令里边算树哈希边拼消息，占位符没被替换；**真实树哈希以"提交前 `git write-tree` = 提交后 `HEAD^{tree}` = `f235e2e4…`"为准**，教训与 ⑮ 同族（占位符也是"写了没生效"），处置记录在本行而不是改写历史。
- 运行态留存：`:8080` 仍由本轮重建的 `target/debug/stepby-axum.exe`（PID 24100）承载，后端日志 `stepby-axum/logs/b117_r1.log` 继续按日轮转。
