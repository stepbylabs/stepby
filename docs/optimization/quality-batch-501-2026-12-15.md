# 质量批次 b501 — 错误监控初始快照、来源保真与按钮键盘契约

- 日期：2026-12-15
- 起点：根 `50b291c` / 前端 `57f7480` / 后端 `459c3ac`（三仓 clean）
- 性质：前端错误监控链路 + 全仓 `role=button` 键盘可达性；后端零改动

## 1. 扫描取证

本轮从 `errorHub` / `ErrorMonitor` 的真实调用链向内查，再向外扩到同类交互控件：

| 扫描面               | 结果                                                                                  | 判定                       |
| -------------------- | ------------------------------------------------------------------------------------- | -------------------------- |
| `errorHub.subscribe` | 全仓仅 `ErrorMonitor` 一个订阅方                                                      | 初始快照只需修一处         |
| `errorHub.flush`     | `BufferedToast.source` 被收集，但 `render()` 两处调用都写死 `'api'`                   | 来源字段被消费方丢弃       |
| `ErrorMonitor` 清空  | `role="button" tabindex="0"` 只绑 `@keydown.enter`，同弹层 trigger 已绑 Enter+Space   | 同一控件族键盘契约不一致   |
| 角标计数             | 有 error 时只显示 error 条数；2 条警告后新增 1 条错误，角标从 2 倒退到 1              | 可见总数倒退、警告被抹掉   |
| `role=button` 全仓   | 209 个 `.vue` / 958 个点击语义标签 / 68 个容器型 / 4 个 `.self` 背板；19 处只绑 Enter | 守卫原口径“Enter 或 Space” |
| 后端                 | 本轮零改动，错误上报接口与落库字段不需要调整                                          | 无后端面                   |

## 2. 缺陷取证

1. **挂载前已经发生的问题永久丢失**：`errorHub.subscribe()` 只把回调登记进
   `listeners`，不补发当前 `items`。`ErrorMonitor` 在布局异步加载/登录完成后才挂载，
   挂载前由启动期异常、首个失败请求写入的问题不会出现在角标和弹层里，直到下一条新错误
   才被看到。用户看到的是“系统没问题”，实际监控列表里已经有记录。
2. **Toast 来源被硬编码成 `api`**：`report()` 把真实 `source` 放进 `buffered`，
   `flush()` 却用 `render(e.level, 'api', ...)` 和 `render(topLevel, 'api', ...)`。
   下载失败、Vue 异常、全局异常、资源加载失败在弹窗里都被标成“接口”，
   用户按提示去查接口，方向从一开始就是错的。
3. **同一弹层里清空控件只支持 Enter**：trigger 已同时支持 Enter/Space，清空
   `span[role=button]` 只有 Enter；键盘用户按 Space 没有反应。它不是一个孤立的
   样式问题，而是“声明了 button 角色却没有兑现 button 键盘契约”。
4. **角标总数会倒退，读屏文案与可见数字不一致**：旧实现 `errorCount > 0 ? errorCount : total`。
   两条警告时角标是 2；再来一条错误，角标变成 1，警告从数字里消失。`aria-label` 却始终
   说“有 N 个错误或警告”，N 只算 error，读屏用户听到的数量也不是列表总数。
5. **同类横向缺陷 19 处**：设置抽屉的菜单/主题选项、标签页左右滚动/关闭/刷新、公告铃铛/
   全部已读/公告项、登录/注册验证码刷新、头像上传、看板待办、Git/Doc 入口，全部只绑
   Enter。项目原有 a11y 守卫只要求 enter/space **任一**处理器，因此这一族长期假绿。

影响面：

- 初始快照缺失会让“启动期错误”不可见，直接削弱监控中心的存在意义。
- 来源错标会误导排障方向；`download`/`other` 的真实来源在列表里可见、在弹窗里却相反。
- 只支持 Enter 的控件对键盘/switch 用户是死路；角标倒退会让用户误以为问题在减少。

## 3. 方案比较

