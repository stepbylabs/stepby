# 质量批次 b126（2026-10-29）——成功/失败结局必须由真实结果决定

> 档位：**增量轮**（全量轮为 b130；本轮只跑本批产生变化的判据 + 影响面 + 收口静态/数据面）。
> 主题：五处缺陷的共同形状是**结局与事实脱钩**——存储/网络失败被写成"成功"，或失败被吞成"静默"。
> 后端两处（SSO 吊销、在线会话时间口径）、前端三处（reactive 克隆、WebAuthn 失败分类、本地记录写失败）。

## 1. 立项（先量后写）

### 1.1 吊销令牌的失败被 `.ok()` 吞掉 ⇒ RFC 7009 的 200 也可以是假的

`stepby-axum/src/service/sso_service.rs::revoke_token` 原先用 `let _ = store.del(&keys).await;`
清理访问令牌绑定与在线会话，索引 `set_rem` 同样忽略结果。RFC 7009 要求**无论令牌是否存在都返回 200**
（防枚举），但那条 200 的含义是"我处理了这次请求"，不是"存储写成功了"：Redis 抖动时绑定仍在、
令牌仍然可用，而调用方（登出、管理员强制下线、令牌轮换）收到 200 ⇒ 用户以为自己已经登出。

这一条与 b125 的下载通道同族：**协议规定的"恒成功"不得覆盖"这次真的没做成"**。

### 1.2 在线会话时间字段有两个时区口径

`stepby-axum/src/handler/monitor_online_handler.rs` 的降级路径（Redis 不可用、改读 `sys_logininfor`）
与主路径（读会话存储）都把 `login_time` 转成毫秒，但两者来源不同：`sys_logininfor.login_time` 是
**UTC naive**（`and_utc()` 才是正确解释），而会话里的 `login_time` 是**本地墙钟字符串**（`%Y-%m-%d %H:%M:%S`，
由 `chrono::Local` 产出）。降级路径原先复用同一个转换函数 ⇒ 同一次登录在两条路径上相差整个时区偏移
（本机 UTC+8 ⇒ 8 小时）。症状只在 Redis 宕机时出现，正是**故障态显示错误**——最不该出错的时刻。

### 1.3 `structuredClone` 撞上 Vue reactive Proxy

`stepby-vue/src/views/tool/gen/editTable.vue` 的 `syncTableInfo` 用 `structuredClone(info.value)` 深拷贝表配置，
而 `info` 是 `ref`，`.value` 是被 reactive 包裹的 Proxy ⇒ 结构化克隆算法对 Proxy 抛 `DataCloneError`。
外层 `catch` 只 `console.error` ⇒ **点"配置"按钮后弹窗根本不出现，界面没有任何提示**（b110 的
"模板变量残留导致整页卸载"是另一种表现，共同的判据是"用户看到的是静默"）。

### 1.4 WebAuthn 的非取消失败被当成"用户取消"

`stepby-vue/src/utils/webauthn.ts` 只有 `isUserCancelled`（NotAllowedError / AbortError）一个判据，
而两个入口（`views/login.vue`、`views/system/user/profile/passkeys.vue`）把**所有**异常都当作用户取消静默返回；
`if (!options) return` 与 `if (!credential) return` 也是裸 return。后果：浏览器不支持、源不匹配
（`SecurityError`）、凭据已被其他设备注册（`InvalidStateError`）都表现为"点了没反应"。
这与 b111 的剪贴板、b112 的全屏/通知同族——**浏览器能力是"会抛错的通道"，失败必须有可归因的结局**。

### 1.5 本地存储写失败仍提示"清空成功"

`stepby-vue/src/plugins/cache.ts` 的 `set` / `setJSON` 丢弃了 `webStorage` 的布尔结果（b89 收口时
`webStorage.setItem` 就会在配额满/隐私模式下返回 `false`），而 `useMenuFavorites` / `useRecentViews`
的 `clear*` 是"先清内存再写存储"，入口再无条件 `ElMessage.success`。配额满时用户看到"清空成功"，
**刷新后记录全部回来**——比"没清空"更坏，因为用户已经据此做出了判断。

## 2. 实施

### 2.1 后端：吊销失败必须上抛，索引失败只降级

