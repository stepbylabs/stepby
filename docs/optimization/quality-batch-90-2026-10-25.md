# 批九十：外链判定并轨、请求结局锚定的 UX 修复、重资源闸门扩到 13 入口

- 批次：b90（2026-10-25）
- 上游：b89 收口台账 §17 留下的 N-D（外链守卫）、N-E（重资源闸门扩员），以及 b89 之后新增的 UX/可靠性取证
- 范围：`stepby-vue`（外链、登录、会话超时、列表末页、缓存页、租户操作）、`stepby-axum`（`resource_gate` 扩员、静默失败收口）、根仓文档
- 不做：N-F（`.app-container` 采集锚迁移，纯测试域且结论会变）、N-G（0 行页数据夹具）、N-E 里已有等价防护的 ① 档入口（叠第二道闸只会互相顶）

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 外链判定 | 四处旁通写法并轨到 `utils/validate.ts`；`isExternal` 补 `//host`（协议相对头像/预览不再被拼上 baseAPI）；新增形状锁 | `externalLink.guard.test.ts` 5 条（真实树 0 违规 / 四类合成违规必抓 / 三个命名出口不误报 / 豁免失效必红 / 行号可信） |
| 登录防重入 | 回车可从三处触发，成功跳转前再点会重复 `/login` | `handleLogin` 入口 `if (loading.value) return` |
| 会话超时 | 误触遮罩/ESC/X 会直接登出并丢掉未保存表单 | `closeOnClickModal:false` / `closeOnPressEscape:false` / `showClose:false`，测试钉住 |
| 末页删空 | 30 个 `useCrudTable` 页面 + 任务日志/用户/字典/SCIM 组手写页停在空页 | 单一实现 `pageAfterEmptyResult`，只回退一页且 `total=0` 不触发 |
| 缓存页失败态 | `.catch(() => {})` + `el-empty` 把加载失败显示成"没有缓存"；刷新提示先于请求 | 两页接 `ListEmpty` + 重试；`getCacheNames/getCacheKeys` 返回 `Promise<boolean>`，提示跟着结果 |
| 租户操作 | 删除/恢复失败时拒绝逸出；状态开关失败不回滚 = 页面骗人 | try/catch + DEV 日志 + 开关回滚；接口错误提示仍由拦截器统一负责 |
| 重资源闸门 | 5 → 13 入口，覆盖报表快照/告警评估/http-debug/16 条导出/6 条清空/缓存维护/批量代码生成/消息重投 | `HeavyEntry::ALL` 13、15 个接线文件 / 20 条接线点；单测 10 条全绿；后端全量 1726 passed |
| 静默失败 | IP 库降级 `.ok()`、审计快照序列化回落 `{}`、LocalStore 过期键删除 `let _ =` | 各补 WARN/DEBUG（路径只打 `file_name()`、键名不落日志） |

## 2. 外链判定并轨（b89 N-D 收口）

### 2.1 改了什么

| 站点 | 原写法 | 落法 | 修掉的行为 |
|---|---|---|---|
| `CommandPalette/index.vue` 菜单收集 | `!r.path.startsWith('http')` | `!isExternal(r.path)` | `//host` 先被 `replace(/\/+/g,'/')` 折叠成 `/host`，再当站内路由 push（实际 404） |
| `CommandPalette/index.vue` 全局搜索 | `/^https?:\/\//i` | `isHttp` → 新窗口；`isExternal` → `location.assign`；否则 `router.push` | `//host` 落进 `router.push`；`mailto:/tel:` 落进 `router.push` ⇒ 404 |
| `views/tool/help/index.vue` 联系卡片 | `startsWith('http') \|\| startsWith('mailto')` | `isHttp` → 新窗口；其余 `isExternal` → `location.assign` | `tel:` 静默无动作（卡片可点、可聚焦、`role=link`，按下去什么都不发生） |
| `layout/components/IframeToggle/index.vue` | `/^(https?:)?\/\//i` | `isAbsoluteUrl(url)`（新增命名出口，锚定） | 判定散落；`isAbsoluteUrl` 与 `isExternal` 的语义差写进注释：能否嵌入 ≠ 是否离开应用 |
| `utils/validate.ts` | `isExternal` 不认 `//host` | 正则补 `\/\/` | 协议相对头像/预览（ImagePreview/ImageUpload/user.ts）被当成站内资源拼上 baseAPI |

