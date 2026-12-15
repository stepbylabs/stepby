# 质量批次 b509 — 密码复杂度前后端对齐与工具边界加固

- 日期：2026-12-16
- 起点：根 `8c6ab18` / 前端 `a7089d9` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具判定、密码策略一致性与异步边界加固；后端零改动

## 1. 扫描取证

本轮继续检查共享纯函数工具、表单守卫与跨端约定，重点核对前端判定是否真实反映后端/浏览器结果：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `utils/passwordRule.ts` | 后端 `pwd_chrtype` 固定返回 `argon2`，前端三套表单规则按 `rules['0']` 只查非法字符与长度 | 与后端 `validate_password_complexity` 的“必须同时含 ASCII 字母与数字”分叉，纯字母/纯数字先过前端再被后端 400 |
| `utils/validate.ts::verifyImageMagicBytes` | 扩展名只查全局白名单，magic 只按 `allowedTypes` 比对 | `a.jpg` 放 PNG 内容且 `allowedTypes=['png']` 会被放行；扩展名、允许类型与真实内容三者不一致 |
| `utils/validate.ts::readFileHeader` | 只挂 `onload`/`onerror`，未处理 `onabort` 与同步抛错 | 中止或 `FileReader` 构造/读取异常时 Promise 可能悬空或拒绝，违背“绝不抛”的校验入口契约 |
| `utils/clipboard.ts::legacyCopy` | `createElement` / `appendChild` 在 `try` 之外 | body 缺失或挂载抛错会 reject，违背“降级绝不抛错”的注释承诺 |
| `utils/cookieConsent.ts::writeConsentState` | `document.cookie` 赋值未抛错就把 `ok` 置 true | 浏览器静默拒绝 cookie 且 localStorage 写入失败时形成假成功，用户选择下次仍重弹 |
| `utils/menuQuery.ts::parseMenuQuery` | number 只判 `typeof`，对象值原样 cast 返回 | `1e999` 解析成 Infinity 进入 query；JSON 自带 own `__proto__`/`constructor` 键未按查询键纪律剔除 |
| `utils/cronPreview.ts::nextFireTimes` | `count=NaN` 时比较永不成立；`from=Invalid Date` 返回 `[]`；`count=Infinity` 枚举 5 年全部匹配点 | 外部参数可造成无界循环/内存膨胀，或把非法参照时间误判成“无触发” |
| `utils/validate.ts::isHttp` | 非锚定 `indexOf('http://')` 与 `startsWith('//')` | 经比对属于已登记契约：`externalLink.guard` 登记单一事实源，`HeaderSearch` 有 `/proxy/http://...` 旧式前缀对照用例；改锚定会破坏现有链路，本轮不采用 |

## 2. 缺陷取证

- 后端 `sys_user_service.rs` 的新增用户、重置密码、个人改密以及 `auth_service.rs` 相关路径均调用
  `validate_password_complexity`，明确要求密码同时包含 ASCII 字母和数字；前端
  `passwordRule.ts` 的四套校验（默认、个人中心、注册、prompt）中，仅注册固定走 `rules['3']`，
  其余因 `pwdChrtype` 实际值为 `argon2` 回落 `rules['0']`，只校验长度和非法字符。
- `verifyImageMagicBytes` 旧实现先检查全局扩展名白名单，再按 `allowedTypes` 匹配 magic：
  当调用方只允许 `png` 时，文件名为 `a.jpg`、内容为 PNG 仍返回 true；且 `allowedTypes`
  未做大小写、前导点与 `jpg`/`jpeg` 别名归一，合法调用会误拒。
- `legacyCopy` 在 `document.body` 为空或 `appendChild` 抛错时直接拒绝，没有机会进入 `finally`，
  与同文件“绝不抛错”契约冲突。
- `writeConsentState` 旧实现只要给 `document.cookie` 赋值的语句不抛异常就置 `ok = true`；
  localStorage 抛配额错误时，如果 cookie 被浏览器静默忽略，函数仍返回 true。
