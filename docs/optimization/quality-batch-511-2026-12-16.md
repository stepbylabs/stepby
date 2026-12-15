# 质量批次 b511 — 定时器墙钟与并发保险、认证失败归因及一次性凭据消费

- 日期：2026-12-16
- 起点：根 `2e572c5` / 前端 `9ae1a9d` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具/composable 的并发计时语义、WebAuthn 失败分类、OAuth 一次性 handoff 消费与指标缺失渲染；后端零改动

## 1. 扫描取证

本轮继续沿着 b510 留下的未覆盖共享工具与 composable 扫描，重点核对“计时是否按墙钟而非 tick 数”“并发条目是否互相误伤”“失败结局是否会被静默吞掉”“一次性凭据是否确认消费”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------- |
| `utils/progress.ts` | 仅在 `counter === 1` 时排一个 35s 全局保险；到期直接把 `counter = 0` | 首请求 35s 到点会把 20s 才发出的第二个在途请求一并“完成”，进度条中途消失；反过来首请求 34s 时加入的新请求 1s 后即被误杀 |
| `composables/useRetryAfterLock.ts` | 每秒 `remaining.value -= 1`，与 `deadline` 无关 | 后台标签页 `setInterval` 被节流到分钟级时，服务端已解禁而按钮继续多锁几十秒；同时该文件在轮询守卫白名单里的理由写明“剩余秒数必须按墙钟走”，实现已与理由分叉 |
| `utils/webauthn.ts` | `isUserCancelled` 与 `classifyWebauthnFailure` 依赖 `instanceof DOMException`；`InvalidCharacterError` 未列入 invalid | 跨 realm 或部分 WebView 抛出的 error-like 对象漏判取消；options 中坏 base64url 让 `atob` 抛 `InvalidCharacterError`，分类落入 unknown 后登录页/通行密钥页按“拦截器已提示”处理，结果零提示 |
| `utils/oauth.ts` + `utils/webStorage.ts` | `takePendingHandoff` 先读后删但不检查删除是否成功；`removeItem` 返回 void；`removeByPrefix` 中途抛错仍返回全部匹配数 | 存储策略让删除抛错或静默忽略时，handoff 已返回却在 sessionStorage 残留，下次登录可被再次消费；前缀批量删除失败时把未尝试的键也算作已删 |
| `utils/apiField.ts::formatMetric` | 仅判 `value === null` | 响应缺键时 `undefined` 被渲染成字符串 `"undefined"`，与同文件 `requireField` 对 null/undefined 统一的缺口径不一致 |
| `composables/visiblePolling.guard.test.ts`（预先存在） | 自排期 `setTimeout` 白名单为空，b510 的 `apiCache.scheduleExpiry` 与本轮 `progress.armSafetyTimer` 均被扫为未登记 | 跨批次守卫红灯（b510 收口未跑这把守卫）；两者都是纯本地生命周期计时，不是网络轮询，需按守卫设计登记自足理由 |

## 2. 缺陷取证