`http-debugger`（必须绝对 http(s)）与 `webHook` 表单规则（同语义）**刻意不并轨**：它们不是"是否外链"，要求的方向相反（拒绝 `//` 与 `tel:`），并轨会把校验改坏。`HeaderSearch` 的 `indexOf('http')` 是**偏移量计算**（入参已由 `isHttp` 判过、-1 分支已处理），保留并作为带理由的豁免。

### 2.2 守卫

`src/utils/externalLink.guard.test.ts`：

- 真实树：`src/**/*.{ts,vue}`（排除 `*.test.ts`）中旁通写法 0 处；采集面 >300 文件；
- 合成违规：`startsWith('http` / `indexOf('http` / `/^https?:\/\//` / `/^(https?:)?\/\//` 四类必须全部被抓（按 pattern id 集合比对）；
- 合规反例：`isExternal/isHttp/isAbsoluteUrl`、注释里的反例不得误报；
- **豁免活性**：四条豁免（`validate.ts` / `http-debugger` / `webHook` / `HeaderSearch`）逐个必须仍命中，文件不存在或已无命中即红；
- 行号：掩码保持等长，`scanExternalJudgments` 报出的行号指向真实行。

用例：新增 5 条；`validate.test.ts` 补 `isExternal('//host')`、非字符串输入、`isAbsoluteUrl` 三组；`CommandPalette/index.test.ts` 补 `//host` 新窗口与 `mailto:` 交系统处理两条。`vitest` 全量 117 文件 / 1416 例（b89 为 116 / 1402）。

## 3. 前端 UX 与可靠性：失败态、成功提示与状态回滚都锚定"请求结局"

### 3.1 登录防重入

`views/login.vue` 的 `handleLogin` 入口加 `if (loading.value) return`。用户名/密码/验证码三处 `@keyup.enter` 与按钮都能触发同一函数，成功跳转前按钮仍可点；重复登录会累加后端失败/限流计数。`afterLoginSuccess` 已有"成功路径重置 loading"（b89 前修），两处合起来覆盖"连点"与"跳转被守卫拒绝"两个分支。

### 3.2 会话超时弹窗

`useSessionTimeout` 的 `ElMessageBox.confirm` 补 `closeOnClickModal:false`、`closeOnPressEscape:false`、`showClose:false`。Element Plus 默认点遮罩/ESC/关闭都 reject，原 `catch` 直接 `handleLogout()`——一次误触就掉线并丢未保存表单。新增测试断言四个选项（含 `duration:0`）。

### 3.3 删除末页最后一条后停在空页

单一实现：

```ts
export function pageAfterEmptyResult(pageNum: number, rowCount: number, total: number): number {
  return rowCount === 0 && total > 0 && pageNum > 1 ? pageNum - 1 : pageNum
}
```

- `useCrudTable.getList`：空页且 `total>0` ⇒ 页码 -1 并重发；`total=0`（筛选无结果）不重发。
- 手写取数页（`monitor/job/log.vue`、`system/user/index.vue`、`system/dict/data.vue`、`system/scimGroup/index.vue`）接同一函数；任务日志"清空全部"后页码归 1。
- 测试：`useCrudTable.test.ts` 增"末页删空自动回退一页"与"第一页为空不重复请求"两条；全量 1416 例通过。

### 3.4 缓存运维页：失败态与刷新提示

`CacheStats.vue` / `CacheKeys.vue`：

- 原 `.catch(() => {})` + `el-empty` ⇒ 网络故障时页面显示"没有缓存/暂无数据"，且无重试入口。现分别接 `ListEmpty`（`prefixError`/`hotError`/`listError`/`keysError`），失败可重试；成功路径的既有空态文案用默认插槽原样保留。
- `refreshCacheNames()` / `refreshCacheKeys()` 原先"先弹刷新成功再发请求" ⇒ 失败时用户以为数据已更新。现取数函数返回 `Promise<boolean>`，`await` 到成功才提示。
- `getCacheKeys` 选中即记 `nowCacheName`（等成功再记会让失败后的"重试"空转）。
- 清理热 Key 后的静默刷新失败也会落到失败态，不再留旧数据冒充新结果。

### 3.5 租户操作

`system/tenant/index.vue`：

- `handleDelete` / `handleRestore`：`try/catch` 包住 API 调用，成功才提示并刷新；拒绝不再逸出到全局 `errorHandler`/`ErrorBoundary`（否则整页可能被卸载）。
- `handleStatusChange`：接口失败时把开关回滚到服务端真实状态（原实现只在"取消确认"时回滚，API 失败后开关停在用户点击的位置，页面在骗人）。

