# 质量批次 b531 — 指定时区墙钟星期口径、存储 JSON 写与空前缀删除防护

- 日期：2026-12-16
- 起点：根 `736d942c0348357331dbd034fc74df699893a7b0` / 前端 `2cd70e949952344aa11cb13ecb1b4e8f45a3b9dc` / 后端 `76f98cadc4d4b78f37272a37b88c976b720f0ef2`（三仓 clean）
- 性质：前端通用时间格式化与浏览器存储通道的三处边界缺陷（跨时区星期错位、JSON 写入假成功/抛穿、空前缀删除误清全部键；P1/P2 正确性及数据安全）

## 1. 扫描取证

本轮聚焦前端通用纯函数与持久化通道，重读 `utils/stepby.ts`、`utils/webStorage.ts`、`utils/backupExport.ts`、`utils/reportBoard.ts`、`utils/recordingCommandScope.ts`、`utils/redirect.ts`、`utils/confirm.ts`、`utils/cookieConsent.ts`、`utils/persistResult.ts`、`utils/crossTab.ts`、`utils/opRecordingCapture.ts` 等文件，并横向检索全仓日期/时区渲染与 JSON 序列化调用面：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端 `utils/stepby.ts::formatZonedWallclock` | 目标时区的年月日时分秒来自 `Intl.formatToParts`，但星期几用 `new Date(guess).getDay()` 取的是浏览器本地日期；跨日期线时目标墙钟日期与本地日期不同，星期错一天。另 `hour12:false` 在部分引擎午夜输出 24 | 确认真实缺陷（P2）：全局时间过滤器传 `{a}` 时输出错误星期；午夜可能显示 `24:00:00` |
| 前端 `utils/webStorage.ts::setJSON` | 注释承诺“不抛；失败返回 false”，但 `JSON.stringify(value)` 在循环引用/BigInt 时直接抛出；对 `undefined`/函数/symbol 又返回 `undefined`，交给 `Storage.setItem` 强转成字符串 `"undefined"` 并返回成功，随后 `getJSON` 解析失败清脏键 | 确认真实缺陷（P1）：破坏存储唯一通道的不抛契约，并造成“写入成功”假象与旧值被覆盖/抹除 |
| 前端 `utils/webStorage.ts::removeByPrefix` | 空前缀 `''` 满足所有键的 `startsWith('')`，会删除同存储空间全部键（布局、锁屏签名、菜单与偏好等） | 确认真实缺陷（P2）：破坏性工具在前缀缺失/动态 pageKey 为空时变成全量清空，无任何告警 |
| 前端 `utils/backupExport.ts`、`utils/reportBoard.ts`、`utils/recordingCommandScope.ts`、`utils/redirect.ts`、`utils/confirm.ts`、`utils/cookieConsent.ts`、`utils/persistResult.ts`、`utils/crossTab.ts`、`utils/opRecordingCapture.ts` | 逐项复核截断格式、卡片校验、命令作用域、开放重定向、确认重入闸、同意状态双写、持久化结局、跨标签广播与录制采集开关 | 未发现新的确定缺陷，不改动 |
| 后端 | b530 已交付取消安全修复；本轮复核无新增确定缺陷 | 本轮后端零改动 |

## 2. 缺陷取证