- 新增 `TokenRevokeOps`（`async_trait`，`del` / `set_rem` 两条）并 `impl for dyn SharedStore`。
  抽出它的唯一理由是**可测**：生产传 `store.as_ref()`，测试传 `RecordingRevokeOps`
  （能构造"删失败但索引正常"这类真实存储不会配合的断面）。
- 新增 `purge_token<S: TokenRevokeOps + ?Sized>(...)`：先删绑定 + 在线会话两键，**失败 ⇒
  `OidcError::new("server_error", tr!("error.common.cache_failed"))`**（handler 映射 500）；
  再删索引，失败只 `tracing::warn!`——绑定已删 ⇒ 令牌已不可用，悬空索引成员由全量吊销自愈。
  这两个方向的差别是**语义**而非风格：前者失败 ⇒ 令牌仍可用（必须报错），后者失败 ⇒ 只多一条垃圾成员。
- `revoke_token` 的 AT / RT 两个分支都改走 `purge_token(...).await?`（RT 分支没有在线会话键）。

### 2.2 后端：两个时间口径分开

- 新增 `logininfor_time_millis(dt: NaiveDateTime) -> i64`（`dt.and_utc().timestamp_millis()`）与
  `session_login_time_millis(raw: &str) -> i64`（`NaiveDateTime::parse_from_str("%Y-%m-%d %H:%M:%S")`
  + `and_local_timezone(Local)`，不可解析 ⇒ 0）。
- 降级路径改用前者，主路径改用后者，并把"两处时间不同源"写进注释。

### 2.3 前端：reactive 克隆走单一实现

- 新增 `src/utils/clone.ts::clonePlain<T>(value: T): T` = `structuredClone(toRaw(value))`，
  模块头写明三件事：Proxy 必抛 `DataCloneError`；只解顶层（本项目需要深拷贝的数据都是 JSON 型）；
  不适用于含函数/Map/类的对象。
- `editTable.vue` 改用它，外层 `catch` 补 `modal.msgError(t('common.failed'))`。

### 2.4 前端：WebAuthn 失败四分类

- `classifyWebauthnFailure(error): 'cancelled' | 'unsupported' | 'invalid' | 'unknown'`：
  `NotSupportedError` / `SecurityError` ⇒ unsupported；`InvalidStateError` / `DataError` ⇒ invalid；
  `TypeError` ⇒ invalid；其余 DOMException 与非 DOM 异常 ⇒ unknown（交给拦截器统一提示）。
- 两个入口：缺 `options` ⇒ `common.passkeyInvalid`；缺 `credential` ⇒ `common.passkeyNoCredential`；
  catch 按 kind 提示（unknown 仍交给拦截器，避免同一次失败两条提示）。
- i18n 新增 `common.passkeyUnsupported` / `passkeyInvalid` / `passkeyNoCredential`（zh/en 同键）。

### 2.5 前端：清空的结局由存储写入决定

- `plugins/cache.ts` 的 `set` / `setJSON` 返回 `boolean`（`remove` 保持 `void`，删除幂等）。
- `useMenuFavorites`：`saveFavorites` 返回 boolean；`addFavorite` / `removeFavorite` / `clearFavorites`
  **先写后改内存**，写失败返回 `false` 且内存不动；`useRecentViews` 的 `clearRecentViews` /
  `removeRecentView` 同理（`recordVisit` 保持 `void`——写失败只影响下次启动，不打扰用户）。
- 两个入口按返回值分流：工作台 `clearRecent` / `clearFav`、Navbar 的 `__clear__`
  ⇒ 失败走 `common.clearFailed`（"清空失败：本地存储不可用或已满，数据未被删除"）。

## 3. 盘上变异（每条只红自己那条腿，还原后逐字节相同）

### 3.1 后端（A–D）

| 编号 | 变异 | 期望转红 | 实测 |
| --- | --- | --- | --- |
| A | `purge_token` 的 `del` 失败改回 `.ok()` 吞掉 | `revoke_purge_reports_error_when_binding_delete_fails` | 1 failed / 3 passed（`/tmp/b126_sso_mutA.log`） |
| B | 分支里 `purge_token(...).await?` 改成 `let _ = …` | 形状锁 `revoke_token_wires_both_branches_into_purge` | **第一版判据未红**（4 passed，`/tmp/b126_sso_mutB.log`）⇒ 判据加强后 B2 恰红 1 条（`/tmp/b126_sso_mutB2.log`） |
| C | 主路径改回 `and_utc()`、降级改回本地解释 | 三条时间判据 | 3 failed / 1 passed（`/tmp/b126_online_mutC.log`） |
| D | 降级路径改回"按本地解释 UTC 值" | `fallback_path_uses_utc_conversion` | 1 failed / 3 passed（`/tmp/b126_online_mutD.log`） |