## 4. 后端：重资源闸门 5 → 13 入口

### 4.1 新增入口与理由

| 入口 | permits | 接线点 | 理由 |
|---|---|---|---|
| `report:snapshot` | 2 | `sys_report_handler` preview / sub_run | 窗口聚合 + 多表 COUNT + JSON 快照；预览与订阅立即执行同成本，共用一桶 |
| `alert:evaluate` | 2 | `monitor_alert_handler.evaluate` | Redis SCAN + 全表 COUNT + sysinfo + 出站；调度器全表评估本身单实例序列，只闸 HTTP 手点入口 |
| `tool:http-debug` | 2 | `sys_http_debug_handler.execute` | 管理员任意 URL 出站，连接/响应体由调用方放大 |
| `export:excel` | 8 | `common/excel.rs::export_to_excel_with_fields` | **16 条导出端点唯一构造点**；逐 handler 接线会留 16 个可漏点 |
| `db:bulk-delete` | 4 | 6 条 `clean` 端点 | 长 DELETE + 防篡改锚点写 + WAL |
| `cache:maintenance` | 2 | `refreshCache` / `clearCacheName` | 无上限 SCAN |
| `gen:batch-code` | 1 | `tool_gen_handler.batch_gen_code` | ≤20 表模板渲染 + 内存 ZIP |
| `msg:outbound` | 1 | `sys_msg_handler.retry_pending` | 批量出站重投（人类触发，非队列） |

取值刻意不做"越小越好"：`export:excel` 取 8、`db:bulk-delete` 取 4，是因为并行集成测试里至少四条导出链/四条清理链会同时跑；取 1~2 会让门禁绿红由并行度决定（AGENTS ㉒），而一个会假红的闸最后一定被人放宽。

导出族闸门保护的是 xlsx 构建/内存峰值与阻塞线程池；DB 读取仍受 `EXPORT_MAX_ROWS=50000` 与连接池约束。这条边界写在 `deploy/README.md`，不藏在注释里。

### 4.2 接线反查

`heavy_entries_are_wired_into_handlers_before_their_work` 的登记表由 5 行扩到 20 行，覆盖 15 个文件（同一入口可多行：报表快照 2、清空族 6、缓存维护 2）。两个方向：

- `ALL` 有而表无 ⇒ 点名哪个成员没接线；
- 表有而 `ALL` 无 ⇒ 点名哪条腐化；
- 逐行仍判"取闸必须排在重活之前"（导出族的重活锚点是 `spawn_blocking(`）。

`ENTRY_COUNT` 作为槽位/计数表/`ALL` 的共用长度，测试同时钉 `ENTRY_COUNT == 13` 与去重后的接线入口数 == 成员数。

### 4.3 端到端形状

`integration_tests/resource_gate.rs` 新增第二个入口的 429 形状：

- 空闸时 `POST /system/report/999999/preview` 穿过闸门落到业务层（400/404，不是 429）；
- 占满两路 ⇒ 429 + 非空 `Retry-After` + 文案点名 `report:snapshot`；
- 释放后同一请求恢复业务结局。

运行态复核：`:8080/metrics` 的 `stepby_resource_gate_permits{entry}` 实测 13 行，数值与代码逐条一致（1/2/2/2/4/2/2/2/8/4/2/1/1）⇒ 不是"只在测试里扩了枚举"。

后端全量：`cargo test -j 4 --lib` ⇒ **1726 passed / 0 failed / 1 ignored，EXIT=0**（b89 为 1725；+1 即本批新集成用例）。新闸门未让并行用例互相 429（若权限取 1~2 会在这里暴露）。

## 5. 后端静默失败收口

| 站点 | 原形状 | 现形状 |
|---|---|---|
| `utils/ip_location.rs` | `reload_xdb(...).ok()`：xdb 降级为 mmdb-only 时原因整个丢掉；加载失败日志里打绝对路径 | WARN 带 `file_name()` + 失败原因；`reload_xdb` 的错误文案不再拼路径；成功日志同样只打文件名 |
| `service/sys_audit_change_service.rs` | 快照序列化失败回落 `"{}"`，变更内容永久丢失且无信号 | `snapshot_json` 统一留痕（表名/主键/哪一侧 + WARN），仍写 JSON 形状的空对象保证下游解析不炸 |
| `shared_store/local_store.rs` | 过期键删除 `let _ = ...`，每次读都重试且无痕 | DEBUG 留痕（键名不落日志，可能含会话标识）；语义仍是返回 None |
| `tests/e2e/backend-log-allowlist.json` | mmdb 缺失告警的正则写死了"路径 + 失败"的旧形状，路径脱敏后会失配 | 正则去掉两侧空格（`加载 mmdb 文件.*失败`），新旧两种格式都能命中；仍是窄匹配，不会吞掉同表其它告警 |
| `repository/sys_alert_rule.rs` | `update_last_fired` 的 `let _ = res.rows_affected`，0 行也返回 Ok | 全仓无调用方（verify-then-delete）⇒ 删除该方法；真正的静默去重在 `claim_fire` 里已返回 `rows_affected` |