- `progress.ts` 旧实现只在 `counter === 1` 分支建定时器；回调固定 `counter = 0` 并 `NProgress.done()`。并发请求下，第二发既没有自己的保险，又会被第一发的到期误杀；随后第二发的 `doneProgress()` 继续在 0 上调用 `done()`，状态机与实际在途数量脱钩。
- `useRetryAfterLock.ts` 旧 interval 回调 `remaining.value -= 1`，若浏览器把后台 interval 合并为一次 delayed tick，锁定读数只减 1，按钮与文案将持续超过 `Retry-After` 承诺；`visiblePolling.guard` 的豁免理由（“纯本地秒表…必须按墙钟走”）已经给出了正确语义。
- `webauthn.ts` 的 `isUserCancelled` 先要求 `error instanceof DOMException`，`classifyWebauthnFailure` 对 `DOMException` 的内部 `name` 分派也只覆盖 NotSupported/Security/InvalidState/DataError；`atob` 对非法 base64url 抛 `InvalidCharacterError`（DOMException 子类）后落 `unknown`，而 `login.vue::handleWebauthnLogin` 对 unknown 明确假定“由 request 拦截器展示”，本地解码抛错从不经过拦截器。
- `oauth.ts::takePendingHandoff` 的无条件返回使“是否真的删除”不可知；`webStorage.removeItem` 捕获异常后仅告警，调用方拿到值后会触发 `bindOauth(handoff)` 并把一次性凭据留在会话存储里，同一标签页后续登录重复提交。`removeByPrefix` 的 catch 返回 `matched.length`，与实际已删除数量不一致。
- `apiField.ts::formatMetric(undefined)` 返回 `'undefined'`；监控/看板在字段缺键时会把缺失显示为一段假文本。
- `visiblePolling.guard.test.ts` 的 `SELF_TIMERS` 为空表，而 `apiCache.ts`（b510 超长 TTL 分片续排）与 `progress.ts`（本轮逐条保险续排）均命中同名自排期判据，全量守卫合跑时红灯。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------- | --------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| A. 进度条继续全局 counter + 单一 35s 保险，改为重置定时器 | 每次 start 都清掉旧保险并重排 35s | 不采用：老的漏调 done 请求会被后续 start 无限续命；且新请求仍可能被旧请求的到期连带清零 |
| B. 进度条按 start 顺序登记到期时刻队列，逐条到期清理 | 每条登记 `Date.now() + 35000`，只给最早一条排定时器；到期只摘除已到期条目，队列清空才 done；done 消耗一条并重排下一条 | **采用**：既不误杀较新的在途请求，也让漏调 done 的残留按各自期限退出；保留现有“无待完成时调用 done 仍幂等”语义 |
| C. Retry-After 继续每秒减一，额外监听 visibilitychange 补算 | 仅在回到前台时修正读数 | 不采用：只覆盖切回前台的时点，后台 throttled timer 的漂移仍在；直接以墙钟截止时刻求剩余秒数覆盖所有 tick |
| D. Retry-After 以 `deadlineMs = Date.now() + seconds*1000` 计算 | 每拍 `ceil((deadline - now) / 1000)`，`<= 0` 清定时器归零；上限仍钳 86400 | **采用**：节流、漂移和多次设置同一把尺，原有假时钟用例保持通过 |
| E. WebAuthn 错误改用 name 字段与 `InvalidCharacterError` 归类 | 抽出安全的 `errorNameOf`（仅对象且 name 为字符串），取消/不支持/invalid 均按 name 判定；`InvalidCharacterError`/`EncodingError`/TypeError 归 invalid | **采用**：跨 realm 与 error-like 对象同样识别，坏 challenge 不再落入静默 unknown；字符串本身仍不算取消 |
| F. OAuth handoff 删除失败时仍返回，只在调用方重试删除 | 保留旧路径 | 不采用：一次性凭据已交出后无法保证不重复消费 |
| G. `removeItem` 返回是否确认删除；`takePendingHandoff` 要求删除成功且回读为空才交出 | 删除抛错/存储不可用返回 false；handoff 删除后再读一次兜底静默忽略 | **采用**：一次性消费闭环，失败时 fail-closed 返回 null；`removeByPrefix` 同步改为只计实际成功删除的条目 |
| H. `formatMetric` 将 null/undefined 统一映射为 `-` | 签名扩展为 `number \| null \| undefined` | **采用**：与 `requireField` 的缺失口径一致，0 与负数不受影响 |
| I. 自排期 setTimeout 守卫登记两个本地计时点 | 在 `SELF_TIMERS` 写明缓存过期清理与进度条保险各自为何不能改走网络轮询器 | **采用**：按守卫既定豁免机制登记自足理由并保留命中校验，修复 b510 遗留的守卫红灯 |

## 4. 落地

### F1 `utils/progress.ts` 逐条到期保险

- 用 `pendingDeadlines: number[]` 替换全局 `counter`；`startProgress` 首次入队时 `NProgress.start()`，每次登记 `Date.now() + 35000` 并保持升序；`doneProgress` 消耗队列首条，仅在队列清空时 `NProgress.done()` 并清定时器，否则重排到剩余最早到期时刻。
- `armSafetyTimer` 只给最早到期条目排定时器；回调清理全部已到期条目，仍有剩余则续排；极端时基抖动提前醒来时继续按剩余时长重排，不空转。
- 测试新增“较早请求到期不误杀较晚在途请求”“先发请求完成后续排到剩余条目到期”两组假时钟用例；原有 35s 强制归零与重启用例保持通过。

### F2 `composables/useRetryAfterLock.ts` 墙钟截止

- 新增 `deadlineMs` 与 `syncRemaining`：每次 interval tick 以 `Math.ceil((deadlineMs - Date.now()) / 1000)` 重算剩余秒数，剩 0 或负数时清定时器并归零；`startSeconds` 以 `Date.now() + clamped * 1000` 设置截止并沿用 86400 上限。
- 作用域销毁只清定时器并把 deadline 置零，保持原有“销毁后不再写 ref”的单测语义；`stop()` 同时归零读数。
- 测试新增后台墙钟跳过 6 秒后一拍归零、以及跳过 3 秒后剩余按墙钟算为 6 而非旧值减一的对照。