**B 的自我订正**：第一版形状锁只数 `purge_token(` 的出现次数，而 `let _ = purge_token(...).await;`
里同样含有这个串 ⇒ 变异体照常绿。改成"每个 `purge_token(` 到下一个 `;` 的片段必须含 `?`"
（并要求该片段不含 `let _: Result<`）之后，B2 恰红。**这与 b125 §3 的"变异刀口要落在落地块上"同族**：
反查型判据的 needle 必须覆盖"用了它的返回值"，不能只覆盖"提到过它"。

### 3.2 前端单测（E–G）

| 编号 | 变异 | 期望转红 | 实测 |
| --- | --- | --- | --- |
| E1 | `editTable.vue` 改回裸 `structuredClone(info.value)` | clone 的接线用例 | 1 failed / 3 passed（`/tmp/b126_clone_mutE1.log`） |
| E2 | `clonePlain` 改回 `structuredClone(value)` | reactive / ref 两条 | 2 failed / 2 passed（`/tmp/b126_clone_mutE2.log`） |
| F1 | 两个入口去掉 `classifyWebauthnFailure(` | 接线用例 | 1 failed / 22 passed（`/tmp/b126_webauthn_mutF1.log`） |
| F2 | 分类器把 `unsupported` 分支改回 `unknown` | unsupported 用例 | 1 failed / 22 passed（`/tmp/b126_webauthn_mutF2.log`） |
| G1 | `clearFavorites` 改回"先清内存再写" | 写失败不得显示已清空 | 1 failed / 15 passed（`/tmp/b126_fav_mutG1.log`） |
| G3 | 两个入口改回无条件 `ElMessage.success` | 接线用例 | 1 failed / 15 passed（`/tmp/b126_fav_mutG3.log`） |

### 3.3 浏览器级 F150（H1–H2，需重建产物）

F150 的注入方式是**真实通道**：覆盖 `Storage.prototype.setItem`，只让 `recent-views-*` 抛
`QuotaExceededError`（其它键照常写，不污染引导状态），退出前还原并在 finally 里兜底。

| 编号 | 变异 | 期望转红 | 实测 |
| --- | --- | --- | --- |
| H1 | `clearRecent` 改回 `recent.clearRecentViews(); ElMessage.success(...)`（修复前形状） | ③ 无"清空失败"提示；④ 出现成功提示 | ③④ 红，⑤⑥⑦ 绿（`/tmp/b126_mutA_f150b.log`） |
| H2 | `clearRecentViews` 改回"先清内存再写" | ⑤ 列表被错误清空；⑦ 对照组按钮已禁用 | ⑤⑦ 红，③④ 绿（`/tmp/b126_mutB_f150b.log`） |

**H1 第一次跑出的是判据自己的洞**：③ 红而 ④ 绿（`success=0`），因为 ④ 是在"轮询错误提示最多 3.6 秒"之后
才读成功 toast，而 EP 的 `.el-message` 3 秒自消 ⇒ 那条成功提示早消失了。这正是 b125 ⑤ 立过的纪律
（toast 类判据必须**累积采样**），我在新判据里只对 ③ 做了采样、对 ④ 用了事后读。改成两类 toast
同时累积采样（第一拍 error 出现后再多采 600ms 覆盖同拍成功提示）之后，H1 稳定红 ③④。

F150 另外两处**判据自身的时序错误**（都由实测暴露，不是推理）：
① ⑦ 在成功提示出现后立刻 `count()` `.recent-item`，而列表外层是 `<Transition name="fade">` 的 out-in 切换，
离场动画期间旧 DOM 仍在（实测 150ms 时读到 1 条）⇒ 改成轮询到 `items === 0`；
② H2 变异下按钮变 `disabled`，`click()` 直接超时 5s 并被 catch 记成一句看不懂的失败 ⇒
改成先 `isEnabled()` 探测并**点名根因**（"按钮已禁用（内存列表在失败时被清空）"）。

## 4. 最终字节上的权威读数

