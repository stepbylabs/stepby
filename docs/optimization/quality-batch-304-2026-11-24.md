# 质量轮台账 b304（2026-11-24）：b303 四类修复的同类横向深查与连带修复

> 指令：深入核查分析项目中是否还有其它类似的问题，一并分析是否有更好的解决方案并优化修复。
> 方法论（b303 定稿延续）：**真实存在且能不破坏链路地修复 ⇒ 修**；横查四维度 = 同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方。

## 1 起点与基线

- 起点：根仓 `65e3ac2` / axum `8532b72` / vue `c2cb362`（b303 终态），三仓 tracked 干净。
- 检索键：`JSON.parse`（生产码 23 处逐一回码）、`localStorage.|sessionStorage.`（确认生产码仍单点）、
  `@size-change|@current-change`（A4' 复核）、`onMounted(...getList)` + watch immediate 双请求形状、
  `与后端(同语义|同口径|一致)|对齐后端`（双端判据副本清单 26 处逐一判定）、
  axum middleware 全量 20 个的输入覆盖回码、`sanitize_filename(`（axum 2 处 + vue 1 处）。

## 2 横查命中与判定

### 命中并修复（2 项）

| # | 缺陷 | 根因 | 修复 |
|---|---|---|---|
| F1 | **菜单 query 解析三副本形状穿透**（SidebarItem `resolveLink` / TopNav `handleSelect` / HeaderSearch `change`——同一渲染分支的三处副本） | 早期 P1 修复只挡了"非法 JSON 抛错"这一半；**合法 JSON 但非 plain object**（`"5"`/`'"abc"'`/`"null"`/`"[1,2]"`）照样穿透：标量/数组喂给 vue-router 产出 `?0=5`/`?0=a&1=b&2=c` 形态垃圾参数（vue-router 按可枚举下标序列化） | 新建 `utils/menuQuery.ts` 单源 `parseMenuQuery`，**两层守卫**：①容器层（plain object 判据：非 null、非数组、typeof object）；②值域层（每个值必须是标量或标量数组——嵌套对象值会被 vue-router `String()` 化成 `[object Object]` 垃圾参数，同一渲染分支的下一层穿透，一并挡掉）。返回类型对齐 vue-router `LocationQueryRaw` 契约（type-only import），唯一的类型放宽收敛在守卫后单源一处、三消费方零断言——vue-tsc 实证：显式 `Record<string, unknown>` 触发 `LocationQueryRaw` 不兼容错误（旧 `JSON.parse` 返回 any 绕过检查），正是这层类型化把形状问题暴露出来 | 三处渲染分支收敛引用；`menuQuery.test.ts` 10 类输入逐项断言（含值域层正反两面）；TopNav 测试 +4 条（it.each 非对象形状）、HeaderSearch 测试 +3 条 |
| F2 | **录制导出文件名双端口径漂移**（vue `slugifyFilename` ↔ axum `op_recording::sanitize_filename`——注释声称"同语义"实则三处不一致，A1 同款注释债） | ① 前端 UTF-16 code unit `slice(0,60)` 截断 vs 后端 UTF-8 字节 `truncate_bytes(..,60)`——中文 21 字（63 字节）起两端文件名分叉；② 空名兜底：后端写死 `"recording"`，前端省略 slug 段（`recording-7.sh` ≠ `recording-7-recording.sh`）；③ code unit 截断可切在增补平面字母字符（CJK 扩展 B `𠀀`）的代理对中间 | 抽 `utils/slugFilename.ts` 单源（折叠 → trim → 空兜底 `"recording"` → 60 UTF-8 字节按码点整装截断，`TextEncoder` 逐码点累计）；recording 页删本地副本改引用，`handleExport` 恒带 slug 段；`slugFilename.test.ts` 6 组用例（ASCII 60 边界/中文 20↔21/混合字节/4 字节码点/emoji 折叠语义——emoji 属 So 非字母数字，两端一致折叠）；**后端不动**（它就是基准） |

F2 的实际后果坐实链：blob 下载走 `saveBlob(blob, filename)`（`request.ts` download），**后端 Content-Disposition 的文件名在下载链路不参与**——实际落盘名由前端 slug 决定，因此两端口径必须逐输入一致（否则用户保存名 ≠ 后端日志/归档口径名）。

### 复核闭合（本轮回码判定，维持现状）