- `formatZonedWallclock` 的契约是“按指定 IANA 时区解释墙钟并按该时区取分量渲染”，且作为全局模板过滤器暴露给任意 `pattern`。例如浏览器本地为 UTC+8 时，`America/Los_Angeles` 的墙钟 `2026-12-04 23:30:00` 对应绝对时刻 `2026-12-05T07:30:00Z`，本地日期是星期六；旧实现的 `{a}` 取本地 `getDay()` 输出星期六，而目标墙钟 2026-12-04 实际是星期五。`{y}-{m}-{d}` 与 `{a}` 拼在同一串时出现自相矛盾的日期/星期。
- `setJSON` 是 `cache.local/session.setJSON` 的底层唯一实现，全部持久化站点依赖它返回 `false` 而不是抛错。循环引用对象（如误传响应上下文/页面状态）或包含 `BigInt` 的数据会让 `JSON.stringify` 抛穿；`undefined` 被写入成 `"undefined"` 后 `getJSON` 立即按脏 JSON 删除该键，而写入方已经收到 `true` 并推进了内存镜像，刷新后数据丢失。旧键还会被直接覆盖。
- `removeByPrefix` 的调用方目前传入常量 `search-persist:`，但函数是通用导出入口；一旦动态页签键或空清理常量拼出空串，`startsWith('')` 命中全部键，登出清理会把无关的用户偏好、锁屏签名与布局设置一并删掉，且返回值只报告“删了很多条”没有拒绝路径。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 星期几继续用本地 `Date.getDay`，仅文档提示不要传 `{a}` | 不改代码，靠调用方约定 | 不采用：全局模板过滤器无法约束未来 pattern，且与函数自身“按目标时区分量渲染”契约矛盾 |
| B. 用目标时区 parts 的 y/m/d 构造 UTC 零点再 `getUTCDay`，并显式 `hourCycle: 'h23'`（采用） | 星期只由目标墙钟日期决定；小时固定 0..23 口径 | **采用**：不依赖浏览器本地时区，不改变自建 absolute 分支与既有 wallclock 输出，跨引擎午夜稳定为 00 |
| C. 整段改用 Luxo/Temporal/第三方时区库 | 引入新依赖重写 | 不采用：现有 Intl 反向求偏移已覆盖 DST 且零依赖，本缺陷只需修正星期来源 |
| D. `setJSON` 只包一层 try/catch，仍允许 `JSON.stringify` 返回 undefined | 捕获抛错，但直接传给 `setItem` | 不采用：undefined 仍会被存成合法字符串 `"undefined"` 并假成功，必须同时判序列化结果类型 |
| E. `setJSON` 序列化失败时先删旧键 | 失败回滚为“没有这个键” | 不采用：失败写入不应破坏旧值；保留旧键让下次恢复可用，符合 webStorage“不自动删别人键”的取向 |
| F. `removeByPrefix` 空前缀直接返回 0（采用） | 非空前缀才进入遍历与删除 | **采用**：空串没有可限定键族，拒绝删除是唯一安全的幂等行为；不影响现有常量调用与正常前缀清理 |
| G. `removeByPrefix` 空前缀抛错 | 让调用方感知错误 | 不采用：与通道“不抛”契约冲突，登出清理链不应因一次清理参数异常阻断；返回 0 可由调用方断言 |

## 4. 落地

### F1 指定时区墙钟星期与午夜小时（`stepby.ts`）

- `formatZonedWallclock` 将 `Intl.DateTimeFormat` 选项由 `hour12: false` 改为 `hourCycle: 'h23'`，避免部分引擎在午夜输出 24。
- 先取出目标时区的 `year/month/day`，用 `setUTCFullYear(year, month - 1, day)` 构造 UTC 日期并取 `getUTCDay()`，不再用绝对时刻的本地 `Date.getDay()`。
- `zonedWallclock.test.ts` 新增两条用例：mock 本地 `Date.prototype.getDay` 为周日，断言 `America/Los_Angeles` 的 2026-12-04 23:30 与 `Asia/Shanghai` 的 2026-12-04 00:30 均输出 `五`；断言午夜输出 `00` 而非 `24`。

### F2 存储 JSON 写序列化防护（`webStorage.ts`）

- `setJSON` 将 `JSON.stringify` 包在 try/catch 中，抛错时经 `warnOnce` 记录并返回 `false`，不触碰存储。
- 序列化结果为非字符串（`undefined`/函数/symbol）时同样返回 `false`，不再把 `"undefined"` 写入 Storage；调用方继续通过既有 `reportPersistWrite` 路径看到失败结局并保持内存镜像不变。
- `webStorage.test.ts` 新增故障用例：循环引用、`BigInt`、`undefined` 均返回 `false` 且不抛；预先写入的旧键值保持不变。