先跑提交前钩子要做的同等动作（`eslint --fix` + `prettier --write`，本轮 17 个改动文件）：
`prettier` 只改写 **1 个** —— `tests/e2e/main.mjs`（3039ms），`src/**` 全部 `(unchanged)`
⇒ **产物无需重建**（`tests/` 不进包），入口仍是 `index-Cs51KBsA.js` / **161,886 字节**；
改写后复跑 F150 同数 8/8。下列判据读同一枚入口：

- **后端 `cargo test -j 4 --lib` = 1816 passed / 0 failed / 1 ignored（150.96s）**
  （`/tmp/b126_libtest.log`；`--list` 含 1 条 `#[ignore]` 活库方言 smoke）。
  相对 b125 的 1808：**+8 / 消失 0** = SSO 吊销 4 条 + 在线会话时间 4 条。
- **`cargo clippy --all-targets -- -D warnings` EXIT=0**（`/tmp/b126_clippy.log`）、
  **`cargo fmt --all -- --check` EXIT=0**、**`docgate` PASS 97.7s**。
- **vitest 200 文件 / 1949 例 EXIT=0**（33.94s，`/tmp/b126_vitest_auth.log`；
  `Test Files 200 passed` / `Tests 1949 passed` 由 runner 给）。
  相对 b125 的 199/1934：**+1 文件 / +15 例** = 新增 `clone.test.ts` 4 例 + `useMenuFavorites.test.ts`
  净 +4（3 条失败链路 + 1 条接线）+ `useRecentViews.test.ts` +2 + `webauthn.test.ts` +5
  （4 类归因 + 两入口接线）。
- **`vue-tsc --noEmit` EXIT=0** / **`eslint .` EXIT=0**。
- **perf-budget 10/10**：首屏 JS **432.1 / 480KB(gzip)**、首屏 CSS 34.9 / 40、全部 JS **1876.6 / 1950**、
  单 chunk 258.4 / 300、全部 CSS 111.6 / 120、单图 126.4 / 140、字体 0 / 100、第三方脚本 0 / 0、
  设计器图标哨兵 0、布局树哨兵 0（`/tmp/b126_perf.log`）。相对 b125 的 432 **+0.1KB**。
- **`deps:check` 无重复**（`/tmp/b126_deps.log`）。
- **main 受影响 6 功能 = 46/46、❌0**（`/tmp/b126_main_subset.log`，入口 `index-Cs51KBsA.js` /
  161,886 字节，段首预检"新鲜且与服务一致"）：F0 1 + F12 6 + F13 2 + F148 3 + **F150 7** + F33 16 + F36 11。
- **F150 单跑 8/8（+F0 = 8/8）EXIT=0**（`/tmp/b126_f150_final.log`）：① 前置条目与按钮可用 ·
  ② 二次确认 · ③ 写失败提示"清空失败" · ④ 无成功提示 · ⑤ 列表不清空 · ⑥ 桩已还原 ·
  ⑦ 对照组真清空（`items 1→0`）。
- **deep 定点 3 模块 = 52✅ / ❌0**（同一枚入口）：`M5` 工作台 **27✅ / 22.7s**（`/tmp/b126_deep_m5.log`）、
  `M22` 通知中心与命令面板 **16✅ / 21.8s**（`/tmp/b126_deep_m22.log`）、
  `M36` 页签管理 **9✅ / 25.4s**（`/tmp/b126_deep_m36.log`）。
- **a11y 全站 = 56 路由 / PASS 560 / FAIL 0 / EXIT=0**（08:20:31–08:25:07Z，`/tmp/b126_a11y.log`，
  与 main 子集读同一枚入口；逐条 560 行 == 汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`）。
  Navbar 在工作台/收藏链路上被改动且**每条路由都渲染它** ⇒ 按纪律全站复跑，而非按"可访问名没变"推断。
- **静态与文档面**：第一轮 15 把里 14 PASS + `assertscan` **FAIL（+2 处 catch-true）**——
  两处都是我新写的 `clearBtn.isDisabled().catch(() => true)`，语义是"取不到就算禁用"（fail-closed），
  但字面正是扫描器要禁的形状 ⇒ 改成 `isEnabled().catch(() => false)`（语义不变、可证伪），
  复跑 0 处。**没有加豁免、没有改扫描器**。最终 15 项 PASS（`mdtable` / `headingsynth` / `heading` /
  `docnumsynth` / `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` /
  `freshsynth` / `perfbudgetsynth` / `perfbudget` / `tsexport`，`/tmp/b126_gates_static.log`）。
  后端静态面 8 把 PASS（`fmt` / `docgate` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` /
  `rusthyg` / `tenant`，`/tmp/b126_gates_backend.log`）。
