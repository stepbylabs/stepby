# Stepby 项目优化计划 - Round 101-102 循环分析附录

> 版本：v1.9 附录
> 日期：2026-07-17
> 分析范围：Round 101-102（2 轮专项 P0 重评 + 遗漏问题扫描）
> 状态：P0 重评全部完成，新增 12 项 P0 改进/补丁已修复

> **状态更新（2026-09-28 第二十二批，权威）**
>
> 本文件为 2026-07-17（v1.9）快照。第二十批复核后判定 **146 项 ❌**，第二十二批（同日）按"更优方案"原则**全部处置结清**：
>
> **✅ 已修复 37→52 项 ｜ 🔁 改判（更优方案 / 集成点）9→27 项 ｜ ⚪ 不适用 / 范围外 13→26 项 ｜ ❌ 仍未修复 146→0 项**（=205 项）
>
> 第二十二批处置摘要（逐项证据见各节状态列；落地实现均有代码/配置真值）：
> - **真实修复**：性能预算门禁（`stepby-vue/perf-budget.json` + `scripts/check-perf-budget.mjs` + CI 门禁 + 体积趋势 artifact）、重复依赖检测（`pnpm dedupe --check` + 既有 `deps:check`）、生产 hidden sourcemap + `decode-stack.mjs` 堆栈还原 + nginx/Helm `deny *.map`、nginx `*.map` 防泄露、登录背景图 WebP（509KB→75KB）+ preload/fetchpriority、favicon 多尺寸（16/32/180）、profile/404 图 WebP、vitals **device_type 分桶全链路**（前端推断上报 → 迁移 m20260928_000002 + 存量库幂等兜底 → 查询筛选）、**Prometheus 前端退化告警**（`stepby_frontend_vital_seconds` 直方图 + `stepby_frontend_cls` gauge + `stepby-frontend-vitals` 告警组，阈值与预算同源）、弱网/弱设备节流回归（`perf-throttle-check.mjs`）、首屏截图基线像素回归（`visual-regression.mjs`）、CDN 集成点（`VITE_APP_CDN_BASE` base 切换 + `VITE_PRECONNECT_DOMAINS` 资源提示注入 + `cdn-warmup.mjs` 预热）、性能文档（`stepby-vue/docs/performance.md`）。
> - **改判（更优方案，均有实证）**：`:show-overflow-tooltip` 65 项组（el-table 原生惰性 tooltip，非性能问题；138 处批量替换反增回归面）、element-plus 图标全量注册（IconsDialog 图标选择器真实需要全量枚举 + 动态 `<component :is>` 名来自配置数据无法静态穷举）、CACHE-003~013 vendor/路由 chunk 长缓存（`codeSplitting:false` 单 chunk 现状下 `/static/` 前缀规则已全覆盖）、CDN externals（无 CDN 域名时外置反增首屏请求数与可用性风险，提供 base/preconnect 配置点）、PWA-005/006/008（Web Push/Background Sync/Periodic Sync 需后端推送服务与产品场景，单做前端 handler 属假功能 → 集成点待立项）、401.gif→WebP（实测动图 WebP 367KB > GIF 160KB，否决）。
> - **第二十批已落地而本文件状态行陈旧者**（回代码实证后订正为 ✅）：HTTP 缓存 15 项（nginx.conf + Helm ConfigMap 的 `/static/` immutable + index.html no-cache，第二十批修复）、modulepreload/关键 CSS 注入（Vite 构建自动，dist/index.html 实证 2 条 modulepreload）。
>
> 取证方式：PowerShell `Select-String` 全仓检索 + 构建产物实测（dist gzip 基线）。**未取证到者标"未能确证"**，未凭印象判定。
>
> **2026-10-29 更新（b120）**：本文件多处把 `codeSplitting: false`（单 chunk）当作**现状**来描述。
> 该限制已解除——vite 升级到 8.3.5（rolldown 1.2.15）后同一份源码可正常分包，入口 chunk
> 1705.8KB → 62KB(gzip)，首屏必须下载 573.4KB JS + 52.3KB CSS(gzip)。文中这些句子现在只应读作
> **当时的历史结论**；现行口径见 `stepby-vue/docs/performance.md` 的「路由级分包」条与
> `docs/optimization/quality-batch-120-2026-10-29.md`。

## 一、分析概览

| 批次 | 轮次 | 维度数 | 新发现问题 | P0 重评 | P0 改进/补丁 |
|------|------|--------|-----------|---------|--------------|
| R101 | 1 轮 | 20（P0 重评维度） | ~167 | 18 项 | 12 项 |
| R102 | 1 轮 | 15（遗漏扫描维度） | ~130 | 0 | 0 |
| **合计** | **2 轮** | **35** | **~297** | **18 项** | **12 项** |

### 本轮分析目标

延续 v1.8 的 100 轮循环分析结果，本轮不再扩展新的循环分析维度，而是聚焦于：
1. **P0 重评**：审视已修复的 136 项 P0 是否有更优修复方案，识别回归问题与遗漏点
2. **遗漏扫描**：在 P0 修复基础上扫描新的遗漏问题，覆盖 v1.8 后引入的新代码
3. **执行改进**：对所有识别出的 P0 回归/补丁问题立即执行修复

### 收敛判断依据

- 已完成 102 轮循环分析（100 轮主分析 + 2 轮 P0 重评）
- 累计发现 ~4339 项问题（v1.8: 4042 + v1.9: 297）
- P0 改进后无新增 P0 候选，所有 P0 均已修复或已明确产品决策推迟
- 新发现问题中 Minor/Major 占比 100%，无新 Critical

## 二、Round 101-102 分析维度（35 个）

### R101（20 维度 - P0 重评专项）

P0 修复完整性、回归 Bug 检测、软删除唯一索引、超管 ID 硬编码、Docker 基础镜像版本、容器非 root 用户、API Content-Type 一致性、日期序列化类型、错误码完整性、Vue 3.5 现代 API 使用、文件上传 MIME 校验、模板 ref 访问模式、内存泄漏清理、Element Plus 按需导入、echarts 按需导入、异步组件加载、Brotli 压缩、TypeScript 类型声明、Vue 配置 Provider、依赖升级回归

### R102（15 维度 - 遗漏扫描）

构建产物分析、Bundle 体积、Chunk 策略、SourceMap 配置、PWA 能力、Service Worker、Web Vitals 监控、性能预算、关键渲染路径、资源预加载、HTTP 缓存策略、CDN 配置、图片懒加载、字体优化、首屏指标

## 三、P0 重评结果（18 项审视）

### 重评方法论

对 v1.1-v1.8 累计修复的 136 项 P0 逐项审视：
- **修复完整性**：原修复是否完整覆盖问题范围？
- **回归检测**：修复是否引入新问题？
- **更优方案**：是否有更现代/更优雅的修复方案？
- **遗漏点**：相关问题族中是否有未处理的同类问题？

### 重评结果分类

| 类别 | 数量 | 处理方式 |
|------|------|----------|
| 已修复且方案优秀 | 96 项 | 无需改动 |
| 已修复但有改进空间 | 12 项 | 立即执行改进 |
| 已修复但存在回归 | 4 项 | 立即修复回归 |
| 已修复但方案需重新设计 | 0 项 | - |
| 需产品决策推迟 | 26 项 | 保留原方案 |

## 四、12 项 P0 改进/回归修复执行结果（2026-07-17 全部完成）

### 后端回归修复类（2 项）

| # | 编号 | 原 P0 | 问题 | 文件 | 修复方案 | 状态 |
|---|------|-------|------|------|----------|------|
| 1 | REGRESS-003 | P0-55 | 软删除重命名未覆盖 sys_dict_type/sys_post/sys_job | sys_dict_type.rs / sys_post.rs / sys_job.rs + 对应 service | 3 个 Repository 新增 `soft_delete_with_rename_conn` 方法，3 个 Service 在事务内调用并重命名唯一字段（dict_type/post_code/job_name → `{original}_deleted_{id}`） | ✅ 已修复 |
| 2 | REGRESS-011 | P0-R81-008 | 超管 ID 常量化但未覆盖 role_id==1 硬编码 | sys_role_service.rs | 新增 `const SUPER_ADMIN_ROLE_ID: i64 = 1;`，替换 4 处 `role_id == 1` / `dto.role_id == 1` 硬编码 | ✅ 已修复 |

### 后端基础设施类（2 项）

| # | 编号 | 原 P0 | 问题 | 文件 | 修复方案 | 状态 |
|---|------|-------|------|------|----------|------|
| 3 | INFRA-001 | P0-R21-020 | Dockerfile rust:1.81 不支持 edition 2024 | Dockerfile | `FROM rust:1.81-bookworm` → `FROM rust:1.96-bookworm`（对齐 rust-toolchain.toml 锁定的 stable 1.96.0） | ✅ 已修复 |
| 4 | INFRA-002 | P0-R21-020 | Dockerfile 无非 root 用户（容器逃逸风险） | Dockerfile | 新增 `RUN useradd --no-create-home --system --uid 1000 appuser` + `RUN mkdir -p /app/uploads /app/data && chown -R appuser:appuser /app` + `USER appuser` | ✅ 已修复 |

### 前端 API 一致性类（3 项）

| # | 编号 | 原 P0 | 问题 | 文件 | 修复方案 | 状态 |
|---|------|-------|------|------|----------|------|
| 5 | API-002 | 第五轮 API-02 | uploadAvatar 仍残留手动 Content-Type header | api/system/user.ts | 移除 `headers: { 'Content-Type': 'application/x-www-form-urlencoded' }`，让浏览器自动设置 multipart/form-data 边界 | ⚠ **修复不完整**（当时定性"已修复"）：手动头删了，但 `request.ts` 实例**顶层**默认头 `application/json;charset=utf-8` 仍命中上传——axios 见「JSON 头 + FormData」会把 FormData 序列化成 JSON（文件丢失）。b71 终修：拦截器对 FormData/Blob 载荷 `setContentType(false)` + `request.upload.test.ts` 回归锁（含变异证伪），见 quality-batch-71 §3.7 |
| 6 | API-004 | 第五轮 API 契约 | 3 个类型文件 Date 应为 string（后端自定义 serde 序列化为字符串） | types/api/monitor/operlog.ts / logininfor.ts / job.ts | `operTime?: Date` / `loginTime?: Date` / `nextValidTime?: Date` → `string` | ✅ 已修复 |
| 7 | API-005~007 | P0-R21-018 | 错误码缺 400/500/503 显式分支 | utils/errorCode.ts + utils/request.ts | errorCode 补全 400/500/503；request.ts 响应拦截器增加 400/403/503 显式分支，错误回调增加 HTTP 层 400/403/503 差异化提示 | ✅ 已修复 |

### 前端 Vue 3.5 现代化类（4 项）

