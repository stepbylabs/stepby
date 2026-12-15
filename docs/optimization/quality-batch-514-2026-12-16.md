# 质量批次 b514 — 远程候选归一、移动卡片重评、电话与媒体边界、列宽键安全及重复在线事件

- 日期：2026-12-16
- 起点：根 `246654b` / 前端 `3e8dde6` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具、远程下拉、移动表格卡片与网络状态边界；后端零改动

## 1. 扫描取证

本轮延续 b513 后的共享工具与 composable 链路扫描，重点核对“页面配置/接口响应是否被原样信任”“一次性跳过标记是否会被永久粘住”“展示归一函数是否符合注释承诺”“协议/扩展名判据是否只做了子串或文件名片段匹配”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `composables/useRemoteOptions.ts` | `pageSize` 仅 `Math.min(Math.max(1, config.pageSize ?? 100), 100)`；`total` 只判 `typeof === 'number' && >= 0`；`res.rows` 未校验数组形状 | NaN/Infinity 配置会得到 NaN 发给后端；小数/越界值未取整；`total=Infinity/负数/小于行数` 与损坏响应会误导总数、截断与空候选展示 |
| `composables/useMobileTableCards.ts::scheduleInject` | 只采集 `.el-table:not(.no-mobile-cards)`，但 `injectLabelsIntoTable` 的注释明确写着“合并表头消失 → 重评时摘掉跳过标记” | 一旦某表因合并表头被挂 `no-mobile-cards`，后续列显隐/展开行变化让表头变普通时，采集面直接排除它，跳过标记永久粘住、普通表永远拿不到 `data-label` |
| `utils/phone.ts::normalizePhoneNumber` | 注释承诺“仅保留数字与开头的 `+` 号”，实现为 `raw.replace(/[^\d+]/g, '')` | 串中与重复的 `+` 全部保留（`138+0013`、`++86` 都原样通过归一），孤立 `+`/空白输入还能留下 `+`，与后端地区校验口径不一致 |
| `utils/validate.ts::isHttp` | 用 `indexOf('http://')`、`indexOf('https://')` 与区分大小写 `startsWith('//')` 判外链 | 串中嵌套 `foohttp://`、`javascript:...http://` 被误判为外链；大写 `HTTPS://` 反被判否，与 `isExternal`/`isAbsoluteUrl` 的锚定口径不一致 |
| `utils/validate.ts::verifyImageMagicBytes` | 扩展名用 `file.name.split('.').pop()`，文件名没有点时 `pop()` 直接得到整个文件名 | 无扩展名文件命名为 `png`、或隐藏文件 `.png` 会把文件名片段当扩展名，绕过“扩展名白名单 + magic bytes”的第一道门 |
| `utils/tableColumnPersist.ts::columnId` / `mergeColumnWidth` | 读入消毒 `sanitizeColumnWidths` 拒绝空/超长/原型危险键，但写入侧 `columnId` 只看长度，`mergeColumnWidth` 完全不校验 `id` | 编程式列若 `property` 为 `__proto__`/`constructor` 或超过 128 字符会进入持久化键表；`__proto__` 赋值还会命中原型 setter 而非写入自有键，行为与读入消毒不一致 |
| `composables/useNetworkStatus.ts::handleOnline` | 每次 `online` 事件都无条件置 `recovered=true` 并排 2.5s 提示 | 初始在线或恢复提示已结束后收到重复/迟到 `online` 事件，会误弹“网络已恢复”横幅 |

## 2. 缺陷取证

