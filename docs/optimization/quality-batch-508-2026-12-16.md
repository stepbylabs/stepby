# 质量批次 b508 — PAT 到期异常态、看板配置结构校验与滚动收尾

- 日期：2026-12-16
- 起点：根 `c39f960` / 前端 `a43dba5` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具边界、时间解析收敛与异步拒绝守卫回归修复；后端零改动

## 1. 扫描取证

b507 收口共享解析入口后，本轮继续检查围绕它消费的页面工具与纯函数：

| 扫描面 | 结果 | 判定 |
| ------------------------------------ | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------- |
| `utils/patUtils.ts` 到期解析 | 自写 `replace(' ', 'T') + new Date`，未复用 b507 的 `parseDateInput` | 空白、小数秒、显式偏移串口径与全站分叉 |
| `computeExpiryInfo` 脏串分支 | `expiresAt` 非空但解析失败时返回 `status: 'never'` | 损坏数据被渲染为“永不过期”，误导用户以为令牌长期有效 |
| PAT 两处到期展示 | 仅覆盖 never / expired / soon / active；active 默认分支拼 `days` | 引入 unknown 后必须同步两页 `expiryText` 与双语 i18n |
| `utils/reportBoard.ts` 结构校验 | `isCardWellFormed` 直接读 `size.w/h`；`validateConfig` 结构失败兜底无条件 `'size'` | `size: null` 可抛 TypeError；非法 chartType/sourceKey 被误报“尺寸不合法” |
| `parseConfig` 卡片元素 | 只判 `cards` 是数组，不校验元素结构 | 坏卡片会进入刷新/渲染链路，与“配置读不出来≠空看板”口径冲突 |
| `utils/scroll-to.ts` 动画边界 | `duration=0` 除零；进度未钳制且末帧不回写精确目标；`move/position` 依赖 `body.parentNode` | 产生 NaN、非 20 整数倍时长少滚，最终位置可能偏不到目标 |
| 页面残留时间解析 | 租户 `isExpired`、流程 `isOverdue` 仍直接 `new Date(...)` | 与 b507 统一解析入口不一致 |
| 异步拒绝守卫（预存） | `asyncApiRejection.guard` 首轮实跑红：`MarkdownEditor/index.vue:117` | `try/finally` 包住 `uploadFile` 批次但外层缺 `catch`，存在拒绝逸出形态 |

## 2. 缺陷取证

- 旧 `patUtils.test.ts` 明确把“非法过期串 → never”钉成预期；页面展示又把 never 显示成“永不过期”，
  数据异常与真实永不过期无法区分。
- `reportBoard.ts` 把外部 JSON 卡片强转后直接取 `size.w`/`size.h`；结构失败后的兜底分支只剩
  `return 'size'`，因此 `chartType: 'gauge'`、非字符串 `sourceKey` 都会落到尺寸错误码。
- `scroll-to.ts` 旧实现 `currentTime += 20` 后直接用 `currentTime` 调缓动函数；duration=0 时
  `t /= d / 2` 除零，duration=30 时末帧归一化进度为 40/15，落点小于目标。
- 影响面首跑 10 文件得到 **1 failed / 144 passed**，唯一失败为
  `src/utils/asyncApiRejection.guard.test.ts` 捕获 `MarkdownEditor/index.vue:117 uploadFile`；
  说明 pre-commit 之外存量树本身已有守卫红灯，本轮一并修复。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------ |
| A. 仅把非法到期串改抛异常 | 调用方 try/catch | 不采用：工具函数抛错会让列表整行渲染中断 |
| B. 新增 `unknown` 到期态并复用 `parseDateInput` | 无法解析或非法 `now` 都返回 unknown，两页/双语同步 | **采用**：永不过期、异常、有效三态互不冒充 |
| C. PAT 解析继续维护独立预处理 | 局部补 trim/小数秒 | 不采用：与 b507 的统一入口再次形成两套规则 |
| D. 看板只给 `validateConfig` 补空值保护 | 继续无条件兜底 `'size'` | 不采用：错误码仍误导，坏卡片仍能进渲染 |
| E. 抽出单卡字段分类器，`parseConfig` 拒绝坏卡片并新增 `'card'` 原因码 | 结构、重复 ID、白名单分阶段判定 | **采用**：与后端 serde/校验分层一致，页面提示准确且不抛错 |
| F. 滚动动画钳制进度并补终帧精确落点；非正时长立即到位 | 重写计时收尾，DOM 读写改 html/body 直取 | **采用**：覆盖 duration=0、任意时长和小数进度 |
| G. 页面时间判断统一走 `parseDateInput` | 两处直接替换 | **采用**：消灭与 b507 入口并行的原始 `new Date` 调用 |
| H. MarkdownEditor 外层补 catch 并保留内层单文件计数 | 外层兜批处理意外异常，取消态静默 | **采用**：保留取消语义与失败计数，同时让守卫归零 |

