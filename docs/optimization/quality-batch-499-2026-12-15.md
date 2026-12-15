# 质量批次 b499 — 快捷键配置链路与会话兜底的真实收口

- 日期：2026-12-15
- 起点：根 `221d89c` / 前端 `0aa95a4` / 后端 `459c3ac`（三仓 clean）
- 性质：前端快捷键偏好、帮助文案、会话超时兜底与 401 队列定时器；后端零改动

## 1. 扫描取证

| 扫描               | 结果                                                   | 判定         |
| ------------------ | ------------------------------------------------------ | ------------ |
| 后端 Rust 卫生     | `rust_hygiene_scan.py` 扫 602 文件                     | 无新增阻塞项 |
| OpenAPI 路由一致性 | 330 文档项 / 426 声明 / 377 运行路由，全部对齐         | 通过         |
| 权限键一致性       | 前端 175 键 / 300 引用，后端 499 键，全部存在          | 通过         |
| 敏感路由档位       | 454 路由 / 71 敏感面 / 69 登记，均有档位               | 通过         |
| 后端 clippy        | `cargo clippy --all-targets -- -D warnings`：PASS      | 通过         |
| 生产码占位能力位   | `placeholder_flag_scan.py --gate`：0 处、豁免 0 条     | 通过         |
| 视图可达性         | 151/151 可达，孤儿 0，断链 0                           | 通过         |
| ts-rs 导出消费     | 89/89 声明有实出、库内无孤儿、正文逐字一致             | 通过         |
| 快捷键配置消费     | `useGlobalHotkeys` 的绑定 / 帮助框 / 帮助页 / 快捷键页 | 见下         |

## 2. 缺陷取证

快捷键此前只有“偏好字段 + 快捷键页展示”，没有真实的自定义入口；沿着这条链路继续检查，
发现同一事实源被复制到了四个地方，且会话兜底仍有一个“非法值静默禁用”的缺口：

1. **`?` 帮助框键位硬编码默认值**：`getHotkeyHelp()` 直接书写 `Ctrl+K` / `Ctrl+Shift+F` 等，
   用户保存自定义后，帮助框仍显示旧键。
2. **浏览器默认动作只拦截写死的 `ctrl_k`**：`onEventFired` 只对 `ctrl_k` 调 `preventDefault`；
   搜索键改成 `Ctrl+J` 后，命令面板会打开，但浏览器下载/其它默认动作不再被拦截。
3. **只在 setup 解析一次 keyName**：`useGlobalHotkeys` 启动时把 `hotkeys.value.search` 等
   解析成固定 `keys[...]`，保存偏好后旧键继续生效、新键没有绑定；同时
   `views/tool/shortcuts` 的提示声称“偏好设置 > 快捷键可自定义”，但 `UserPrefsDialog`
   没有这个入口——界面在承诺一个不存在的功能。
4. **非法 `sessionTimeout` 静默关闭超时**：`NaN` / `Infinity` / 负数乘 60000 后得到
   `NaN` 或负毫秒，`timeoutMs <= 0` 与 `elapsed >= timeoutMs` 都为 false，会话超时被禁用；
   禁用只应认显式的 `0`。
5. **帮助页维护第二份硬编码 `commonShortcuts`**：用户改键后帮助页不更新；且从 composable
   导入 `formatHotkey` 会把 `@vueuse/core`、Element Plus 与 store 拖进页面模块图。
6. **帮助框 HTML 注入面**：自定义键位被拼进 `dangerouslyUseHTMLString`，未转义。
7. **401 队列的 60s 兜底定时器正常 flush 后未清**：每个挂起项留下一个 timer 与闭包，
   页面切走后仍保留到一分钟；`resetReloginState` 也只清数组、不清定时器。

可证伪判据（先红后绿，b499 已实测）：

- 把 `useGlobalHotkeys.ts` / `useSessionTimeout.ts` 临时还原到 HEAD 旧实现，跑新增用例：
  **5 failed / 37 passed**（自定义帮助键位、`ctrl_j` 默认拦截、NaN/Infinity/-5 三条超时回落）；
  旧实现退出码 1。恢复修复版后同一组用例全绿。
