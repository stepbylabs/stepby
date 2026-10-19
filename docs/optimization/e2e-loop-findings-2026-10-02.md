# e2e 大循环发现台账（2026-10-02，第 22 轮测试循环）

> 来源：测试域广度+深度双提升循环（capture-kit 信息捕获 / a11y 全站扫描 / M78-84 新模块 / 恒真断言清理）。
> 状态标记：✅ 已修复 / 📋 已登记待拍板 / ⚠️ flaky 已复验。

## 0. 第 22 轮收尾结果（2026-10-02 深夜追加）

- **a11y 全站扫描：560 PASS / 0 FAIL（EXIT=0）**——从首轮 80 FAIL 逐步清零（见 §7）。
- **vitest：55 文件 827/827 通过**；deep-e2e 1-15 段 298/298（M3/M11 修复后）、3-11 段 EXIT=0、M84 7 PASS/0 FAIL/6 SKIP。
- deep-e2e `--range=N` 单数字解析 bug 修复（`Number.isNaN(undefined)` 假阴性 → `parts[1] ?? start`）。

## 7. ✅ a11y 域清零战役（80 FAIL → 0，逐项根因与修复）

### 7.1 测试脚本层修复（a11y-full.mjs / collect-warnings.mjs）
- **`url.includes('/login')` 子串误判**：`/monitor/logininfor` 撞 `/login` 前缀被误判为登录页，
  整页 10 项连锁 FAIL → 改为 pathname 精确正则 `/\/login(?:[/?#]|$)/`（共 3 处，含登录流程）。
- **死路由清单修正**（两文件同步）：`/system/dashboard` 菜单表（sys_menu）中不存在 → 移除；
  `/monitor/pat` 实际挂载在系统工具目录（menu_id=3560, parent=3 tool）→ 改 `/tool/pat`（补覆盖）。
- **表单控件标签关联口径补全**：EP 复合组件内部 input 的可访问名称由
  ①外层 el-form-item label 文本 ②控件 placeholder ③容器内已选值/占位文本
  （`.el-select__placeholder/.el-select__selected-item` 合并文本，首个匹配可能是 is-hidden 的
  input-wrapper，需 querySelectorAll 拼接）承接，均为 SR 实际可读来源，补全判定不放水。
- **display:none input 过滤**：`getClientRects().length>0 && offsetParent!==null`（el-upload__input
  等隐藏 input 对 a11y 树不可见，属误报）。

### 7.2 应用层修复（13 处 aria-label + 字号 16 处 + 键帽 1 处）
- **表格行内裸奔 el-switch/el-input-number 加 `:aria-label`**（"行名 + 列名"语义，
  全部走现有 i18n 键并逐一核验存在）：system/user、role、dept(orderNum)、menu(orderNum×214)、
  tenant、oauth/provider、oauth/client、webHook、monitor/job、system/rateLimit。
- **autoRefresh 开关 3 处**：monitor/server、health、logtail（active-text 不被 EP 关联到 input）。
- **msgPref 免打扰开关**（form-item 无 label 场景）+ **tool/build 文档链接 a**（title≠可访问名称）
  + **tool/http-debugger icon-only 删除按钮**（`common.delete`）。
- **字号 11px→12px**：`text-[11px]`→`text-[12px]` 7 文件 15 处 + `tool/help` 键帽 `.key-cap` font-size
  12px（中文 11px 渲染发虚，辅助文本 +1px 视觉差异可忽略）。

### 7.3 验证方式
- 单路由复测（--route）快速闭环 → 全量扫描终验；EP 组件 DOM 结构用探测脚本实测
  （_probe_*.mjs，分页器 select 的语义文本在 is-hidden wrapper 之后的兄弟节点）。

## 8. ✅ 暗色模式刷新后丢失（M11 根因，真产品缺陷）

- **现象**：deep M11 在暗色下 goto /system/user 等三页 → 检测到 el-table 纯白背景 → 3 FAIL。
- **根因**：`followSystemDark` 存量迁移默认升级为 true（settings.ts:156-164）→ 手动切暗色后
  整页刷新 → `setupSystemDarkWatcher` 初始 handler 按系统偏好（light）**强制 toggleDark(false)
  覆盖用户手动选择** → 页面回亮色，"白背景"是亮色正常表现。
