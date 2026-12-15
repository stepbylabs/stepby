# 质量批次 b498 — 会话超时登出的生命周期收口

- 日期：2026-12-15
- 起点：根 `afdeaff` / 前端 `e94ca72` / 后端 `459c3ac`（三仓 clean）
- 性质：前端会话超时链路的重复登出与卸载残留；后端零改动

## 1. 扫描取证

| 扫描 | 结果 | 判定 |
| --- | --- | --- |
| 后端 Rust 卫生 | `rust_hygiene_scan.py` 扫 602 文件，open 183 / qualified 52 | 无新增阻塞项 |
| OpenAPI 路由一致性 | 330 文档项 / 426 声明 / 377 运行路由，全部对齐 | 通过 |
| 权限键一致性 | 前端 175 键 / 300 引用，后端 499 键，全部存在 | 通过 |
| 敏感路由档位 | 454 路由 / 71 敏感面 / 69 登记，均有档位 | 通过 |
| 后端 clippy | `cargo clippy --all-targets -- -D warnings`：PASS（2m21s） | 通过 |
| 生产码占位能力位 | `placeholder_flag_scan.py --gate`：0 处、豁免 0 条 | 通过 |
| 视图可达性 | 151/151 可达，孤儿 0，断链 0 | 通过 |
| ts-rs 导出消费 | 89/89 声明有实出、库内无孤儿、正文逐字一致 | 通过 |
| 会话超时生命周期 | `useSessionTimeout` 的 confirm / close / 卸载三处 | 见下 |

## 2. 缺陷取证

`composables/useSessionTimeout.ts` 旧实现有三个同源缺口：

1. **登出重入**：`handleLogout()` 先 `ElMessageBox.close()`，再 `await userStore.logOut()`。
   Element Plus 的 `close()` 会让仍在 pending 的 `confirm` 以 reject 结束；`handleWarning()`
   的 `catch` 因此又调用一次 `handleLogout()`。真机后果是**一次超时发两次远程登出**，
   并且排两次跳转（第二次会清掉第一次的定时器，但请求已经发出）。
2. **卸载残留**：警告框 append 在 body 上，`onBeforeUnmount` 只清监听和定时器，没有关框。
   跨页签登出、上层强制卸载等场景下，路由已经到登录页，警告框仍留在屏幕上。
3. **卸载后跳转**：若宿主在 `await logOut()` 期间卸载，`onBeforeUnmount` 清不到“尚未排期”
   的跳转；`handleLogout` 恢复后仍会新建 `logoutRedirectTimer`，把已离开的页面强行送走。

可证伪判据（先红后绿）：

- 旧实现 `useSessionTimeout.test.ts` **16 tests / 2 failed**：
  - 卸载时关框断言 `close` 为 0；
  - 让 close 真正 reject pending confirm 后，`logOut` 被调用 **2** 次。
- 新实现 **17/17 passed**，新增三条 b498 用例。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只加 `loggingOut` | 防重复登出 | 不采用：卸载残留与卸载后跳转仍在 |
| B. 只在卸载时关框 | 清掉 body 上的框 | 不采用：close 触发 catch，反而在卸载后再发一次登出 |
| C. `disposed` + `loggingOut` + 卸载关框 + 登出恢复后复检 | 生命周期只留一个终态 | **采用**：三条缺口一次收口，且不改变正常超时行为 |
| D. 把超时登出搬进 user store | 复用全局登出 | 不采用：会话超时的警告框生命周期属于 UI 层，搬进 store 会把组件状态耦合进全局 |

## 4. 落地

### F1 登出重入闸（`handleLogout`）

- 新增 `loggingOut`：进入后立即置位，`disposed || loggingOut` 时直接返回。
- 超时登出是终态动作，不做“失败后重试”；因此闸门不在 finally 复位，避免晚到的
  catch 再发一次登出。
- 原有 `ElMessageBox.close()` / `warningShown = false` / `logOut()` / 300ms 跳转顺序不变。

### F2 卸载收口（`onBeforeUnmount` / `handleWarning`）

- 新增 `disposed`，卸载时**先落 disposed，再关框**；close 触发的 confirm reject
  会被 `handleWarning` 的 `catch` 看到 disposed 后直接返回。
- `handleWarning` 的 resolve 分支同样检查 disposed，避免卸载后写 `lastActivity`。
- `checkTimeout` 增加 disposed 早退，拦住卸载后已排队的 interval 回调。
- `onBeforeUnmount` 在 `warningShown` 为真时显式 `ElMessageBox.close()`，清掉 body
  上残留的警告框；并在 `await logOut()` 恢复后再次检查 disposed，不再排跳转。