- F3/F6 属于新增能力与新增生命周期判据，旧实现没有对应代码路径，由新增用例直接锁定。

## 3. 方案比较

| 方案                                               | 做法                                        | 结论                                                                                       |
| -------------------------------------------------- | ------------------------------------------- | ------------------------------------------------------------------------------------------ |
| A. 只在帮助框里读 store                            | 修一处显示                                  | 不采用：默认拦截、运行时重绑、假入口仍在                                                   |
| B. 自定义快捷键单独做页面                          | 新增路由与保存动作                          | 不采用：偏好分散、还要第二套保存/脏检查；放进 `UserPrefsDialog` 与整份偏好一次保存更一致   |
| C. 保存后要求刷新                                  | 监听 `storage` 或整页重载                   | 不采用：用户会认为“保存成功但没生效”                                                       |
| D. 纯函数工具 + 运行时 `watch` 重绑 + 偏好面板录入 | 单一事实源，保存即生效                      | **采用**                                                                                   |
| E. 非法超时值全部夹到默认                          | `NaN`/Infinity/负数/空串/布尔都回落 30 分钟 | **采用**：禁用只认 0，其余不可计算值不能静默关闭                                           |
| F. 401 队列只清数组                                | 保持现状                                    | 不采用：60s timer 与闭包仍存活；改为逐项 `clear401Timer`，正常 flush / 超时 / 复位三路共用 |

## 4. 落地

### F1 快捷键纯函数出口（`utils/hotkeys.ts`，新增）

- `formatHotkey`、`hotkeyFromKeyboardEvent`、`isReservedHotkey`、`hotkeysOverlap` 全部零运行时依赖。
- `hotkeyFromKeyboardEvent`：字母/数字/F1-F12/方向键/常见符号归一为 `ctrl_shift_k`；
  纯修饰键、无 Ctrl/Alt/Meta、不可映射符号返回 null；Shift+符号按 `event.code` 映射，
  避免 `!`、`?` 这类 `event.key` 在键盘布局间漂移。
- `isReservedHotkey`：拒绝 Ctrl+W/T/N/L/R、Ctrl+Shift+W/T/N/R、Meta+W/T/N/L/R/Q、
  Meta+Shift+W/T/N/R/Q、Alt+F4、Ctrl+Tab 等浏览器保留组合。
- `hotkeysOverlap`：主键（物理键）相同即冲突（如 `ctrl_j` 与 `ctrl_shift_j`、`ctrl_j` 与
  `alt_j`），因为 `useMagicKeys` 的 `ctrl_j` 不排斥额外修饰键，Ctrl+Shift+J 或 Ctrl+Alt+J
  下都可能同时为真；`?` 按 Shift+/ 的同一物理键参与判定。

### F2 运行时重绑与默认拦截（`composables/useGlobalHotkeys.ts`）

- 新增 `parseHotkey` / `matchesHotkey` / `escapeHtml`；`getHotkeyHelp(active)` 使用当前生效键位，
  并对键位与标签做 HTML 转义。
- `onEventFired` 改为 `matchesHotkey(e, hotkeys.value.search, isMac)`，用户改成 `Ctrl+J`
  后默认动作同样被拦截。
- `bind/bindWithMeta` 改为登记动作 + `applyBindings()` 统一绑定；`watch(hotkeys, ..., { deep: true })`
  在保存后即时停止旧绑定、注册新绑定，不需要刷新页面。
- `getCurrentInstance()` 守卫：测试直接调用 composable 时不再触发 `onBeforeUnmount` 警告；
  卸载时停止 watch 与全部 `whenever`。

### F3 真实的自定义入口（`components/UserPrefsDialog/index.vue`）

- 新增“快捷键”分区：8 个动作（search/help/fullscreen/lockScreen/toggleDark/settings/
  toggleSidebar/cycleTheme）的只读输入框，点击后按键录入。