## 6. 影响面与不做什么

| 项 | 处置 | 理由 |
|---|---|---|
| N-E ① 档（已有等价防护的入口） | 不再叠闸 | `/ai/chat`（`inference_gate`）、dataset preview（`dataset_gate`）、webhook 重投（排队语义）、backup restore / ipLocation reload（全局互斥）、分片上传 complete（独立 semaphore）各自已有一道语义不同的闸；叠第二道会让两个闸互相顶 |
| N-E 余项（约 20 个 export 之外的 `clean`/缓存/批量出站） | 本批已覆盖到 13 入口；剩余同族入口按"是否真能耗尽资源"逐条留待观测数据 | 不把"所有 POST 都加闸"当质量；`decisions_total{outcome="rejected"}` 才是扩员依据 |
| N-F（`.app-container` 采集锚迁移） | 不做 | 纯测试域，且 (d) 类会把"无作用域点击"变成"有作用域点击"（结论会变）；改它必须重跑并重签 deep 全量，属独立批次 |
| N-G（0 行页数据夹具） | 不做 | 棘轮分母已由承诺面守住；"0 行即 UNRUN"会让每轮必红，结局是被放宽 |
| 陈旧夹具 `seed_diff` | 本批未改种子/迁移，不重跑本体；收口时按需重建夹具 | 本批后端改动不涉及种子值；若复跑发现陈旧夹具，按 b87 ㉚ 的闸处理（当前 exe 重建） |

## 7. 验证凭证