| 面 | 证据 |
|---|---|
| C 组 5 项挂账 | 触发条件均为外部事件（路由漏登记被抓/票据泄露+存储故障/恢复半态/合规要求/包体积影响首屏），本轮未触发 |
| 页面加载双请求（watch immediate + onMounted 同调 getList） | 全 views 检索无坐实命中（config/setup 顶层单次、其余 onMounted 单次） |
| b191 HeaderSearch 测试偶发红 | 组跑/负载下偶发 `pending=2` 假红——实证链：改动版组跑 3 轮绿 + HEAD 版组跑 4 轮绿 + 两次红均在高负载初启窗口；**修确定性**：`await Promise.resolve()`（单轮微任务）→ `await flushPromises()`（判据不变，排空时序不再依赖机器负载） |
| websocket.ts onmessage | try/catch + 解析失败 DEV warn，闭合 |
| operlog/detail `formatJson`、webHook/log `formatPayload`、auditChange `parseSnapshot/parseObject`、opRecordingCapture `restore`（字段级形状校验）、tool/recording `submitImport`（Array.isArray） | 各自形状/异常防护完备，闭合 |
| axum uri_limit | 四种 request-target 形态计量 + 双向对账 + 变异证伪，闭合 |
| axum rate_limit | `extract_client_ip` + trusted_proxies（早期批次已处置），闭合 |
| 双端手机号判据 | 前端 libphonenumber-js / 后端 phonenumber crate（同 libphonenumber 家族）+ 后端直接钉表测试，闭合 |
| reportBoard 常量副本 | MAX_CARDS=24/64 长度/按码点计数逐点一致 + 白名单由后端下发，闭合 |
| axum 双 `sanitize_filename` 同名 | http_download（通用下载头清洗）vs op_recording（slug 折叠）语义各异、用途不重叠、各有测试——刻意共存，不改名（改名 diff 风险 > 收益） |

## 3 实验记录（如实）

- 二分定位 b191 偶发红过程中，`git restore`（二分第一步）**先于备份执行**，导致 HeaderSearch 组件/测试改动一度丢失且首份"备份"实为 HEAD 版——已按对话内 Edit 记录重放全部改动；此教训：**做破坏性回退前必须先确认备份内容与工作树一致**。
- b304b 变异实证后 `git checkout --` 整文件还原**连带回退了同文件未提交的 export 改动**（与上一条同款教训第二次发生）——变异还原必须只做目标行的反向替换，不得整文件 checkout；已重放 export 并记入本条。
- 复跑实证：真实改动版组跑 3 轮 50/50 绿；5 文件组跑 67/67 绿。

## 3b b304b 追加轮（用户追问"清单是否全部修复 + 继续深查同类"）

### 命中并修复（1 项，守锁缺口）

| # | 缺陷 | 修复 |
|---|---|---|
| F3 | **双端判据副本守锁待遇不一致**：dataRuleRules（b234）/fieldLimits（b228）/rateLimitRange 均有跨仓守卫（readFileSync 解析后端源码，任一侧改判据即红），但 flowGraph 五组判据与 fieldPerm 白名单只有注释声称"对齐后端"、测试只钉前端自身——任一侧改白名单/上限另一端静默漂移 | 回码逐条对照确认**当前两端一致**（NODE_TYPES/ACTIONS_WHITELIST/CONDITION_OPS/MULTI_MODES/MAX_EDGES/threshold 正整数+1000 上限+weighted 必填/条件值形态字符串或数字），无现存漂移；补 `flowGraph.guard.test.ts`（7 断言，含后端 match 臂/枚举变体/硬编码字面量数组三种提取形态）与 `fieldPerm.guard.test.ts`（表/字段清单逐项相等）两把跨仓守卫；flowGraph.ts 五常量加 export（双端判据不是模块私有细节）。变异实证：MAX_EDGES 127 ⇒ L1b 精确红，还原后全绿 |

### 复核闭合（b304b 追加回码）

| 面 | 证据 |
|---|---|
| dataRuleRules ↔ validate_dto | 跨仓守卫已存在（集合相等 + 数字断言），闭合 |
| patUtils ↔ 后端 scope | 展示语义（创建走权限树勾选无自由输入，后端 is_valid_perm_key fail-closed），闭合 |
| axum pwd_gate | fail-closed 完备（查库失败拒绝 + 快照沿用分流 + 白名单复用 is_login_only_path 单源），闭合 |
| axum export_gate | 路由表事实派生采集面 + fail-closed 双落点，闭合 |

## 4 验证

| 项 | 结果 |
|---|---|
| vitest 全量（pwsh 通道，b272 纪律） | b304：327 文件 3063 条全绿；b304b 终验：**329 文件 3073 条全绿**（+2 守卫 +8 断言 +2 值域守卫用例） |
| vue-tsc --noEmit | EXIT 0（b304 首轮抓出 2 处 `LocationQueryRaw` 不兼容 → 值域守卫 + 契约类型化修复；b304b 终验 EXIT 0） |
| eslint（改动文件，--max-warnings=0） | EXIT 0（b304 10 文件 + b304b 3 文件） |
| 守卫组跑（6 文件 50 条） | 全绿；变异实证 MAX_EDGES 127 ⇒ L1b 红精确抓到 |
| 修复面组跑（5 文件 69 条） | 全绿；真实改动版组跑 3 轮 50/50 绿（b191 偶发零复现） |
| axum | 无改动（F2 后端为基准不动作；F3 守卫全在前端测试侧；其余命中面全在前端） |

## 5 改动面

- vue 13 文件：新增 `utils/menuQuery.ts` + 测试、`utils/slugFilename.ts` + 测试、`flowGraph.guard.test.ts`、`utils/fieldPerm.guard.test.ts`；改 SidebarItem/TopNav/HeaderSearch（三渲染分支收敛 + import）、TopNav 测试（+4）、HeaderSearch 测试（+3 + flushPromises 确定性）、recording/index.vue（删本地 slug 副本改单源引用）、flowGraph.ts（五常量 export）。
- axum 0 文件；根仓台账 + CHANGELOG + gitlink。
- 提交序：vue → 根仓（axum 无改动）。