- `parseMenuQuery` 使用 `Object.values(obj)` 校验值但直接把原对象 cast 成 `LocationQueryRaw`；
  JSON.parse 的 `"__proto__"` 是 own 数据属性，可携带进查询对象；`1e999` 会变成 Infinity。
- `nextFireTimes` 的 `count = NaN` 让 `result.length >= NaN` 恒为 false，在 5 年窗口里按秒枚举
  全部匹配点；`from` 为 Invalid Date 时 `start.getFullYear()` 为 NaN，循环直接跳过并返回 `[]`。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------ | ------------------------------------------------------------ | ------------------------------------------------------------------------------ |
| A. 仅保留后端密码复杂度校验 | 前端继续只查长度/非法字符，等接口 400 提示 | 不采用：用户先看到表单通过再被服务端拒绝，前后端规则不一致且增加无效请求 |
| B. 前端增加第四条复杂度规则并统一四套规则；黑名单仍由后端权威 | 每条规则数组追加 `lettersAndDigits` 校验，显式导入 Vue API | **采用**：镜像稳定的“字母+数字”结构下限，避免复制易漂移的弱口令黑名单 |
| C. 前端复制后端整份弱口令黑名单 | 维护两份黑名单交叉校验 | 不采用：黑名单是安全策略且更新频繁，跨仓复制会形成第二事实源 |
| D. `verifyImageMagicBytes` 只看 magic 不看扩展名 | 放宽扩展名检查 | 不采用：扩展名白名单是既有契约，允许上传任意扩展名会破坏上传入口提示 |
| E. 扩展名、allowedTypes、magic 三者 canonical 一致，并加固 FileReader | 归一 jpg/jpeg/大小写/前导点，先校验扩展名在允许集合，再按扩展名校验 magic | **采用**：不合法组合（`.jpg` 装 PNG）被拒绝，合法别名正常放行，读取失败回落 false |
| F. `legacyCopy` 整体纳入 try/catch，清理与焦点恢复分别保护 | 任意 DOM 异常返回 false | **采用**：兑现“绝不抛错”，并保证 textarea 不残留 |
| G. `writeConsentState` 写后回读 cookie 验证 | 仅当 cookie 中实际存在目标键值才置 true | **采用**：消除静默拒绝造成的假成功，localStorage 成功时仍返回 true |
| H. `parseMenuQuery` 过滤原型键并拒绝非有限数 | 复用 `isQueryPrototypeKey`，数组复制，Infinity 整体拒绝 | **采用**：与 queryUrl 查询键纪律一致 |
| I. `nextFireTimes` 校验表达式/参照时间/次数并设预览上限 | 非法 from 返回 null；非法 count 返回空数组；小数取整、上限 100 | **采用**：避免无界枚举，同时保留正常预览语义 |
| J. 修改 `isHttp` 为锚定匹配 | 改用正则只认串首协议 | 不采用：与登记契约和 HeaderSearch 旧式代理前缀链路冲突 |

## 4. 落地

### F1 `utils/passwordRule.ts` 与四套密码校验

- `PwdFormRules` 扩展为四元组（required → length → charset → complexity），新增 `PwdComplexityRule` 与
  `COMPLEXITY_PATTERN = /^(?=.*[A-Za-z])(?=.*[0-9])/`，消息复用 `passwordRule.lettersAndDigits`。
- `pwdValidator`、`infoPwdValidator`、`registerPwdValidator` 统一追加第四条复杂度规则；
  `pwdPromptValidator` 在长度/非法字符之后检查同一正则，纯字母、纯数字返回 `lettersAndDigits`。
- 显式从 `vue` 导入 `computed`、`ref` 与 `type Ref`，避免共享工具依赖自动导入全局声明。
- 测试更新为四条规则断言，覆盖纯字母/纯数字拒绝、chrtype=1 时 prompt 仍执行后端复杂度下限、
  个人中心与注册规则第四条存在性。

### F2 `utils/validate.ts::verifyImageMagicBytes`

- 新增 `canonicalImageType`：大小写、前导点归一，`jpg`/`jpeg` 统一为 `jpeg`；magic 表移除重复 jpg 键。
- 先确认扩展名在白名单内并得到 canonical 类型，再确认它在 canonical 的 `allowedTypes` 集合中，
  最后按该 canonical 类型比对 magic bytes。
