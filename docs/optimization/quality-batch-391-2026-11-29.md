# 质量批次 b391（2026-11-29）—— 表格列宽个性化持久化（全局透明包装）

## 一、扫描结论（29 个角度全收敛）

本轮按"历史盲区判据 × 最近变更涟漪 × 深水区"做了系统扫描，**全部有既有防线**，逐项判定（含取证点）：

| # | 角度 | 判定 |
|---|---|---|
| 1 | crypto-js 残留（b390 收口验证） | 干净：src 只剩注释，package.json 只剩 @noble/hashes |
| 2 | 裸 `permissions.includes()` | 干净：patUtils.ts:60 是超管通配判定（正确语义） |
| 3 | `replace('T',' ')` 时间列 | 干净：只剩 TenantDomainPanel.vue:268 注释 |
| 4 | 硬编码 z-index | 语义正确：Tour/skip-link/水印是"主动压人"层（与 b321/b347 修的"被弹层压"方向相反） |
| 5 | 生产路径 unwrap/expect | 干净：audit/handler.rs:351 在 `#[cfg(test)]` 内 |
| 6 | panic!/unreachable! | 合理：ai/service.rs:112 是 DbBackend 非穷尽匹配防御兜底（fail-fast） |
| 7 | 前端 catch 后无条件关窗 | 零命中 |
| 8 | garde 缺 chars 校验 | 零命中 |
| 9 | WS 裸 send | 形状锁守着（handle_ws_never_sends_without_a_deadline） |
| 10 | vue-i18n 裸 `{}` 占位 | 零命中 |
| 11 | `_ => clone()` 租户三态折叠 | 四处全正确：`?` 上抛 Err 后 `_` 只匹配 None/缺省回落（ai/config_service.rs:149 / scim_group_service.rs:615 / upload_config_service.rs:175,245 / sys_tenant_service.rs:2116） |
| 12 | chunk 加载失败兜底 | 已接线（routerError.ts + router.onError） |
| 13 | errorHandler/unhandledrejection | 已接线（main.ts:138/186） |
| 14 | HTTP 安全响应头 | 已接线（security_headers.rs，XFO/CSP/nosniff/Referrer-Policy 带双向测试） |
| 15 | 水印 MutationObserver 泄漏 | unmounted 双清理完整（watermarkObservers + themeObservers） |
| 16 | 多标签页登录态同步 | 已接线（crossTab.ts storage 事件） |
| 17 | 上传孤儿文件清理 | 三道防线（chunk_cleanup 定时 + .tmp 清扫 b324 + 备份孤儿留痕 b97） |
| 18 | WS 4KiB 帧上限涟漪（b388） | 无涟漪：tungstenite max_frame/message 只限**入站**，出站广播帧不受限 |
| 19 | i18n 前端 key 存在性 | 四向完备（i18n-keys.test.ts：存在性/双语言对齐/采集面自证/位置占位禁令） |
| 20 | i18n 后端 tr! key 解析 | 四向完备（i18n.rs 批七十四 B2：键解析/双语对称/顶层节/占位符对账） |
| 21 | console.log/println!/dbg! 残留 | 干净：前端 1 处在注释，后端 38 处全在测试/CLI 工具 |
| 22 | 生产代码 unsafe | 零（全部在 `#[cfg(test)]` 后：scheduler 2633 行起 / settings 3658 行起） |
| 23 | b390 全量 4 FAIL 复盘 | 是门禁电池层时序（依赖切换窗口）+ 悬挂引用，已修复，非 flaky 测试 |
| 24 | i18n 双语言页面对齐 | 已有 i18n-keys.test.ts |
| 25 | 慢查询可观测 | 已接线（db/pool.rs G-12，slow_sql_threshold_ms 三后端统一） |
| 26 | 备份可恢复性验证 | 已有（integrity_check + 核心表齐全 + SQLite Backup API 恢复） |
| 27 | ACME 证书集成点 | 已落地（settings.rs `[acme]` 段 webhook 推送模式，默认 off） |
| 28 | ECharts 引入方式 | 已按需（utils/echarts.ts 走 echarts/core） |
| 29 | 表格列宽个性化持久化 | **空白 → 本批立案**（见下） |

## 二、立案：b391-1 表格列宽个性化持久化

**定性**：全仓 **67 个视图**使用 el-table，零处 `header-dragend` 接线——用户拖完列宽刷新即丢，每次进页都要重拖。中后台高频 UX 痛点；符合 AGENTS.md"大而全"定位。