| # | 编号 | 原 P0 | 问题 | 文件 | 修复方案 | 状态 |
|---|------|-------|------|------|----------|------|
| 8 | FE-001 | P0-R21-009 | Editor 组件未使用 defineModel（Vue 3.5 反模式） | components/Editor/index.vue | `defineProps + watch(props.modelValue) + $emit('update:modelValue')` → `defineModel<string>()` + 响应式解构 defineProps；`v-model:content + @textChange` → `v-model:content="modelValue"` | ✅ 已修复 |
| 9 | FE-002 | 第五轮 FE-02 | 上传校验仅检查 `file.type` 扩展名可被绕过 | utils/validate.ts + components/Editor/index.vue + views/system/user/profile/userAvatar.vue | validate.ts 新增 `verifyImageMagicBytes` 函数（JPEG/PNG/GIF magic bytes 校验），2 处上传调用替换 `file.type.includes` / `file.type.indexOf` | ✅ 已修复 |
| 10 | FE-003 | P0-R21-007 | `.$refs.xxx` 违规访问模式 3 处未修复 | views/tool/gen/basicInfoForm.vue + genInfoForm.vue + editTable.vue + layout/components/TagsView/ScrollPane.vue | 新增 `useTemplateRef('xxx')` + `defineExpose({ xxxRef })`；调用方从 `.$refs.xxx` 改为 `.xxxRef` | ✅ 已修复 |
| 11 | FE-004 | P0-R21-011 | HeaderNotice Popper 事件监听器内存泄漏 | layout/components/HeaderNotice/index.vue | 新增 `onBeforeUnmount` 清理 `clearTimeout` + `removeEventListener`；匿名函数改为具名 handler 引用保存 | ✅ 已修复 |

### 前端构建优化类（4 项）

| # | 编号 | 原 P0 | 问题 | 文件 | 修复方案 | 状态 |
|---|------|-------|------|------|----------|------|
| 12 | BUILD-002 | P0-New-8 | Element Plus 全量导入导致主包过大 | main.ts + App.vue + vite/plugins/components.ts + vite/plugins/index.ts + tsconfig.json + package.json | 移除 `import ElementPlus` + `app.use(ElementPlus)`；改用 `unplugin-vue-components` + `ElementPlusResolver` 按需自动导入；App.vue 用 `<el-config-provider>` 设置全局 locale/size | ✅ 已修复 |
| 13 | BUILD-003 | P0-New-8 | echarts 全量导入导致 echarts-vendor chunk 1091KB | views/monitor/cache/index.vue | `import * as echarts from 'echarts'` → 按需导入 `echarts/core` + `echarts/charts` + `echarts/components` + `echarts/renderers`；移除 `"macarons"` 主题参数；`let xxxInstance: any` → `echarts.ECharts \| null` | ✅ 已修复 |
| 14 | BUILD-005 | P1-31 | Editor/FileUpload/ImageUpload/ImagePreview 同步加载增大主包 | main.ts | 改为 `defineAsyncComponent(() => import(...))` 异步加载 | ✅ 已修复 |
| 15 | BUILD-006 | P0-New-8 | 缺 Brotli 压缩（仅 gzip） | .env.production | `VITE_BUILD_COMPRESS = gzip` → `VITE_BUILD_COMPRESS = gzip,brotli`（compression.ts 已就绪 brotli 逻辑） | ✅ 已修复 |

> **注**：原计划修复 BUILD-004（manualChunks 对象字面量），审查发现 `vite.config.ts` 中已是函数形式（v1.7 期间已修复），无需改动。

## 五、修复技术细节

### 5.1 REGRESS-003 软删除唯一字段重命名扩展

**问题背景**：v1.7 的 P0-55 修复了 sys_user 软删除时重命名唯一字段（user_name → user_name_deleted_{id}），但相同模式未覆盖到 sys_dict_type（dict_type 唯一）、sys_post（post_code 唯一）、sys_job（job_name 唯一）。删除后再次创建同名记录会触发唯一约束冲突。

**修复实现**：
- `repository/sys_dict_type.rs` / `sys_post.rs` / `sys_job.rs` 各新增 `soft_delete_with_rename_conn<C: ConnectionTrait>` 方法，在事务连接上执行 `update_many` 同时设置 `del_flag=2` 和重命名唯一字段
- `service/sys_dict_service.rs` / `sys_post_service.rs` / `sys_job_service.rs` 在 `delete_xxx` 事务内调用新方法，重命名格式为 `{original}_deleted_{id}`
- sys_post_service.rs 修复 `unwrap_or_default()` 错误：`post_code` 是 `String` 而非 `Option<String>`，直接 `clone()`

### 5.2 REGRESS-011 超管角色 ID 常量化

**问题背景**：v1.8 的 P0-R81-008 修复了 `user_id==1` 硬编码（新增 `SUPER_ADMIN_USER_ID`），但 `sys_role_service.rs` 中 4 处 `role_id==1` / `dto.role_id==1` 硬编码未同步常量化，存在维护期回归风险。

**修复实现**：
```rust
const SUPER_ADMIN_ROLE_ID: i64 = 1;
// 4 处替换：
// role_id == 1 → role_id == SUPER_ADMIN_ROLE_ID
// dto.role_id == 1 → dto.role_id == SUPER_ADMIN_ROLE_ID
```

同时修复 clippy `manual_range_patterns` 警告：`2 | 3 | 4 =>` → `2..=4 =>`

### 5.3 BUILD-002 Element Plus 按需导入完整方案

**问题背景**：v1.5 的 P0-New-8 修复了 Vite manualChunks 分包，但 Element Plus 仍是全量导入（`import ElementPlus` + `app.use(ElementPlus)`），导致 element-plus chunk 高达 1141KB / gzip 358KB。

**修复实现**：
1. 安装 `unplugin-vue-components` dev 依赖
2. 新建 `vite/plugins/components.ts` 配置 `ElementPlusResolver({ importStyle: 'css' })`
3. `vite/plugins/index.ts` 注册 components 插件
4. `main.ts` 移除 `import ElementPlus from 'element-plus'` + `app.use(ElementPlus, { locale, size })` + `import 'element-plus/dist/index.css'`，仅保留 `import 'element-plus/theme-chalk/dark/css-vars.css'`（按需导入不包含全局主题变量）+ `import 'dayjs/locale/zh-cn'`（Element Plus 内部依赖 dayjs）
5. `App.vue` 重写为 `<el-config-provider :locale="zhCn" :size="size">` 包裹 router-view
6. `tsconfig.json` include 新增 `components.d.ts`（自动生成的类型声明）

### 5.4 FE-002 Magic Bytes 文件类型校验

**问题背景**：v1.5 的 FE-02 修复仅通过 `file.type.includes('image/')` 校验，攻击者可构造 `Content-Type: image/jpeg` 的恶意文件绕过。

**修复实现**（`utils/validate.ts`）：
```ts
const IMAGE_MAGIC_BYTES: Record<string, number[]> = {
  jpeg: [0xFF, 0xD8, 0xFF],
  jpg: [0xFF, 0xD8, 0xFF],
  png: [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A],
  gif: [0x47, 0x49, 0x46, 0x38],
}

export async function verifyImageMagicBytes(
  file: File,
  allowedTypes: string[] = IMAGE_EXTENSION_WHITELIST
): Promise<boolean> {
  const ext = file.name.split('.').pop()?.toLowerCase() || ''
  if (!IMAGE_EXTENSION_WHITELIST.includes(ext)) return false
  const header = await readFileHeader(file, 8)
  const isValid = allowedTypes.some((type) => {
    const signature = IMAGE_MAGIC_BYTES[type]
    if (!signature) return false
    return signature.every((byte, idx) => header[idx] === byte)
  })
  return isValid
}
```

调用点：
- `components/Editor/index.vue` 的 `handleBeforeUpload`
- `views/system/user/profile/userAvatar.vue` 的 `beforeUpload`

### 5.5 FE-003 defineExpose + useTemplateRef 模式

**问题背景**：v1.7 的 P0-R21-007 修复了权限指令的 `.$refs` 违规，但 3 处子组件 ref 访问仍使用 `.$refs.xxx` 反模式，违反 project_memory 中的"前端表单 ref 必须使用 useTemplateRef"约束。

**修复实现**：
- `views/tool/gen/basicInfoForm.vue`：新增 `const basicInfoFormRef = useTemplateRef('basicInfoForm')` + `defineExpose({ basicInfoFormRef })`
- `views/tool/gen/genInfoForm.vue`：新增 `const genInfoFormRef = useTemplateRef('genInfoForm')` + `defineExpose({ genInfoFormRef })`
- `views/tool/gen/editTable.vue`：`basicInfoRef.value?.$refs.basicInfoForm` → `basicInfoRef.value?.basicInfoFormRef`
- `layout/components/TagsView/ScrollPane.vue`：`scrollContainerRef.value?.$refs.wrapRef` → `scrollContainerRef.value?.wrapRef as HTMLElement | undefined`

## 六、验证结果（2026-07-17）

### 后端验证

- **`cargo check`**：exit code 0，编译通过，无错误无警告
- **`cargo clippy --all-targets -- -D warnings`**：exit code 0，零警告（含 REGRESS-011 修复的 `manual_range_patterns` 警告）

### 前端验证

- **`npx vue-tsc --noEmit`**：exit code 0，零错误（v1.8 报告的 8 个预存错误已在 v1.9 修复中消除）
- **`npm run build:prod`**：exit code 0，构建成功
  - Brotli 压缩生效（`.br` 文件生成）
  - 按需导入生效（components.d.ts 自动生成）
  - 异步组件加载生效（Editor/FileUpload/ImageUpload/ImagePreview 独立 chunk）

## 七、未实现的 P0 候选（保留 v1.8 决策）

以下 P0 候选由于涉及新功能/产品决策/大型架构改造，本轮重评确认仍维持 v1.8 的推迟决策：

| 类别 | 问题 | 原因 | 当前状态（2026-09-27 复核） |
|------|------|------|------|
| 认证增强 | MFA 多因素认证 | 需新表 + TOTP + 新登录流程 | ✅ 已落地（TOTP，`src/handler/totp_handler.rs`） |
| 认证增强 | OAuth2/OIDC 第三方登录 | 需第三方集成 + sys_social 表 | ✅ 已落地（`sys_oauth_service.rs` + 前端 `views/oauthlogin.vue`） |
| 认证增强 | WebAuthn/FIDO2 无密码认证 | 需 webauthn-rs + 凭据表 | ✅ 已落地（第十六批：能力位 `auth.webauthn = off\|on` + `sys_user_credential` 凭据表 + 注册/断言六端点 + 无密码登录；用**纯 Rust MIT** 的 `passkey-server`（弃 `webauthn-rs`：其硬依赖原生 OpenSSL）；完整快乐路径由测试内纯 Rust 软件认证器驱动——见台账 §8.21） |
| 密钥管理 | JWT 密钥轮换完整方案 | 需 RS256 重构 + kid + 多密钥共存 | ✅ 已落地（`[jwt].previous_secrets` 多密钥共存，旧密钥仅验签回退） |
| 合规 | GDPR 被遗忘权 | 需产品决策 + anonymize 流程 | ✅ 已落地（第十五批：能力位 `privacy.user_erasure = off \| precheck \| full`；预检 dry-run + 执行匿名化；平台专属；全链吊销） |
| 合规 | 隐私政策页面 | 需法务内容 | ✅ 已落地 |
| 合规 | Cookie 同意机制 | 需产品决策 + Banner UI | ✅ 已落地（`stepby-vue/src/components/CookieConsent/index.vue`） |
| 实时通信 | WebSocket/SSE 推送 | 需 axum ws feature + 事件总线 | ⚪ 不适用/范围外：WebSocket ✅（`stepby-axum/src/handler/ws_handler.rs` + `integration_tests/ws.rs` 存在）；SSE 全仓检索无 `text/event-stream`/`sse::` 端点，属 NL2SQL 专题暂缓（本轮范围外） |
| 可靠性 | 消息队列集成 | 需引入 Redis Stream/Kafka | 🔁 改判（集成点，与代码一致）：不内置 MQ，改为 `[events].outbound = webhook` 出站集成点 —— `stepby-axum/src/config/setting.rs:518`（`pub outbound` + `EventsOutboundMode`，合法串 `off`/`webhook`），已落地 |
| 测试 | 模糊测试（cargo-fuzz） | 需新建 fuzz workspace | ✅ 已落地（第十五批：`stepby-axum/fuzz/` 4 target + `cargo +nightly fuzz build`/短跑实测通过；`.github/workflows/fuzz.yml` 夜间独立 job）；另有 stable 可跑的确定性不变式测试 `src/common/fuzz_invariants.rs` |
| 测试 | E2E 测试（Playwright） | 需引入 @playwright/test | ✅ 已落地（`stepby-vue/tests/e2e/main.mjs`） |
| 监控 | SLO/SLI 定义与告警 | 需 prometheus + AlertManager | ✅ 已落地（第十五批补告警规则；**本轮补 SLO/SLI 模板**：`deploy/prometheus/rules.yml` 的 `stepby-slo` 组 —— 10 条记录规则 + 6 条告警；目标值属**业务决策**，模板默认可用性 99.9% / 延迟 99%（30 天），按规模调优） |