- `readFileHeader` 增加 `settled` 防重入、`onabort`/同步抛错/result 非 ArrayBuffer 防护，统一 resolve 空数组。
- 测试新增扩展名与 allowedTypes 交叉不一致、大小写/前导点/jpg-jpeg 别名、FileReader 抛错与中止用例。

### F3 `utils/clipboard.ts::legacyCopy`

- 创建 textarea、挂载、select、`setSelectionRange`、`execCommand` 全部纳入 `try/catch`；
  body 缺失直接返回 false；`finally` 中移除节点与恢复焦点分别用 try/catch 包裹。
- 测试新增 body 被移除与 `appendChild` 抛错两个分支，断言返回 false 且不残留 textarea。

### F4 `utils/cookieConsent.ts::writeConsentState`

- 新增 `hasCookieValue`：按 `;` 拆 `document.cookie`，同时兼容编码值、原始 JSON 值与 `decodeURIComponent` 结果。
- cookie 赋值后只有回读确认目标值存在才把 `ok` 置 true；localStorage 成功时保持 true。
- 测试新增 localStorage 抛配额错误但 cookie 成功返回 true 并可读回、两通道均失败返回 false 两条判据。

### F5 `utils/menuQuery.ts::parseMenuQuery`

- 运行时值守卫增加 `Number.isFinite`；数组值复制而不是复用原引用。
- 导入 `isQueryPrototypeKey`，逐键跳过 `__proto__`/`prototype`/`constructor` 后再做值校验。
- 测试新增 `1e999` 单值/数组拒绝、原型键剔除且返回对象原型保持 `Object.prototype` 的判据。

### F6 `utils/cronPreview.ts::nextFireTimes`

- 增加非字符串表达式、非 Date/Invalid Date 参照时间守卫，非法统一返回 null。
- 表达式与参照时间校验后规整 `count`：非数字/非有限/小于 1 返回空数组，小数向下取整，
  上限 `MAX_PREVIEW_COUNT = 100`，避免 5 年窗口按秒枚举。
- 测试新增非法 from、null、NaN/Infinity/0/负数、小数取整、超大值钳制与非字符串表达式用例。

### F7 判据

- 核心判据 6 个文件 **136 tests passed**；变化面与影响面合跑 22 个文件 **384 tests passed**；
  显式导入调整后密码与 i18n 复核 3 个文件 **70 tests passed**。
- 全量测试按“每十轮一次”约定本轮未跑，覆盖变化工具、全部直接消费者、持久化/外部链接/字段上限守卫与构建产物。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 核心判据（6 文件） | **136 tests passed**（validate 69、clipboard 16、cookieConsent 14、menuQuery 8、cronPreview 10、passwordRule 19；其中新增/改写判据覆盖本轮全部缺陷） |
| 变化面 + 影响面合跑（22 文件） | **384 tests passed**（含 clipboard/webStorage/persistResult/fieldLimits/externalLink/queryUrl 守卫、HeaderSearch、TopNav、CommandPalette、ImageUpload、Editor、userAvatar、user store、useCron 等） |
| 密码与双语复核（3 文件） | **70 tests passed**（passwordRule 19、i18n-keys 5、locales i18n 46） |
| 定向 `vue-tsc`（12 个改动/判据文件） | PASS（临时 tsconfig 与最小 auto-import/cache/i18n 类型桩隔离 request→router 级联，跑完已删除，不入库） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 12 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，24.10s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 437.8/480KB、首屏 CSS 36.6/40KB、全部 JS 1907.8/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ------------------------------------------------------ | ------------------------------------------------------------------------------------------------ |
| 密码策略消费点 | `usePasswordRule` / `pwdValidator` / `pwdPromptValidator` | 四套规则（默认、个人中心、注册、prompt）已统一带复杂度下限；登录/锁屏仅输入不校验策略，其余 password 输入为配置项，无需改 |
| 图片上传入口 | `verifyImageMagicBytes` 调用点 | `ImageUpload`、`Editor` 两处、`userAvatar` 均经同一入口；别名与 allowedTypes 归一后默认 `['png','jpg','jpeg']` 行为保持，头像/编辑器上传测试全绿 |
| 剪贴板降级 | `legacyCopy` / `copyText` 调用点 | 复制指令与工具单一路径；新增 body 缺失/挂载抛错分支均返回 false，不产生未处理拒绝 |
| 持久化写结局 | `writeConsentState` / `webStorage.setItem` | `cookieConsent` 是唯一直接回读 cookie 的写入口；`persistResult.guard` 与 `webStorage.guard` 全绿 |
| 菜单 query 解析 | `parseMenuQuery` 三处消费方 | `HeaderSearch`、`TopNav`、`SidebarItem` 共用同一解析入口；新增原型键过滤与有限数约束由统一单测覆盖，HeaderSearch 影响面通过 |
| 定时表达式预览 | `nextFireTimes` / `useCron` 消费链 | `useCron.test` 通过；上限与非法时间规整只影响异常输入，正常预览 5 次语义不变 |