### F3 判据

`useSessionTimeout.test.ts` 新增三条：

- 「unmount closes an open warning without a late logout/redirect (b498)」：
  关闭 mock 会让 pending confirm reject；卸载后 close 恰好 1 次，`logOut` / `goLogin`
  均为 0，5 秒后仍为 0。
- 「timeout logout is not re-entered by closing its own warning dialog (b498)」：
  超时登出 close 自己的警告框时，`logOut` 恰好 1 次、`goLogin` 恰好 1 次。
- 「does not schedule a redirect when the host unmounts during an in-flight logout (b498)」：
  `logOut` 未决时卸载，resolve 后不得再排跳转。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 聚焦：`npx vitest run src/composables/useSessionTimeout.test.ts` | 修复前 16 tests / 2 failed；修复后 **17/17 passed** |
| 关联面：sessionTimeout + crossTab + crossTabHandlers + crossTabWiring + user store | **5 files / 60 tests passed** |
| `npm run typecheck` | PASS |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 21.04s`） |
| `npm run check:budget` | PASS（首屏 JS 435.3/480KB，全部 JS 1902.8/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 文档门禁 | 17 PASS / 0 FAIL / 0 UNRUN |
| 后端 clippy | PASS（`--all-targets -- -D warnings`） |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `ElMessageBox.close()` | 全仓仅 2 处，均在本模块（`handleLogout` / `onBeforeUnmount`）；无其它副本 |
| 同一入口 | `ElMessageBox.confirm(` | `useUnsavedGuard` / `useRowActionGuard` / 各页面 catch 多为返回 false 或空操作；只有超时登出的 catch 会触发终态登出，已加闸 |
| 同一入口 | `handleLogout(` | 仅 `checkTimeout` 与 `handleWarning` catch 两个调用点；两者均被 `loggingOut` 覆盖 |
| 同一渲染分支 | 全局警告框 | 只有 `useSessionTimeout` 一个全局超时警告框；未发现第二个组件自行管理同类框 |
| 共享工具 | `ElMessageBox` | 非本仓公共封装，无法在工具层统一收口；按“谁创建谁关、谁卸载谁收尾”在本模块闭环 |
| 生命周期 | `disposed` | b496 上传取消域已采用同一纪律；本模块此前缺失，现补齐 |

## 7. 已知边界

- 警告框仍不可通过遮罩 / ESC / 右上角关闭：这些路径会走 catch 直接登出，是 b179 的既有设计。
- `ElMessageBox.close()` 会关闭当前所有 MessageBox 实例，这是 Element Plus 的既有行为；
  `handleLogout` 原本就调用它，本轮不改其语义，只在卸载路径上限定“仅当本模块的警告框仍开着”。
- `loggingOut` 为终态闸：远程登出若永久悬挂，不会自动重试或跳转；这与改造前“无重试”一致，
  只是不再重复发第二次。
- 跨页签 `session-ended` 的本地收尾仍由 `crossTabHandlers` 负责；本模块只负责卸载时清掉自己的框。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 **314 枚**，tip `f28d02a`。
- 本批前端提交 `0aa95a4` 时 lint-staged 留下备份 `b2c5788`（WIP on main: `e94ca72`）：
  `b2c5788^{tree}` 与 `0aa95a4^{tree}` 同为 `e8d78f6e…`，`git diff --name-only b2c5788 0aa95a4`
  为 0 文件；以旧归档 tip `f28d02a` 与本枚为父生成包装 `ba37051`，
  `refs/archive/lint-staged-backups` 前移，`merge-base --is-ancestor b2c5788` 核对可达。
  基线 `archived` / `dispositions` 登记数 314 → **315**，提交后审计仍为 **40 枚、无新增**。
- `graphify update .`：**44195 nodes / 92641 edges / 1681 communities**；产物在
  `graphify-out/`（被 `.gitignore` 忽略，不入库）。warning 仍是 2 个 `.sql` 缺解析器、
  55 个非符号文件跳过；不影响 TS/Vue 图。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useSessionTimeout.ts`（登出重入闸、卸载收口、卸载后跳转复检）
- 修改：`stepby-vue/src/composables/useSessionTimeout.test.ts`（新增 3 条 b498 判据）
- 修改：`CHANGELOG.md`
- 新增：`docs/optimization/quality-batch-498-2026-12-15.md`

## 10. 后端

- 零改动；后端仍为 `459c3ac`。本轮缺陷完全位于前端会话超时的 UI 生命周期。