### F3 `utils/webauthn.ts` 失败归因

- 新增 `errorNameOf`，只读取对象的字符串 `name`；`isUserCancelled` 按 `NotAllowedError`/`AbortError` 判定，不再依赖 `instanceof DOMException`。
- `classifyWebauthnFailure` 按 name 分派 unsupported（NotSupportedError/SecurityError）、invalid（InvalidStateError/DataError/InvalidCharacterError/EncodingError/TypeError），其余 unknown；`TypeError` 同时兼容 `instanceof` 与对象 name。
- 测试新增 error-like 对象识别取消/unsupported/TypeError、`InvalidCharacterError` 归类，以及 `toRequestOptions` 收到非法 base64url 后分类为 invalid 的端到端判据。

### F4 `utils/webStorage.ts` + `utils/oauth.ts` 一次性消费

- `removeItem` 返回 boolean：存储不可用或删除抛错返回 false，键不存在仍返回 true（幂等）。
- `removeByPrefix` 只在实际删除成功后累加计数，中途抛错返回已删条数而不是全部匹配数。
- `takePendingHandoff` 要求 `removeItem` 返回 true 且回读为 null 才返回 handoff；删除失败或被静默忽略时返回 null，保留原值待后续重试而非重复交出。
- 新增 `oauth.test.ts` 覆盖正常一次性消费、无值、删除抛错、删除静默忽略四种路径；`webStorage.test.ts` 补充返回布尔值与部分失败计数用例。

### F5 `utils/apiField.ts::formatMetric`

- 签名扩为 `number | null | undefined`，null/undefined 均返回 `-`；测试补 `undefined` 判据。

### F6 `composables/visiblePolling.guard.test.ts`（预先存在问题）

- 在 `SELF_TIMERS` 登记 `utils/apiCache.ts`（缓存 TTL 过期与超长分片续排）与 `utils/progress.ts`（逐条进度保险），两条理由逐条自足；更新表注释说明只收纯本地生命周期计时。
- 重新运行守卫：真实树同名自排期 2 处、豁免 2 条，无未登记站点、无失效豁免。

### F7 判据

- 核心变化面 6 个文件 **75 tests passed**（progress 9、useRetryAfterLock 15、webauthn 26、apiField 5、oauth 4、webStorage 16）。
- 变化面 + 守卫 + 持久化/i18n 影响面合跑 15 个文件 **189 tests passed**；另有认证/限流/重试链路 7 个文件 **56 tests passed**（request.retryAfter、retryAfterNotice、retry、passkeysRace、oauthYnSemantics.guard、useSessionTimeout、login.totp）。
- 整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 核心工具测试（6 文件） | **75 tests passed**（progress 9、useRetryAfterLock 15、webauthn 26、apiField 5、oauth 4、webStorage 16） |
| 变化面 + 影响面合跑（15 文件） | **189 tests passed**（含 visiblePolling.guard、webStorage.guard、persistResult.guard、persistResult、cache、i18n index/lazyLocale、login.captcha、useMenuFavorites） |
| 认证/重试链路影响面（7 文件） | **56 tests passed**（request.retryAfter 7、retryAfterNotice 2、request.retry 16、passkeysRace 1、oauthYnSemantics.guard 4、useSessionTimeout 22、login.totp 4） |
| 定向 `vue-tsc`（13 个改动 TS/判据文件） | PASS（临时 tsconfig 纳入改动文件与 `src/types/global.d.ts`，跑完已删除，不入库） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 13 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，22.70s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438/480KB、首屏 CSS 36.6/40KB、全部 JS 1908.3/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| 秒表/倒计时递减 | `remaining.value -=` / `setInterval(` | 仅 `useRetryAfterLock` 按拍递减，已改墙钟；`useSessionTimeout` 每次检查按 `lastActivity` 墙钟差判断，无同病；`views/lock.vue` 每秒展示当前墙钟 `new Date()`，不累计递减 |
| 全局并发保险 | `counter++` / `clearTimeout` / `setTimeout` | `progress.ts` 是唯一“多 start 共用一个全局保险”的模块，已改到期队列；`apiCache` 与 `visibility` 等定时器各有明确单实例用途，未发现同类误杀 |
| DOMException 判定 | `instanceof DOMException` | 生产码仅 `webauthn.ts` 一处，已改 name 判定；`requestAbort.ts` 早已按 `name === 'AbortError'` 结构判定，无需变更 |
| 存储删除结果 | `removeItem(` / `removeByPrefix(` | `webStorage.ts` 返回布尔值后，`plugins/cache.ts::remove` 与各调用点继续按幂等语义忽略返回值，无契约破坏；`oauth.ts` 为唯一依赖删除确认的一次性消费方，已接入；`removeByPrefix` 计数已修正 |
| 可空指标渲染 | `formatMetric(` / `UNKNOWN_METRIC` | 生产调用点在监控看板；签名扩展 undefined 后所有调用点直接获益，`requireField` 现有 null/undefined 判据未受影响的同文件口径统一 |
| 自排期守卫 | `SELF_TIMERS` / 扫描输出 | `apiCache.ts` 与 `progress.ts` 均登记自足理由并验证命中；其余 36 个含 setTimeout 文件无新增同名自排期命中 |