### F3 前缀删除防护（`webStorage.ts`）

- `removeByPrefix` 在访问存储前拒绝非字符串与空字符串前缀，返回 0；正常前缀行为不变。
- `webStorage.test.ts` 新增用例：已有键在 `removeByPrefix('')` 与 `removeByPrefix(undefined)` 后原样保留。

## 5. 验证

| 命令 | 结果 |
| ----------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 改动前基线 `npx vitest run src/utils/zonedWallclock.test.ts src/utils/webStorage.test.ts` | **2 files / 24 tests passed**（zonedWallclock 8、webStorage 16） |
| 变化面 `npx vitest run src/utils/zonedWallclock.test.ts src/utils/stepby.time.test.ts src/utils/stepby.test.ts src/utils/webStorage.test.ts src/utils/webStorage.guard.test.ts src/plugins/cache.test.ts src/utils/persistResult.test.ts` | **7 files / 155 tests passed**（stepby 32、stepby.time 45、webStorage 18、cache 24、zonedWallclock 10、webStorage.guard 9、persistResult 17） |
| 影响面 `npx vitest run src/utils/stepby.dictTree.test.ts src/utils/selectDictTagType.test.ts src/utils/templateUndefined.guard.test.ts src/utils/cookieConsent.test.ts src/utils/crossTab.test.ts src/utils/opRecordingCapture.test.ts src/utils/layoutSnapshot.test.ts src/store/modules/lock.test.ts src/store/modules/settings.test.ts` | **9 files / 159 tests passed**（crossTab 10、cookieConsent 17、selectDictTagType 15、stepby.dictTree 29、layoutSnapshot 10、opRecordingCapture 25、lock 12、settings 34、templateUndefined 7） |
| `npx eslint` 改动 4 文件 | EXIT=0 |
| `npx prettier --check` 改动 4 文件 | PASS，All matched files use Prettier code style |
| 前端提交钩子 lint-staged | PASS（eslint --fix、prettier --write） |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 指定时区日期/星期 | 全前端 `Intl.DateTimeFormat`、`.getDay()`、`hour12: false`、`hourCycle` 检索 | 生产码命中 `stepby.ts`、`views/monitor/job/index.vue::schedulerWallClockNow`、`utils/cronPreview.ts`、锁屏/工作台本地星期。`stepby.ts` 已修复；`job/index.vue` 对午夜 24 已用取模归一并只构造本地墙钟 Date（无星期计算），行为等价且保持原样；`cronPreview` 与锁屏/工作台使用本地日期，语义正确；`parseTime`/`formatDateValue` 的本地 `getDay` 是本地格式化契约，未改。 |
| JSON 写入通道 | 全前端 `JSON.stringify` 与 `setJSON` 调用面检索 | 持久化写入全部经 `cache.local/session.setJSON` → `webStorage.setJSON`，修复覆盖全部站点；直接 `JSON.stringify` 的 `store/modules/lock.ts`、`utils/crossTab.ts`、`utils/opRecordingCapture.ts`、`utils/cookieConsent.ts` 均只序列化模块内构造的固定字段对象（字符串/数字），不存在循环引用或 undefined 字段值风险；`request.ts` 仅用于请求去重键，不落存储。 |
| 前缀删除通道 | 全前端 `removeByPrefix` 调用面检索 | 唯一调用点 `composables/useSearchPersistence.ts` 传常量 `search-persist:`，现回收通道对空/非字符串前缀返回 0；未发现其他裸存储清理后门（webStorage.guard.test 9 项通过）。 |
| 存储降级行为 | `webStorage` 读写删、`getJSON`、`storageAvailable` 全部行为测试与 `cookieConsent`、`persistResult`、`lock`、`settings` 调用链 | 314 项变化面与影响面测试全部通过；存储不可用、配额满、脏 JSON、同意状态双写、锁屏签名与设置落盘口径均未回退。 |