- **修复**：`toggleTheme()` 中手动切换即视为显式接管——`followSystemDark=true` 时
  `updateUserPrefs({ followSystemDark: false })`（写存档 + user_set 标记 + 解除系统监听）。
- **影响面**：Settings 面板仍可重新打开跟随；ThemeEditor 选色退出暗色时连带退出跟随
  （语义一致：显式编辑即接管）。

## 9. ✅ 接口文档 Swagger iframe 被拒显（M3 根因，真产品缺陷）

- **现象**：M3 控制台错误 `Refused to display 'http://localhost:8080/' in a frame ... X-Frame-Options: deny`。
- **根因链**：前端 iframe src = `VITE_APP_BASE_API + '/swagger-ui/index.html'` = `/prod-api/swagger-ui/index.html`
  → 后端无此路由（/prod-api 前缀仅 API）→ 404 fallback 带 `X-Frame-Options: DENY` → iframe 拒显。
  后端 security_headers 的 swagger 豁免（SAMEORIGIN）本身正常（/swagger-ui/index.html 实测 200+SAMEORIGIN），
  但 iframe 拼了错误前缀永远打不中豁免路径。
- **修复**：①`swagger/index.vue` src 改同源页面路径 `/swagger-ui/index.html`（Swagger UI 是页面不是 API）；
  ②`vite.config.ts` proxy 补 `'/swagger-ui'` 转发（dev/preview 下同样可用）。

## 1. 📋 后端列表排序参数全库未消费（P1 功能缺口，需拍板）

- **现象**：所有服务端分页列表页（登录日志/操作日志等）表头排序箭头可点击、前端也真实发出了
  `orderByColumn` + `isAsc` 查询参数，但**列表顺序永远不变**。
- **根因**：
  - `sys_logininfor_service.rs:58` / `sys_oper_log_service.rs:66` 的 `From<PageDomain>` impl 把
    `order_by_column` / `is_asc` 硬编码为 `None`；
  - 全库没有任何 service 消费 `PageDomain.order_by_column`（排序参数在服务层被丢弃）。
- **影响面**：所有走 `PageDomain` 的服务端分页列表（几十个页面）排序均为"假实现"。
- **修复方向（需拍板，改动面大）**：
  1. 方案 A（保守）：只在登录日志/操作日志两个 service 支持白名单列排序（列名映射到真实列 + 防 SQL 注入白名单）；
  2. 方案 B（完整）：在 sea-orm 查询构造层统一接入 `PageDomain` 排序（列名→数据库列的映射表 + 白名单校验），全列表生效。
- **附带发现**：前端透传风格不一致——部分页面发 `isAsc=ascending/descending`（EP 原生），部分发 `asc/desc`（若依风格），后端若实现需同时兼容或统一。

## 2. ✅ TagsView 下拉菜单命令 handler 拼写错误（真功能 bug）

- `src/layout/components/TagsView/index.vue:81` 模板绑定 `@command="handleDropdownComman"`（少 `d`），
  而 script 定义是 `handleDropdownCommand` → **标签页下拉菜单的"关闭其他/关闭左侧/右侧/全部关闭/全屏"全部静默失效**。
- 已修正绑定；vue-tsc 通过。

## 3. ✅ 全局组件 a11y 修复（无障碍域全站扫描暴露）

- `LangSelect/index.vue` / `SizeSelect/index.vue` 触发器加 `:aria-label`（i18n 新键 `langSelect.triggerAriaLabel` / `sizeSelect.triggerAriaLabel`，zh+en）。

## 10. ✅ 第 22 轮后续循环：deep 16-77 段 + main.mjs 75 功能全绿（M77 列清单修正）

- **执行方式**：deep-e2e 16-77 按 7-8 模块/段分 8 段前台跑（后台 run_in_background 实测 120s 被截断，
  无 FAIL/Error 标记、日志停增长即为截断特征；前台 + timeout=600000 是可靠配方）。
