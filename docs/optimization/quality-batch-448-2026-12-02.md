# 质量批次 b448（2026-12-02）：真机反馈五缺陷 + 横向收口

> 触发：福哥真机登录后连续报四处现象——①用户名旁的图片显示不出来且带警告；
> ②控制台一直循环加载；③每次登录前都弹 Cookie；④密码框下面有个东西闪一下就消失。
> 全部当场复现、定位到根因、修复并给出可证伪判据。

## 1. 缺陷清单与根因

| # | 现象（用户原话） | 根因 | 级别 |
|---|---|---|---|
| A1 | 「用户名旁边的图片都显示不出来还有警告信息」 | 头像 `error` 回退守卫 `img.src !== defAva` **恒为真**（`img.src` 是绝对 URL，`defAva` 是站内路径）⇒ 每次 `error` 重设同一失效地址 ⇒ **自激循环**。站内 4 处同款实现全部中招 | P0 |
| A2 | 「控制台一直显示加载出错，一直循环加载」 | A1 的直接后果：`sys_frontend_error` 表里同一条 `Resource load failed: IMG …/profile-*.webp` 累积 **64218 行**，单秒峰值 350 行、每分钟 1.3 万行 | P0 |
| A3 | 截图里被裁成「超纟」的碎片 | 头像 `<img>` 带完整 `alt="超级管理员的头像"`，图片加载失败时浏览器把 alt 文本画进 30px 圆框并被裁切 | P1 |
| A4 | 「每次登录前这玩意都弹出来」 | Cookie 同意机制只认 `accepted`/`rejected` 两态，**30 秒超时静默关闭不写任何状态** ⇒ 用户不点按钮就永远重弹。且系统实际只用必要 cookie（登录态 + 偏好），按 GDPR/《个保法》口径**本不该征询** | P1 |
| A5 | 「密码框下面还有个什么玩意每次打开页面就闪一下就消失」 | `captchaEnabled` 初值写死 `true`，而真实值要等 `/captchaImage` 返回 ⇒ 后端关闭验证码时，验证码输入框与图片位**先渲染再撤回**（不是加载态也不是错误态，纯粹"猜错了再撤销"） | P1 |
| A6 | 「2 个警告」橙色角标 | `sys_menu.icon` 存量数据拼错 `histroy`（正确 `history`，精灵图有后者无前者）⇒ 前端每次渲染记一条「未知图标名」警告进角标。启动对账只 WARN 不修，静态守卫只扫源码扫不到库内直改 | P1 |

## 2. 修复落地

### A1/A2/A3 头像三条

- **新增 `utils/avatarFallback.ts`（单一事实源）**：`createAvatarErrorHandler(fallback)`。
  判据从"比较地址"换成**显式标记**（`data-avatar-fallback`）+ 归一化比较（剥 origin/query）。
  两次失败后 `removeAttribute('src')` 走空图占位——这是唯一**确定终止**的动作。
- **4 处调用点全部改用同一实现**（横向检索四维之"共享工具全部调用方"）：
  `layout/components/Navbar.vue`、`views/lock.vue`、`views/workbench/index.vue`、
  `views/system/user/profile/userAvatar.vue`。
- **alt 清空 + 容器 `overflow:hidden`**：`alt=""`（装饰性图像，可读名由外层 `aria-label` 承载），
  头像位加 `overflow:hidden; object-fit:cover; background`，任何回退文案都不得溢出。
- **前端上报层加按资源 URL 去重**（`utils/frontendErrorReporter.ts`）：
  同一资源 **1 小时只落一条**；`main.ts` 的资源错误过滤补上 `/static/`、`data:`、`blob:`
  （构建产物缺失会**每帧**重试，与 favicon/uploads 同族）。
- **服务端加独立闸**（`service/sys_frontend_error_service.rs`）：
  新增 `dedupe_identical()`，同批内 `(level, source, message)` 最多落 **1** 条。
  理由：前端去重只约束新版本客户端，旧客户端/脚本能绕过——服务端必须有自己的一道。

### A4 Cookie 同意（按福哥的第三种方案实现）

- **新增 `utils/cookieConsent.ts`（三态模型）**：`decision: 'accepted' | 'rejected' | null`，
  `null` = 非必要分类尚未决策。
- **`DECIDABLE_CATEGORIES` 当前为空数组** ⇒ `needsConsentPrompt()` 恒 false ⇒ **登录前不再弹窗**。
  未来接入统计埋点时在表里登记一条，弹窗与隐私面板自动出现，组件逻辑一行不用改。
- **超时静默关闭改为"落盘为仅必要"**（`rejectAllOptional()`）：
  沉默 = 保持最低权限，不是"下次再问一遍"。用户可随时在隐私设置里提升权限。
- **必要项只展示不可关闭**（关掉登录态系统就坏，那是假开关）。
- **重写 `components/CookieConsent/index.vue`**：支持 `prompt` / `settings` 两态，
  `defineExpose({ open })` 供任何入口打开；存储统一走 `webStorage` 通道
  （首版绕过被 `webStorage.guard` 判红，按纪律改回，见 §5）。

### A5 验证码闪烁

- `captchaEnabled` 改为 `ref<boolean | null>(null)`，模板 `v-if="captchaEnabled === true"`：
  未确定时**整块不渲染**（不占位、不闪烁），认定后才出现。
- 连带修正三处 `=== true` 严格判（提交前闸、失败重取、getCode 分支），
  `null` 一律按"不要求填码"处理。

### A6 图标错名