- `useRemoteOptions` 旧代码 `const pageSize = Math.min(Math.max(1, config.pageSize ?? SERVER_MAX_PAGE_SIZE), SERVER_MAX_PAGE_SIZE)`：`Math.max(1, NaN)` 为 NaN，`Math.min(NaN, 100)` 仍为 NaN；`10.9` 原样下发小数；`total` 的 `typeof declared === 'number' && declared >= 0` 会放行 `Infinity` 和负数偏小声明——当 `total=1` 而实际 `rows.length=2` 时 `truncated=false` 且总数显示 1，候选数自相矛盾；接口返回 `null` 时旧代码在 `res.rows` 处抛错落入失败，但 `rows` 为非数组字符串时 `options` 被赋成字符串，模板遍历会渲染出逐字符候选。
- `useMobileTableCards` 旧 `scheduleInject` 的采集选择器与 `injectLabelsIntoTable` 的重评能力互相打架：函数内部确实会 `classList.remove('no-mobile-cards')` 并继续注入，但外层从不再把已挂该类的表送进函数。于是“列显隐/展开行导致合并表头消失”后卡片标签永远不会恢复，`data-label` 缺失使移动端卡片只剩值没有字段名。b381 的测试手工直调 `injectLabelsIntoTable` 模拟重评，绕过了 `scheduleInject` 的真实入口，未暴露此闭环缺口。
- `normalizePhoneNumber` 的字符类取反 `[^\d+]` 把 `+` 当成每处都合法的字符；文档与 `isValidPhoneByRegion` 的地区解析都按 E.164“最多开头一个 +”理解。旧测试只测了正常格式，没有覆盖中间/重复 `+` 与纯符号输入。
- `isHttp` 的 `indexOf` 是子串判据；`isExternal` 已用锚定 `/^(https?:|mailto:|tel:|\/\/)/i`，`isAbsoluteUrl` 已用 `/^(https?:)?\/\//i`，唯 `isHttp` 保留了旧写法。`externalLink.guard` 的豁免说明也要求这些 helper 只在 `validate.ts` 内做统一判据。
- `verifyImageMagicBytes` 的 `split('.').pop()?.toLowerCase() || ''` 对 `photo.` 能正确得到空串，但对 `png` 这类无点文件名会得到 `'png'` 并命中白名单；与同文件 `photo.` 用例的“必须真有扩展名”语义不一致。
- `tableColumnPersist` 读侧 `sanitizeColumnWidths` 已按 128 长度与 `UNSAFE_RECORD_KEYS`（`__proto__`/`constructor`/`prototype`）拦截，但 `columnId` 只判长度、`mergeColumnWidth` 只判宽度；写入键表时 `merged['__proto__'] = 300` 在普通对象上不产生自有属性（甚至可能改变原型），但脏键已经造成列标识与持久化结果分叉。
- `useNetworkStatus` 的 `handleOnline` 没有记录此前是否离线；在线状态重复派发 `online` 事件（浏览器/测试桩/扩展均可）会重新亮出恢复横幅，向用户传达并未发生的断线恢复。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| A. 远程下拉只在调用点各自校验配置 | 每个页面先算 pageSize | 不采用：5 个生产调用点重复防御，且响应归一仍分散 |
| B. `useRemoteOptions` 入口统一归一 pageSize、校验响应形状、收口 total/truncated | 新增 `normalizePageSize`；空响应/非数组 rows 按失败进入 `loadError`；total 取有限非负整数且不小于实际行数 | **采用**：一处收口 5 个调用链路，坏响应不冒充空候选，Infinity/偏小 total 不再误导展示 |
| C. 移动卡片恢复旧选择器并在合并表消失时另写监听 | 单独追踪表头变化事件 | 不采用：MutationObserver 已监听 childList/characterData，额外监听重复且易漏；只需让 `scheduleInject` 重评全部 `.el-table`，幂等函数会自行摘标记 |
| D. 电话归一改写为“只保留首位之外的 +” | 简单替换 | **采用**并以 trim 后首字符判定；无数字返回空串，避免孤立 `+` |
| E. `isHttp` 改用锚定且大小写不敏感的协议正则 | 仅接受串首 `http(s)://` 或 `//` 起始 | **采用**：与 `isExternal`/`isAbsoluteUrl` 口径一致，保留既有 `//` 协议相对 URL 行为 |
| F. 图片扩展名要求最后一个点位于首位之后 | `lastIndexOf('.') > 0` 后切片 | **采用**：拒绝无扩展名与 `.png` 隐藏文件，不改变合法文件名大小写归一逻辑 |
| G. 列宽键统一走 `isSafeColumnKey` | 读、写、列标识三处共享同一判据 | **采用**：空/超长/原型危险键在读入、生成标识、合并写入三端口径一致 |
| H. 在线恢复提示只在“离线 → 在线”跃迁时展示 | 先读旧 `online` 再置 true，非跃迁直接返回 | **采用**：保住断网后恢复提示，消除重复 online 误报 |

## 4. 落地

### F1 `composables/useRemoteOptions.ts` 配置与响应归一

- 新增 `normalizePageSize`：非 number/NaN/Infinity 回落服务端上限 100，其余 `Math.floor` 后钳制到 `1..100`，再传给 `fetchPage`。
- `search` 校验响应：`null`/非对象与 `rows` 非空且非数组抛错进入既有失败链（清空候选、`loadError=true`、复位 loading）；`rows ?? []` 落地；`total` 只接受有限非负数并向下取整，非法值用实际行数，最终取 `Math.max(safeDeclared, rows.length)` 保证总数不小于实际行数，`truncated` 按该总数判。
- 测试新增 pageSize 七种配置归一、Infinity/负数/偏小 total、空响应与非数组 rows 三组用例。

### F2 `composables/useMobileTableCards.ts` 跳过表重评闭环

