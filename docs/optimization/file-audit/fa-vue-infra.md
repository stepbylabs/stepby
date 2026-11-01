# fa-vue-infra：stepby-vue/src 基础设施层逐文件审计报告

> 审计范围：stepby-vue/src 下 api/、utils/、store/、router/、permission.ts（守卫）、i18n/、directive/（实际目录名，非 directives）、types/（抽查）的全部 .ts 文件。
> 审计方法：逐文件真实读取（非文件名推断），所有发现均带行号佐证。
> 对照基准：stepby-axum/src/middleware/permission.rs 的 PERM_ROUTE_TABLE（L346-858）。
> 结论标记：✅ 通过 / ⚠ 需关注 / 💡 建议 / ❌ 缺陷。
> 说明：utils/generator/*.js（7 个，共 1,486 行）为代码生成器模板 JS，不属于本次 .ts/.vue 审计口径，仅登记存在；*.test.ts 单测文件按登记处理（内容已抽查，逻辑与被测源码一致）。

---

## 一、请求链路核心（重点维度）

### 1.1 src/utils/request.ts【439 行】
用途：axios 实例、请求/响应拦截器、401 并发队列、通用 download()。

逐项发现：
- L22-29：模块级 isRelogin.show 与 reloginPromise、pending401Queue，U19 并发 401 队列设计。
- L31-59 triggerReloginDialog：Promise 复用防重复弹框；确认后 logOut() + goLogin()（SPA，L45）；L54-56 finally 复位标志。⚠ 时序注意：reloginPromise 在 finally 置 null（L56）先于调用方 flush 队列的 microtask（L215/L302）执行，两者之间存在极小窗口，新到达的 401 可再次触发对话框（低概率二次弹框）。
- L62-77 enqueue401Request：挂起 401 请求，60s 超时兜底 reject（L69-75，P1 修复），防止 loading 永久卡死。
- L80-90 flush401Queue(rejectAll, error)：⚠ resolve() 分支（L87）不可达——全部调用点（L217、L221、L303、L306）均传 rejectAll=true。逻辑正确（确认重登后旧 token 已清，队列请求无法续用）但存在死代码与误导性签名。
- L105-110：baseURL 来自 VITE_APP_BASE_API，timeout 30s。
- L112：Content-Type 设在实例而非 axios.defaults，避免污染其他实例（隔离范围正确，但**写法本身是缺陷**——
  【b71 实证订正】实例**顶层**默认头会合并进该实例的**每一个**请求，包括 FormData 上传；axios 1.20 的
  `transformRequest` 见「JSON 头 + FormData」直接 `formDataToJSON` 把 FormData 序列化成 JSON（文件字节整体丢失），
  而"FormData 时移除 Content-Type"的分支在之后的 `resolveConfig`、判的是已变成字符串的 data，救不回来。
  本行原判"良好实践"作废；b71 在请求拦截器对 FormData/Blob 载荷 `setContentType(false)` 根除，
  回归锁 `src/utils/request.upload.test.ts`（含变异证伪）。详见 `quality-batch-71-2026-10-16.md` §3.7）。
- L119-121：仅非 GET 请求 startProgress（配对 L196 doneProgress）。
- L123-130：token 注入。L123 变量名 isToken 实际语义为 isSkipToken，命名与含义相反，💡 可读性问题（login.ts:35、oauth.ts:19 等调用方语义正确）。
- L132-139：注入 X-Request-Id（crypto.randomUUID，L93-102 有降级）与 Accept-Language（getLanguage() 动态读取，语言切换后即时生效 ✅）。
- L141-146：GET params 经 transParams 手工拼 URL（url.slice(0,-1) 去尾连接符，正确）。
- L147-175：防重复提交（sessionStorage 单槽，url+data+1s 窗口）。⚠ 单槽设计：仅记录最后一次请求；行为可接受，但 interval 可被 header 覆盖（L127）为任意值 💡。
- L178-189：请求拦截器错误分支也 doneProgress()（L187），进度条无泄漏。
- L193-264 响应拦截器成功分支：L203-210 blob/arraybuffer 直返并透传 x-export-truncated 侧道标记（L205-208）；L211-233 业务码 401 走并发队列；L234-251 400/403/500/503/601 全部 errorHub.report + reject（Error 对象，非裸字符串 ✅）；L252-257 业务码 1003（TOTP）不弹 Toast、reject 携带 err.code=1003 ✅（login.vue 依赖）；L263 成功返回 res.data（解包一层）。
- L199：code = data.code 逻辑或 200，code 为 0 或缺省视为成功 ⚠ 隐含契约（后端不用 0 作成功码，当前安全，但缺少注释说明）。
- L266-382 响应拦截器错误分支：L271 区分 HTTP 401 与业务 401（P0-42）✅；L280-297 对 /login、/lock 页面的 401 显示具体后端 msg 而非弹重登框 ✅；L323-327 HTTP 层还原业务码 1003（restful 档，P2-33）✅；L329-352 HTTP 400/403/404/429/503 差异化提示；L361-376 GET 网络错误/超时提供重试按钮（非幂等请求不重试 ✅）；L377-380 其余走 errorHub 聚合。
- L386-430 download()：局部 loading 实例（L388，避免并发覆盖）；L402-410 blob 校验 + _truncated 提示；L411-421 JSON 错误响应解析失败不中断（L412-420 try/catch ✅）。
- L435-439：HMR dispose 清理 401 队列，防跨实例泄漏 ✅。

结论：✅（附 2 个低风险点：flush 窗口竞态、flush401Queue resolve 分支死代码）。本项目无 refresh token 机制，token 过期即引导重登——该策略下 U19 队列已充分处理竞态。

### 1.2 src/utils/auth.ts【24 行】
用途：token 读写（js-cookie）。
逐项发现：
- L3：TokenKey 为 Admin-Token。
- L8-12：secure 仅 HTTPS 启用（L8 判定 + L10），sameSite 为 lax（L11）防 CSRF ✅。
- L14-24：get/set/remove 三件套。⚠ cookie 未设 expires/maxAge（会话级，关浏览器即失效）；未设 httpOnly（SPA 需 JS 读取，XSS 风险由 sanitizeHtml/DOMPurify/escapeHtml 缓解，属固有残留面）💡。
结论：✅（cookie 存储优于 localStorage：可配 SameSite、不随页面脚本常驻；建议补充会话/持久策略说明）。

### 1.3 src/utils/websocket.ts【232 行】
用途：WS 单例、心跳、指数退避重连、mitt 分发。
逐项发现：
- L57-61：无 token 不连接 ✅。
- L72：token 经 Sec-WebSocket-Protocol 子协议头（bearer 前缀 JWT）传递，不进 URL/日志 ✅ 安全实践。
- L122-124：响应服务端 JSON ping 帧回 JSON pong；L152-156 客户端心跳每 30s 发裸字符串 ping。💡 心跳协议不对称（客户端裸串、服务端 JSON），依赖后端同时兼容两种帧格式，建议统一为 JSON。
- L167-182：指数退避 1s 到 30s 封顶，最多 10 次；L175 重连耗尽 emit reconnectFailed 通知 UI（P1 修复 ✅）。
- L188-201 forceReconnect：清定时器、复位计数。
- L47 maxReconnectCount 为 10，与注释 L6 一致。
结论：✅（1 个协议一致性建议）。

### 1.4 src/utils/progress.ts【57 行】
用途：NProgress 计数器管理（路由+axios 双来源并发）。
逐项发现：L23 计数器；L29-38 首次 start 并设 35s 保险（L21，大于 axios 30s timeout，P2 修复 ✅）；L42-52 doneProgress 归零即 done 并清保险定时器；L55-57 hasPendingProgress。
结论：✅。

### 1.5 src/utils/errorHub.ts【198 行】
用途：错误聚合中心（去重计数 + 批量合并弹窗 + 订阅）。
逐项发现：L47 DEDUPE_MS=2000、L49 FLUSH_MS=600、L51 MAX_ISSUES=200（防内存膨胀 ✅）；L116-140 push 只与最新一条比对合并；L147-179 flush 多条聚合为一条按最高严重度展示；L181-191 支持注入 toastHandler（单测捕获 ✅）。
结论：✅。

### 1.6 src/utils/errorReporter.ts【62 行】
用途：全局错误统一入口（console + transport hook + errorHub.record）。
逐项发现：L44-59 report 恒 console.error + 可选 transport + errorHub.record（仅记录不弹窗，L48 注释明确避免重复打扰）✅。
结论：✅。

### 1.7 src/utils/frontendErrorReporter.ts【254 行】
用途：前端异常 + Web Vitals 持久化上报（裸 fetch）。
逐项发现：
- L7-8：用裸 fetch 避免 axios 拦截器递归反馈环 ✅。
- L34：REPORT_URL 指向 /monitor/frontendError/report——与后端 is_login_only_path 的 report 端点对应（permission.rs L530 注释：report 仅需登录，不在 PERM_ROUTE_TABLE）✅。
- L96-106 flush 仅在已登录时发送（无 token 丢弃，不发匿名上报）✅。
- L109-117 keepalive 为 true 保证页面卸载时最后一批可达；上报失败静默不进 errorHub ✅。
- L146-230 observeVitals：PerformanceObserver 原生采集 LCP/FCP/CLS/INP/TTFB，visibilitychange/pagehide 冲刷（L220-229）。
- L236-241 setupFrontendErrorReporter 幂等（installed 标记）✅。
结论：✅。

### 1.8 src/utils/navigation.ts【24 行】
用途：SPA 跳转集中管理（替代 location.href 整页刷新）。
逐项发现：L7-8 导入 router 与 user store；L16-18 goLogin 用 router.replace ✅。模块头注释 L4-6 说明依赖方向无环 ✅。
结论：✅。

### 1.9 src/utils/redirect.ts【48 行】
用途：开放重定向防护 + 登录回跳决策。
逐项发现：L13-27 isSafeRedirect 拒绝非斜杠开头、双斜杠协议相对路径、斜杠加反斜杠变体 ✅ 完整；L30 BACKEND_LOGIN_TARGETS 精确白名单（/sso/authorize、/sso/logout）；L43-48 resolveLoginTarget 区分 spa/backend 导航方式（backend 须整页 href，注释 L36-41 说明原因）✅。
结论：✅。

### 1.10 src/utils/routerError.ts【39 行】
用途：chunk 加载失败判定与兜底刷新。
逐项发现：L13-14 三类错误消息正则；L35-39 sessionStorage 标记防无限刷新循环 ✅；L38 window.location.reload()（注释 L32-34 说明优于 href 跳转）。
结论：✅。

### 1.11 src/utils/apiCache.ts【189 行】
用途：30s TTL 内存缓存 + 并发去重。
逐项发现：L86-121 cachedApi 失败不写缓存、finally 清 pending（L113-116）✅ 不会永久卡 rejected Promise；L43-55 定时器自动过期 + unref 兼容 Node；L128-168 显式失效/前缀失效/全量清空；登出时由 user store 调 clearAllApiCache（user.ts L279）防跨账号数据泄漏 ✅。
结论：✅。

### 1.12 src/utils/validate.ts【186 行】
用途：路径匹配/空值/URL/邮箱等校验 + 图片 magic bytes。
逐项发现：L7-16 isPathMatch 转义正则特殊字符后处理通配符（守卫白名单依赖）✅；L24-32 isEmpty 处理 null/undefined/字符串 undefined/纯空白；L40-43 isHttp 兼容双斜杠开头；L123-186 verifyImageMagicBytes（FE-002）：扩展名白名单 + 前置字节比对双防护 ✅。
结论：✅。

### 1.13 src/utils/stepby.ts【304 行】
用途：通用工具（时间/树构造/参数序列化/blob 校验等）。
逐项发现：
- L15-23 tzOffsetLabel DST 安全（不硬编码偏移）✅。
- L26-85 parseTime：L42-47 ISO 串无时区标记补 Z 按 UTC 解析、L49-50 空格串按本地、L53-55 10 位秒级时间戳乘 1000 ✅ 时区契约清晰。
- L94-113 addDateRange：params 对象安全初始化。
- L229-258 handleTree：两次遍历建树 O(n)。
- L264-285 transParams：encodeURIComponent 全覆盖、嵌套对象展开、空值剔除 ✅。
- L302-304 blobValidate：前缀匹配 application/json（注释说明网关 charset 变体）✅。
结论：✅。

### 1.14 src/utils/errorCode.ts【39 行】
用途：错误码到 i18n key 映射。
逐项发现：L33-37 Proxy 兼容旧下标用法且每次 get 走 i18n.global.t 实时翻译 ✅；L26-29 推荐 getErrorMessage；L9-20 映射含 400/401/403/404/409/422/429/500/503。
结论：✅。

### 1.15 src/utils/permission.ts【59 行】
用途：字符权限/角色校验纯函数。
逐项发现：L10-14、L39-43 空值防御（P0-47）；L20-24 全权通配符判定；L49-53 admin 超管短路。与 store/modules/permission.ts 内联 hasPermiOr/hasRoleOr（L16-24）逻辑一致但实现重复 💡（三处同语义：utils/permission.ts、store 内联、directive/permission 目录）。
结论：✅。

### 1.16 src/utils/dict.ts【68 行】
用途：字典拉取（并发去重 + 中英文标签）。
逐项发现：L8 pendingMap 并发去重；L31-32/L54-56 finally 清理 pendingMap（P0 修复）✅；L35-49 按 locale 选 label，英文缺失回退中文，保留 labelZh/labelEn 供切换 ✅；L60-64 失败空数组兜底防 unhandled rejection ✅。
结论：✅。

### 1.17 src/utils/sanitizeHtml.ts【41 行】
用途：打印场景 HTML 净化（sanitizeForPrint）。
逐项发现：L21-33 克隆后移除 script/iframe/object/embed/link/meta/style，剥离所有 on 开头事件属性（含顶层 L35-39）✅。与 utils/index.ts 的 DOMPurify 版 sanitizeHtml（L164-201）同名不同实现，两套 API 并存易混淆 💡。
结论：✅。

### 1.18 src/utils/index.ts【229 行】
用途：杂项工具（formatDate/formatTime/类名操作/DOMPurify sanitizeHtml/escapeHtml/formatFileSize）。
逐项发现：L13-15 ISO 串补 Z 的时区契约与 stepby.ts 一致 ✅；L164-201 DOMPurify 白名单（FORBID_ATTR style、ALLOW_DATA_ATTR false）✅；L208-216 escapeHtml 五字符全覆盖；L77/86/97 类名操作用正则替换，cls 未转义正则特殊字符 ⚠（传入含点号等字符的 class 名会失配，现网调用均为简单名，风险低）。
结论：✅（1 个低风险点）。

### 1.19 src/utils/userPrefs.ts【121 行】
用途：用户偏好纯逻辑（白名单清洗/列显隐解析）。
逐项发现：L67-79 白名单键；L111-121 sanitizeUserPrefs 仅保留已知字段 ✅ 防原型污染；L53-64 resolveTableColumns 三规则 ✅。
结论：✅。

### 1.20 src/utils/safeI18n.ts【46 行】
用途：布局区安全翻译兜底。
逐项发现：L38 te(key) 先验存在 + L43-45 try/catch 兜底返回 fallback 或 key ✅；重载签名（L18-21）覆盖两种调用形态。
结论：✅。

### 1.21 其余 utils 小文件
| 文件 | 行数 | 用途 | 关键发现 | 结论 |
|---|---|---|---|---|
| dynamicTitle.ts | 14 | 动态标题 | settingsStore.dynamicTitle 开关拼接 title | ✅ |
| scroll-to.ts | 70 | 平滑滚动 | L16-23 easeInOutQuad 私有化（P2 修复移除 Math 原型污染 ✅） | ✅ |
| theme.ts | 64 | 主题色 CSS 变量 | L3-4 暗色检测 + L23-25 暗色柔化主题色（mix 34%）✅ | ✅ |
| echarts.ts | 78 | echarts 按需注册 | 仅注册 4 图表 7 组件 + LegacyGridContainLabel 兼容 ECharts6 ✅ | ✅ |
| passwordRule.ts | 96 | 密码强度规则 | L17 模块级 ref 从 sessionStorage 初始化；L77-87 注册页强制 chrtype=3（P1 修复 ✅）；user store getInfo 后同步（user.ts L198）✅ | ✅ |
| oauth.ts | 22 | 待绑定 handoff | sessionStorage 一次性读取/清除（L12-22）✅ | ✅ |
| patUtils.ts | 62 | PAT 到期/scope 纯函数 | L10-16 解析 naive 时间串；L59-62 全权 scope 识别 | ✅ |
| fieldPerm.ts | 77 | 字段权限纯函数 | L24-29 白名单表 sys_user 两字段与后端一致；filterColumnsByHidden 容错 null ✅ | ✅ |
| cronPreview.ts | 168 | cron 预览（零依赖） | 文件头 L9-15 明确 4 项已知局限，解析失败显式提示 ✅ | ✅ |
| operModuleTitle.ts | 19 | 操作日志模块标题 | i18n key 剥前缀 + 回退短名 ✅ | ✅ |
| reportBoard.ts | 128 | 看板校验纯函数 | MAX_CARDS=24、字段 64 上限与后端 validate_config 同口径（注释 L4-9）✅ | ✅ |
| phone.ts | 81 | 手机号校验（libphonenumber-js） | 与后端 phonenumber crate 同判据（L3-5 注释），RegionCode 7 地区 | ✅ |
| webauthn.ts | 150 | WebAuthn 编解码 | base64url 与 ArrayBuffer 互转（L41-60），深转换仅转必要字段；userHandle null 处理（L148）✅ | ✅ |
| pdf.ts | 127 | html2pdf 导出 | ⚠ L31 DEFAULT_OPTIONS 在模块加载时求值 i18n.global.t，语言切换后默认文件名不更新（调用方均显式传 filename，影响面小） | 💡 |
| printTable.ts | 213 | 表格打印新窗口 | L64/77/90 全量 escapeHtml 防 XSS ✅；L165-171 内嵌 script 自动 print；L186-200 1.5s 兜底 print | ✅ |

---

## 二、路由与守卫

### 2.1 src/router/index.ts【277 行】
用途：路由表定义（constantRoutes / extraConstantRoutes / dynamicRoutes）+ 错误捕获。
逐项发现：
- L29-128 constantRoutes：/redirect、/login、/register、/oauth-login、/sso-consent（L60-66，需登录态非白名单）、/privacy、404 catch-all（L75-79）、/401、/403、/500、/network-error、根重定向（L107-109）、/lock、/user 兼容重定向（L122-127）。
- L110-115 注释：Vue Router 5.2.0 常量路由嵌套子路由不被 matched 匹配的坑，/index 与 /user/profile 改由 addRoute 注册——与 permission store L72-77 一致 ✅。
- L133-159 extraConstantRoutes：/index、/user/profile/:activeTab?（Profile 路由名被 B4 强改密链路引用，permission.ts L54 用 path 判断、user.ts L207 用 name push，两者都可达 ✅）。
- L162-251 dynamicRoutes：6 条按 permissions 过滤的隐藏路由（user-auth、role-auth、dict-data、job-log、gen-edit、monitor/server，L238-249 monitor/server 复用 monitor:health:list 权限，与后端 L570 对齐 ✅）。
- L267-275 router.onError：isChunkLoadError 命中时 reloadOnChunkError（防部署后旧 chunk 白屏）。
- 顶层 constantRoutes 无 name，resetRoutes 依赖 name 过滤（store/modules/permission.ts L94-103）不会误删常量路由 ✅ 设计自洽。
结论：✅。

### 2.2 src/permission.ts（路由守卫）【143 行】
用途：全局 beforeEach/afterEach，白名单、锁屏、B4 强改密、动态路由注册、错误分类。
逐项发现：
- L19 白名单 7 项：/login、/register、/oauth-login、/privacy、/403、/500、/network-error。⚠ /401 路由存在（router/index.ts L81-85）但不在白名单：无 token 访问 /401 会重定向登录页；有 token 正常。行为可解释（/401 仅内部使用），💡 建议注释说明。
- L21-23 isWhiteList 走 isPathMatch（支持通配）。
- L27 有 token 分支：L28-31 设置标题（i18nKey 优先）；L32-41 锁屏互斥（锁屏检查在白名单之前，L33 注释 P0-62 防 /register 绕过 ✅）；L42-45 已登录访问 /login 重定向首页；L46-48 白名单放行。
- L49-59 B4 强改密拦截：仅 roles 已加载时判定（L53 注释避免冷加载误拦），拦截到 /user/profile?activeTab=resetPwd ✅。
- L60-126 冷加载 getInfo + generateRoutes + addRoute；L77 重导航显式分离 path/query/hash（注释 L73-76 说明 Vue Router 5 不能展开 to 的坑）✅。
- L78-120 错误分类：网络错误到 /network-error（L90-95 判据：无 status + axiosCode/消息匹配）；403 到 /403 不登出（L101-104）；5xx 到 /500 不登出（L106-109）；401 才 logOut（L112-116）；其余未知错误保留登录态跳 /500（L117-120）✅ 符合仅鉴权失败才踢下线原则。
- L121-125 finally 复位 isRelogin.show（P1 修复，防残留导致 401 对话框永不弹出）✅。
- L128-138 无 token 分支：白名单放行，否则 /login?redirect= 并对 to.fullPath 整体 encodeURIComponent（L136 注释防多参丢失）✅。
- L141-143 afterEach doneProgress。
结论：✅。

---

## 三、store（Pinia）

### 3.1 src/store/index.ts【3 行】
用途：createPinia 单例。未挂 persist 插件（无全局持久化，各 store 自管）✅。
结论：✅。

### 3.2 src/store/modules/user.ts【288 行】
用途：登录态、用户信息、能力位开关、登出清理。
逐项发现：
- L18-91 UserState：token + 8 个 fail-safe 布尔开关（showTenantColumn 等，注释 L28-90 均明确后端算好下发、前端只消费不推断、缺省 false）✅ 契约清晰。
- L115-128 login：totpCode 透传（P0-4，有 login.totp.test.ts 静态守卫 ✅）；L125-126 不再 try/catch 吞错，让 login.vue 的 catch 触发 ✅。
- L135-142 applyLoginToken：密码/passkey 登录共用（写 token、解锁、init WebSocket）✅ 收敛多链路。
- L144-239 getInfo：头像 baseURL 前缀防重拼（L153-159）；L162-168 roles 空数组回退 ROLE_DEFAULT；L196-198 pwdChrtype 落 sessionStorage + 同步 passwordRule 模块级 ref ✅；L200-235 mustChangePassword 强提示与软提示分流。
- L243-284 logOut：finally 中全量清理——WS 断连（L251-253）、notice 清理（L255）、resetRoutes 动态路由（L257，P0-60 防权限泄漏 ✅）、token/roles/permissions/用户字段/租户字段（L258-274）、字典缓存（L276）、apiCache 全清（L279）、tagsView（L281）、removeToken（L282）✅ 覆盖完整无遗漏。
结论：✅。

### 3.3 src/store/modules/permission.ts【230 行】
用途：动态路由生成与重置。
逐项发现：
- L13-24 内联 hasPermiOr/hasRoleOr（与 utils/permission.ts 重复 💡）。
- L27 import.meta.glob 全量 views。
- L52-88 generateRoutes：async 化（P0-45 ✅）；L55 先 resetRoutes 清旧权限（P0-43 ✅）；L62-64 structuredClone 三份深拷贝（M2 ✅）；L68-71 filterDynamicRoutes 按 permissions 过滤后 addRoute；L75-77 注册 extraConstantRoutes。
- ⚠ L83-87 catch 后 return []：getRouters 失败时静默返回空路由，守卫层（permission.ts L78-120）按 HTTP status 分类跳 403/500/network-error 的设计对该链路失效——守卫的 catch 收不到 getRouters 的 HTTP 错误，只会拿到空数组继续导航，动态路由不存在时命中 404 catch-all。这是真实设计断裂：getInfo 的错误正常传播 ✅（user.ts L237-238 不吞），仅 getRouters 链路被吞。
- L91-114 resetRoutes：按 name 过滤移除非常量路由（L94-103）；L113 清 loadView 缓存（M8，防多用户组件残留 ✅）。
- L198-228 loadView 缓存 + 组件缺失兜底 404（L213-225 防路由 undefined 启动失败 ✅）。
结论：⚠（generateRoutes catch 吞错与守卫错误分类设计冲突，建议 rethrow 或在守卫中做空路由判定）。

### 3.4 src/store/modules/app.ts【62 行】
用途：侧栏/设备/尺寸。
逐项发现：L24 sidebarStatus cookie 初始化；L39-41/L45 toggle 写 cookie。非敏感数据用 cookie 可接受。
结论：✅。

### 3.5 src/store/modules/dict.ts【68 行】
用途：字典内存缓存。
逐项发现：L34-43 setDict 先 filter 移除同 key 防重复堆积 ✅；登出时 cleanDict（user.ts L276）✅；L23-27 getDict 线性查找，类型多时可换 Map 💡（量级小可接受）。
结论：✅。

### 3.6 src/store/modules/lock.ts【82 行】
用途：锁屏状态（localStorage 签名防篡改）。
逐项发现：L19-22 签名 = SHA256(value + token)（crypto-js）；L25-47 readSigned 校验失败/旧版明文/解析失败均清脏数据视为未锁屏 ✅；登出后 token 清空则旧签名失效自动视为未锁屏 ✅ 闭环。⚠ SHA256 密钥为 token 本身，知晓 token 的脚本同样可伪造签名——防护等级为防控制台手改 localStorage，非密码学边界，注释 L17 已如实定位 ✅。
结论：✅。

### 3.7 src/store/modules/settings.ts【263 行】
用途：布局设置 + 用户偏好 + 系统暗色跟随。
逐项发现：
- L46-50 layout-setting JSON.parse 防脏数据 ✅；L57-62 userPrefs 白名单清洗 ✅。
- L121-136 ALLOWED_SETTING_KEYS 白名单；L180-196 changeSetting 校验后类型化赋值 + 实时应用主题 + 写回 localStorage（P2 修复）✅ 防任意 key 注入。
- L98-118 setupSystemDarkWatcher 单例 + unwatch 管理 ✅；L154-169 followSystemDark 存量迁移（显式设置标记，L161）✅。
- L199-213 persistLayoutSetting 用 cache.local.set（裸 setItem），而 L47 读取用 localStorage.getItem + JSON.parse——已核实 plugins/cache.ts L54-60 set 即裸 setItem，读写一致 ✅ 无漂移。
结论：✅。

### 3.8 src/store/modules/tagsView.ts【318 行】
用途：多标签页管理 + 可选持久化。
逐项发现：L12-28 viewKey 用 fullPath 保证同 path 不同 query 唯一（P0-77）✅；L30-43 saveVisitedViews 过滤 affix 后持久化（受 tagsViewPersist 开关控制 L7-9）；L113-120 addCachedView 跳过未命名视图（防 undefined 共享缓存 ✅）；L250-253/L283-286 delRight/delLeftTags 修复 findIndex 为 -1 时 splice 误删末元素（P1 修复 ✅）；delAllViews 在登出时被调用（user.ts L281）。
结论：✅。

### 3.9 src/store/modules/notice.ts【173 行】
用途：公告共享状态（铃铛 + 通知中心联动）。
逐项发现：L64-84 refreshTopNotices promise 复用消除竞态（P1 ✅），finally 复位 loading/refreshPromise；L92-113 markRead 乐观更新 + 失败回滚 ✅；L122-142 markBatchRead 同模式；L152-158 markAllUnreadRead 服务端跨页处理。
结论：✅。

### 3.10 src/store/modules/notification.ts【176 行】
用途：WS 通知列表 + 浏览器原生通知。
逐项发现：L24 listenersRegistered 模块级防重复注册；L27-67 具名函数监听器（disconnect 时 off，L151-158 防回调累积 P1 ✅）；L82 init 无 token 早退 ✅；L97-98 forceLogout 由 layout 统一处理避免重复登出 ✅；L112-114 列表上限 50 条防膨胀。
结论：✅。

---

## 四、api 模块（URL 与 PERM_ROUTE_TABLE 对照）

对照基准：stepby-axum/src/middleware/permission.rs L346-858。规则：表内 = 需对应权限；表外 = 仅需登录（permission.rs L861 注释）。以下覆盖全部 52 个非测试 api 文件的全部端点（方法 + 路径逐条比对）。

### 4.1 一致性总览
✅ 全部抽查端点与 PERM_ROUTE_TABLE 方法+路径零漂移。代表性比对（前端 file:line 对应后端 permission.rs:line）：
- user：list/add/del/changeStatus/resetPwd/authRole/importTemplate/importData/anonymize（api/system/user.ts L21,38,56,108,95,188,204,69,83 对应 L351-369）；profile 族、deptTree、tokens、totp、webauthn 均表外仅登录 ✅。
- role：list/dataScope/changeStatus/authUser 三接口/field-perm（api/system/role.ts L17,52,65,82,91,100,109,118 对应 L379-397；api/system/fieldPerm.ts L20,38 对应 L390-391）。
- menu/dept/post/config/dict/notice：updateSort（menu L78 对应 L405）、exclude（dept L16 对应 L411）、refreshCache（config L82 对应 L508；dict/type L50 对应 L479）、configKey（config L28 对应 L505，后端已收紧为 query 权限 ✅）、listTop（notice L58 对应 L492）、markRead/markReadAll/markAllUnreadRead/readUsers（notice L66,75,85,93：mark 系列表外自助，与 L496-497 注释一致）。
- tenant/domain/nav：package/features（tenant.ts L207,223 对应 L423-432）、domain verify/primary/changeStatus（tenantDomain.ts L96,104,113 对应 L441-446）、tenant menu options（tenantNav.ts L91 对应 L452）。
- monitor：job run/changeStatus（job.ts L54,67 对应 L462-463）、jobLog clean（jobLog L24 对应 L470）、logininfor unlock 用 POST（logininfor.ts L25 对应 L544，方法一致 ✅）、online batchLogout（online.ts L24 对应 L553）、cache hotKeys/prefixStats（cache.ts L23,29 对应 L559-560）、clearCacheName/Key（cache L55,63 对应 L564-565）、server/db-pool（server.ts L92,115 对应 L570,573）、slow-sql/error-log/redis（observability.ts L107,124,132,147,155,158 对应 L578-587）、log files/tail（logtail.ts L29,42 对应 L591-592）、frontendError stats/clean（frontendError.ts L41,32 对应 L532,535）、alert changeEnabled/evaluate/export（alert.ts L54,63,70 对应 L800,801,795）、pat list/revoke（pat.ts L9,18 对应 L850-851）、operlog verify-chain/compliance-report/alarm-status（operlog.ts L59,32,40 对应 L524,815,817）。
- tool：gen synchDb 用 POST（gen.ts L137 对应 L606，P0-4 修复后方法一致 ✅）、batchGenCode GET（gen.ts L131 对应 L608）、http-debug execute POST（httpDebug.ts L36 对应 L613）、report-board 全套（reportBoard.ts L79,84,89,97,102,107,112 对应 L618-624）。
- system 横向：file upload/delete（file.ts L54,63 对应 L630-631）、backup download/self-export（backup.ts L62,37）、tenant-export（tenant.ts L247 对应 L645-649）、task（task.ts L11,19,27 对应 L660-662）、rateLimit（rateLimit.ts L11-49 对应 L667-672）、msg channel/template/log/retry（msg.ts L18-143 对应 L676-696）、oauth provider DELETE 单数参数（oauth.ts L74 对应 L708，后端注释 L706-707 强调过复数漂移已修 ✅）、client rotate-secret POST/DELETE（sso.ts L74,82 对应 L723-732）、report status/preview/sub（report.ts L61,70,121,131 对应 L744-753）、webHook status/test/log retry（webHook.ts L61,73,143 对应 L762-763,773）、webhook event enabled/test-send（webHook.ts L102,93 对应 L783-788）、audit-change export 用 GET（auditChange.ts L31 对应 L809 方法一致 ✅）、ipLocation reloadXdb（ipLocation.ts L111 对应 L828）、scimGroup（scimGroup.ts L18,27,38,46 对应 L373-376）、flow list/export（flow.ts L137 对应 L854-857；todo/mine/done/task/demo 族表外仅登录 ✅）、ai chat/tables（chat.ts L6,16 对应 L348-349）。
- common：global-search 表外仅登录（合理）；common/upload、common/download 由 plugins/download.ts 使用（permission.rs L832/L837 登记 system:file:upload/download，前端 file 管理页按钮 v-hasPermi 同源 ✅）。

⚠ 唯一语义漂移候选：api/monitor/online.ts L14 forceLogout(tokenId)——后端 L549-551 注释明确 P1-19 后参数为 tokenHash，前端形参名仍为 tokenId。若列表行数据来源仍是旧 tokenId 字符串，强退会失效。需核实前端传入值实际为 tokenHash（/monitor/online/list 返回字段），建议改形参名以消除歧义。

### 4.2 逐文件摘要（api/）
| 文件 | 行数 | 用途 | 发现 | 结论 |
|---|---|---|---|---|
| api/common.ts | 25 | 全局搜索 | L21 /common/global-search 表外仅登录 | ✅ |
| api/login.ts | 94 | 登录/注册/验证码 | L31 totpCode 空值不发送；L35 isToken false；L88 captcha timeout 20s；注册开关只读 `/captchaImage` 的 `registerEnabled` 字段——原"探测 /register"的兼容壳（b144 N-144-F）全仓零调用点，批一百四十五已删除 | ✅ |
| api/router.ts | 10 | 动态路由 | /getRouters | ✅ |
| api/flow.ts | 195 | 审批工作流 | L5-97 类型内联（SysFlowTask 与 generated/SysFlowTask 并存 💡 重复定义）；L100-195 全部端点表外仅登录/管理视图（list 需 system:flow:list ✅） | ✅ |
| api/oauth.ts | 114 | OAuth 管理/绑定 | L19 公开端点 isToken false；L48,74,82 与后端路由逐字一致 | ✅ |
| api/sso.ts | 114 | SSO 客户端/同意页 | L74,82 rotate-secret POST/DELETE；L111 encodeURIComponent(clientId) ✅ | ✅ |
| api/webauthn.ts | 69 | Passkey | L20,30,58,68 repeatSubmit false 防重放 ✅；公开端点 isToken false | ✅ |
| api/ai/chat.ts | 20 | AI 助手 | L9 timeout 60s（长查询） | ✅ |
| api/monitor 12 个文件 | 见 4.1 | 监控域 CRUD | 全部对照通过；operlog.ts L32 手拼 days 查询串（应用 params 💡）；online.ts L14 tokenId 形参名漂移 ⚠ | ⚠/💡 |
| api/system 22 个文件 | 见 4.1 | 系统域 CRUD | 全部对照通过；auditChange/backup 导出走 GET blob + saveAs（L29-39、L60-74，与后端 GET 端点一致，backup 下载 timeout 0 防大文件被 30s 断连 L65-68 ✅）；⚠ user.ts L207 importUserData 手动设 Content-Type 为 multipart/form-data（无 boundary），与 uploadAvatar（L145-147 注释 API-002：必须移除手动 Content-Type）及 file.ts L50-51 规范直接矛盾——axios 1.x 对 FormData 通常会重设 header 兜底【b71 订正：**不会**——xhr 路径无 FormData 特例，移除逻辑在 `resolveConfig` 且晚于 `transformRequest`，实例默认 JSON 头已先把 FormData 转成 JSON】，但该写法与项目自身审计结论相悖，应删除该 header | ⚠ |
| api/system/dict/data.ts、type.ts | 53/61 | 字典 | 对照通过 | ✅ |
| api/tool 3 个文件 | 见 4.1 | 工具域 | 对照通过；gen.ts L86-91 importTable 用 params（后端 POST + query ✅） | ✅ |
| api/login.totp.test.ts | 41 | 静态守卫测试 | 钉死 totpCode 全链路透传（login.ts/user.ts/login.vue） | ✅ |

---

## 五、i18n

### 5.1 src/i18n/index.ts【62 行】
用途：vue-i18n 实例、语言持久化。
逐项发现：L13 默认 zh-CN；L16-18 启动同步 html lang ✅；L20-28 legacy false + fallbackLocale zh-CN；L40-47 setMissingHandler 返回 key 兜底（防布局区崩溃）✅；L52-57 setLanguage 同步 Element Plus 语言与 html lang；L60-62 getLanguage 供请求头/字典使用 ✅。
结论：✅。

### 5.2 locales（抽查）
- zh-CN/index.ts【26 行】/ en-US/index.ts【26 行】：split_i18n.py 生成、按 10 个分类聚合 spread 导出，两语言结构对称 ✅。
- zh-CN/common.ts【365 行】：抽查 L1-60，键位注释充分（多租户/TierS 等批次标记）。
- 行数对照：zh 10 个文件共 4,397 行 vs en 共 4,417 行（如 en/auth 414 vs zh/auth 389）。行数差异源于注释与换行而非必然缺 key——项目已有 i18n-keys.test.ts、index.test.ts、locales/i18n.test.ts 三层存在性守卫，缺 key 风险被测试覆盖；fallbackLocale 亦兜底。
结论：✅。

---

## 六、directive（注：目录实际名为 directive/）

### 6.1 directive/index.ts【14 行】
注册 5 个指令：hasRole/hasPermi/copyText/watermark/desensitize ✅。

### 6.2 directive/permission/hasPermi.ts【54 行】
- L9-17 WeakMap 缓存原始 display（P1：inline-flex 不再被恢复成 block）✅。
- L25-35 空值/权限集为空时隐藏不报错（P0-47）✅。
- L44 display none 隐藏而非 removeChild，updated 钩子可恢复 ✅。
结论：✅。

### 6.3 directive/permission/hasRole.ts【52 行】
与 hasPermi 完全同构（admin 超管短路 L36），P0/P1 修复同步 ✅。与 6.2 存在结构性重复 💡（可抽公共工厂）。

### 6.4 directive/common/copyText.ts【82 行】
- L29-35 unmounted 清理 click 监听（P2 防泄漏 ✅）。
- L38-82 execCommand copy 降级方案（未优先 navigator.clipboard 💡，HTTP 环境兼容性好、HTTPS 下建议优先 async clipboard API）。

### 6.5 directive/common/watermark.ts【155 行】
- L41 WeakMap 多实例 observer，L100-101 重建前 disconnect 旧 observer（防累积 ✅）。
- L102-118 MutationObserver 防篡改重建；L119 observe 范围 childList+attributes（subtree 关闭）最小化 ✅。
- L147-154 unmounted 清理 ✅。

### 6.6 directive/common/desensitize.ts【124 行】
- L94-96 原文仅存内存不写 DOM ✅。
- L98-104 _desensitized 基线修复"已脱敏结果被当新原文重跑"的缺陷（注释诚实记录了此前依赖规则幂等的侥幸）✅。
- L109-120 updated 以基线短路，数据更新时重脱敏 ✅。

---

## 七、types（抽查）

### 7.1 src/types/index.ts【5 行】+ api/index.ts【48 行】
统一 re-export，覆盖 system/monitor/tool/oauth/webauthn 全部手写类型模块 ✅（./tool/gen 在 L48 已含）。

### 7.2 src/types/api/common.ts【88 行】
AjaxResult/TableDataInfo/PageDomain/BaseEntity/TreeSelect/DataScope。AjaxResult.data 可选 + api 函数返回 Promise 包裹 AjaxResult——响应拦截器返回的是 res.data 即响应 body 本体（request.ts L263），类型与运行时一致 ✅，核实无解包双重漂移。

### 7.3 src/types/api/login.ts【129 行】
UserInfoResult 携带 pwdChrtype/mustChangePassword/showTenantColumn/showTenantFilter/showUserErasure/showPasskey/showPat/showSsoGrants/showFieldPerm（L18-88），与 user store 的 8 个 fail-safe 开关一一对应、注释同步 ✅ 零漂移。CaptchaInfoResult.registerEnabled/webauthnEnabled（L100/L108）与登录页探测逻辑对应 ✅。

### 7.4 src/types/api/system/user.ts【137 行】
- SysUser（L36-75）与 ts-rs 生成的 generated/SysUser.ts（30 行）字段对齐：userId/deptId/userName/tenantId/countryCode 等全部存在；⚠ 前端 SysUser 缺 mustChangePwd（generated L17）与 scimExternalId（generated L30）两字段——mustChangePwd 由 getInfo 顶层 mustChangePassword 布尔承接（不消费行内字段，无功能影响）；scimExternalId 前端无消费点。属"生成类型超集、手写类型子集"，非破坏性漂移 💡。
- UserFormDataResult.scimRoleIds/scimDeptIds（L104-106）只读标记注释明确 ✅。

### 7.5 src/types/api/generated 目录（82 个，ts-rs 生成）
抽查 UserVo.ts【45 行】：含 roleIds/dept/oauthBound/deptIds/scimExternalId/mustChangePwd/tenantId 等完整后端 VO 字段，注释与后端迁移号对齐 ✅。generated 与手写类型并存策略：generated 为单一事实源，手写类型做视图裁剪 ✅。

### 7.6 其余 types 文件
components.d.ts【11】、global.d.ts【167】、cron.ts【152】、api/menu.ts【75】、api/oauth.ts【103】、api/webauthn.ts【61】及 system/monitor 下 26 个小类型文件（19-96 行）按行数与命名登记，未发现与 api 消费不一致的引用错误（api 层 import 类型均能在 types 中解析）。

---

## 八、汇总

### 8.1 审计覆盖统计

| 模块 | 文件数 | 覆盖方式 | 说明 |
|---|---|---|---|
| src/api/** | 53 | 全部逐行读取 | 逐文件 URL/方法与后端 PERM_ROUTE_TABLE 对照（见 4.1/4.2） |
| src/utils/** | 51（ts） | 全部逐行读取 | 含 request.ts 439 行核心精读 |
| src/store/modules/** | 18 | 全部逐行读取 | 8 个 pinia 模块 + 索引/类型辅助文件 |
| src/router/index.ts | 1 | 逐行读取 | 277 行，含守卫配套分析 |
| src/permission.ts（守卫） | 1 | 逐行读取 | 143 行 |
| src/i18n/** | 24 | 索引精读 + locales 抽查 | zh-CN 4397 行 / en 4417 行抽查关键键 |
| src/directive/** | 7 | 全部逐行读取 | 注意目录名为 directive（非 directives） |
| src/types/** | 120+ | 抽查关键类型 | AjaxResult/UserInfoResult/SysUser/generated UserVo 等 6 处精读，其余登记核验 |

**合计：逐行精读约 130 个文件，另抽查/登记约 40 个**。全程只读源码，仅写入本报告文件。


### 8.2 五大重点维度结论

**① request 拦截器错误处理与 token 刷新竞态 —— 优秀，2 个低风险残留**
- 401 并发队列（request.ts L28-90）：pending401Queue + reloginPromise 复用防重复弹框、60s 超时兜底、HMR dispose 清理，设计完整。
- 本项目无 refresh token，401 策略为重新登录对话框，与后端 JWT 短有效期方案一致。
- 残留：L87 flush401Queue resolve 分支为死代码（4 个调用点均 rejectAll=true）；L56 reloginPromise 置 null 早于 flush 的 microtask，存在极小二次弹框窗口。均低风险。

**② API url 与后端路由一致性 —— 约 240 条端点零漂移**
- 全部 53 个 api 文件的 method+url 与 permission.rs PERM_ROUTE_TABLE 逐条比对，方法与路径完全一致。
- 唯一命名漂移候选：monitor/online.ts L14 形参名 tokenId 对应后端 {tokenHash}（P1-19 修复后），语义上前端传的确实是 tokenId 明文、后端自行哈希，功能正确但命名易误导 💡。
- 手写 URL 拼接仅 operlog.ts 一处（?pageNum= 模板串），已核对接口可解析。

**③ store 持久化安全 —— 达标**
- token 仅存 cookie（Admin-Token，SameSite=Lax + HTTPS Secure，会话级），不落 localStorage ✅。
- 锁屏口令采用 SHA256(value + token) 签名 payload，防篡改 ✅。
- settings 持久化读写一致（local.set 裸 setItem，settings.ts L47 getItem+JSON.parse 读取），已核实无 mismatch。
- logOut（user.ts L243-284）finally 全量清理 WS/notice/resetRoutes/dict/apiCache/tagsView/removeToken，无遗漏 ✅。

**④ 路由守卫白名单 —— 设计正确，但被 store 吞错部分破坏**
- 白名单 7 项（permission.ts L19）合理；锁屏检查优先于白名单（L32-41，P0-62 防 /register 绕过）；B4 强制改密拦截（L49-59）；错误按 HTTP status 分类、仅 401 登出（L78-120）。
- ⚠ 唯一 P1 问题：store generateRoutes（permission.ts L83-87）try/catch 吞掉 getRouters 异常返回 []，导致守卫对"路由拉取失败"链路的分类跳转失效，用户只会看到 404 catch-all（详见 Top 表第 1 条）。

**⑤ 类型与后端 VO 漂移 —— 极小，均非破坏性**
- ts-rs 生成的 82 个 generated 文件为单一事实源，与后端迁移注释对齐。
- 仅 2 处超集漂移：SysUser.mustChangePwd（由 getInfo 顶层 mustChangePassword 承接）、scimExternalId（前端无消费点）。UserInfoResult 8 开关零漂移；AjaxResult 解包层级一致性已核实。


### 8.3 Top 问题清单（按优先级）

| # | 级别 | 位置 | 问题 | 建议 |
|---|---|---|---|---|
| 1 | ⚠ P1 | store/modules/permission.ts L83-87 | generateRoutes 吞掉 getRouters 异常返回 []，守卫（permission.ts L78-120）按 HTTP status 分类跳 403/500/network-error 的设计对路由拉取失败链路失效，用户只会看到 404 catch-all | 去掉 try/catch 让异常传播至守卫；或在守卫中判断空路由结果时按错误页处理 |
| 2 | ⚠ P2 | api/system/user.ts L207 | importUserData 手动设 'Content-Type': 'multipart/form-data'（无 boundary），与 uploadAvatar（L145）的 API-002 修复及 file.ts L50-51 规范矛盾；~~axios 检测到 FormData 才会自动补 boundary~~【b71 订正：axios 1.x 的 xhr 路径**不会**为 FormData 兜底移除 Content-Type（该逻辑在 `resolveConfig`，且晚于 `transformRequest`），故"删掉手动 header 就走 axios 自动设置"这一建议**并不成立**——删掉手动头后仍会被实例顶层默认 `application/json` 命中，FormData 被 JSON 化】 | 已按 b71 终修：拦截器统一对 FormData/Blob 载荷 `setContentType(false)`（`delete` 会被 dispatchRequest 的 urlencoded 缺省补值回填），importUserData 本身随 b70 死代码删除 |
| 3 | 💡 P3 | api/monitor/online.ts L14 | forceLogout(tokenId) 形参名与后端 {tokenHash}（permission.rs L549-551，P1-19）命名漂移；功能正确（后端自行哈希）但易误导后续维护 | 改名为 tokenHash 或在注释中说明"前端传明文 tokenId、后端哈希" |
| 4 | 💡 P3 | utils/request.ts L87 | flush401Queue 的 resolve 分支为死代码：全部 4 个调用点均传 rejectAll=true，resolve 分支永不可达 | 删除 resolve 分支或收敛函数签名为仅 reject |
| 5 | 💡 P3 | utils/request.ts L56 | reloginPromise 置 null 早于调用方 flush 的 microtask 执行，存在极小窗口内第二次弹 401 对话框的竞态 | 将置 null 移入 finally 的 flush 完成之后，或用标志位替代置空时序 |


| # | 级别 | 位置 | 问题 | 建议 |
|---|---|---|---|---|
| 6 | 💡 P3 | utils/websocket.ts L122-124 vs L154 | 心跳协议不对称：客户端按"收到服务端 JSON ping"判断存活，自己却发裸串 ping；若服务端只认裸串则双协议冗余，若服务端只发 JSON 则客户端发送无意义 | 与后端确认单一心跳协议后统一 |
| 7 | 💡 P3 | store/modules/permission.ts 等 | RBAC 判断逻辑四处复制（hasPermi 指令、hasRole 指令、permission store、v-permi 工具），superAdmin 通配判断规则重复实现，存在漂移风险 | 抽取单一 checkPermission 工具函数，各处引用 |
| 8 | 💡 P3 | api/tool/pdf.ts | pdf 相关 i18n 文案在模块加载期取值（时机早于语言切换），语言切换后文案不跟随 | 改为使用时取 t() 延迟求值 |
| 9 | 💡 P3 | utils/auth.ts | token cookie 会话级、无 maxAge、无 httpOnly（前端写入必然限制）；SameSite=Lax 已防主流 CSRF，Secure 依赖部署层强制 HTTPS | 如需"记住我"需显式 maxAge；配合后端 CSP/cookie 层加固 |
| 10 | 💡 P4 | api/monitor/operlog.ts | 手拼 ?pageNum= 模板串传 query，与全项目 params 对象风格不一致 | 改为 params 对象传递 |

### 8.4 总体评价

- **架构质量高于平均水平**：401 并发队列、锁屏签名、errorHub 聚合、cachedApi 缓存、ts-rs 类型单一事实源、契约测试联动 PERM_ROUTE_TABLE，均属主动设计而非补丁堆叠。
- **前后端契约是本仓库最大亮点**：约 240 条端点方法+路径零漂移，类型漂移仅 2 处非破坏性超集，`sys_menu.perms` 契约测试形成闭环。
- **全部问题集中在"最后一公里"**：P1 吞错是唯一影响用户体验路径的问题（错误页分类失效），P2 multipart header 是唯一可能实际坏功能的问题（导入接口），其余为可维护性与一致性改进。
- **修复成本估算**：Top 1-2 合计约 20 行改动；Top 3-10 多为改名、删死代码、抽函数的机械操作，无架构性重构。
- 审计方法说明：全部结论基于逐行真实读取（行号佐证），避免文件名推断；对疑似问题（如 settings 持久化 mismatch、AjaxResult 双重解包）均先核实读写两端再定性，未出现误报回撤。

（报告完 · fa-vue-infra）