- **迁移 `m20261202_000001_menu_icon_typo_fix.rs`**：`UPDATE sys_menu SET icon='history' WHERE icon='histroy'`
  （幂等；`down()` 有意不回滚——改回错名没有任何正当理由）。
- **启动兜底 `fix_menu_icon_typos`**（`initialize/menu.rs`）：存量库不跑 `Migrator::up`，
  两条建库路径都要修。**顺序**：先修再对账（反了会把"能修好的"也报成未知名）。
- 真机验证：重启后端后日志 `启动兜底：已修正拼错的菜单图标名 fixed=1 from="histroy" to="history"`，
  紧随其后的对账为 `全部在精灵图里`。

## 3. 同类横向检索（四维，缺一即未完成）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `img.src !==` / `.src !=` | 4 处（Navbar/lock/workbench/userAvatar） | **同缺陷，已全部改用 `createAvatarErrorHandler`** |
| 同一判据 | `img.src =`（其余赋值点） | `composables/useFaviconBadge.ts:87` | 不同：一次性赋值 + `onerror` 只 resolve(null)，无重试路径，不构成自激 |
| 同一入口 | 资源失败上报 | `main.ts`（window error 捕获）+ `frontendErrorReporter.ts`（transport） | **两层都加了闸**：前者按 URL 前缀过滤，后者按 URL 去重 |
| 同一入口 | 前端错误落库 | `sys_frontend_error_service::report` | **已加服务端去重**，不依赖客户端自律 |
| 同一渲染分支 | `alt=` 头像文本 | Navbar / lock / workbench（3 处 img 或 el-avatar） | **已全部清空**（userAvatar 为裁剪器输入，alt 无渲染面） |
| 同一渲染分支 | Cookie 状态存储 | `components/CookieConsent` + 新 `utils/cookieConsent` | **已收敿到单一模块**，组件只读不写键 |
| 共享工具调用方 | `captchaEnabled` 全部读取点 | `login.vue` 内 8 处 | **逐处改为 `=== true`**，`null` 语义统一 |
| 共享工具调用方 | 图标名写入面 | 迁移 + `initialize/menu.rs` + 前端守卫 | **三处同源**：错名表两端各一份但由测试双向钉住 |

## 4. 判据与变异（全部当场红，逐处还原）

| 变异 | 期望 | 实测 |
|---|---|---|
| `avatarFallback`：已回退后改为"再赋一次 fallback"（还原旧缺陷） | 红 | **3 例红** |
| `avatarFallback`：归一比较退化为原始字符串比较 | 红 | **2 例红** |
| `svgMenuIcons.guard`：占位符识别退回只挡 `{}` | 红 | **2 例红** |
| `sys_frontend_error_service`：`MAX_IDENTICAL_PER_REPORT` 1→100 | 红 | **2 例红** |

新增/加固判据：

- `utils/avatarFallback.test.ts`（10 例）——核心是"**必须能停**"：50 次 error 最多 1 次赋值。
- `utils/cookieConsent.test.ts`（12 例）——核心是"沉默落盘"与"非必要默认关闭"。
- `components/SvgIcon/iconNameTypo.guard.test.ts`（3 例）——读后端 `MENU_ICON_TYPO_FIXES`
  构造判据（表一改自动跟进），并校验迁移 crate 同源。
- `svgMenuIcons.guard.test.ts` 增 1 例：**UPDATE 扫描器必须忽略 `format!` 命名占位符**。
- `initialize/tests.rs` 的 `data_migrations_must_declare_a_startup_fallback` 自动纳入新迁移
  （首跑即红，提醒登记——这条既有锁本轮发挥了作用）。
- `initialize/menu.rs` 增 2 例：修正目标必须是真实 sprite 图标 / 修正表与迁移 crate 同源。

## 5. 本轮踩到的两个"判据工程"问题（如实记录）

1. **判据把解药当病灶**：新迁移写成 `format!("UPDATE sys_menu SET icon = '{good}' …")`，
   `svgMenuIcons.guard` 的 `SET icon = '([^']+)'` 把 `{good}` 当图标名收集，导致"真实树"用例报红。
   旧实现只挡 `m[1] === '{}'`，漏掉命名占位符。修法是显式识别 `{identifier}` / `{0}` 形态，
   并补合成用例锁定。
2. **迁移测试的判据自吞**：首版 `down_is_intentionally_noop` 用 `include_str!` 扫**自己所在文件**
   找 `UPDATE sys_menu`，而测试体内的字符串本身含这几个字 ⇒ 永远红。改为断言语义
   （错名表不存在逆向映射），不再扫自己。
3. **新模块绕过统一通道**：`cookieConsent` 首版直接 `window.localStorage`，
   被既有 `webStorage.guard` 判红（4 处违规）。这是项目的正确答案——存储可能抛
   （隐私模式/配额满），绕过通道等于放弃降级层。已改用 `getItem/setItem/removeItem`。

## 6. 终态

- 前端：**379 文件 / 3445 例全绿**（连跑两次）。
- 后端：**3093 passed / 0 failed / 1 ignored**（含新增 6 例）。
- `vue-tsc` 0 error；eslint / prettier 干净；clippy `-D warnings` 干净。
- 真机（5173 与 8080 双通道）：验证码框 0 帧渲染、Cookie 0 次弹窗、
  8 档宽度顶栏 0 溢出且昵称可见、头像 404 后请求数 2 且不再增长、错误角标 null。
- 存量数据：清掉 64218 条资源类噪音（剩余 6578 条均为 `vital` info 级性能采样，属正常数据）。

## 7. 挂账

无。