## 7. 已知边界

- 进度条保险按每个 `startProgress` 的登记顺序消耗；无 token 的 API 无法把某个 `doneProgress` 精确绑定到某次 start，因此队列始终按最早登记项出队，但到期清理逐条独立，不会因某个漏调 done 误伤较新请求。
- `useRetryAfterLock` 的 86400 秒上限与非法值拒绝逻辑保持不变；`syncRemaining` 依赖系统墙钟，若用户手动大幅回调系统时间，锁定读数会相应顺延，这是墙钟语义的自然结果。
- WebAuthn 取消判定改为 name 后，任何带 `name === 'NotAllowedError'` 或 `'AbortError'` 的对象都被视为取消；这正是浏览器标准错误命名，字符串或空对象仍不算取消。
- `takePendingHandoff` 删除失败时 fail-closed 返回 null，原 handoff 若未被策略清除可能留在 sessionStorage，但不会在本次被交出；下次登录会再次尝试读取与删除。
- `removeByPrefix` 在中途失败时只返回本次已成功删除的数量，已尝试但存储静默忽略的键无法由标准 Storage API 检出，与 `removeItem` 同一边界。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制，本轮以定向 `vue-tsc` + 构建覆盖类型。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、共享工具消费者、守卫、认证/重试链路与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`1bd81aaffcdd08c957722e9646f29b707c292129` `fix(frontend,b511): harden timer deadlines, auth handoff and failure attribution`。
- 根仓提交：`09ff3ea docs(b511): record timer, auth attribution and storage batch`（本台账 + `CHANGELOG.md` +
  `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `1bd81aa`）；本段 graphify 实测值回填后
  二次根仓提交本台账。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `f563822b8c022640cc90aac650767ebca6d30f62`（树 `df1cd6e6e508f1c508a05c925837f062bd10491d` 与最终提交
  `1bd81aa` 逐字节相同）；已造归档 wrapper `879fe70c634c73bfc2204fee8f684906101de388`（父提交为旧 wrapper `ce2e269` 与本备份）
  接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记证据后执行
  `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，
  合计 **41 枚**；归档引用逐枚覆盖 **334 枚**（b510 为 333），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、
  metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、
  doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、
  doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）
  全部 EXIT=0。
- graphify：提交后执行 `graphify update .`，增量重提取 **27/2698** 个扫描文件，重建
  **44588 nodes / 93621 edges / 1684 communities**（b510 为 44561 / 93544 / 1653）；
  448 个已保存标签，253 个社区按 hub 重命名；warning 仍为 2 个 `.sql` 缺 `tree_sitter_sql`，
  另有 2 个代码文件无符号提示（`stepby-vue/src/utils/apiField.test.ts`、
  `stepby-vue/src/utils/oauth.test.ts`）；`graphify-out/graph.json` 49,508,068 bytes，
  产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useRetryAfterLock.ts`
- 修改：`stepby-vue/src/composables/useRetryAfterLock.test.ts`
- 修改：`stepby-vue/src/composables/visiblePolling.guard.test.ts`
- 修改：`stepby-vue/src/utils/apiField.ts`
- 修改：`stepby-vue/src/utils/apiField.test.ts`
- 修改：`stepby-vue/src/utils/oauth.ts`
- 新增：`stepby-vue/src/utils/oauth.test.ts`
- 修改：`stepby-vue/src/utils/progress.ts`
- 修改：`stepby-vue/src/utils/progress.test.ts`
- 修改：`stepby-vue/src/utils/webStorage.ts`
- 修改：`stepby-vue/src/utils/webStorage.test.ts`
- 修改：`stepby-vue/src/utils/webauthn.ts`
- 修改：`stepby-vue/src/utils/webauthn.test.ts`
- 新增：`docs/optimization/quality-batch-511-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`