## 4. 落地

### F1 `utils/patUtils.ts` 与两处 PAT 页面

- `parsePatTime` 改为先 trim 再委托 `parseDateInput`，与全站时间解析同源。
- `ExpiryStatus` 增加 `'unknown'`；`expiresAt` 无法解析或 `now` 非法时返回 `{ status: 'unknown', days: null }`。
- `expiryTagType('unknown')` 返回 `'info'`；管理员页与个人中心页 `expiryText` 显式展示 `pat.expiry.unknown`，
  中英文案分别为“到期时间异常”和 `Invalid expiry`。

### F2 `utils/reportBoard.ts` 与看板页面

- 新增 `isRecord` 与内部 `cardFieldError`，先收窄对象/数组/`size` 形状再读取字段，任何脏输入不再抛异常。
- `ConfigErrorReason` 增加 `'card'`；`validateConfig` 按 id → 重复 id → title → card → size → source 顺序返回精确原因。
- `parseConfig` 要求 `cards.every(isCardWellFormed)`，含结构坏卡的配置返回 `null`，页面进入只读异常态而非渲染坏卡。
- 看板页 `reasonToI18n` 增加 card 分支，中英 i18n 增加 `reportBoard.errCard`。

### F3 `utils/scroll-to.ts`

- `easeInOutQuad` 对 `d <= 0` 返回终点值，动画总时长归一：有限数字直接用，省略/非有限回落 500ms。
- 进度 `Math.min(currentTime, total)` 钳制，结束时再写一次精确目标并只回调一次；`duration <= 0` 立即到位。
- 非法目标值保持起点不变，避免向 scrollTop 写 NaN；`move/position` 只读写 `documentElement` 与 `body` 并带空保护。

### F4 页面时间解析收敛

- `views/system/tenant/index.vue` 的 `isExpired` 改用 `parseDateInput`，非法值与空值均视为未过期。
- `views/system/flow/index.vue` 的 `isOverdue` 改用 `parseDateInput`，仅待处理且解析成功且早于当前时间才算逾期。

### F5 预存异步守卫回归：`components/MarkdownEditor/index.vue`

- 外层 `try/finally` 补 `catch`：非取消且未卸载时用 `errorHub.report` 展示批次失败提示，开发态打印错误；
  内层单文件循环 catch 保留，`finally` 仍统一 `uploads.finish(controller)`。

### F6 判据

- `patUtils.test.ts`：空白/小数秒/绝对时区串、非法过期串与非法参照时间返回 unknown、`expiryTagType('unknown')`。
- `reportBoard.test.ts`：坏卡片 `parseConfig` 返 null；非法 chartType/sourceKey/null 卡返回 `'card'`；`size: null`/字符串返回 `'size'` 不抛错。
- 新增 `scroll-to.test.ts`：duration=0 立即到位、30ms/150ms 精确收尾且中途不越界、NaN 目标不写坏值。
- 既有 `asyncApiRejection.guard.test.ts` 作为存量缺陷判据，修复后真实树 0 违规。

## 5. 验证