- **结果**：16-23 / 24-30 / 31-38 / 39-45 / 46-53 / 54-60 / 61-68 段一次全过（EXIT=0）；
  69-77 段首跑 M77 租户管理 2 FAIL。
- **M77 根因**：测试脚本列清单停留在旧租户模型（期望「负责人/leader」「用户数/userCount」），
  而产品已演进为「租户短码/联系人/租户套餐/主域名/已用上限/到期时间」（i18n `system.ts` tenant 域
  无 leader/userCount 键，后端字段亦无）→ **脚本过时期望，非产品缺陷**。
- **修复**：`deep-e2e.mjs` M77 columns 清单对齐真实列集（租户 ID/租户名称/租户短码/联系人/租户套餐/
  已用上限/状态/创建时间），M77 复跑 15/0 全过。
- **main.mjs 回归**：75 功能分 5 段（1-15/16-30/31-45/46-60/61-75）全绿 EXIT=0。
  捕获到的 403/401/JSON 解析失败 WARN 均为负路径测试的预期产物（fail-closed 权限拒绝、
  令牌失效、危险扩展名上传拒绝等）。
- **后台任务铁律补充**：`run_in_background` 的 PowerShell 任务同样吃 120s 默认超时，
  长套件（>2 分钟）必须前台 timeout=600000 分段跑，或 Start-Process 分离 + PID 记录轮询。
- `TagsView/index.vue` 下拉触发 span 加 `:aria-label`（新键 `layout.tagsView.tagActions`，zh+en）。
- 判定依据：a11y-full.mjs 每路由均报「交互元素可访问名称缺失」3 处，均为全局组件，一次修复全站生效。
- 残余（未修，影响面在 EP 组件内部）：`el-select__input`（role=combobox）无标签关联——需各页面给 el-select 传 aria-label，量大，登记待专项。

## 4. ⚠️ main.mjs 功能 50 / 52 偶发 flaky（已复验为通过）

- 功能 50「参数值列渲染行内编辑单元格」：`page.goto: Timeout 30000ms exceeded`；单跑 exit=0。
- 功能 52「新增后列表出现该用户行」：`rows=0`（列表渲染/查询竞态）；单跑 exit=0。
- 处置：本轮按 flaky 复验处理；后续可给 `searchBy` 后加 `waitForResponse`/重试窗（测试健壮性专项）。

## 5. 📋 msg channel 发送测试返回未翻译错误 key

- M80 捕获：`POST /system/msg/channel/test/27 → 400 {"code":400,"msg":"error.msg.mail_disabled"}`。
- 后端返回 i18n key 原文（`error.msg.mail_disabled`），前端若直接 Toast 展示则为英文 key。
- 处置建议：确认前端错误码翻译映射是否覆盖 `error.msg.*` 前缀；若无，补前端映射或后端按 Accept-Language 返回已翻译文案。需拍板归属侧。

## 6. ✅ 测试工程化改进（本轮落地）

- `tests/e2e/capture-kit.mjs`：统一信息捕获（Toast 实时回传 / HTTP>=400 响应体 / 慢请求 / console / swallowed / 后端日志摘要），接入 main.mjs 与 deep-e2e（runner.mjs）。
- deep-e2e：64 处 `|| true` 恒真断言 → `recordSoft`；74 处「跳过即判绿」→ `recordSkip`（SKIP 三态，runner 汇总 TOP5）。
- 新测试域：`a11y-full.mjs`（全站无障碍 9 项检测）。
- 新模块：deep-e2e M78-M84（报表/子报表、webHook+日志、msg 三页、oauth provider 启停、cache 清除、file 批量删、列排序真实点击）。
- 已知注入坑：addInitScript 阶段 `document.documentElement` 为 null，MutationObserver 必须 `observe(document)`。

## 11. ✅ §1/§5 拍板后专题修复：排序统一层全列表接入 + i18n 双语补齐（2026-10-03 凌晨）

> 福哥拍板：「问题1 执行方案B 专题修复；问题2 按建议优化修复」。

### 11.1 方案 B：动态排序统一层（`src/common/sort.rs`，新）