- **`testdata` PASS**（`/tmp/b126_gates_data.log` 首轮为 UNRUN：浏览器套件刚停、库内最近一条 `oper_log` 写入距今不足 2 分钟 ⇒ 时序前置闸按纪律拒绝判据；等库静默后复跑 **PASS 2 / FAIL 0 / UNRUN 0**）。**这一条不是"重试到绿"**：判据拒绝的是"证不了没人在写库"的快照，两次跑的是同一份代码与同一份库。
- **`backendlog` / `operlog` = 诚实 UNRUN（EXIT=2）**：增量轮没有全量浏览器断面，
  两把都要求显式 `--since`（不得退化成"不设限"），留待 b130 全量轮（`/tmp/b126_gates_logs.log`）。

## 5. 边界与负结论

- **RFC 7009 的"恒 200"没有被推翻**：令牌不存在、令牌类型不支持、令牌已过期仍然 200；
  只有"存储写失败导致令牌仍然可用"这一种情况变成 500。判据是**这次请求到底做成没做成**，
  不是"令牌合不合法"——后者恰恰不能靠状态码泄露。
- **索引删除失败仍然只 WARN**：绑定已删 ⇒ 令牌不可用（安全目标已达成），悬空成员由
  `revoke_all_for_user` 自愈。把它也变成 500 会让"成功登出"在索引脏时反复失败，收益为负。
- **`clonePlain` 只解顶层**：本项目需要深拷贝的对象都是 JSON 型数据（表配置）；`toRaw` 之后
  `structuredClone` 能正确处理嵌套的普通对象/数组。含函数、Map、类的对象不适用——写在模块头。
- **WebAuthn 的 `unknown` 仍交给拦截器**：入口只在 cancelled 时静默、在 unsupported / invalid 时
  给具体文案；`unknown` 不重复提示（同一次失败两条 toast 会让人以为是两个问题）。
- **`removeRecentView` 的 `false` 目前没有消费点**（工作台只接了 `clearRecentViews`）。
  这不是遗漏：单条记录移除的入口在"最近访问"行内菜单里，失败时保留记录本身已经是安全方向；
  要不要加提示属产品取舍，登记为 N-126-A，不在本批扩面。
- **`cache.local.remove` 保持 `void`**：删除是幂等的，"目标态已达成"不需要返回值。

## 6. 待处置

- **N-126-A（观察）**：`removeRecentView()` 的 `false` 暂无消费点（见 §5）。要么接一个行内提示，
  要么把返回值收回——两者都涉及产品取舍，登记。
- **N-126-B（留人工裁定）**：本批 lint-staged 备份的归档与清理见 §7；清理不可逆，不在本批执行。
- **N-126-C（观察）**：`useMenuFavorites.test.ts` 的失败链路用 `vi.spyOn(Storage.prototype, 'setItem')`
  注入，而浏览器级只有 F150 覆盖了"最近访问"这一侧；"收藏"一侧的浏览器级判据仍缺（工作台与 Navbar
  两个入口的单测接线已钉住）。补一条 F151 属另立批次。

## 7. 提交与悬挂

- **`stepby-axum`：`1399070`**（`fix(security)`，两文件 **+348 −36**）。无钩子（`core.hooksPath` 为空、
  `.git/hooks` 无非 sample 文件）；提交后 `git write-tree` = `HEAD^{tree}` =
  `f38394193d7fbeac4349322bc7ae4c47e837061f`，工作树 0 项改动。
- **`stepby-vue`：`707c18f`**（`fix(frontend)`，**17 文件 +496 −53**，含两个新文件 `utils/clone.ts` /
  `clone.test.ts`）。提交前 `git write-tree` = **`4bf0284d194ee4f1320113c8bb58fc97e41722dc`**，
  提交后 `HEAD^{tree}` **同一枚**（钩子一字未改；格式化动作在提交之前已手工跑过，
  `prettier` 只改写 `tests/e2e/main.mjs`，`src/**` 全部 `(unchanged)` ⇒ 产物仍是
  `index-Cs51KBsA.js` / 161,886 字节，改写后复跑 F150 同数 8/8）。