| 方案                                  | 做法                                         | 结论                                                            |
| ------------------------------------- | -------------------------------------------- | --------------------------------------------------------------- |
| A. 只修 `ErrorMonitor` 首次挂载       | 在组件里额外读一次 `errorHub.issues`         | 不采用：订阅契约仍然“只发未来”，第二个订阅方还会踩同一个坑      |
| B. 订阅时补发快照（采用）             | `subscribe()` 注册后立即 `cb([...items])`    | **采用**：契约变成“当前快照 + 后续变更”，订阅方无需知道挂载时序 |
| C. 来源只在列表展示，弹窗继续写 `api` | 保持现状                                     | 不采用：弹窗是用户第一眼看到的，错标来源比不显示更坏            |
| D. 来源参与去重键                     | 同文案不同来源各弹一条                       | 不采用：会恢复“一屏多条弹窗”，与聚合目标冲突                    |
| E. 只修 ErrorMonitor 的 Space         | 单点补键                                     | 不采用：同类 19 处仍假绿；应同时收紧静态守卫                    |
| F. 来源保真 + 跨来源归并 `other`      | 单条保留真实来源；混合来源归并为 `other`     | **采用**：既不冒充，也不把同文案拆成多条                        |
| G. 角标显示总数、红色表示有错误       | `total` 作为数字，`hasError` 只控制颜色      | **采用**：数字不倒退，读屏与可见数字同源                        |
| H. 全仓补齐 19 处 Enter+Space         | 统一两键，并把守卫从“二选一”收紧为“两者都要” | **采用**：WAI-ARIA button 的键盘契约本来就不是二选一            |

## 4. 落地

### F1 订阅立即交付当前快照（`utils/errorHub.ts`）

- `subscribe(cb)` 在 `listeners.add(cb)` 后立即 `cb([...this.items])`。
- 交付的是快照，不是内部数组引用；后续仍由 `emit()` 发送快照，延续 b124 的渲染纪律。
- JSDoc 明确“注册时立即回调一次，随后每次变更再回调”，避免下一个调用方按旧契约理解。

### F2 Toast 来源保真与归并（`utils/errorHub.ts`）

- `byKey` 分组记录 `source` 与 `mixedSource`；`source` 不参与分组键，避免同文案拆条。
- 单条输出：`mixedSource ? 'other' : source`。
- 多条聚合：仅当所有分组都单一来源且来源集合大小为 1 时保留该来源，否则 `other`。
- 修正了聚合分支的一个隐藏边界：混合组即使与另一组同为 `api`，也不能被覆盖成 `api`；
  判据用“混合组 + 另一条 api 文案”锁定。

### F3 角标与读屏口径（`layout/components/ErrorMonitor/index.vue`）

- 删除 `errorCount`，新增 `hasError = items.some(level === 'error')`。
- 角标数字固定为 `total`；`hasError` 只控制红色样式。
- `aria-label` 使用同一个 `total`，读屏文案与可见数字一致。

### F4 清空控件键盘契约（`layout/components/ErrorMonitor/index.vue`）

- 清空 `span[role=button]` 补 `@keydown.space.prevent="clear"`，与 trigger 的
  Enter/Space 双通道对齐。

### F5 全仓 `role=button` 两键补齐

- 19 处只绑 Enter 的容器补齐 `@keydown.space.prevent`；关闭类保持 `.prevent.stop`，
  避免 Space 冒泡到父级标签。
- 覆盖：`HeaderNotice`（3）、`Settings`（6）、`TagsView`（4）、`Stepby/Doc`、
  `Stepby/Git`、`FlowTodoWidget`、`login` 验证码、`register` 验证码、`userAvatar`。
- `a11yClickTarget.guard.test.ts` 新增 `scanRoleButtonKeys()` 与真实树判据：
  `role=button` 的容器必须 Enter 与 Space 两键都有真实处理器体；合成夹具同时锁定
  “只绑 Enter 必须点名缺 Space”和“两键齐全不得误报”。

### F6 判据

- `errorHub.test.ts` 新增 3 条：subscribe 立即快照；单条 `download` 保留真实来源；
  同文案跨来源聚合 `other`（含“混合组 + 另一条 api 文案”的多条聚合分支）。
- `ErrorMonitor/index.test.ts` 新增 3 条：挂载前记录首次挂载可见；角标总数/红色/读屏文案；
  清空控件 Space 可清空。现有 7 条全部通过。
- `a11yClickTarget.guard.test.ts` 新增 1 条真实树 + 双向对照，守卫总数 8 条。

## 5. 验证