- `scheduleInject` 的 rAF 回调改为 `document.querySelectorAll('.el-table').forEach(injectLabelsIntoTable)`；已挂 `no-mobile-cards` 的表也会被重评，合并表头仍在时函数幂等加回类名，合并消失时摘类并注入 `data-label`。
- 测试把 rAF stub 改为可捕获队列 + `flushRaf()` 显式推进，新增“已挂 `no-mobile-cards` 的普通表在 `scheduleInject` 后摘标记并注入标签”用例；形状锁更新为要求覆盖全部 `.el-table` 且不得再出现排除选择器。

### F3 `utils/phone.ts` 电话归一

- `normalizePhoneNumber` 先 `trim`，取出所有数字后仅在原串（忽略前导空白）以 `+` 开头时补一个 `+`；纯空白、纯符号、无数字输入返回空串。
- 测试新增中间/重复 `+`、带前导空白、孤立 `+` 与纯空白用例；`isValidPhoneByRegion` 继续复用归一结果。

### F4 `utils/validate.ts` 外链与图片扩展名边界

- `isHttp` 改为 `/^(https?:\/\/|\/\/)/i.test(url)`，协议必须位于串首且大小写不敏感。
- `verifyImageMagicBytes` 用 `file.name.lastIndexOf('.')`，仅当 `dot > 0` 才截取 after-dot 扩展名；无扩展名、隐藏点文件、尾点文件都按空扩展名拒绝。
- 测试新增大写 HTTPS、串中嵌套 `http://`、`javascript:` 与相对跳转参数用例，以及无扩展名 `png` 与 `.png` 隐藏文件名用例。

### F5 `utils/tableColumnPersist.ts` 列宽键安全

- 抽出 `isSafeColumnKey`：必须是长度 1..128 且不在 `UNSAFE_RECORD_KEYS` 的字符串；`sanitizeColumnWidths`、`mergeColumnWidth`、`columnId` 三处统一复用。
- `columnId` 的 `property` 非法（空/超长/原型危险键）时回落合法 `label`，两者皆非法返回 null；`mergeColumnWidth` 对非法 id 原样返回浅拷贝且不改原型。
- 测试新增危险键/超长键回落、`__proto__` 合并后仍为自有普通键表且原型不变、空/超长 id 不写入用例。

### F6 `composables/useNetworkStatus.ts` 重复在线事件

- `handleOnline` 先保存 `wasOffline = !online.value`，置 `online=true` 后仅当此前确实离线才亮 `recovered=true` 并排隐藏定时器；仍保留重复事件时清理旧定时器的行为。
- 测试新增“初始在线/恢复提示消失后收到重复 online 不显示恢复”用例。

### F7 判据

- 核心变化面 + 直接守卫 11 个测试文件 **180 tests passed**（useRemoteOptions 14、useMobileTableCards 9、phone 13、phone.error 1、phonePattern.guard 4、validate 71、externalLink.guard 5、tableColumnPersist 32、userPrefs 18、useNetworkStatus 6、pageSizeLimit.guard 7）。
- 间接影响面 6 文件 **35 tests passed**（remoteMethodDebounce.guard 1、useMobileFilter 7、routeParamNumber.guard 8、crossTabWiring.guard 4、loadBeforeWrite.guard 11、uploadGuard.guard 4）。
- 合计 **17 files / 215 tests passed**；整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 核心变化面 + 直接守卫（11 文件） | **180 tests passed** |
| 间接影响面（6 文件） | **35 tests passed**（共 **17 files / 215 tests passed**） |
| 定向 `vue-tsc`（phone/validate/tableColumnPersist/userPrefs 源测 + global.d.ts） | PASS（临时 `_tsconfig_b514.json` 跑完已删除，不入库；composable 由 ESLint 与完整 `vite build` 覆盖） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 12 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，23.39s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.2/480KB、首屏 CSS 36.6/40KB、全部 JS 1908.9/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 远程候选源 | `useRemoteOptions<...>(` 生产调用 | 5 处：`monitor/alert/index.vue`（2 个）、`system/flow/index.vue`、`system/message/template/index.vue`、`system/report/sub/index.vue`，全部走同一 composable，配置/响应归一自动覆盖；`pageSizeLimit.guard` 与 `remoteMethodDebounce.guard` 全绿 |
| 电话归一 | `normalizePhoneNumber(` 生产调用 | `phone.ts::isValidPhoneByRegion` 内部、`UserFormDialog.vue`、`profile/userInfo.vue` 三处同源；后两处保存前清洗直接受益于首位 `+` 口径 |
| 外链与图片校验 | `isHttp(` / `verifyImageMagicBytes(` 生产调用 | `verifyImageMagicBytes` 生产调用 4 处：`Editor/index.vue` 两处、`ImageUpload/index.vue`、`profile/userAvatar.vue`，共享判据全部受益；`uploadGuard.guard` 4 tests 全绿；`externalLink.guard` 豁免活性仍绿 |
| 列宽持久化 | `mergeColumnWidth(` / `columnId(` 生产调用 | 仅 `StepTable/index.vue` 使用两函数（列定义与拖拽结束写入），读入消毒与写入键安全现在共用 `isSafeColumnKey`；`userPrefs.test` 18 tests 全绿 |
| 移动卡片注入 | `scheduleInject(` / `useMobileTableCards(` | 仅 `useMobileTableCards.ts` 内部 observer 与 `layout/index.vue` 开关注册；采集面改为全部 `.el-table` 后覆盖所有表格，不再有被标记排除的死角 |
| 网络状态 | `useNetworkStatus(` 生产调用 | 仅 `components/NetworkStatusBanner/index.vue` 一处，修复直接覆盖全站网络横幅；`crossTabWiring.guard` 绿灯 |