- `clonePrefs` 深拷贝 `customHotkeys`，未保存的录入不会提前写进 store；取消可整体放弃。
- 录入要求至少一个 Ctrl/Alt/Meta；拒绝浏览器保留组合；用 `hotkeysOverlap` 检查与其它动作
  的主键冲突；`resetShortcut` 删除自定义项恢复默认，并检查默认值冲突。
- 保存仍走原 `updateUserPrefs(form.value)`；布局侧 watch 即时重绑。
- 对话框 body 增加 `max-height: min(70vh, 640px)` 滚动，避免新增 8 行后在矮屏溢出。

### F4 帮助页与帮助框同一事实源

- `views/tool/help/index.vue`：`commonShortcuts` 改为 `computed`，按
  `{ ...DEFAULT_HOTKEYS, ...customHotkeys }` 生成 6 个常用快捷键；`formatHotkey` 改从
  `@/utils/hotkeys` 导入。
- `views/tool/shortcuts/index.vue`：`formatHotkey` 改从纯函数工具导入。
- i18n 中静态写死的“Ctrl+K”说明改为不绑定具体组合的表述，避免自定义后文案失真。

### F5 会话超时非法值回落（`composables/useSessionTimeout.ts`）

- `getTimeoutMs()` 兼容字符串数字；`undefined/null`、非 number/string、空字符串、
  `NaN`/`Infinity`、负数全部回落默认 30 分钟；只有显式 `0` 才禁用。

### F6 401 队列定时器生命周期（`utils/request.ts`）

- `Pending401` 增加 `timer`；`clear401Timer()` 统一清除并递减存活计数。
- 正常 `flush401Queue`、60s 超时自身、`__testables.resetReloginState` 三路都清 timer。
- 新增 `pending401TimerCount` 测试观测点；b497 的“非 axios 入口先触发”用例补
  “入队 1 个 timer、收口后 0 个”的断言。

### F7 判据

- `utils/hotkeys.test.ts`：格式化、事件归一、保留组合、同主键冲突、`?` 与 Shift+/。
- `useGlobalHotkeys.test.ts`：自定义帮助键位、HTML 转义、自定义 search 默认拦截、
  运行时重绑（旧 binding stop、重新注册 8 个）。
- `useSessionTimeout.test.ts`：NaN/Infinity/-5/空串/false 均按 30 分钟默认弹警告。
- `UserPrefsDialog/userPrefsDialog.test.ts`：快捷键录入写入 `customHotkeys` 并随整份偏好保存；
  同主键冲突被拒绝并提示。
- `request.relogin.test.ts`：401 队列正常收口后 timer 计数归零。

## 5. 验证

| 命令                                                | 结果                                                                                         |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| 变化面（6 files，含 401 死锁回归）                  | **69 tests passed**                                                                          |
| 401 关联面：request.relogin + reloginLogoutDeadlock | **2 files / 10 tests passed**                                                                |
| i18n 键完整性                                       | **1 file / 46 tests passed**                                                                 |
| `npm run typecheck`                                 | PASS                                                                                         |
| `npm run lint`                                      | 0 errors / 0 warnings（`--max-warnings=0`）                                                  |
| `npm run build:prod`                                | PASS（`✓ built in 23.46s`）                                                                  |
| `npm run check:budget`                              | PASS（首屏 JS 435.2/480KB，全部 JS 1904.6/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 文档门禁                                            | 17 PASS / 0 FAIL / 0 UNRUN                                                                   |
| 后端 clippy                                         | PASS（`--all-targets -- -D warnings`）                                                       |
| 后端                                                | 零改动（`459c3ac` 不变）                                                                     |

## 6. 同类横向检索