**方案比较**：
- A：composable 逐页接入——67 页工作量大，新页面必漏（无结构保证）；
- B（选定）：**编译期全局接管**——unplugin-vue-components 自定义 resolver 把 `ElTable` 全量指向 `components/StepTable` 包装组件，67 页零改动获得"拖宽即存、进页即恢复"，结构上不可漏。

### 实现面

| 文件 | 内容 |
|---|---|
| `src/utils/tableColumnPersist.ts` | 纯逻辑：页键（route.path）/列标识（property→label 兜底）/宽度值域消毒（40–2000）/合并纯函数 |
| `src/components/StepTable/index.vue` | 包装组件：显式 import EP 本体（防递归）+ 表格样式接管 + props/emits/实例方法/slots 四面全转发 + header-dragend 接管（持久化 + 转发页面处理器） |
| `vite/plugins/components.ts` | 自定义 resolver（排 ElementPlusResolver 之前，`name: 'default'`，未命中回落 EP 原生） |
| `src/utils/userPrefs.ts` | UserPrefs 加 `tableColumnWidths` 字段（白名单第 12 键） |
| 三个测试文件 | 纯逻辑 12 用例 + 组件 9 用例 + 形状锁 6 条 |

### 关键决策与取证

1. **存储面收进 userPrefs**（与列显隐 tableColumns 同族同面）：初稿曾用独立 localStorage 键（`stepby:colwidth:*`），四维检索撞见既有列显隐基建（useColumnPreferences/useTableColumns 走 settingsStore.userPrefs）后**口径收敛**——列宽并入 `userPrefs.tableColumnWidths`，登出复位（b326）/写失败口径（b141 reportPersistWrite）/单键容量管理自动继承，不另开独立键。shape 锁 ④b 钉住（`stepby:colwidth` 字面量出现即红）。
2. **unplugin dts 重定向的类型面**：components.d.ts 里 ElTable 指向 StepTable 后，vue-tsc 按 StepTable 的类型检查 67 个文件的绑定 ⇒ 必须声明 `TableProps<T>`（generic="T" 与 EP DefaultRow 同约束）——泛型透传保住页面 `(row: SysAlertRule) => string` 格式化器的逆变类型（不声明 T = 全仓 TS2322）。
3. **emits 声明的代价**：声明后 Vue 把监听器从 attrs 摘除 ⇒ 18 个事件必须模板显式 reemit（rest 参数保多参数签名）；`header-dragend` 刻意不进 emits（留在 attrs 被接管）。
4. **实例方法转发**：页面大量 `tableRef.value?.clearSelection()` / `.sort()`——模板 ref 现在指向包装组件，不转发 = 运行时静默失效。显式方法对象（12 个方法）惰性解引用内部 EP 实例；**不用 Proxy**（exposeProxy 的 `in` 探测与 Proxy has trap 交互有坑，实测 `Cannot read exposeProxy of undefined`）。
5. **inheritAttrs: false 是硬前提**：缺它时页面 attrs 走「显式 v-bind + 自动 fallthrough」双通道，同名事件监听被 Vue 合并成数组 ⇒ `@row-click` 等处理器触发两次（变异实证抓到并补了 toHaveBeenCalledTimes(1) 判据）。
6. **恢复时机**：watch EP 内部 `store.states.columns`（deep）幂等重放——动态列（v-if/权限/字典驱动）晚于 mounted 注册也能恢复；重放**每次重读最新存档**（闭包旧值会把用户刚拖的新宽度覆盖回去——变异实证抓到的原始缺陷形状）。EP 升级若重排 store 形状，shape 锁 ⑤（读 node_modules 产物 watcher.mjs 的 `columns = ref(` 构造，零运行时加载）红并指路。

### 变异实证（六刀全命中）

| 变异 | 预期 | 实测 |
|---|---|---|
| 删 resolver 自定义分支 | shape ① 红 | ✅ |
| 删样式 import | shape ③ 红 | ✅ |
| 删 inheritAttrs: false | "接管不吞事件"红（次数断言） | ✅ |
| 删页面处理器转发 | "接管不吞事件"红 | ✅ |
| 重放改闭包旧值 | "幂等重放"红 | ✅ |
| ⑤ 产物锁锚点在真包上成立 | 绿 | ✅ |