## 7. 已知边界

- `useRemoteOptions` 将 `rows` 为 `null`/缺省视为合法空候选（沿用 `rows ?? []` 契约），仅对“有值但不是数组”和空响应按失败处理；`total` 小数按向下取整，后端实际计数应为整数。
- `useMobileTableCards` 每次 DOM 变化都会重评全部 `.el-table`（含已挂跳过类的表），函数幂等且只改属性/类名不触发 childList/characterData 观察器；大量表格页面会有轻微额外遍历成本，换取跳过标记不再永久粘住。
- `normalizePhoneNumber` 不再净化字符串中间的 `+` 为保留符号，而是丢弃后按数字拼接；分机号等非数字后缀仍按原逻辑被丢弃，地区校验规则本身未改。
- `isHttp` 仍把协议相对 `//` 视为真（既有测试契约）；`verifyImageMagicBytes` 仍要求扩展名在点后且点不在首位，`.png` 这类隐藏文件按无扩展名处理。
- `tableColumnPersist` 对历史已存脏键仍由 `sanitizeColumnWidths` 在读入时丢弃；`mergeColumnWidth` 只保护新写入 id，不会主动清洗调用方传入的 `pageWidths`（正常链路来自已消毒存档）。
- `useNetworkStatus` 仅展示一次在线跃迁的恢复提示；若浏览器真正离线但从未派发 `offline` 事件，仍按浏览器事件模型视为在线，不在本轮引入主动探测。
- 整仓 `npm run typecheck` 仍受当前 Windows 会话既有 OOM 环境限制；本轮以独立 utils 定向 `vue-tsc`、12 文件 ESLint、完整 `vite build` 与相关守卫覆盖。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、5 处远程候选调用链、电话/图片上传链路、StepTable 列宽与移动卡片、网络横幅及相关守卫。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`3fec51e6dcbd528d32e6c768629d92dc302b636a` `fix(frontend,b514): harden remote options, mobile cards, phone, validation and network edges`（12 文件，+174/−23）。
- 根仓首次提交：`bd89270610b4a30d328ed6c1411ec4e6fd5032ba` `docs(b514): record remote options, mobile cards, validation and network batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `3fec51e`）；本段 graphify 实测值回填后再做一次根仓文档提交。
- 后端零改动，`459c3ace132fba44defda9434161cfa2659eee22` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `4df7947127f62693642ab3d837518822e034b4fd`（树 `8a72034c8b5b68264be43440daaaa487fb341b34` 与最终提交 `3fec51e` 逐字节相同，`git diff HEAD 4df7947` 为空）；已造归档 wrapper `ae6fbde586971874b2a27aed4fa794fa7ab6c0be`（父提交为旧 wrapper `bd09fe2c421f985da7a538b0a016525130318dc7` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记后执行 `--update-baseline`。只读 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **337 枚**（b513 为 336），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手写文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0；回填本段后复跑仍全绿。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **26/2702** 个扫描文件，重建 **44662 nodes / 93841 edges / 1662 communities**（b513 为 44637 / 93752 / 1686）；443 个已保存标签，251 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 2 个新增测试文件（`phone.test.ts`、`tableColumnPersist.test.ts`）未产出符号；`graphify-out/graph.json` **49,601,643 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useRemoteOptions.ts`
- 修改：`stepby-vue/src/composables/useRemoteOptions.test.ts`
- 修改：`stepby-vue/src/composables/useMobileTableCards.ts`
- 修改：`stepby-vue/src/composables/useMobileTableCards.test.ts`
- 修改：`stepby-vue/src/utils/phone.ts`
- 修改：`stepby-vue/src/utils/phone.test.ts`
- 修改：`stepby-vue/src/utils/validate.ts`
- 修改：`stepby-vue/src/utils/validate.test.ts`
- 修改：`stepby-vue/src/utils/tableColumnPersist.ts`
- 修改：`stepby-vue/src/utils/tableColumnPersist.test.ts`
- 修改：`stepby-vue/src/composables/useNetworkStatus.ts`
- 修改：`stepby-vue/src/composables/useNetworkStatus.test.ts`
- 新增：`docs/optimization/quality-batch-514-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`