- **根仓：`97da5dc`**（本台账 + AGENTS（新前言 59 + 六行基线）+ TESTING + `current-baselines.json` +
  两个 gitlink，**6 文件 +256 −16**）；无钩子，提交前 `git write-tree` = 提交后 `HEAD^{tree}` =
  `2e5d9181bff4642d4de9af8052a7482f12b0877a`。其后的补记提交只动本台账正文（补记提交哈希与悬挂记录），
  **不改变任何被引用的判据与数字**。
- **悬挂提交**：本轮 `stepby-vue` 的 lint-staged 生成备份
  **`5cedd3e8fe18910553ac2c9a5c56fc8b219de041`**（提交 `707c18f` 时，16:34:39），其
  `^{tree}` = **`4bf0284d194ee4f1320113c8bb58fc97e41722dc`** —— 与提交前 `git write-tree` 及提交后
  `HEAD^{tree}` **逐字符相同**，`git diff --name-only 5cedd3e HEAD` 文件数 **0**
  ⇒ 结构上未携带任何未提交内容（b89 §19 那条"树哈希成立则分级回查退化成一次哈希比对"）。
  `git commit-tree HEAD^{tree} -p 48c7dcad1dd569421c4eb162287d8cb1a480c220 -p 5cedd3e` 生成新归档 tip
  **`31cb4a1871eec181decf06e10b03eadac5771dc8`**，`refs/archive/lint-staged-backups` 前移，
  `archived` **61 → 62 枚**逐枚 `rev-list` 核对；证据写进 `dispositions`（62 → 63 条）后
  `--update-baseline` 走登记通道落盘（工具先打「归档事实待登记：stepby-vue 1 枚 ⇒ 由 archived 段的自动并集写入」），
  复跑三仓审计 **0 枚新增**、`✅ 无新增不可达提交`（`/tmp/b126_dang_update.log`、`/tmp/b126_dang_final.log`）。
  仍剩的 1 枚 `b4cf85f` 是已登记的归档提交；**清理不可逆、处置留人工裁定**（N-126-B）。

### 7.1 补记（第二次提交的文档补记与第二枚备份）

- **`stepby-vue` 补记：`a336c2b`**（`docs(e2e)`，`tests/e2e/RUN-RECIPE.md` **+31**，新增 §3.123
  "结局类浏览器判据的三条实测陷阱"）。提交前 `git write-tree` = 提交后 `HEAD^{tree}` =
  `85dd6cd8300a36ef3a0effebcc6756f8663a5feb`（钩子一字未改）。
- **第二枚 lint-staged 备份 `fdfe59e655eb241f292aed6814ce6a87a6e2d66a`**（16:36:49，来自这次补记提交）：
  其 `^{tree}` = `85dd6cd8…` **与提交后 `HEAD^{tree}` 逐字符相同**，`git diff --name-only fdfe59e HEAD`
  文件数 **0**（与 `707c18f` 的 1 个文件差异正是那次补记的 `RUN-RECIPE.md`，已落地）
  ⇒ 结构上未携带任何未提交内容。归档为 tip **`3b51c74a0ab6ca60599a7b53388cf259f8637b96`**
  （父 `31cb4a18` + 本备份），`archived` **62 → 63 枚**，`dispositions` **63 → 64 条**；
  `--update-baseline` 落盘后复跑 **0 枚新增**、`✅ 无新增不可达提交`（`/tmp/b126_dang_final2.log`）。
- **根仓补记二**：本段文字 + `stepby-vue` gitlink 前移到 `a336c2b` + 悬挂基线。
- **观察项（不是本批引入，未处置）**：`stepby-vue/stepby-vue/` 嵌套目录仍在（被 gitignore），
  删除属破坏性动作，留人工裁定；本批未动它，也未让任何判据读它。

## 8. 状态

**收口**（五项修复完成；盘上变异 12 条各自只红自己那条腿，还原后逐字节相同；最终字节上
libtest 1816/0/1、vitest 200/1949、vue-tsc/eslint EXIT=0、perf-budget 10/10、main 子集 46/46、
F150 8/8、deep 定点 52✅、a11y 560/0、静态面 23 项 PASS）。