## 7. 已知边界

- `formatZonedWallclock` 的 absolute 分支（含 `T`/`Z`/偏移的绝对时刻串）仍按既有测试契约交给 `parseTime` 按浏览器本地时区换算，本轮未改；修复仅作用于无时区墙钟串按指定 IANA 时区解释的路径。
- `{a}` 的文案仍走 `time.weekdays` 语言包，与 `parseTime` 共用同一份星期翻译；本轮只修正星期索引的日期来源。
- `setJSON` 现在对 `undefined`/函数/symbol 返回 `false` 而不写入；这是把“JSON 无该值”与真实失败统一到既有返回契约，旧数据不会被自动迁移。
- 接入极老且不支持 `hourCycle` 选项的运行时可能忽略该选项；仓库面向现代浏览器构建，且 `Intl.DateTimeFormat` 其他选项同样依赖 ES2020+ 运行时。
- 按约定本轮不跑全量测试；后端零改动，未运行 Rust 测试。

## 8. 提交、悬挂提交与 graphify

- 前端代码提交：`fb3e1d56d3a2684987e74c9f967fbb52c5c42441` `fix(frontend,b531): correct zoned weekday and harden storage JSON/prefix`（4 文件，+76/−8）；前端树 `0f0f19ff0b8b1702e50e51929b6b2d7857ee384e`。
- 后端代码提交：本轮零改动，仍为 `76f98cadc4d4b78f37272a37b88c976b720f0ef2`。
- 根仓文档首次提交：`f5398382477c9664bd16fadd16431d6872902559` `fix(b531): correct zoned weekday and harden storage JSON/prefix`（本台账 + `CHANGELOG.md` + 前端子模块指针，3 文件 +118/−1，树 `30c79b415cf69a4706e4a2cef5c2edad9a823551`）；本条回填实测值与悬挂基线后做第二次根仓文档提交。
- 文档门禁：写文档后首跑 `python scripts\\run-gates.py --only doc --log _b531_docgate1.log` **7 把全 PASS**（docgate 4.1s、dupdoc 0.8s、docdeltasynth 9.1s、docdelta 0.5s、metricsdoc 0.6s、docnumsynth 1.5s、docnum 0.2s，共 17s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段与基线后复跑仍 7/7 PASS 且 11 把守卫全部 EXIT=0。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **18/2722** 个扫描文件（AST 缓存 0/51），重建 **45114 nodes / 94444 edges / 1685 communities**（b530 为 45097 / 94415 / 1714）；422 个已保存标签，1685 个社区按 hub 重命名 250 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,094,023 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计发现 1 枚新增不可达提交 `ec67d55ff2bd825b4fc4f8423f57f699c4ee36ab`（前端 lint-staged 备份，两父为提交前 HEAD `2cd70e9` 与 index `f1ddf174`，树 `0f0f19ff0b8b1702e50e51929b6b2d7857ee384e`）；核对 `git rev-parse ec67d55^{tree}` 与提交后 `fb3e1d56^{tree}` 逐字符相同、`git diff --name-only ec67d55 fb3e1d56` 为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `dac157afd8c834654f5d851d409dd636d789d5a8` 与该枚为父生成归档包装 `71038e51220e5098a6c265f5571f1af81d817530`（tree=HEAD 树），前移前端 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证可达；基线 `dispositions` 补入该枚证据后运行 `python scripts\\dangling_audit.py --update-baseline`，前端归档段登记由 347 枚增至 348 枚；终态只读审计：根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/stepby.ts`
- 修改：`stepby-vue/src/utils/webStorage.ts`
- 修改：`stepby-vue/src/utils/webStorage.test.ts`
- 修改：`stepby-vue/src/utils/zonedWallclock.test.ts`
- 新增：`docs/optimization/quality-batch-531-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b531 lint-staged 备份 `ec67d55` 处置证据并更新归档基线）