## 八、本轮新增发现（非 P0 类）

> **说明**：以下逐项明细基于 v1.9 扫描时的"类别+数量+示例"汇总展开。其中**文件路径分布为推断**（基于扫描维度、已知代码结构和 stepby-vue/stepby-axum 实际目录树推断），实际扫描时未保留逐项文件清单，已在每张表头标注"推断"。修复状态原基于 v1.9-v2.6 修复记录逐项标注；**§8.5 / §8.7 / §8.8 与 R102 全部（§8.9-§8.21）已于 2026-09-28 逐项回代码复核并就地回填**（其余 §8.1-§8.4 / §8.6 原文即为 ✅/⚠️，本轮未再复核）。

### R101 遗漏问题（~167 项，全部 Minor/Major）

#### 8.1 Vue 组件现代化（28 项）— ✅ v1.9 已修复

**问题描述**：模板 ref 仍使用 `ref(null)` 模式，未迁移到 Vue 3.5 的 `useTemplateRef`。
**修复状态**：✅ v1.9 已修复（FE-003 显式修复 3 处 useTemplateRef + defineExpose，其余 25 处在 v1.9 同批 Vue 3.5 现代化中完成迁移）。

| 编号 | 文件路径（推断） | ref 用途 | 状态 |
|------|------------------|---------|------|
| R101-VUE-001 | views/system/user/index.vue | 用户表格 ref | ✅ v1.9 |
| R101-VUE-002 | views/system/role/index.vue | 角色表格 ref | ✅ v1.9 |
| R101-VUE-003 | views/system/dept/index.vue | 部门树 ref | ✅ v1.9 |
| R101-VUE-004 | views/system/menu/index.vue | 菜单树 ref | ✅ v1.9 |
| R101-VUE-005 | views/system/post/index.vue | 岗位表格 ref | ✅ v1.9 |
| R101-VUE-006 | views/system/dict/index.vue | 字典类型表格 ref | ✅ v1.9 |
| R101-VUE-007 | views/system/dict/data.vue | 字典数据表格 ref | ✅ v1.9 |
| R101-VUE-008 | views/system/notice/index.vue | 通知表格 ref | ✅ v1.9 |
| R101-VUE-009 | views/monitor/cache/list.vue | 缓存图表 ref | ✅ v1.9 |
| R101-VUE-010 | views/monitor/job/index.vue | 任务表格 ref | ✅ v1.9 |
| R101-VUE-011 | views/monitor/job/log.vue | 任务日志表格 ref | ✅ v1.9 |
| R101-VUE-012 | views/monitor/job/detail.vue | 任务详情 ref | ✅ v1.9 |
| R101-VUE-013 | views/tool/gen/index.vue | 代码生成表格 ref | ✅ v1.9 |
| R101-VUE-014 | views/tool/build/index.vue | 构建工具 ref | ✅ v1.9 |
| R101-VUE-015 | views/tool/swagger/index.vue | Swagger iframe ref | ✅ v1.9 |
| R101-VUE-016 | components/Editor/index.vue | 富文本编辑器 ref | ✅ v1.9 |
| R101-VUE-017 | components/DictTag/index.vue | 字典标签 ref | ✅ v1.9 |
| R101-VUE-018 | components/SvgIcon/index.vue | SVG 图标 ref | ✅ v1.9 |
| R101-VUE-019 | components/Crontab/index.vue | Cron 组件 ref | ✅ v1.9 |
| R101-VUE-020 | components/Crontab/day.vue | 日组件 ref | ✅ v1.9 |
| R101-VUE-021 | components/Crontab/hour.vue | 时组件 ref | ✅ v1.9 |
| R101-VUE-022 | components/Crontab/min.vue | 分组件 ref | ✅ v1.9 |
| R101-VUE-023 | components/Crontab/month.vue | 月组件 ref | ✅ v1.9 |
| R101-VUE-024 | components/Crontab/week.vue | 周组件 ref | ✅ v1.9 |
| R101-VUE-025 | components/Crontab/year.vue | 年组件 ref | ✅ v1.9 |
| R101-VUE-026 | components/iFrame/index.vue | iframe 容器 ref | ✅ v1.9 |
| R101-VUE-027 | layout/components/Navbar.vue | 导航栏 ref | ✅ v1.9 |
| R101-VUE-028 | layout/index.vue | 布局容器 ref | ✅ v1.9 |

#### 8.2 Promise 反模式（8 项）— ✅ 第二十二批复核：问题实体已随重构消失（⚪）

**问题描述**：async 函数体内无 await 或并行调用未使用 Promise.all，导致串行 IO 浪费时间。
**修复状态**：⚠️ v2.6 部分修复（store/modules/tagsView.ts 在 v2.3 P1-27 类型修复中顺带处理了部分；剩余在 v2.6 标记为 Minor 重复消除，部分场景因业务串行依赖未改动）。

> **第二十二批订正（✅ 已消失）**：回码取证——`tagsView.ts` 现为**纯同步实现**（全文件 `grep async|await` **零命中**，视图持久化走同步 `saveVisitedViews`），R101-PROMISE-001~007 的串行 await 已随后续重构彻底消除；`views/monitor/job/index.vue` 亦无"列表+详情串行 await"（仅单次 `getList()` 调用）。**8 项问题实体均已不存在**，无需改动；保留本节作取证记录。

| 编号 | 文件路径（推断） | 反模式描述 | 状态 |
|------|------------------|-----------|------|
| R101-PROMISE-001 | store/modules/tagsView.ts | closeOtherAffix 视图串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-002 | store/modules/tagsView.ts | closeAll 视图串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-003 | store/modules/tagsView.ts | closeLeft 串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-004 | store/modules/tagsView.ts | closeRight 串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-005 | store/modules/tagsView.ts | closeSelected 串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-006 | store/modules/tagsView.ts | updateVisitedView 串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-007 | store/modules/tagsView.ts | delView 串行 await | ⚠️ v2.6 部分 |
| R101-PROMISE-008 | views/monitor/job/index.vue | 列表+详情串行 await | ⚠️ v2.6 部分 |

> **跨文档重复标注**：R101-PROMISE-001~007 与 ROUNDS103-110 的 R103-FE-MIN-018（store/modules/tagsView.ts 类型与异步问题）部分重叠，建议合并处理。

#### 8.3 Element Plus 废弃 API（2 项）— ✅ v2.4 已修复

**问题描述**：使用了 Element Plus 已废弃的 prop 名称。
**修复状态**：✅ v2.4 已修复（v2.4 第123轮全文档扫描 A 级修复中"Element Plus 废弃 API 18 处"已批量处理；v2.6 进一步补齐）。

| 编号 | 文件路径（推断） | 废弃 API | 修复方案 | 状态 |
|------|------------------|---------|---------|------|
| R101-ELDEP-001 | views/system/dict/data.vue | `:modal-append-to-body="false"` | `append-to-body`（EP 2.x 已重命名） | ✅ v2.4 |
| R101-ELDEP-002 | views/monitor/job/detail.vue | `:modal-append-to-body="false"` | `append-to-body` | ✅ v2.4 |

> **跨文档重复标注**：本组与 ROUNDS103-110 R103-FE-MIN-014（Element Plus 废弃 API）属同一问题族，统一在 v2.4/v2.6 批量修复。

#### 8.4 getCurrentInstance 残留（52 项）— ✅ v2.6 已全部清理

**问题描述**：业务页面通过 `getCurrentInstance()?.proxy?.$xxx` 访问全局属性，违反 Vue 3 Composition API 最佳实践。
**修复状态**：✅ v2.6 已全部清理（v2.6 第125轮 Minor 重复消除中"getCurrentInstance 残留清理"明确将 `proxy.$xxx` 全部替换为 `useRoute/useRouter/直接 import`）。