| 维度         | 检索键                      | 命中与判定                                                                     |
| ------------ | --------------------------- | ------------------------------------------------------------------------------ |
| 同一事实源   | `formatHotkey`              | composable re-export、快捷键页、帮助页三处统一到 `utils/hotkeys`；无第四份实现 |
| 同一展示     | `commonShortcuts`           | 仅帮助页一处；已改为 computed，无第二份硬编码                                  |
| 同一入口     | `customHotkeys`             | store 类型、偏好面板、布局 watch、快捷键页/帮助页读取；链路闭合                |
| 同一默认拦截 | `preventDefault` + `ctrl_k` | 仅 `onEventFired` 一处；改为当前 search 组合                                   |
| 同一 HTML 面 | `dangerouslyUseHTMLString`  | 帮助框一处；键位/标签均已转义                                                  |
| 同一生命周期 | 401 `setTimeout(60 * 1000)` | 仅 `enqueue401Request` 一处；三路清理已统一到 `clear401Timer`                  |
| 同一文案     | i18n `Ctrl+K`               | `common` / `error` 中面向用户的说明已去掉具体组合；注释与测试断言保留          |

## 7. 已知边界

- 旧版本已保存的同主键组合不会自动迁移；本轮只阻止新录入继续产生这类冲突。
- `matchesHotkey` 仍允许“配置里没写的修饰键同时按下”（例如 `ctrl_k` 遇到 Ctrl+Shift+K
  也命中），这是 `useMagicKeys` 的既有语义，也兼容 `?` 需要 Shift 的物理事实；新录入由
  `hotkeysOverlap` 按主键保守收口，但历史存档与手工改 localStorage 不在自动修复范围。
- 浏览器保留组合清单覆盖主流桌面浏览器；不同平台/输入法仍可能占用未列出的组合。
- 401 timer 计数是测试观测点，不进入生产 API；超时路径与正常 flush 共用同一个清理函数。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 **315 枚**提交。
- 本批前端提交 `c22b407` 时 lint-staged 留下备份 `1b91fd4`（WIP on main: `0aa95a4`）：
  `1b91fd4^{tree}` 与 `c22b407^{tree}` 同为 `473cb7e7…`，`git diff --name-only 1b91fd4 c22b407`
  为 0 文件；以旧归档 tip `ba37051` 与本枚为父生成包装 `b739fe0`，
  `refs/archive/lint-staged-backups` 前移，`merge-base --is-ancestor 1b91fd4 b739fe0` 核对可达。
  基线 `archived` / `dispositions` 登记数 315 → **316**，提交后审计仍为 **40 枚、无新增**。
- `graphify update .`：**44264 nodes / 92774 edges / 1657 communities**；产物在
  `graphify-out/`（被 `.gitignore` 忽略，不入库）。warning 仍是 2 个 `.sql` 缺解析器、
  55 个非符号文件跳过；另有 1 个测试文件（`hotkeys.test.ts`）无顶层符号，不影响 TS/Vue 图。

## 9. 文件清单

- 新增：`stepby-vue/src/utils/hotkeys.ts`
- 新增：`stepby-vue/src/utils/hotkeys.test.ts`
- 修改：`stepby-vue/src/composables/useGlobalHotkeys.ts`
- 修改：`stepby-vue/src/composables/useGlobalHotkeys.test.ts`
- 修改：`stepby-vue/src/composables/useSessionTimeout.ts`
- 修改：`stepby-vue/src/composables/useSessionTimeout.test.ts`
- 修改：`stepby-vue/src/components/UserPrefsDialog/index.vue`
- 修改：`stepby-vue/src/components/UserPrefsDialog/userPrefsDialog.test.ts`
- 修改：`stepby-vue/src/views/tool/help/index.vue`
- 修改：`stepby-vue/src/views/tool/shortcuts/index.vue`
- 修改：`stepby-vue/src/utils/request.ts`
- 修改：`stepby-vue/src/utils/request.relogin.test.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/{common,error,system}.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/{common,error,system}.ts`
- 修改：`CHANGELOG.md`
- 新增：`docs/optimization/quality-batch-499-2026-12-15.md`

## 10. 后端

- 零改动；后端仍为 `459c3ac`。本轮缺陷完全位于前端快捷键、会话兜底与请求队列生命周期。