- **三层防线**：①`PageDomain::sanitize_order_fields()` 格式白名单（标识符字符集 + 方向枚举）；
  ②`sort::resolve_column()` 列名白名单（camelCase→snake_case 归一后必须命中 `SORTABLE_COLUMNS`，
  未命中回退默认列）；③sea-orm `Column` 枚举 + `QueryOrder` 参数化 ORDER BY，零字符串拼接。
- `apply_order(query, order_by_column, is_asc, allow, default)`：keyset 深分页与动态排序互斥
  （last_id 携带时固定 PK DESC）；`parse_direction` 兼容 asc/ascending/desc/descending。
- **接入规模**：16 个 service 文件 26 处 `From<PageDomain>` 全部透传 + sanitize；22 个 repository
  分页函数加 `sort: Option<SortOrder<Column>>` 尾参；handler 字面量连带修复 3 处
  （sys_oper_log_handler.rs:199、sys_web_hook_handler.rs:205/462、data_scope_tenant.rs:32）。
- **白名单排除列**：config_value（大文本）、password、web_hook secret、oauth client_secret、
  tenant_id 等内部列——密钥/大字段不可作为排序键。
- **特殊适配**：sys_config `find_effective_page`（DB+内存合并）用 `sort_models_by` 内存排序；
  sys_notice_read 原生 SQL 联表白名单用 `(prop, SQL列表达式)` 二元组；gen_table 三方言
  ORDER BY 动态化（`DbTableSortColumn`）。
- **验证**：cargo check 0 error；clippy -D warnings 0 error；cargo test **1060/1060**（67.53s）；
  新增 e2e 排序专项 `stepby-vue/tests/e2e/sort-verify.mjs`（API 级 8 用例）**8/8 全绿**——
  白名单内列 asc/desc 行序单调（50/50 样本）、白名单外列回退默认、非法 isAsc 回退 Desc、
  新接入表 config/user 生效。
- **⚠️ e2e 假阳性教训**：首轮 3/8 失败全是 asc 用例、desc 全"过"——根因是 8080 跑着改造前的
  旧二进制（排序参数被旧 serde 静默忽略，desc"通过"全是默认排序假阳性）。**改后端代码后必须
  重启服务进程再跑 e2e**。重启配方：`cargo build` → 清理进程环境重复 Path/PATH/path 键
  （本机实测 3 个变体并存，Start-Process 环境块重建会炸「字典关键字重复」）→
  Start-Process 启动 exe（CWD=仓库根）→ HTTP 探活。

### 11.2 问题 2：i18n 未翻译 key 双语补齐 + 防回归测试

- **根因升级**：`error.msg.mail_disabled` 不是单个 key 缺失——zh-CN.yml 整个 `msg:` 域缺失
  （channel/template/log 三域共 14 key：channel_not_found/disabled/code_duplicate/type_invalid/
  in_use/id_invalid、config_json_invalid、mail_disabled、template_not_found/disabled/
  code_duplicate/id_invalid、log_not_found/id_invalid，含 %{channel_type}/%{channel_name} 插值）。
- **连带真实缺失**（代码在用、双文件或单文件缺）：`msg.success.operation`、`log.auth.tenant_grace/
  tenant_disabled`（代码用 3 层 key 而 yml 挂在 error.auth 2 层——域错位，zh 补 3 层真值）、
  `error.oauth.provider_type_invalid/enabled_invalid/client_id_required`、
  `error.common.invalid_param`、en-US 独缺 `error.rate_limit.service_unavailable/too_many_requests`、
  `error.gen.invalid_table_name_with_value`、`excel.sheet.user_import`。共 **21+ key** 双语补齐。
- **防回归测试**（`src/integration_tests/i18n_keys.rs`，新）：正则扫描 src/**/*.rs 的
  `tr!("key"` 字面量（过滤 `//` 注释行防示例 key 误报）+ 简易缩进栈解析两个 locale YAML，
  断言每个 tr key 在双文件都存在；内嵌基准 key 自检防解析器静默失效（fallback=zh-CN 会让
  行为判定漏报 en 缺失，故必须直接比对 YAML 源文件）。

### 11.3 遗留收口