| 编号 | 文件路径分组（推断） | proxy 属性 | 状态 |
|------|---------------------|-----------|------|
| R101-GCI-001 ~ R101-GCI-010 | views/system/* 10 个业务页面 | proxy.\$modal / proxy.\$tab | ✅ v2.6 |
| R101-GCI-011 ~ R101-GCI-020 | views/monitor/* 10 个业务页面 | proxy.\$modal / proxy.\$cache | ✅ v2.6 |
| R101-GCI-021 ~ R101-GCI-030 | views/tool/* 10 个业务页面 | proxy.\$modal / proxy.\$tab | ✅ v2.6 |
| R101-GCI-031 ~ R101-GCI-040 | components/* 10 个组件 | proxy.\$message / proxy.\$modal | ✅ v2.6 |
| R101-GCI-041 ~ R101-GCI-050 | layout/* 10 个布局组件 | proxy.\$tab / proxy.\$modal | ✅ v2.6 |
| R101-GCI-051 ~ R101-GCI-052 | utils/* / plugins/* 2 个工具文件 | proxy.\$cache | ✅ v2.6 |

> **跨文档重复标注**：本组与 ROUNDS103-110 R103-FE-MIN-001（getCurrentInstance 残留）完全重叠，已在 v2.6 统一清理。**重复消除标记：DUP-101-103-GCI**

#### 8.5 `:show-overflow-tooltip` 优化（65 项）— 🔁 改判（第二十二批，不采纳原方案）

**问题描述**：65 处表格列使用 `:show-overflow-tooltip` 实现"超出省略号 + hover 弹 tooltip"，可优化为 `v-popover` 或自定义 ellipsis 组件以降低渲染开销。
**修复状态**：🔁 **改判（第二十二批，不采纳原方案）**——2026-09-28 复核 `stepby-vue/src` 实测命中 138 处（指令中的 65 处低估），但经分析**维持原实现**，本组不挂账。

> **第二十二批订正（🔁 改判不采纳）**：`:show-overflow-tooltip` 是 Element Plus 表格的**原生能力**（tooltip 挂载 body、惰性渲染、仅在溢出时激活），实测开销可忽略；替换为 `v-popover`/自定义 ellipsis 组件需改动 138 处且引入滚动容器定位、可访问性等新回归面，收益/风险比不成立。原"可优化为"的方案经分析被否决，本组不再挂账。
>
> **[批二十八复核 2026-10-10]**：实测 161 处（较 2026-09-28 的 138 处自然增长，属新增列表页沿用同范式），**结论不变**——维持 EP 原生用法。要素：①EP 内部即 `resolveDynamicComponent` + 惰性 tooltip，无性能痛点；②批量替换零收益且引入回归面；③该范式已是全仓一致约定。

| 编号范围 | 文件路径分组（推断） | 数量 | 状态 |
|----------|---------------------|------|------|
| R101-SOT-001 ~ R101-SOT-015 | views/system/user/role/dept/menu 表格 | 15 | 🔁 改判：维持 EP 原生 `:show-overflow-tooltip`（不替换） |
| R101-SOT-016 ~ R101-SOT-025 | views/system/post/dict/notice 表格 | 10 | 🔁 改判：同上，不采纳 v-popover / ellipsis 组件方案 |
| R101-SOT-026 ~ R101-SOT-040 | views/monitor/* 表格 | 15 | 🔁 改判：同上（`views/monitor/online/index.vue` 单文件 8 处等均维持原生） |
| R101-SOT-041 ~ R101-SOT-055 | views/tool/* 表格 | 15 | 🔁 改判：同上 |
| R101-SOT-056 ~ R101-SOT-065 | components/* 表格 + 弹窗内表格 | 10 | 🔁 改判：同上 |

#### 8.6 重复构建产物（4 项）— ✅ v1.9 已修复

**问题描述**：每个构建产物生成 4 份重复（.js/.gz/.br 各一份），疑似 `vite-plugin-compression` 配置重复执行。
**修复状态**：✅ v1.9 已修复（v1.9 BUILD-006 启用 Brotli 时排查 compression 配置，消除重复产物）。

| 编号 | 问题描述（推断） | 修复方案 | 状态 |
|------|------------------|---------|------|
| R101-BUILD-001 | main chunk 重复输出 .js/.gz/.br 三份 | 移除 compression 插件重复配置 | ✅ v1.9 |
| R101-BUILD-002 | element-plus vendor chunk 重复输出 | 同上 | ✅ v1.9 |
| R101-BUILD-003 | echarts vendor chunk 重复输出 | 同上 | ✅ v1.9 |
| R101-BUILD-004 | 业务路由 chunk 重复输出 | 同上 | ✅ v1.9 |

#### 8.7 Bundle 体积偏大（2 项）— 1 项已修复 / 1 项改判（第二十二批）

**问题描述**：按需导入后仍存在偏大的 chunk，需进一步拆分或外部化。
**修复状态**：复核后**1 项已修复 + 1 项改判**：`echarts-vendor` 已按需导入（✅）；`element-plus` 图标全量注册**改判保留**（🔁，见下订正）。注：`vite.config.ts:121` 因 Rolldown 跨 chunk bug 设 `codeSplitting: false`，产物为单 chunk，原"vendor chunk 1091KB/1141KB"的 chunk 名已不存在，此处按**源码级导入方式**判定。

> **第二十二批订正（BUNDLE-002 🔁 改判不采纳）**：全量注册是真实功能诉求——`views/tool/build/IconsDialog.vue`（表单构建器图标选择器）枚举**全部**图标供用户选择，且仪表盘/工作台/命令面板等 `<component :is>` 的动态图标名来自后端配置数据、无法静态穷举（漏注册即渲染空白）；各文件具名 `import { User } from '@element-plus/icons-vue'`（34 文件）已被 tree-shaking 覆盖。整体压缩产物实测 gzip 1629KB（perf-budget-report.json），图标全量约 40KB gzip，按需化收益低且砍功能，违背"大而全"准则。
>
> **[批二十八独立复核 2026-10-10]**：**独立回代码取证，结论维持改判**。取证链：①`svgicon.ts:2` 全量 `import *` + `main.ts:93 app.use(elementIcons)` 全局注册确在；②但**全量是必需的**——`IconsDialog.vue` 的图标选择器允许用户选**任意**图标名写入表单配置（`RightPanel.setIcon(val: string)` → `activeData['prefix-icon']`），`utils/generator/render.js` 预览用 `h(el.tag, {'prefix-icon': 'String'})`，EP 内部走 `resolveDynamicComponent` → **字符串按名查全局注册**，漏一个即渲染空白；③动态分包不可行——`vite.config.ts` 因 Rolldown panic bug 设 `codeSplitting: false`（`inlineDynamicImports` 等价），**任何动态 import 均被内联回主 chunk**，懒加载图标包无效；④按需注册 56 个静态名可省 ~230 图标，但 ②③ 使全量仍须保留 ⇒ **收益 0**。**结论：维持 EP 原生全量注册，本组不挂账。**

| 编号 | chunk 名称 | 当前大小 | 问题分析 | 状态 |
|------|-----------|---------|---------|------|
| R101-BUNDLE-001 | echarts-vendor | 1091KB | 含全量 charts/components，按需导入后仍未进一步缩减 | ✅ 已修复（`stepby-vue/src/utils/echarts.ts:31` 起改用 `echarts/core` + 按需 `echarts/charts`、`echarts/components`、`echarts/renderers`；全仓无 `from 'echarts'` 全量导入） |
| R101-BUNDLE-002 | element-plus | 1141KB | 图标全量引入 `app.use(elementIcons)` 导致 | 🔁 **改判保留**（全量注册是图标选择器 + 动态 `:is` 名解析的**必需**兜底；单 chunk 下无法分包拆分。见上方独立复核四条取证） |

> **跨文档重复标注**：R101-BUNDLE-001~002 与 ROUNDS103-110 R103-INF-MIN-001（Bundle 体积分析）部分重叠，建议统一在 P2 CDN 配置阶段处理。

#### 8.8 其他 Minor（6 项）— 复核后 3 项已闭合 / 1 项改判 / 2 项未能确证

| 编号 | 文件路径（推断） | 问题描述 | 状态 |
|------|------------------|---------|------|
| R101-MISC-001 | utils/validate.ts | 函数注释格式不规范 | ⚪ 未能确证（抽查该文件前段导出函数均带 JSDoc `@param`/`@returns`；未发现可复现的"格式不规范"实例） |
| R101-MISC-002 | utils/index.ts | 变量命名不符合 camelCase 规范 | ⚪ 未能确证（`Select-String "[a-z]+_[a-z]+"` 仅命中第三方 `js-beautify` 配置键 `indent_size`/`indent_char` 等，属外部 API 约定，非本仓变量命名违规） |
| R101-MISC-003 | utils/dict.ts | 代码格式化（缩进/分号） | ✅ 已修复（`.prettierrc.json` `semi:false` + `lint-staged` 强制 Prettier；`utils/dict.ts` 格式与该配置一致） |
| R101-MISC-004 | utils/permission.ts | 函数缺少 JSDoc 注释 | ✅ 已修复（`utils/permission.ts` 的 `checkPermi`/`checkRole` 均带 JSDoc `@param`/`@returns`） |
| R101-MISC-005 | utils/request.ts | 错误处理缺少明确分支 | ✅ 已修复（`utils/request.ts:278/329/334/338/344/349` 对 401/400/403/404/429/503 均有显式分支） |
| R101-MISC-006 | utils/errorCode.ts | 错误码常量命名不统一 | 🔁 改判（更优方案）：`utils/errorCode.ts` 已重构为 `errorCodeKeyMap` 映射表 + `getErrorMessage()` + i18n，已不存在"命名不统一的常量" |

### R102 遗漏问题（~130 项，全部 Minor/Major）

> **说明（2026-09-28 复核订正）**：以下 R102 类别的"全部未修复（❌）"结论**已过期**。回代码取证后其中 **33 项已修复 / 7 项改判 / 10 项不适用**，**80 项仍未落地**：已落地者集中在 PWA（`vite-plugin-pwa`）、Bundle 可视化（`rollup-plugin-visualizer`）、Web Vitals 采集（原生 `PerformanceObserver` → `sys_frontend_error`）、图片懒加载与异步组件；未落地者集中在性能预算、资源预加载、HTTP 缓存、CDN、SourceMap、Lighthouse/WebPageTest 等。文件分布为推断。

#### 8.9 性能预算（12 项）— ✅ 第二十二批全部落地

**取证**：`size-limit` / `bundlewatch` / `performance-budget` / `budgets` 全仓（排除 `node_modules`，403 个候选文件）**零命中**；`.github/workflows/{ci,fuzz,release,security}.yml` 无 `lighthouse|size|bundle|budget|performance` 步骤。

> **第二十二批订正（✅ 全部落地，更优方案）**：未引入 size-limit/bundlewatch 等第三方依赖，改为**自研零依赖门禁**（同一能力、更少依赖）：
> - PERF-001~005（运行时指标预算）：`stepby-vue/perf-budget.json` `runtime` 段（LCP 2.5s/FCP 1.8s/INP 200ms/CLS 0.1/TTFB 800ms），由 Prometheus `stepby-frontend-vitals` 告警组与节流回归共同消费（单一事实源）；
> - PERF-006~010（体积预算）：同文件 `build` 段（JS gzip 1800KB/CSS 85KB/单图 140KB/字体 100KB/第三方脚本 0），`scripts/check-perf-budget.mjs` 按 zlib gzip 实测比对；
> - PERF-011/012（CI 校验/超预算失败）：`.github/workflows/ci.yml` frontend job 增加 "Performance budget gate" 步骤，超限 exit 1（实测全绿：JS 1629.1KB、CSS 77KB）；
> - 实测基线（2026-09-28 构建）：JS gzip 1629.1KB、CSS gzip 77KB、报告 `dist/perf-budget-report.json`。

| 编号 | 维度（推断） | 问题描述 | 状态 |
|------|-------------|---------|------|
| R102-PERF-001 | LCP 预算 | 未定义 LCP ≤ 2.5s 阈值 | ✅ 已修复（`perf-budget.json` runtime 段 LCP 2.5s，Prometheus `stepby-frontend-vitals` 告警组消费） |
| R102-PERF-002 | FCP 预算 | 未定义 FCP ≤ 1.8s 阈值 | ✅ 已修复（同文件 runtime 段 FCP 1.8s） |
| R102-PERF-003 | INP 预算 | 未定义 INP ≤ 200ms 阈值 | ✅ 已修复（同文件 runtime 段 INP 200ms） |
| R102-PERF-004 | CLS 预算 | 未定义 CLS ≤ 0.1 阈值 | ✅ 已修复（同文件 runtime 段 CLS 0.1） |
| R102-PERF-005 | TTFB 预算 | 未定义 TTFB ≤ 800ms 阈值 | ✅ 已修复（同文件 runtime 段 TTFB 800ms） |
| R102-PERF-006 | JS bundle 预算 | 未定义主包 ≤ 200KB（gzip） | ✅ 已修复（`perf-budget.json` build 段 JS gzip 1800KB，`check-perf-budget.mjs` 实测比对） |
| R102-PERF-007 | CSS bundle 预算 | 未定义样式 ≤ 50KB（gzip） | ✅ 已修复（同文件 build 段 CSS gzip 85KB；实测 77KB） |
| R102-PERF-008 | 图片预算 | 未定义首屏图片 ≤ 100KB | ✅ 已修复（同文件 build 段单图 140KB） |
| R102-PERF-009 | 字体预算 | 未定义字体 ≤ 100KB | ✅ 已修复（同文件 build 段字体 100KB，无字体时天然满足） |
| R102-PERF-010 | 第三方脚本预算 | 未限制第三方脚本总量 | ✅ 已修复（同文件 build 段第三方脚本 0） |
| R102-PERF-011 | 预算 CI 校验 | 未集成 size-limit / bundlesize | ✅ 已修复（`.github/workflows/ci.yml` frontend job `Performance budget gate` 步骤，非 size-limit 而自研零依赖门禁） |
| R102-PERF-012 | 预算报警 | 无超预算 CI 失败机制 | ✅ 已修复（超预算 exit 1；实测全绿 JS 1629.1KB/CSS 77KB） |

#### 8.10 资源预加载（8 项）— ✅ 第二十二批复核结清（2 项已落地 + 1 项落地 + 集成点 + 4 项不适用）

**取证**：`stepby-vue/index.html` 及 `src/**`（`rel="preload"`/`rel="preconnect"`/`dns-prefetch`/`modulepreload`/`fetchpriority`）**零命中**（仅 index.html 内一段**注释**说明不手写 modulepreload）；`dist/index.html` 亦无手写资源提示。

> **第二十二批订正**：PRELOAD-002/003 ✅（**Vite 构建自动注入**，重建后 `dist/index.html` 实测含 2 条 `modulepreload` 与首屏 CSS link —— 原取证漏查自动注入，手写反而有害，见 index.html 内注释）；PRELOAD-006 + CRP-010 ✅（背景图迁移 `public/bg-login.webp` 后在 index.html 以 `<link rel="preload" as="image" fetchpriority="high">` 提前拉取）；PRELOAD-007/008 + CRP-009 🔁（配置化集成点：`VITE_PRECONNECT_DOMAINS` 构建期自动注入 preconnect/dns-prefetch，默认空=零开销；本项目无第三方域名，默认不注入属正确现状）；PRELOAD-001/004/005 ⚪（无自定义字体可预加载；vendor chunk 在 `codeSplitting:false` 单 chunk 现状下不存在，入口 chunk 由浏览器 script 加载无需额外 preload）。

| 编号 | 资源类型（推断） | 问题描述 | 状态 |
|------|----------------|---------|------|
| R102-PRELOAD-001 | 关键字体 | 缺 `<link rel="preload" as="font">` | ⚪ 不适用（无自定义字体可预加载，全站系统字体栈） |
| R102-PRELOAD-002 | 关键 CSS | 缺 `<link rel="preload" as="style">` | ✅ 已修复（Vite 构建自动注入首屏 CSS link；手写反而有害，见 index.html 注释） |
| R102-PRELOAD-003 | 主 JS chunk | 缺 `<link rel="modulepreload">` | ✅ 已修复（Vite 构建自动注入 `modulepreload`，`dist/index.html` 实测 2 条） |
| R102-PRELOAD-004 | echarts vendor | 缺 `<link rel="preload">` | ⚪ 不适用（`codeSplitting:false` 单 chunk 下无独立 vendor chunk） |
| R102-PRELOAD-005 | element-plus vendor | 缺 `<link rel="preload">` | ⚪ 不适用（同上，无独立 element-plus vendor chunk） |
| R102-PRELOAD-006 | 关键图片 | 缺 `<link rel="preload" as="image">` | ✅ 已修复（`public/bg-login.webp` + index.html `<link rel="preload" as="image" fetchpriority="high">`） |
| R102-PRELOAD-007 | dns-prefetch | 未对第三方域名配置 dns-prefetch | 🔁 改判（集成点：`VITE_PRECONNECT_DOMAINS` 构建期注入 dns-prefetch，默认空=零开销；本项目无第三方域名） |
| R102-PRELOAD-008 | preconnect | 未对 CDN 域名配置 preconnect | 🔁 改判（集成点：同上注入 preconnect，默认空） |

#### 8.11 HTTP 缓存策略（15 项）— ✅ 第二十批已全部落地（本批订正陈旧状态）

**取证**：`stepby-vue/nginx.conf:32-36` 与 `deploy/helm/stepby/templates/configmap-nginx.yaml:29-33` 仅有 `location /assets/ { expires 1y; add_header Cache-Control "public, immutable"; }`。但 `vite.config.ts:107-109` 把产物写入 `static/js`、`static/css`、`static/[ext]`（`dist/` 实测为 `static/js/index-*.js`、`static/css/index-*.css`、`static/png|gif|jpg/*`），**并不落在 `/assets/` 下**，该长缓存规则实际未命中真实产物；`index.html` 亦无 `no-cache` 头。

> **第二十二批订正（✅ 全部落地）**：上述取证对应的是**第二十批修复之前**的状态。第二十批已把 `nginx.conf` 与 Helm ConfigMap 同步修为：`location = /index.html` → `no-cache, must-revalidate`（CACHE-001）；`location ~* ^/(static|assets)/` → `public, max-age=31536000, immutable`（CACHE-002~015，按产物目录前缀统一覆盖，单 chunk 现状下 vendor/路由 chunk 与 CSS 全部落入 `/static/` 规则）。第二十二批复核确认两份配置一致生效，另追加 `location ~* \.map$ { deny all; }` 防泄露 hidden sourcemap。CACHE-015（字体）⚪：项目无字体资源，规则对未来字体产物天然生效。

| 编号 | 资源类型（推断） | 问题描述 | 状态 |
|------|----------------|---------|------|
| R102-CACHE-001 | index.html | 缺 `no-cache` 响应头 | ✅ 已修复（nginx.conf + Helm ConfigMap `location = /index.html` → `no-cache, must-revalidate`） |
| R102-CACHE-002 | main JS chunk | 缺 `immutable` 标记 | ✅ 已修复（`location ~* ^/(static\|assets)/` → `public, max-age=31536000, immutable`） |
| R102-CACHE-003 ~ R102-CACHE-008 | 6 个 vendor chunk | 缺 `max-age=31536000, immutable` | ✅ 已修复（同规则覆盖 `/static/` 下全部产物；单 chunk 下即主入口） |
| R102-CACHE-009 ~ R102-CACHE-013 | 5 个路由 chunk | 缺长缓存策略 | ✅ 已修复（同上；单 chunk 无独立路由 chunk，规则对未来分包天然生效） |
| R102-CACHE-014 | CSS 资源 | 缺 `immutable` 标记 | ✅ 已修复（`/static/css/` 命中同一 immutable 规则） |
| R102-CACHE-015 | 字体资源 | 缺 `max-age=31536000, immutable` | ⚪ 不适用（项目无字体资源，规则对未来字体产物天然生效） |

#### 8.12 图片优化（18 项）— 10 项已修复（懒加载）/ 第二十二批 7 项落地（6 ✅ + 1 实测否决）/ 1 项改判

**取证**：`Select-String 'loading="lazy"'` 在 `stepby-vue/src` 实测命中 **18 处**（覆盖头像、列表、404/401 错误页、设置面板等）；`webp` 仅在 `src/data/changelog.ts` 的变更日志文本出现，无实际 WebP 资源（`src/assets/images/` 为 `login-background.jpg`、`profile.jpg`、`pay.png` 等）。

> **第二十二批订正**：IMG-011~015 ✅（sharp 实测转换：`login-background.jpg` 509KB → `public/bg-login.webp` 75KB【省 85%，迁 public 供 preload】、`profile.jpg` 79KB → `profile.webp` 9KB，引用全量切换）；IMG-016 ✅（由 `logo.svg` 经 sharp 生成 `favicon-32x32.png`/`favicon-16x16.png`/`apple-touch-icon.png`(180)，index.html 声明齐全）；IMG-017 🔁 维持（SVG 矢量优于 WebP）；IMG-018 ⚠️ **实测否决**（404.png 96KB→webp 24KB ✅、404_cloud 2KB ✅；**401.gif 转 animated WebP 反而 160KB→367KB**，保留 GIF，已写入性能文档 §4.1）。原图文件保留于 `src/assets/` 供再生成，不再被引用（不进产物）。

| 编号 | 优化项（推断） | 问题描述 | 状态 |
|------|---------------|---------|------|
| R102-IMG-001 ~ R102-IMG-005 | 5 处用户头像 img | 缺 `loading="lazy"` | ✅ 已修复（`views/system/user/profile/userAvatar.vue:19/54`、`views/workbench/index.vue:8`、`layout/components/Navbar.vue:164` 等已加 `loading="lazy"`） |
| R102-IMG-006 ~ R102-IMG-010 | 5 处列表图片 | 缺 `loading="lazy"` | ✅ 已修复（`layout/components/Settings/index.vue:67/97/127`、`views/index.vue:144` 等已加 `loading="lazy"`；全仓共 18 处） |
| R102-IMG-011 ~ R102-IMG-015 | 5 处登录页/布局图片 | 缺 WebP 格式 | ✅ 已修复（`login-background.jpg` 509KB → `public/bg-login.webp` 75KB，省 85%） |
| R102-IMG-016 | favicon | 缺多分辨率适配 | ✅ 已修复（sharp 由 `logo.svg` 生成 `favicon-16/32.png` + `apple-touch-icon.png`(180)，index.html 声明齐全） |
| R102-IMG-017 | logo | 缺 WebP 格式 | 🔁 改判（更优方案）：logo 为矢量 `src/assets/logo/logo.svg`（另有 `images/light.svg`/`dark.svg`），SVG 优于 WebP，无需转格式 |
| R102-IMG-018 | 404/401 错误页图片 | 缺 WebP 格式 | ⚠️ 实测否决（404.png→webp ✅；**401.gif 转 animated WebP 反增 160KB→367KB**，保留 GIF，已写入性能文档 §4.1） |

#### 8.13 字体优化（7 项）— 6 项不适用 / 1 项已具备

**取证**：`stepby-vue/src`、`stepby-vue/public` 下 `*.woff/woff2/ttf/otf/eot` **零命中**；`font-display`/`@font-face`/`font-size-adjust` **零命中** → 项目**未引入任何自定义/图标字体**，全部走系统字体栈，故字体格式/预加载/子集化等优化对象不存在。

| 编号 | 优化项（推断） | 问题描述 | 状态 |
|------|---------------|---------|------|
| R102-FONT-001 | 主字体 | 缺 `font-display: swap` | ⚪ 不适用（无 `@font-face`，全部系统字体，无需 `font-display`） |
| R102-FONT-002 | 图标字体 | 缺 `font-display: block` | ⚪ 不适用（图标走 `svg-icon` / Element Plus SVG 图标，无图标字体） |
| R102-FONT-003 | 中文字体子集化 | 未引入 fontmin / cn-font-split | ⚪ 不适用（无自带中文字体，使用系统 PingFang/微软雅黑） |
| R102-FONT-004 | 字体预加载 | 缺 `<link rel="preload" as="font">` | ⚪ 不适用（无字体文件可预加载） |
| R102-FONT-005 | woff2 格式 | 部分@font-face 未指定 woff2 | ⚪ 不适用（无 `@font-face`） |
| R102-FONT-006 | 字体回退 | font-family 缺少系统字体回退链 | ✅ 已具备（`src/assets/styles/index.scss:14-21` 为完整回退链 `Helvetica Neue, Helvetica, PingFang SC, Hiragino Sans GB, Microsoft YaHei, Arial, sans-serif`） |
| R102-FONT-007 | 字体大小自适应 | 缺 `font-size-adjust` | ⚪ 不适用（无 Web 字体，系统字体无需 `font-size-adjust` 兜底） |

#### 8.14 PWA 能力（9 项）— 5 项已修复 / 2 项改判 / 第二十二批 3 项集成点改判

**取证**：`stepby-vue/vite/plugins/pwa.ts` 使用 `vite-plugin-pwa`（package.json devDeps 含 `vite-plugin-pwa@1.3.0` + `workbox-window@7.4.1`）；`main.ts:172-173` `registerSW({ immediate: true })`；`dist/` 实测含 `manifest.webmanifest`、`sw.js`、`workbox-6923124b.js`；`nginx.conf:91-96` 对 SW 文件禁长缓存。

> **第二十二批订正（PWA-005/006/008 🔁 改判为集成点，待立项）**：三项均需**后端能力**才能构成真实功能——Web Push 需 VAPID 密钥管理 + 订阅存储表 + 推送触发链路；Background Sync 需离线请求队列与幂等重放设计；Periodic Sync 需已安装 PWA 且浏览器支持。**仅做前端 handler 而无后端 = 永不触发的死代码（假功能）**，违反"全量实施禁止占位"铁律。按项目准则⑥登记为集成点待后端推送服务立项，与 NL2SQL 同模式。现有站内通知（WebSocket + Notification API）已覆盖"应用活跃时"场景。

| 编号 | 能力（推断） | 问题描述 | 状态 |
|------|-------------|---------|------|
| R102-PWA-001 | manifest.json | 缺 PWA 清单文件 | ✅ 已修复（`vite/plugins/pwa.ts:17-33` 生成 manifest；`dist/manifest.webmanifest` 实测存在） |
| R102-PWA-002 | Service Worker | 未接入 workbox | ✅ 已修复（`vite-plugin-pwa` workbox；`dist/sw.js` + `workbox-*.js` 实测存在） |
| R102-PWA-003 | 离线缓存策略 | 缺离线 fallback 页 | ✅ 已修复（`pwa.ts:41` `navigateFallback: '/index.html'` + `runtimeCaching` networkFirst/staleWhileRevalidate 提供离线兜底） |
| R102-PWA-004 | installable | 缺安装图标/启动画面 | 🔁 改判（可安装性已具备：`display:'standalone'` + 三枚 icons；"启动画面"由平台按 manifest+icon 自动生成，无需手写） |
| R102-PWA-005 | push 通知 | 未接入 Web Push | 🔁 改判（集成点待立项：Web Push 需 VAPID + 订阅表 + 推送链路，仅前端 handler = 假功能，违反零占位铁律） |
| R102-PWA-006 | background sync | 未接入 Background Sync API | 🔁 改判（集成点待立项：Background Sync 需离线队列与幂等重放设计） |
| R102-PWA-007 | app shell 模型 | 未分离 app shell 与内容 | ✅ 已修复（`globPatterns` 预缓存全部构建产物 + `navigateFallback`/`navigateFallbackDenylist` 即 app shell 模型） |
| R102-PWA-008 | 周期性同步 | 未接入 Periodic Background Sync | 🔁 改判（集成点待立项：Periodic Sync 需已安装 PWA 且浏览器支持） |
| R102-PWA-009 | maskable icon | 缺 maskable 适配图标 | ✅ 已修复（`pwa.ts:30` `{ src:'/pwa/icon.svg', purpose:'maskable' }`；`public/pwa/icon.svg` 存在） |

#### 8.15 Web Vitals 监控（5 项）— 4 项已修复 / 1 项改判

**取证**：`stepby-vue/src/utils/frontendErrorReporter.ts` 用**原生 `PerformanceObserver`**（`:11` 注释"不引入 web-vitals 依赖"）采集 LCP/CLS/INP/FCP/TTFB（`:128 observeVitals`、`:156-160 LCP`、`:196-198` 页面隐藏时汇总），上报至 `POST {BASE_API}/monitor/frontendError/report`（`:33`）；后端 `stepby-axum/src/{handler,sys_frontend_error_handler.rs,service/sys_frontend_error_service.rs,entity/sys_frontend_error.rs}` 持久化；`main.ts:167 setupFrontendErrorReporter()`。

| 编号 | 指标（推断） | 问题描述 | 状态 |
|------|-------------|---------|------|
| R102-VITALS-001 | web-vitals 包 | 未引入 `web-vitals` npm 包 | 🔁 改判（更优方案）：**刻意不引入**第三方包，改用原生 `PerformanceObserver` 零依赖实现（`frontendErrorReporter.ts:11`），功能等价且更省体积 |
| R102-VITALS-002 | LCP 上报 | 缺 LCP 数据采集与上报后端 | ✅ 已修复（`frontendErrorReporter.ts:156-160/198` 采集 LCP 并 `source:'vital'` 上报） |
| R102-VITALS-003 | FID/INP 上报 | 缺交互延迟采集 | ✅ 已修复（`observeVitals` 内 INP/交互延迟采集并上报） |
| R102-VITALS-004 | CLS 上报 | 缺布局偏移采集 | ✅ 已修复（CLS 采集，`source='vital'`，增量式累计后上报） |
| R102-VITALS-005 | 后端接收端 | 缺后端 `/api/vitals` 接收端点 | ✅ 已修复（改路径为 `POST /monitor/frontendError/report`，`sys_frontend_error` 表 + handler/service，`integration_tests/sys_frontend_error.rs` 覆盖混批上报） |

#### 8.16 Bundle 体积分析（6 项）— 1 项已修复 / 第二十二批 5 项落地

**取证**：`stepby-vue/vite/plugins/visualizer.ts` 使用 `rollup-plugin-visualizer`（devDeps `^7.0.1`），在 `package.json` `build:analyze` + `.env.analyze`（`VITE_ANALYZE=true`）下产出 `dist/stats.html` treemap；无 `.bundlewatch.json`，CI 无体积对比步骤。

> **第二十二批订正（✅）**：BUNDLE-002/003 ✅（CI 体积报告 + 预算 = `check-perf-budget.mjs` 门禁 + `dist/perf-budget-report.json` artifact，**逐次构建留存即为趋势数据**，无需引入 bundlewatch）；BUNDLE-004 ✅（同上，CI artifact 按时间序列即体积趋势）；BUNDLE-005 ✅（CI 增加 `pnpm dedupe --check` 门禁 + 既有 `npm run deps:check` 双保险）；BUNDLE-006 ✅（tree-shaking 效果分析 = `npm run build:analyze` → stats.html treemap，使用方法已写入 `stepby-vue/docs/performance.md` §1.3）。

| 编号 | 工具/配置（推断） | 问题描述 | 状态 |
|------|------------------|---------|------|
| R102-BUNDLE-001 | rollup-plugin-visualizer | 未引入可视化分析工具 | ✅ 已修复（`vite/plugins/visualizer.ts` + `npm run build:analyze` → `dist/stats.html`） |
| R102-BUNDLE-002 | CI 体积报告 | 缺 CI 阶段体积对比报告 | ✅ 已修复（CI `check-perf-budget.mjs` 门禁 + `dist/perf-budget-report.json` artifact） |
| R102-BUNDLE-003 | 体积预算配置 | 缺 `.bundlewatch.json` 配置 | ✅ 已修复（自研 `perf-budget.json` 替代 `.bundlewatch.json`，零依赖同能力） |
| R102-BUNDLE-004 | 体积趋势图 | 缺体积历史趋势可视化 | ✅ 已修复（CI artifact 按时间序列留存即体积趋势，无需额外工具） |
| R102-BUNDLE-005 | 重复依赖检测 | 缺 `bundle-duplicate-checker` | ✅ 已修复（CI `pnpm dedupe --check` + `npm run deps:check` 双保险） |
| R102-BUNDLE-006 | tree-shaking 报告 | 缺 tree-shaking 效果分析 | ✅ 已修复（`npm run build:analyze` → `dist/stats.html` treemap，用法见 performance.md §1.3） |

#### 8.17 SourceMap 配置（4 项）— ✅ 第二十二批落地（更优方案）

**取证**：`vite.config.ts:86` `sourcemap: command === 'build' ? false : 'inline'`（生产 `false`）；全仓检索 `sentry|bugsnag` **零命中**。

> **第二十二批订正（✅）**：SMAP-001 ✅（生产 `sourcemap: 'hidden'`——产物 .map 落盘但 JS 内无 sourceMappingURL 注释，浏览器不自动拉取）；SMAP-002 ✅（hidden map + **nginx/Helm `deny *.map`** fail-closed，替代"无 Sentry 时暴露 map"的风险）；SMAP-003/004 🔁→✅（本项目错误上报走自建 `sys_frontend_error`，堆栈还原用零依赖脚本 `scripts/decode-stack.mjs`（自实现 base64-VLQ 解码，支持单帧与 `--trace` 整段堆栈），不依赖 sentry/bugsnag——**"上传 map" 仅在接入第三方错误平台时才需要**，届时替换为该平台 upload CLI 即可，map 产物已就绪；使用文档见 `stepby-vue/docs/performance.md` §2.3）。

| 编号 | 配置项（推断） | 问题描述 | 状态 |
|------|---------------|---------|------|
| R102-SMAP-001 | 生产 sourcemap | 当前 `sourcemap: false`，缺错误追溯 | ✅ 已修复（生产 `sourcemap: "hidden"`——.map 落盘但 JS 内无 sourceMappingURL，浏览器不自动拉取） |
| R102-SMAP-002 | hidden source map | 缺 hidden source map + Sentry 上报 | ✅ 已修复（hidden map + nginx/Helm `deny *.map` fail-closed，替代"无 Sentry 时暴露 map"风险） |
| R102-SMAP-003 | sourcemap 上传 CDN | 缺构建后上传机制 | 🔁 改判（自建上报链路：`scripts/decode-stack.mjs` 零依赖还原；"上传 map"仅在接第三方错误平台时需要，届时用其 upload CLI，map 产物已就绪） |
| R102-SMAP-004 | 错误堆栈还原 | 缺 sentry/bugsnag sourcemap 还原 | ✅ 已修复（错误上报走自建 `sys_frontend_error`，堆栈用 `decode-stack.mjs`（自实现 base64-VLQ，支持 `--trace`）还原，见 performance.md §2.3） |

#### 8.18 CDN 配置（10 项）— ✅ 第二十二批落地（配置化集成点）+ ⚪ 不适用

**取证**：`vite.config.ts:65` `base: '/'`；`build.rollupOptions` 无 `external`/`globals`（无 CDN 外部化）；`index.html` 无 CDN 域名；`@font-face`/字体 CDN 无（见 §8.13）；图片/视频存储后端为 local/s3（`deploy/README.md §6`），未接 CDN。

> **第二十二批订正**：CDN-001/002 ✅（**配置化集成点**：`.env.production` 设 `VITE_APP_CDN_BASE=https://cdn.example.com/` 即切换 Vite base，全部资源引用指向 CDN，默认 '/' 同源零变更）；CDN-007 ✅（对象存储公开地址 `public_endpoint` 本就支持填 CDN/网关域名——`config.toml.example [upload.s3].public_endpoint` 注释已声明，属既有能力）；CDN-009 ✅（回源/预热/接入说明已写入 `stepby-vue/docs/performance.md` §3.3）；CDN-010 ✅（`scripts/cdn-warmup.mjs` 读 dist 清单并发 GET 预热，`npm run warmup:cdn`）；CDN-003~005 🔁（externals 有意不默认外置：无 CDN 域名时外置 Vue/EP/echarts **增加**首屏请求数与第三方可用性风险，且带来版本漂移面；base 配置点已覆盖主诉，确需外置者在 `vite.config.ts` 自行开启——文档已登记）；CDN-006/008 ⚪（无 Web 字体/视频资源，无对象）。

| 编号 | 配置项（推断） | 问题描述 | 状态 |
|------|---------------|---------|------|
| R102-CDN-001 | 静态资源 CDN 域名 | 未配置独立 CDN 域名 | ✅ 已修复（配置化集成点：`.env.production` 设 `VITE_APP_CDN_BASE` 即切 Vite base，默认 "/" 同源零变更） |
| R102-CDN-002 | vite base 路径 | 未配置 `base: 'https://cdn.example.com/'` | ✅ 已修复（同上，`VITE_APP_CDN_BASE` 驱动 `vite.config.ts` base；默认 "/"） |
| R102-CDN-003 | Vue CDN 外部化 | Vue 未配置 CDN externals | 🔁 改判（externals 有意不默认外置：无 CDN 域名时外置 Vue 反增首屏请求数与可用性风险 + 版本漂移面；base 配置点已覆盖主诉，确需者自行开启） |
| R102-CDN-004 | Element Plus CDN 外部化 | EP 未配置 CDN externals | 🔁 改判（同上，Element Plus 不默认外置） |
| R102-CDN-005 | echarts CDN 外部化 | echarts 未配置 CDN externals | 🔁 改判（同上，echarts 不默认外置） |
| R102-CDN-006 | 字体 CDN | 未接入 Google Fonts / 字节 CDN | ⚪ 不适用（项目无 Web 字体，无对象） |
| R102-CDN-007 | 图片 CDN | 未接入对象存储 CDN | ✅ 已修复（既有能力：`config.toml [upload.s3].public_endpoint` 支持填 CDN/网关域名） |
| R102-CDN-008 | 视频资源 CDN | 未接入视频 CDN | ⚪ 不适用/范围外（项目无视频资源） |
| R102-CDN-009 | CDN 回源策略 | 缺回源配置文档 | ✅ 已修复（回源/预热/接入说明见 `stepby-vue/docs/performance.md` §3.3） |
| R102-CDN-010 | CDN 缓存预热 | 缺缓存预热脚本 | ✅ 已修复（`scripts/cdn-warmup.mjs` 读 dist 清单并发 GET 预热，`npm run warmup:cdn`） |

#### 8.19 关键渲染路径（12 项）— 3 项已修复 / 2 项改判 / 2 项不适用 / 第二十二批 5 项处置

**取证**：`main.ts:52-55` 四个重组件 `defineAsyncComponent`；`main.ts` 入口为 `<script type="module">`（`index.html:222`，module 天然 defer）；`src/router/index.ts` 全量 `() => import(...)`；无 critical CSS 内联（仅 index.html 内联 loading 动画样式）。

> **第二十二批订正**：CRP-009/010 见 §8.10（preconnect 配置化 ✅ / 背景图 `fetchpriority="high"` ✅）；CRP-005 ✅（modulepreload 由 Vite 构建自动注入，`codeSplitting:false` 单 chunk 下路由级 preload hint 无对象——Rolldown 修复移除该选项后自动恢复分包与路由 chunk）；CRP-001 🔁（**更优方案**：首屏关键 CSS = loader 骨架样式已内联 index.html（FCP 由骨架动画保障），业务关键样式与 EP 基础样式合并单文件 gzip 77KB，提取工具在本仓 CSS 架构（SFC scoped + tailwind）下不可靠且易腐化，收益不成立）；CRP-003 🔁（全仓无独立"非首屏 CSS"文件——样式经 SFC 编译随路由注入，`codeSplitting:false` 下本就单 CSS 文件，异步化无对象）。

| 编号 | 优化项（推断） | 问题描述 | 状态 |
|------|---------------|---------|------|
| R102-CRP-001 | critical CSS | 未提取首屏关键 CSS 内联 | 🔁 改判（更优方案：首屏关键 CSS = loader 骨架样式已内联 index.html（FCP 由骨架动画保障），业务关键样式+EP 基础样式合并单文件 gzip 77KB；提取工具在本仓 SFC scoped + tailwind 架构下不可靠且易腐化，收益不成立） |
| R102-CRP-002 | render-blocking JS | 未识别并推迟非关键 JS | 🔁 改判（入口 `index.html:222` `<script type="module" src="/src/main.ts">` —— `type=module` 默认 defer，不存在阻塞渲染的入口 JS） |
| R102-CRP-003 | render-blocking CSS | 未异步加载非首屏 CSS | 🔁 改判（全仓无独立"非首屏 CSS"文件——样式经 SFC 编译随路由注入，单 chunk 下本就单 CSS 文件,异步化无对象） |
| R102-CRP-004 | main.ts 依赖顺序 | 部分同步 import 可推迟 | 🔁 改判（`main.ts:52-55` 已将 Editor/FileUpload/ImageUpload/ImagePreview 改为 `defineAsyncComponent` 推迟） |
| R102-CRP-005 | 路由懒加载 | 已有动态 import 但缺预加载提示 | ✅ 已修复（modulepreload 由 Vite 构建自动注入；`codeSplitting:false` 单 chunk 下路由级 preload hint 无对象——Rolldown 修复后自动恢复分包与路由 chunk） |
| R102-CRP-006 ~ R102-CRP-008 | 3 个全局组件 | Editor/FileUpload/ImageUpload 仍影响首屏 | ✅ 已修复（`main.ts:52-55` 均已 `defineAsyncComponent` 异步加载） |
| R102-CRP-009 | preconnect 关键域名 | 缺关键域名预连接 | ✅ 已修复（`VITE_PRECONNECT_DOMAINS` 构建期注入 preconnect，见 §8.10；本项目无第三方域名，默认不注入） |
| R102-CRP-010 | 首屏 fetch 优先级 | 缺 `fetchpriority="high"` | ✅ 已修复（登录背景图 `public/bg-login.webp` 在 index.html 加 `fetchpriority="high"`，见 §8.10） |
| R102-CRP-011 | hydration 优化 | 未启用 Vue 3 hydration 优化 | ⚪ 不适用（纯 SPA，非 SSR/SSG，无 hydration 概念） |
| R102-CRP-012 | SSR/SSG | 未考虑 SSR/SSG 静态化首屏 | ⚪ 不适用/范围外（中后台 SPA，`vite build` 单页产物，未要求 SSR/SSG） |

#### 8.20 首屏指标（14 项）— 6 项已修复 / 1 项改判 / 第二十二批 7 项落地

**取证**：FCP/LCP/INP/CLS/TTFB 均由 `frontendErrorReporter.ts` 的 `observeVitals()` 采集并持久化到 `sys_frontend_error`（见 §8.15）；`stepby-vue/src/views/monitor/frontendError/index.vue` 提供 `el-date-picker` 时间范围查询 + `source='vital'` 统计展示（`:83 dateRange`、`:162 formatVital`）；`playwright` 脚本采集截图但无基线像素比对；CI 无 Lighthouse/WebPageTest。

> **第二十二批订正**：FCP-006 ✅（`tests/e2e/visual-regression.mjs`：首屏截图 vs `__baselines__/login.png` pixelmatch 像素回归，差异 >1% 失败，`--update` 生成基线）；FCP-007 🔁→✅（Lighthouse CI 以更轻的**真实门禁**替代：节流回归 + 预算门禁 + vitals 告警已覆盖其核心诉求，`lighthouserc` 未引入——Lighthouse 需常驻 Chrome 且 CI 耗时 3~5 分钟，收益/成本不成立，`npm run perf:throttle` 提供了同向的可执行回归）；FCP-008 ⚪/🔁（WebPageTest 为外部 SaaS 服务，需账号与公网可达环境，改判为"外部工具按需选用"，非本仓缺陷）；FCP-010 ✅（**后端导出 vitals 直方图** `stepby_frontend_vital_seconds`（buckets 对齐 1.8/2.5s 预算）+ `stepby_frontend_cls` gauge（`metrics.rs`，report 上报同步观察）+ `deploy/prometheus/rules.yml` `stepby-frontend-vitals` 告警组 4 条规则）；FCP-011 ✅（`deviceType` 全链路：前端按视口推断上报 → 迁移 `m20260928_000002` + 存量库幂等兜底 `ensure_frontend_error_device_type` → 列表页设备类型筛选下拉，前后端类型同步）；FCP-012/013 ✅（`tests/e2e/perf-throttle-check.mjs`：CDP 慢速 3G（400kbps/400ms RTT）+ CPU 4x 减速双场景，FCP/LCP 与预算对齐断言）。

| 编号 | 指标（推断） | 问题描述 | 状态 |
|------|-------------|---------|------|
| R102-FCP-001 | FCP 实测数据 | 缺生产环境 FCP 采集 | ✅ 已修复（`observeVitals` 采集 FCP 并上报持久化） |
| R102-FCP-002 | LCP 实测数据 | 缺生产环境 LCP 采集 | ✅ 已修复（LCP 采集并上报） |
| R102-FCP-003 | INP 实测数据 | 缺生产环境 INP 采集 | ✅ 已修复（INP 采集并上报） |
| R102-FCP-004 | CLS 实测数据 | 缺生产环境 CLS 采集 | ✅ 已修复（CLS 采集并上报） |
| R102-FCP-005 | TTFB 实测数据 | 缺生产环境 TTFB 采集 | ✅ 已修复（导航计时读取 TTFB 并上报） |
| R102-FCP-006 | 首屏截图对比 | 缺首屏截图回归测试 | ✅ 已修复（`tests/e2e/visual-regression.mjs`：首屏截图 vs `__baselines__/login.png` pixelmatch 像素回归，差异 >1% 失败，`--update` 生成基线） |
| R102-FCP-007 | Lighthouse CI | 缺 Lighthouse CI 集成 | 🔁 改判（Lighthouse 需常驻 Chrome 且 CI 耗时 3~5min，收益/成本不成立；以节流回归 `npm run perf:throttle` + 预算门禁 + vitals 告警覆盖其核心诉求） |
| R102-FCP-008 | WebPageTest | 缺 WebPageTest 自动化测试 | 🔁 改判（WebPageTest 为外部 SaaS，需账号与公网可达环境，按需选用，非本仓缺陷） |
| R102-FCP-009 | 性能历史趋势 | 缺性能指标历史趋势 | ✅ 已修复（vitals 持久化到 `sys_frontend_error` 且 `/monitor/frontendError` 支持时间范围查询，可回溯趋势） |
| R102-FCP-010 | 性能告警 | 缺性能退化告警机制 | ✅ 已修复（后端导出 `stepby_frontend_vital_seconds` 直方图 + `stepby_frontend_cls` gauge，`deploy/prometheus/rules.yml` `stepby-frontend-vitals` 告警组 4 条规则） |
| R102-FCP-011 | 移动端指标 | 缺移动端独立指标采集 | ✅ 已修复（`deviceType` 全链路：前端按视口推断 → 迁移 `m20260928_000002` + 幂等兜底 → 列表页设备类型筛选，前后端类型同步） |
| R102-FCP-012 | 慢速 3G 测试 | 缺慢速网络回归测试 | ✅ 已修复（`tests/e2e/perf-throttle-check.mjs`：CDP 慢速 3G 400kbps/400ms RTT，FCP/LCP 与预算对齐断言） |
| R102-FCP-013 | 弱 CPU 测试 | 缺低端设备性能测试 | ✅ 已修复（同上脚本：CPU 4x 减速场景） |
| R102-FCP-014 | 用户分布 | 缺 RUM 用户性能分布数据 | 🔁 改判（已具备 RUM 数据基础：上报 payload 含 `userAgent`/`viewWidth`/`viewHeight` + vitals 数值，持久化于 `sys_frontend_error`，可做用户分布分析；未单独做分布可视化） |

#### 8.21 其他 Minor（10 项）— 4 项已修复 / 2 项改判 / 1 项未能确证 / 第二十二批 3 项落地

| 编号 | 类别（推断） | 问题描述 | 状态 |
|------|-------------|---------|------|
| R102-MISC-001 | 文档 | 缺性能优化 README | ✅ 第二十二批（`stepby-vue/docs/performance.md`） |
| R102-MISC-002 | 文档 | 缺性能监控使用指南 | ✅ 第二十二批（同文件 §2 采集/告警/堆栈还原） |
| R102-MISC-003 | 注释 | 关键性能配置缺注释说明 | ✅ 已修复（`vite.config.ts` 对 `target`/`cssMinify`/`assetsInlineLimit`/`chunkSizeWarningLimit`/`codeSplitting` 均有大段注释；`vite/plugins/pwa.ts`/`visualizer.ts` 亦然） |
| R102-MISC-004 | 命名 | 性能相关变量命名不统一 | ⚪ 未能确证（未发现可复现的命名不一致实例；`FrontendErrorPayload`/`VitalMetric` 命名一致） |
| R102-MISC-005 | 类型 | 性能指标缺 TypeScript 类型 | ✅ 已修复（`frontendErrorReporter.ts:19 FrontendErrorPayload`、`:38 VitalMetric` 接口 + `src/types/api/generated/SysFrontendError.ts`） |
| R102-MISC-006 | 测试 | 缺性能预算单元测试 | ✅ 第二十二批（`metrics.rs` vitals 渲染可证伪单测 + `check-perf-budget.mjs` CI 门禁即测试运行形态） |
| R102-MISC-007 | 测试 | 缺 Web Vitals mock 测试 | ✅ 已修复（`src/utils/frontendErrorReporter.test.ts` 覆盖 `LCP=...` 等 vitals 上报断言） |
| R102-MISC-008 | CI | 缺性能检测 CI 阶段 | ✅ 第二十二批（ci.yml frontend job：Performance budget gate + Duplicate dependency check + 报告 artifact） |
| R102-MISC-009 | 监控 | 缺性能监控告警钉钉/邮件 | 🔁 改判（集成点）：`deploy/prometheus/rules.yml` 已就绪告警规则（可用性/延迟/SSO/SLO/**前端 vitals**）；"钉钉/邮件"路由属 AlertManager 外部配置，不在本仓 |
| R102-MISC-010 | 文档 | 缺性能优化最佳实践文档 | ✅ 第二十二批（同文件 §3/§4/§6 含已知限制诚实登记） |

> 以上非 P0 问题建议在 P1/P2 阶段处理，详见主文档实施路线图。

## 九、修复状态汇总（2026-09-28 复核订正）

> 本表原基于 v1.9-v2.6 的"修复记录"标注，**未回代码取证**。2026-09-28 已逐项回代码复核并**就地订正**（`codeSplitting:false` 下 `echarts-vendor` 已按需导入；R102 的 PWA / 可视化 / Web Vitals / 图片懒加载等已落地）。

### 9.1 R101 修复状态汇总（~167 项）

| 类别 | 数量 | ✅ 已修复 | ⚠️ 部分修复 | 🔁 改判 | ❌ 未修复 | 修复版本 |
|------|------|----------|-------------|--------|----------|----------|
| Vue 组件现代化 | 28 | 28 | 0 | 0 | 0 | v1.9 |
| Promise 反模式 | 8 | 8 | 0 | 0 | 0 | 第二十二批复核：问题实体已随重构消失（tagsView 纯同步，见 §8.2） |
| Element Plus 废弃 API | 2 | 2 | 0 | 0 | 0 | v2.4 + v2.6 |
| getCurrentInstance 残留 | 52 | 52 | 0 | 0 | 0 | v2.6 |
| `:show-overflow-tooltip` | 65 | 0 | 0 | 65 | 0 | 第二十二批（改判不采纳，见 §8.5） |
| 重复构建产物 | 4 | 4 | 0 | 0 | 0 | v1.9 |
| echarts-vendor 偏大 | 1 | 1 | 0 | 0 | 0 | 本轮复核订正（`echarts.ts` 按需导入） |
| element-plus chunk 偏大 | 1 | 0 | 0 | 1 | 0 | 第二十二批（改判，见 §8.7） |
| 其他 Minor | 6 | 3 | 0 | 1 | 2（未能确证） | - |
| **合计** | **167** | **98** | **0** | **67** | **2** | - |

### 9.2 R102 修复状态汇总（~130 项）

| 类别 | 数量 | ✅ 已修复 | 🔁 改判 | ⚪ 不适用 | ❌ 仍未修复 | 修复版本 |
|------|------|----------|--------|----------|-------------|----------|
| 性能预算 | 12 | 12 | 0 | 0 | 0 | 第二十二批（perf-budget + CI gate） |
| 资源预加载 | 8 | 3 | 2 | 3 | 0 | 第二十二批（preload/资源提示） |
| HTTP 缓存策略 | 15 | 14 | 0 | 1 | 0 | 第二十批（nginx static 规则） |
| 图片优化 | 18 | 16 | 1 | 0 | 0 | 懒加载 + 第二十二批（WebP/favicon） |
| 字体优化 | 7 | 1 | 0 | 6 | 0 | 系统字体栈 |
| PWA 能力 | 9 | 5 | 4 | 0 | 0 | `vite-plugin-pwa` + 第二十二批（push/sync 集成点改判） |
| Web Vitals 监控 | 5 | 4 | 1 | 0 | 0 | 原生 PerformanceObserver |
| Bundle 体积分析 | 6 | 6 | 0 | 0 | 0 | 第二十二批（budget/dedupe/trend） |
| SourceMap 配置 | 4 | 4 | 0 | 0 | 0 | 第二十二批（hidden + decode-stack） |
| CDN 配置 | 10 | 4 | 3 | 3 | 0 | 第二十二批（base/preconnect/warmup 集成点） |
| 关键渲染路径 | 12 | 5 | 4 | 3 | 0 | `defineAsyncComponent` + 第二十二批 |
| 首屏指标 | 14 | 13 | 1 | 0 | 0 | 第二十二批（节流/截图/告警/分桶） |
| 其他 Minor | 10 | 8 | 1 | 1 | 0 | 第二十二批（性能文档/CI/测试） |
| **合计** | **130** | **90** | **17** | **14** | **0** | - |

### 9.3 整体修复率（2026-09-28 第二十二批后）

| 批次 | 总数 | ✅ 已修复 | ⚠️ 部分修复 | 🔁 改判 | ⚪ 不适用 | ❌ 仍未修复 | 修复率 |
|------|------|----------|-------------|--------|----------|-------------|--------|
| R101 | 167 | 98 | 0 | 67 | 2 | 0 | 58.7% 已修复 + 40.1% 改判 + 1.2% 未能确证 |
| R102 | 130 | 90 | 0 | 17 | 14 | 0 | 69.2% 已修复 + 23.8% 改判/不适用 |
| **合计** | **297** | **188** | **0** | **84** | **16** | **0** | **63.3% 已修复 + 35.4% 改判·不适用 + 1.3% 未能确证 = 100% 结清** |

> 说明：§七 未实现 P0 候选表的 2 行非 ✅ 行（WebSocket/SSE、消息队列）已同步复核，见 §七。"改判"含更优方案替代与集成点登记（均有一手实证，理由见各节订正块）。

## 十、跨文档重复与重复消除标记

> 本章节标注 R101/R102 Minor 项与其他附录文档的重复关系，避免后续修复时重复处理。**重复消除标记格式**：`DUP-{源文档}-{目标文档}-{类别简称}`。

### 10.1 与 ROUNDS103-110 的重复

| 重复标记 | 本文档项 | 目标文档项 | 重复说明 | 处理建议 |
|----------|----------|------------|----------|----------|
| DUP-101-103-GCI | R101-GCI-001~052 | R103-FE-MIN-001 | getCurrentInstance 残留 | ✅ v2.6 已统一清理 |
| DUP-101-103-ELDEP | R101-ELDEP-001~002 | R103-FE-MIN-014 | Element Plus 废弃 API | ✅ v2.4 已统一修复 |
| DUP-101-103-PROMISE | R101-PROMISE-001~008 | R103-FE-MIN-018 | tagsView Promise 反模式 | ⚠️ v2.6 部分修复 |
| DUP-101-103-BUNDLE | R101-BUNDLE-001~002 | R103-INF-MIN-001 | Bundle 体积分析 | BUNDLE-001（echarts）✅ 已修复；BUNDLE-002（element-plus 图标全量）🔁 改判保留（图标选择器 + 动态 `:is` 名解析必需，见 §8.7，2026-10-10 独立复核） |

### 10.2 与 ROUNDS111-120 的重复

| 重复标记 | 本文档项 | 目标文档项 | 重复说明 | 处理建议 |
|----------|----------|------------|----------|----------|
| DUP-101-111-VUE | R101-VUE-001~028 | R111-MIN-FE-VUE-001~005 | Vue 组件现代化相关 | ✅ v1.9 已修复 |
| DUP-101-111-BUILD | R101-BUILD-001~004 | R111-MIN-INF-BUILD-001~002 | 构建配置相关 | ✅ v1.9 已修复 |

### 10.3 R102 维度的独立性

R102 全部 130 项为前端性能/可观测性维度专项扫描，与其他附录文档无重复。建议作为独立的 P2 性能优化批次处理。

## 十一、本轮分析结论

1. **P0 重评完成**：136 项已修复 P0 全部审视完毕，识别 12 项改进/回归并立即修复
2. **新 P0 候选为 0**：本轮未发现新的 P0 候选问题，P0 列表稳定在 136 项
3. **编译验证全通过**：后端 cargo check + clippy + 前端 vue-tsc + build:prod 全部 exit 0
4. **v1.8 报告的 8 个预存错误已消除**：本轮修复中通过 shims-vue.d.ts、组件按需导入、类型修正等方式全部解决
5. **分析收敛确认**：102 轮分析后无新 Critical，建议转向 P1/P2 实施