### 同类横向检索（四维）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同判据 | "可调 UI 状态未持久化" | 列**显隐**已有基建（useTableColumns/useColumnPreferences → settingsStore.userPrefs）⇒ 本批列宽**并入同一偏好面**（口径统一，不重复建设）；列宽此前确为空白 |
| ② 同入口 | ElTable 旁路（显式 import / h() / resolveComponent / :is / el-table-v2） | 全仓零命中 ⇒ resolver 单点接管无旁路 |
| ③ 同渲染分支 | 嵌套表格组件（ExcelImportDialog/RecordingCommandManager/SkeletonTable/TenantColumn） | 全走 resolver 模板解析 ⇒ 自动接管；零显式 import |
| ④ 共享工具调用方 | tableColumnPersist（调用方仅 StepTable）、userPrefs（**共享面**） | userPrefs 加字段 ⇒ 既有 userPrefs.test.ts 白名单键集断言同步更新（新增键同步进 expected）；settings store 全量消费面跑全量 vitest 验证 |

## 二点五、b391-2：扫描器的 naive `[^>]*` 开标签正则被 generic 属性值内的 `>` 掐断

**定性（变化面涟漪，落地当轮即被抓）**：StepTable（本仓**首个泛型组件**）落地后全量 vitest 出现 **7 个失败**——全部是 a11y/i18n/desensitize/fakeRequired 六把守卫的"刀口活性"测试（对每个被扫文件注入合成违规断言 +1，实测 207 vs 208）。

**回码取证（file:line + 失败链）**：
1. `i18nFactoryTranslation.guard.test.ts:45` 的 `sourceView` 用 `/<script[^>]*\bsetup\b[^>]*>([\s\S]*?)<\/script>/` 提取 script setup——`[^>]*` 是 naive 开标签匹配，不认识**属性值里的 `>`**；
2. StepTable 的 `<script setup lang="ts" generic="T extends Record<PropertyKey, any>">` 属性值内合法含 `>` ⇒ 正则在 `any>` 提前终止开标签，捕获区**多出一个前导 `"`**（generic 值残余）；
3. 下游 `maskComments`（引号状态机）以 `"` 起步 ⇒ 从文件头进入字符串态 ⇒ script 的注释/字符串状态全错位：头注释里成对的 ASCII 引号（`"隐身"` / `"类型完备性"` / `"没存过"` / `"ref 未挂载时调用无效"`，探针记录 enters 615/2250/2262/3066/4048/5920 逐对错位闭合）把状态搅乱，**script 尾部整段被抹白**；
4. 注入行在 script 尾 ⇒ 被抹 ⇒ 刀口活性 +1 断言红。逐层探针（sourceView 捕获 8510 字符含注入行 → mask 后注入行消失、stripped 尾部全空白）钉死吞没点在 mask 层。

**方案比较**：
- A：StepTable 绕开（generic 值不含 `>` / script 块挪回 template 前）——被扫对象迁就扫描器盲区；任何后续泛型组件再踩同一坑；
- B（选定）：**修扫描器**——generic 是 Vue 3.3+ 合法语言特性，扫描器必须容忍（b203 修 BOM 同哲学：盲区在扫描器，不限制文件形状）。

**修复（四维同类检索后单点收敛）**：全仓检索同判据正则 `/<script[^>]*…>/` 命中 **4 个守卫副本**（i18nFactoryTranslation:45 / i18nOptionLabel:59 / i18nSetupMessage:50 / noDoubleToast:18）——`e2eSuiteScanKit.ts` 新增**引号感知提取** `scriptSetupRegion`（script setup 块）与 `scriptFirstRegion`（任意首块，noDoubleToast 用），内核 `sliceUntilClose` 逐字符扫描开标签、引号字符串整段跳过（含转义），四守卫全部改引用单点；探针残留清理。

**验证**：六把守卫 + 新功能测试 56/56 绿；全量 vitest 复跑（见 §三）。

**教训入档**：① naive 开标签正则（`[^>]*`）是 SFC 扫描器的结构性盲区——**任何**属性值都可合法含 `>`（generic 只是第一个踩中的），引号感知是唯一结构正确解；② "刀口活性"测试（合成违规 +1 断言）再次证明价值：它抓的不是扫描器漏报现有违规，而是**扫描面被静默破坏**——采集面坏 ⇒ 判据恒绿 ⇔ 看不见；③ 新语言特性（Vue generic attribute）落地时，**所有对 SFC 做文本切分的工具都要重审**——这族工具此前没有"属性值引号感知"的任何先例。

## 二点六、b391 附带修正：StepTable 文件顺序回归全仓惯例