| 门禁 | 结果 | 凭证 |
|---|---|---|
| 后端 fmt / clippy | `cargo fmt --all` + `cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（收口期 webhook 夹具修正后复跑） | `_logs/b90_clippy.log`（首次）/ `_logs/b90_clippy2.log`（最终字节） |
| 后端 lib tests | **1726 passed / 0 failed / 1 ignored / EXIT=0**（夹具修正后单跑 144.49s；最终 80 把电池内再跑一遍 163.66s） | `_logs/b90_libtest2.log` + `_logs/_gates_b90_r3_detail.log` |
| 闸门单测 | 10/10 通过（含真假两侧的接线反查与顺序反证） | `_logs/b90_gate_tests2.log` |
| 前端 vitest | 117 文件 / **1416 例** / EXIT=0（最终字节；`Test Files 117 passed` / `Tests 1416 passed`） | `_logs/_gates_b90_r3_detail.log`（首次凭证 `_logs/b90_vitest.log`） |
| 前端 eslint | 全仓 EXIT=0（最终字节） | `_logs/_gates_b90_r3_detail.log`（首次凭证 `_logs/b90_eslint.log`） |
| 前端 typecheck | `vue-tsc --noEmit` EXIT=0（最终字节） | `_logs/_gates_b90_r3_detail.log`（首次凭证 `_logs/b90_vue_tsc2.log`） |
| 前端构建 | `npm run build:embedded` EXIT=0；入口 `index-D7M9MS6R.js` / 5,813,438 B（最终字节；两次构建之间还有一次 loading 守卫修正） | `_logs/b90_build_vue2.log` |
| 产物新鲜度 | 四路浏览器轮段首预检同读一枚入口 chunk `index-D7M9MS6R.js` / 5,813,438 B ⇒ 结论落在同一份产物上 | `build-freshness.mjs` 实测 |
| 后端构建/重启 | `cargo build` EXIT=0；`:8080` PID 25092；`/health` db UP / redis UP | `_logs/b90_build_backend.log` |
| deep 全量 | **93 模块 / 1366✅ / ❌0 / 32 SKIP / EXIT=0 / 3790.3s**；判定行 1398 = 1366 + 32 + 0 轮内自洽，93 条模块结束行求和 1366/0；`deep-e2e-reqstats.json` 自证 `full=true` / `modulesPlanned=modulesAttempted=93` / `totalVerdictRows=1398` / `envNetworkAbort=0`，窗口 07:20:58.728–08:24:15.751 UTC；对同批 `full3` 跑 `deep-verdict-diff` ⇒ 两轮各 1398 条逐条一致、翻转 0；SKIP 32 == 棘轮基线 | `_logs/_deep_b90_full4.log`（`.exit`=0） |
| main 全量 | **144 功能 / 1265 断言（1257 ✅ + 8 SKIP + ❌0）/ EXIT=0**；与汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源；浏览器会话 06:36:50–07:15:16 UTC，段首预检入口 `index-D7M9MS6R.js` / 5,813,438 B | `_logs/_main_b90_full.log`（`.exit`=0） |
| a11y | **56 路由 / PASS=560 / FAIL=0 / EXIT=0**；逐路由求和 56 行 = 560 = 汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`（求和前剔除 `总计：` 同形行）；段首预检"新鲜且与服务一致" | `_logs/_a11y_b90_r1.log` |
| 80 把门禁 | **PASS 80 / FAIL 0 / UNRUN 0（659s）**；`ENV_ABSENT` 0 条（依赖齐时归因通道静默）；`actgate` 56 页 / 404 动作 / 覆盖 100% / 点击证据 338 / Σt=Σc=59 / backlog 44 / stateLocked 22，`✅ 逐页明细与基线完全一致`；`tenant` PASS（610 文件 / 候选 8 / 差集 0）；`endpcov` PASS（197 路由 / 106 未触达与基线逐条一致） | `_logs/_gates_b90_r3.log` + `_logs/_gates_b90_r3_detail.log`（`.exit`=0） |
| backendlog / operlog | backendlog 窗口 06:30→09:08Z 实测 **2456 条 / 扫描 46 / 已登记 46 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型未触发但生产者仍在 8 / 停顿 0 / 允许表 24 条**；operlog 同窗口 **556 操作 / 94 失败 / 已登记 94 / 未登记 0 / 未命中 0 / 允许表 84 条**；窗口与 deep 全量自证 07:20–08:24Z 相交 ⇒ ㊱ 的闸放行 | `_logs/b90_backendlog_final.log` / `_logs/b90_operlog_final.log` |
| 悬挂提交 | 三仓合计 **20 枚**（根仓 0 / axum 0 / vue 20），全部在基线内，`✅ 无新增不可达提交`；本批新增 1 枚 `dd01e5c` 已按树哈希定性（见 §8） | `docs/optimization/dangling-audit-baseline.json`（20 条 dispositions）+ `_logs/b90_dangaudit_final.log` |

### 7.1 收口期发现与处置

四条都在真跑时暴露、都按"修根因或重跑，不放宽判据"处置：

1. **`endpcov` 首轮 UNRUN：基线断面 ≠ 本轮数据集断面**。本批在 07:20–08:24Z 重跑 deep 之后，基线仍记着上一轮的 22:xx 窗口，判据按 ⑩ 拒绝比对。处置是用本轮数据集**同批重生成** `endpoint-coverage-baseline.json`（`--update-baseline --operlog`）：197 条写路由 / 106 条未触达与旧基线逐条相同、106/106 已签名、`kind=todo` 0 条 ⇒ 换的是断面不是口径；随后 `--gate` PASS。
2. **`tenant` 首轮 FAIL：R3 把闸门标签读成 Redis 键**。`resource_gate.rs` 的 `HeavyEntry::ReportSnapshot => "report:snapshot"` 与断言字符串 `.contains("report:snapshot")` 含 `report:` / `msg:` 前缀，被 R3 报成"无 tid 的 Redis 键"（8 条候选里净增 2 条）。处置是根修 `scripts/tenant-audit.mjs`：`NON_KEY_LINE_RE` 增加 `HeavyEntry::` 与 `.contains(` 两类非键行，并补 2 条自检（闸门标签、断言串必须不报；同时保留"真键 `format!("report:{}", id)` 仍照常报"的方向），自检 27 → **29 条双向**。复跑 `--full --gate` PASS（610 文件 / 候选 8 / 差集 0）。
3. **`libtest` 第二轮 FAIL：webhook 事件的登录来源不可区分**。`TestContext::new()` 的上下文登录会 `tokio::spawn` 火后即忘地派发 `login.success`，负载高时可能在本用例插入 hook 之后才落库，于是同一个 hook 上出现 **2 条** login.success，`left=2 / right=1` 随机红。处置是根修测试夹具：新增 `post_json_from(ip, …)` 以固定来源 IP（198.51.100.42）触发登录，`count_logs_from_ip` 只数该 IP 的投递行——把"等到非零"的竞态换成"只数本次触发的因果链"，且断言仍是**恰 1 条**（方案 C 双发删除的回归锁不减弱）。修后单跑 1726 passed / 1 ignored（144.49s），电池内复跑同数（163.66s）。
4. **deep 与 main 断面跨度 14 小时**：`clickfail` 的 `BATCH_SPAN_HOURS = 8` 判 FATAL。没有调大阈值，而是按"两路必须同批"重跑 deep 全量（full4，07:20–08:24Z），使 main/deep 跨度收窄到 **1.75h**；新轮与同批 `full3` 逐条 diff **0 翻转**，且 SKIP 32 == 棘轮基线。