| 命令 | 结果 |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 核心判据（3 文件） | **41 tests passed**（patUtils 14、reportBoard 23、scroll-to 4） |
| 变化面 + 影响面合跑（15 文件） | **190 tests passed**（含 asyncApiRejection 8、visiblePolling 11、reportBoardSnapshot 15、MarkdownEditor 相关 4 等） |
| 双语文案完整性（2 文件） | **51 tests passed**（i18n-keys 5、locales i18n 46） |
| 异步守卫回归 | 修复前 10 文件跑出 **1 failed / 144 passed**；补 catch 后该文件 **8 tests passed**，最终合跑全绿 |
| 定向 `vue-tsc`（6 个纯 TS 改动/判据文件） | PASS（临时 tsconfig 与 API 类型桩隔离 request 级联，跑完已删除，不入库） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 16 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，23.7s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 437.5/480KB、首屏 CSS 36.6/40KB、全部 JS 1907.4/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| ------------------ | -------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| PAT 到期状态消费点 | `expiryTagType` / `expiryText` / `computeExpiryInfo` | 生产代码仅管理员页、个人中心页两处展示与工具/单测；两页与中英 i18n 已同步 |
| 看板配置校验入口 | `parseConfig` / `validateConfig` / `isCardWellFormed` | 页面层仅 `views/tool/reportBoard/index.vue` 使用，结构坏卡在解析阶段拦截；snapshot 15 tests 全绿 |
| 页面时间串原始 `new Date` | 生产代码 `new Date(` 逐处复核 | 租户/流程/ PAT 已收敛；其余为当前时刻、Date 对象运算、纯日期选择或年份数字，无后端 naive 时间字符串直读 |
| 滚动实现 | `scroll-to` / `scrollTop` / `requestAnimationFrame` | 工具唯一调用点为 `Pagination/index.vue` 的 `scrollTo(0, 800)`；TagsView ScrollPane 独立直接写 scrollTop 且末帧有精确赋值，无需改 |
| 异步拒绝守卫 | `asyncApiRejection.guard`（187 个 `.vue` / 113 个含请求层导入 / 205 个 try 块） | 修复后违规 0；模板绑定第二腿 808 个处理器 / 187 处 await 逸出 0 |
| 双语键集合 | `i18n-keys.test.ts` | 新增 `pat.expiry.unknown`、`reportBoard.errCard` 在 zh-CN/en-US 同时存在且源码引用全部可解析 |

## 7. 已知边界

- 后端 PAT `fmt_dt` 按服务器本地墙钟输出无时区字符串，本轮保持项目既有“空格 naive 串按浏览器本地墙钟解析”口径，
  不处理服务器与浏览器跨时区偏移；该约定为全站范围，不在 b508 单独变更。
- 后端看板配置已由 serde 枚举校验，前端本轮补的是脏行/旧配置/外部对象进入页面时的防抛错与原因码分类；
  `id` 长度仍沿用前端生成短 ID 的 ASCII 约定。
- `scroll-to` 的动画只在 jsdom 帧队列判据中验证，未做真机手势/高刷屏人工验收；唯一现有调用时长 800ms 为 20 整数倍，行为保持。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制，本轮以定向 `vue-tsc` + 构建覆盖类型。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、共享解析链路、看板快照、守卫与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`a7089d9 fix(frontend,b508): harden PAT expiry, board config validation and scroll bounds`。
- 根仓提交：本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json`。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `15befca`（树 `5f6895f` 与最终提交
  `a7089d9` 逐字节相同）；已造归档 wrapper `88680f9`（父提交为旧 wrapper `ff41b33` 与 `15befca`）
  接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记证据后执行
  `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，
  合计 **41 枚**；归档引用逐枚覆盖 **331 枚**（b507 为 330），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、
  docdelta、metricsdoc、docnumsynth、docnum，14s）；11 把手工文档守卫（md_table_guard、
  doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、
  doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、
  eol_discipline）全部 EXIT=0。
- graphify：提交后执行 `graphify update .`，增量重提取 **30/2694** 个扫描文件，重建
  **44501 nodes / 93387 edges / 1636 communities**（b507 为 44472 / 93308 / 1654）；
  459 个已保存标签，240 个社区按 hub 重命名；warning 仍为 2 个 `.sql` 缺 `tree_sitter_sql`，
  另有 5 个语言包/测试 TS 文件无符号提示；`graphify-out/graph.json` 49,366,965 bytes，
  产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/components/MarkdownEditor/index.vue`
- 修改：`stepby-vue/src/i18n/locales/en-US/system.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/tool.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/system.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/tool.ts`
- 修改：`stepby-vue/src/utils/patUtils.ts`
- 修改：`stepby-vue/src/utils/patUtils.test.ts`
- 修改：`stepby-vue/src/utils/reportBoard.ts`
- 修改：`stepby-vue/src/utils/reportBoard.test.ts`
- 修改：`stepby-vue/src/utils/scroll-to.ts`
- 新增：`stepby-vue/src/utils/scroll-to.test.ts`
- 修改：`stepby-vue/src/views/monitor/pat/index.vue`
- 修改：`stepby-vue/src/views/system/flow/index.vue`
- 修改：`stepby-vue/src/views/system/tenant/index.vue`
- 修改：`stepby-vue/src/views/system/user/profile/patToken.vue`
- 修改：`stepby-vue/src/views/tool/reportBoard/index.vue`
- 新增：`docs/optimization/quality-batch-508-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`