- §1（排序未消费）、§5（mail_disabled 未翻译）均已修复闭环，本节为终态记录。
- 前端仅 3 页真实透传排序且 isAsc 已统一 asc/desc（§1 附带发现的「风格不一致」复核不成立，
  EP `ascending/descending` 在请求层已归一）。

## 12. ✅ a11y-full.mjs 验证闭环：limit=8 链路验证 + 全量 56 路由（2026-10-03 凌晨）

> 第 22 轮建立的 a11y 巡检域当时因 8080 服务不可达挂起（任务链 #5→#3→#4）；
> 本轮 8080 已由新二进制恢复（`GET /login` 200），阻塞解除后按序闭环。

### 12.1 执行结果

- **limit=8 链路验证**：8 路由（/index、/dashboard、/workbench、system/user|role|dept|menu|post）
  × 10 检查项 = **PASS=80 FAIL=0**，EXIT=0。
- **全量验证**：56 路由 × 10 检查项 = **PASS=560 FAIL=0 RECORDS=560**，
  汇总「未发现无障碍问题」，每路由统计全 `FAIL=0`。
- 9 项检测（键盘可达性/交互元素名称/图片 alt/表单标签/标题层级/页面语言/语义地标/前景背景色/字号）
  在全部路由无一处异常——§3 的全局组件修复（skip-link/sidebar-logo/user-avatar `:aria-label`）
  与 EP 复合组件表单标签判定口径在全站范围得到确认。

### 12.2 运行环境坑复现实证（与 §3 铁律一致）

- **`run_in_background` 同样吃 120s 默认超时**：全量首跑后台任务 2m01s 被杀、stdout/stderr 全空
  （管道缓冲未刷出即终止）；被杀前日志显示已扫至第 41/56 路由且全 PASS，脚本健康。
- **配方**：Start-Process 分离 + `-PassThru` 记 PID + 前台 Start-Sleep 轮询到进程退出
  （全量实际仅 ~3 分钟：分离进程无宿主开销，浏览器/资源缓存复用后每路由 ~3s）。
- **环境块 Path 三变体坑再次实证**：`path-variants=Path,PATH,path` 并存，Start-Process 前
  循环 `SetEnvironmentVariable($null,'Process')` 清到剩 1 个 `Path` 再启动，未触发
  「字典关键字重复」崩溃。

## 13. ✅ M 级功能运行时验收：mlevel-verify.mjs 16/16（2026-10-03 13:35）

> M 级对标缺口全量落地后的真实链路验收。新测试域：`tests/e2e/mlevel-verify.mjs`
> （纯 API 级、redis 真码登录、16 用例，复用 test-config.mjs + fetchCaptchaForApi）。

### 13.1 验收结果（8080 新二进制）

- M1 变更留痕 / M2 告警规则 / M3 事件目录（16 种子）/ M4 db-pool（dbKind 真实统计）/
  M5 全局搜索 / M6 verify-chain 全 PASS。
- **M7 AK/SK 端到端 10 段**：创建(withAk) → SK 明文仅响应一次 → 正确签名 200 → 错签 401 →
  同 nonce 重放 401 → rotate 后旧 SK 失效/新 SK 生效 → 吊销 401，全 PASS。
- M8：`/api-docs/openapi.json` 全部新域 6 路径注册断言（paths=278）。
- 回归：cargo test --lib **1096/1096**、sort-verify 8/8、clippy --all-targets 0。

### 13.2 修复项

- `open_profile` 漏 utoipa 注解与 docs.rs 注册 → 补齐（私有 fn 需 `pub(crate)`
  才能被 paths 宏引用，`AjaxResult` 全路径 `crate::common::response::AjaxResult`）。
- flaky 两用例确定性修复：`test_dict_type_chain` 固定键 `it_test_dict` → 运行时唯一后缀
  （跨运行残留使 `rows==1` 断言偶发翻车）；`test_http_debug` `timeoutSecs` 2→8
  （并行负载下 SQLite 单写者排队容差）。
- **脚本陷阱教训**：M7 假失败根因是 assertOk 返回值未接收（取了原始 resp.data）——
  双通道对照（fetch vs http_request 同请求）定位到脚本自身；e2e 失败先分清
  「功能挂」vs「脚本取值 bug」。