重排过程中 `src.index('</template>')` 曾误取第一个闭合（v-for 插槽模板）截坏文件（缺根闭合与 `</ElTable>`），探针（vueTemplateRegion 返回 null + 深度扫描端点缺失）当场暴露，手工补回；教训：**结构重排脚本对同名标签取"第一个"匹配是错的，SFC 根闭合是最后一个 `</template>`**——已改为人工精确编辑落地。StepTable 最终顺序 template 在前、script 在后（与全仓 67 页惯例一致；曾试过 script 在前被 plantInVueTemplate 的行首锚 `/^<template/` 跳过注入——保持惯例即避免该面）。

## 三、验证结果（变化面 + 共享面全量）

- 变化面测试：纯逻辑 12 + 组件 9 + 形状锁 6 + userPrefs 既有回归 = **41/41 绿**
- **全量 vitest**（userPrefs 为共享消费面，按"改共享工具跑全量"）：358 文件全绿
- vue-tsc 全仓 **0 error**（generic 修复后页面逆变错误全消）
- eslint 新增/修改文件 **0 error**
- vite build 成功（27.9s），产物含列宽持久化逻辑（`stepby:colwidth` 消毒逻辑与 onHeaderDragend 处理在 chunk 中）；components.d.ts 的 ElTable 指向 StepTable default 导出

## 三点五、b392（同日追加轮）：b391 功能的运行时链路实测与横向排查

### 扫描（新角度，延续 b391 未覆盖面）

| # | 角度 | 判定 |
|---|---|---|
| 1 | 前后端错误消息对齐链路 | 健康：request 层直显后端已翻译 `msg`（后端按 Accept-Language 经 tr! 输出），无共享键空间、无对齐需求；ServiceError 码全集 400/401/403/404/409/500 + TOTP 1003（集成测试实证）在前端全部有归宿；前端 601 分支后端现无生产发送点（历史码表防御分支，保留成本低不立案） |
| 2 | 表格 ref 访问非转发成员（$el 等） | 零命中 |
| 3 | 权限指令挂 el-table-column | oauth/client:116 的 v-hasPermi 在列上——列是 EP 原生组件经默认插槽透传，包装无涟漪 |
| 4 | b391 功能运行时验证缺口 | 见下（本轮主产出） |

### b391 功能运行时链路实测（补验证闭环）

b391 的列宽持久化此前有 9 条组件测试 + 12 条纯逻辑 + 6 条形状锁 + build 产物指纹，但无真实服务链路证据。本轮补齐（浏览器工具不可用，改用 HTTP 层 + 产物加载性）：

| 步骤 | 结果 |
|---|---|
| 后端启动（SQLite 零配置档） | health 200（db/redis UP） |
| 真实登录 admin | 200，JWT 293 字符 |
| 受保护 API（/system/user/list + Bearer） | 200，admin 2 行数据 |
| 无 token 访问受保护路由 | HTTP 401 |
| 生产产物 `vite preview` | HTTP 200，HTML 16.2KB，JS 入口引用正常 |
| StepTable 代码进产物 | `tableColumnWidths` 属性名指纹命中 settings chunk；旧独立键 `stepby:colwidth` 零命中（恰证独立键已根除） |

**已知边界（如实记录）**：浏览器内真实拖拽（EP `header-dragend` 触发与 realWidth 同步）属 element-plus 自身契约面，本仓无浏览器 e2e 基建（Browser Use 工具本轮不可用），由 EP 自身测试保障 + 本仓单测覆盖业务逻辑。

**附带观察（不立案，记录在案）**：开发库启动日志打印"管理员凭据已自定义"但 admin123 仍可登录——该库密码历史上被改回 admin123（Argon2 新哈希）。b386 的等值判据语义是"从未修改过"，如实报告了"已自定义"；弱口令是历史遗留数据而非代码缺陷（pwd_gate 弱口令黑名单已拦新设）。

**运维观察（非应用缺陷）**：后台任务管理的进程在启动后恰好 30s 收到外部 shutdown 信号触发优雅停机（两次一致）——graceful shutdown + drain 超时兜底（b324 链路）工作正常；生产部署由 systemd/docker 托管不受影响。

## 四、遗留与边界（当轮闭环声明）

- **列显隐 vs 列宽的页键体系**：列显隐是逐页手写常量（'system:user'，5 页）；列宽用 route.path 自动派生（67 页零配置）。两者域不同（两个记录分面），互不冲突；后续若列显隐迁移到 route.path 派生，属独立优化项。
- EP 升级新增表格事件时需同步 StepTable 的 emits 清单（模板区注释已指路；漏了的事件经 attrs fallthrough 仍工作，属类型完备性而非运行时可达性）。