| 命令                                  | 结果                                                                                         |
| ------------------------------------- | -------------------------------------------------------------------------------------------- |
| 变化面（`errorHub` + `ErrorMonitor`） | **2 files / 27 tests passed**                                                                |
| 键盘修改面组件测试                    | **8 files / 52 tests passed**                                                                |
| `npm run typecheck`                   | PASS                                                                                         |
| `npm run lint`                        | 0 errors / 0 warnings（`--max-warnings=0`）                                                  |
| `npm run build:prod`                  | PASS（`✓ built in 27.22s`，3676 modules）                                                    |
| `npm run check:budget`                | PASS（首屏 JS 435.6/480KB、全部 JS 1904.8/1950KB、单 chunk 257.9/300KB、首屏 CSS 36.6/40KB） |
| 文档门禁                              | **17 PASS / 0 FAIL / 0 UNRUN**（doc / heading / mdtable / nclaim / eol / prettier）          |
| 后端                                  | 零改动（`459c3ac` 不变）                                                                     |

## 6. 同类横向检索

| 维度                 | 检索键                         | 命中与判定                                                                |
| -------------------- | ------------------------------ | ------------------------------------------------------------------------- |
| 订阅初始状态         | `errorHub.subscribe`           | 全仓仅 `ErrorMonitor` 一个订阅方；契约修在 hub，不在组件打补丁            |
| Toast 来源           | `setToastHandler` / `render(`  | 仅 `errorHub.flush` 两处出口；列表与弹窗现在同源                          |
| `role=button` 键盘键 | `role="button"`                | 209 个 `.vue`、19 处缺 Space；已全部补齐，守卫从“任一”收紧为“两者都要”    |
| 同类角标             | `errorCount` / `ariaWithCount` | 无第二处“errorCount 覆盖 total”的写法；角标/读屏统一走 `total`            |
| 清空类控件           | `error-monitor-clear`          | 仅此一处；同弹层 trigger 已有双键，现两处一致                             |
| 静态守卫的假绿通道   | `hasActivationKeyHandler`      | 旧函数只判 enter/space 任一；新增 `hasNamedActivationKeyHandler` 分键判定 |

## 7. 已知边界

- 本轮没有真人浏览器/移动端手工验收；键盘行为由组件单测 + 静态守卫锁定。
- 角标数字是“问题条数”（去重后的记录数），不是每条 `count` 的累计次数；列表里的 `×N`
  仍是重复次数，二者语义不同且都可见。
- 19 处补齐只覆盖 `role=button`；`role=menuitem` / `role=option` 的键盘模型不同，
  由各自的菜单/列表框逻辑处理，本轮未改。
- `errorHub` 仍是会话内内存态，刷新页面即清空；这是既有设计，不在本轮扩成持久化。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  前端提交 `e566d6d` 的 lint-staged 备份 `08a0ab3` 与提交树逐字符相同（`2775682`），
  已包装归档为 `c96d91a`；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段
  登记的 **318 枚**提交（317 → 318）。提交后复审仍是 40 枚、无新增。
- `graphify update .`：**44314 nodes / 92847 edges / 1681 communities**；
  增量重提取 28/2685 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`、55 个非符号文件跳过；
  community 集合由 1653 变为 1681，473 个保存标签中 270 个按 hub 重命名（`graphify label`
  可重新生成语义名，不影响代码图）。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/errorHub.ts`
- 修改：`stepby-vue/src/utils/errorHub.test.ts`
- 修改：`stepby-vue/src/layout/components/ErrorMonitor/index.vue`
- 修改：`stepby-vue/src/layout/components/ErrorMonitor/index.test.ts`
- 修改：`stepby-vue/src/utils/a11yClickTarget.guard.test.ts`
- 修改：`stepby-vue/src/components/Stepby/Doc/index.vue`
- 修改：`stepby-vue/src/components/Stepby/Git/index.vue`
- 修改：`stepby-vue/src/layout/components/HeaderNotice/index.vue`
- 修改：`stepby-vue/src/layout/components/Settings/index.vue`
- 修改：`stepby-vue/src/layout/components/TagsView/index.vue`
- 修改：`stepby-vue/src/views/dashboard/widgets/FlowTodoWidget.vue`
- 修改：`stepby-vue/src/views/login.vue`
- 修改：`stepby-vue/src/views/register.vue`
- 修改：`stepby-vue/src/views/system/user/profile/userAvatar.vue`
- 新增：`docs/optimization/quality-batch-501-2026-12-15.md`
- 修改：`CHANGELOG.md`

## 10. 后端

- 零改动；后端仍为 `459c3ac`。错误上报的 `source` 字段仍是自由文本，前端归并
  `other` 不需要后端枚举变更。