## 8. 悬挂提交分析

提交后 `dangling_audit.py` 实测三仓合计 **20 枚**（根仓 0 / stepby-axum 0 / stepby-vue 20），其中基线内 19 枚 + 本批新增 1 枚；复跑判据 `✅ 无新增不可达提交`。

本批新增的一枚是 `dd01e5c6d507c404ec9a3c15ba47cb4575eaba81`（`WIP on main: ef25b2f`，提交 `e1e51e6` 时由 lint-staged 留下的备份）。按 ㊲ 先比树哈希，**无需分层回查**：

- `git rev-parse dd01e5c^{tree}` 与提交后的 `HEAD^{tree}` 逐字符相同，均为 `1b5b643a6545341b3b51cd608011b196ba81d6f5`；
- `git diff --name-only dd01e5c HEAD` 的文件数 = **0**；
- ⇒ 结构上不可能携带任何未提交内容；证据已写进基线 `dispositions`（20 条，空证据 0 条）。

三条提交的树哈希对账（㊲ 的提交面闭环）：

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 相等 |
|---|---|---|---|---|
| stepby-axum | `baca8d5` | `bce359f05dcd0dbc9f881202fc595820694ca023` | `bce359f05dcd0dbc9f881202fc595820694ca023` | ✅ |
| stepby-vue | `e1e51e6` | `1b5b643a6545341b3b51cd608011b196ba81d6f5` | `1b5b643a6545341b3b51cd608011b196ba81d6f5` | ✅ |
| 根仓 | `08c6fd9` | `63f5fb5a8460da43d532fe2b0269cffe69bf2989` | `63f5fb5a8460da43d532fe2b0269cffe69bf2989` | ✅ |

收口第二轮根仓提交 `a623fdb`（悬挂证据入基线）同法对账：提交前 `git write-tree` = 提交后 `HEAD^{tree}` = `6f0eaf04aea03977fe957546ada8f16546f3fbfe`。

⇒ pre-commit 钩子（`stepby-vue` 的 lint-staged：`eslint --fix` + `prettier --write`）在提交时**一字未改**：钩子动作在提交前已手跑一遍（`prettier --check` 23 个文件全部匹配、`eslint` 只读 EXIT=0），提交后树哈希与提交前逐字符相同。

不做任何不可逆清理（`git gc --prune` 禁止，b86 N-5）；20 枚的逐枚证据见 `docs/optimization/dangling-audit-baseline.json`。

## 9. 待处置

| 编号 | 事项 | 建议 |
|---|---|---|
| N-90-1 | `export:excel` 闸门在查询之后（构造点），DB 全量读不在闸内 | ✅ **b91 收口**：`resource_gate::precheck` 非持有式前置拒绝挂在受保护路由最内层，闸满时在 DB 全量读之前返回同一 429 契约；构造点许可不变。见 `quality-batch-91-2026-10-25.md` §2 |
| N-90-2 | `alert:evaluate` 的调度器全表评估未占闸 | 调度器单实例串行且与手点共用 `claim_fire` 去重；若要统一，需先给调度器设计"闸满延后"语义，不能静默跳过（b91 维持） |
| N-90-3 | N-F / N-G 仍留给后续批次 | 理由见 §6；改 N-F 必须重签 deep 全量（b91 维持） |
| N-90-4 | 缓存页刷新失败态只在"列表为空"时可见 | ✅ **b91 收口**：非空列表刷新失败保留旧数据 + 顶部错误条；键值详情失败先清旧值再给重试。见 `quality-batch-91-2026-10-25.md` §3 |