## 7. 已知边界

- 前端只镜像后端 `validate_password_complexity` 的结构性下限（ASCII 字母 + 数字）；后端弱口令黑名单
  继续作为唯一权威，避免在两仓维护易漂移的名单。若后端结构调整规则，前端需同步更新
  `COMPLEXITY_PATTERN` 与判据。
- `isHttp` 保持既有非锚定语义以兼容登记契约与 HeaderSearch 旧式代理前缀链路；本轮未将其收紧为锚定匹配。
- `writeConsentState` 回读校验依赖 `document.cookie` 的同步可见性；极端隐私模式下 cookie 写入与读取均被拦截时
  返回 false，属于预期最低权限行为。当前 `DECIDABLE_CATEGORIES` 为空，该路径只在显式写入状态时触发。
- `cronPreview` 预览上限为 100；对外展示仍默认请求 5 次，超过上限的请求按 100 次截断。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制，本轮以定向 `vue-tsc` + 构建覆盖类型。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、共享工具消费者、守卫与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`6ed269c fix(frontend,b509): align password complexity and harden utility boundaries`。
- 根仓提交：本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json`。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `1a02cfc`（树 `d1b1f06` 与最终提交
  `6ed269c` 逐字节相同）；已造归档 wrapper `2c2f023`（父提交为旧 wrapper `88680f9` 与 `1a02cfc`）
  接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记证据后执行
  `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，
  合计 **41 枚**；归档引用逐枚覆盖 **332 枚**（b508 为 331），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、
  metricsdoc、docnumsynth、docnum，14s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、
  doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、
  doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）
  全部 EXIT=0。
- graphify：提交后执行 `graphify update .`，增量重提取 **26/2695** 个扫描文件，重建
  **44530 nodes / 93471 edges / 1683 communities**（b508 为 44501 / 93387 / 1636）；
  457 个已保存标签，260 个社区按 hub 重命名；warning 仍为 2 个 `.sql` 缺 `tree_sitter_sql`，
  另有 1 个代码文件无符号提示（`stepby-vue/src/utils/menuQuery.test.ts`）；
  `graphify-out/graph.json` 49,452,968 bytes，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/validate.ts`
- 修改：`stepby-vue/src/utils/validate.test.ts`
- 修改：`stepby-vue/src/utils/clipboard.ts`
- 修改：`stepby-vue/src/utils/clipboard.test.ts`
- 修改：`stepby-vue/src/utils/cookieConsent.ts`
- 修改：`stepby-vue/src/utils/cookieConsent.test.ts`
- 修改：`stepby-vue/src/utils/menuQuery.ts`
- 修改：`stepby-vue/src/utils/menuQuery.test.ts`
- 修改：`stepby-vue/src/utils/cronPreview.ts`
- 修改：`stepby-vue/src/utils/cronPreview.test.ts`
- 修改：`stepby-vue/src/utils/passwordRule.ts`
- 修改：`stepby-vue/src/utils/passwordRule.test.ts`
- 新增：`docs/optimization/quality-batch-509-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`