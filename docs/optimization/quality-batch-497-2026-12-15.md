# 质量批次 b497 — 会话失效对话框的单一收口

- 日期：2026-12-15
- 起点：根 `3d76fbd` / 前端 `f0e579c` / 后端 `459c3ac`（三仓 clean）
- 性质：前端会话失效链路与 401 并发队列；后端零改动

## 1. 扫描取证

| 扫描 | 结果 | 判定 |
| --- | --- | --- |
| 后端 Rust 卫生 | `rust_hygiene_scan.py` 扫 602 文件，open 183 / qualified 52 | 无新增阻塞项 |
| OpenAPI 路由一致性 | 330 文档项 / 426 声明 / 377 运行路由，全部对齐 | 通过 |
| 权限键一致性 | 前端 175 键 / 300 引用，后端 499 键，全部存在 | 通过 |
| 敏感路由档位 | 454 路由 / 71 敏感面 / 69 登记，均有档位 | 通过 |
| 生产码占位能力位 | `placeholder_flag_scan.py --gate`：0 处、豁免 0 条 | 通过 |
| 视图可达性 | 151/151 可达，孤儿 0，断链 0 | 通过 |
| ts-rs 导出消费 | 89/89 声明有实出、库内无孤儿、正文逐字一致 | 通过 |
| 401 队列入口审计 | axios 拦截器、`blobRequest` 下载、分片上传三入口 | 见下 |

三条会话失效入口：

1. axios 成功响应 401 与错误响应 401，直接调用 `triggerReloginDialog()`；
2. `utils/blobRequest` 的下载/导出 401，调用 `notifySessionExpired()`；
3. 分片上传 401，同样调用 `notifySessionExpired()`。

三条入口共用同一个 `reloginPromise`，但旧实现的队列 flush 只挂在 axios 拦截器的
`triggerReloginDialog().then(...)` 上。若对话框先由下载或分片入口触发，随后入队的 axios 401
没有任何时机被 flush，只能等 `enqueue401Request` 的 60s 兜底超时——用户已确认重登或取消，
页面仍可能卡 loading 一分钟。另有 `reloginPromise` 在 `.finally` 先置空、外层 flush 尚未执行
的微任务窗口，可能让新 401 再弹一次对话框。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只给 `notifySessionExpired` 补 flush | 下载/分片入口各自 flush | 不采用：axios 与 notify 会形成两个收口点，重复 flush 与竞态仍在 |
| B. 对话框生命周期内部单一 flush | `triggerReloginDialog` 在决策落定时清队列，再释放 `reloginPromise` | **采用**：三条入口共用同一结局，时序连续 |
| C. 每次 401 都立即 reject | 取消并发队列 | 不采用：回归 U19 的并发一致性与 b186 的显式取消语义 |
| D. 延长/去掉 60s 兜底 | 等对话框自然结束 | 不采用：对话框无人处理时仍会永久挂起 |

## 3. 落地

### F1 队列唯一收口（`utils/request.ts`）

- `triggerReloginDialog()` 在 `.catch` 得到 `confirm|cancel` 后新增
  `.then(decision => { flush401Queue(queueRejectionFor(decision)); return decision })`，
  然后才 `.finally` 清 `isRelogin.show` / `reloginPromise`。
- axios 成功响应 401 与错误响应 401 两处，删除外部
  `triggerReloginDialog().then(decision => flush...)`，改为 `void triggerReloginDialog()`，
  确保全仓只有一个 flush 调用点。
- `notifySessionExpired()` 只等待同一份对话框；注释明确 flush 已在对话框内部完成，
  下载/分片先触发时并发入队的 axios 401 也会被同一次决策收场。

### F2 删除不可达的 resolve 通道

- `Pending401` 删除 `resolve` 字段；`enqueue401Request` 只保留 `reject`。
- `flush401Queue(makeError)` 只逐项 reject，删除 `rejectAll=false` / `item.resolve()` 分支。
  旧签名的所有调用点都传 `rejectAll=true`，resolve 分支在生产与测试中都不可达；保留它只会
  让后续维护者误以为“确认后可以继续原请求”。
- HMR dispose 同步改为 `flush401Queue(() => new Error('HMR'))`。
- 顶部 U19 注释从“统一 resolve/reject”改为“统一按决策 reject”，与真实语义一致。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 聚焦：`npx vitest run src/utils/request.relogin.test.ts` | 修复前 6 passed / 1 failed；修复后 **7/7 passed** |
| 关联面：relogin / logout 死锁 / unhandledPromise / blobRequest / upload API / download 插件 | **6 files / 71 tests passed** |
| 全部 request 族：`src/utils/request` + `requestAbort` + `permission` | **14 files / 121 tests passed** |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 20.47s`） |
| `npm run check:budget` | PASS（首屏 JS 435.3/480KB，全部 JS 1902.6/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 占位/视图/导出扫描 | 0 占位；151/151 视图可达；89/89 导出有消费 |
| 后端 | 零改动（`459c3ac` 不变） |

新增判据：

- `utils/request.relogin.test.ts` 新增「blobRequest/分片入口先触发对话框时，排队的 axios 401
  也必须收口(b497)」：
  - 先调用 `notifySessionExpired()` 触发对话框；
  - 再发一个 axios 401，确认其进入队列（`pending401Count() === 1`）；
  - 取消对话框；
  - 旧实现 `pending401Count()` 仍为 1，500ms 内等不到归零（实测 `expected 1 to be +0`）；
  - 新实现 500ms 内队列归零，排队请求以 `common.reloginCanceled` reject，
    `ElMessageBox.confirm` 只调用一次。

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 对话框启动 | `triggerReloginDialog(` | 定义 1 处；生产调用仅 axios 两个 401 分支与 `notifySessionExpired`；flush 只在定义内部 |
| 队列收口 | `flush401Queue(` | 仅对话框决策点与 HMR dispose 两处；无第二个业务收口点 |
| 非 axios 入口 | `notifySessionExpired(` | `blobRequest`、分片上传；只等待同一份对话框，不各自 flush |
| 队列项形状 | `Pending401` / `pending401Queue` | 队列项只有 `reject` + `traceId`；无 resolve 残留 |
| 取消语义 | `reloginCanceled` | 取消不带 `httpStatus=401`，`permission.ts` 不会误判为会话失效 |
| 内部请求 | `RELOGIN_INTERNAL_HEADER` | `/logout` 的 401 仍走内部快速失败，不进入队列，b251 死锁防护不变 |

## 6. 已知边界

- 用户确认后，排队请求以 `sessionExpired`（`httpStatus=401`）reject，不会自动重放；登录完成后由
  页面自身重新取数。这是既有契约，本轮不改变。
- 对话框无人处理时，队列仍有 60s 兜底超时；本轮修的是“已有决策却无人 flush”，不是取消兜底。
- 登出动作自身挂起超过 60s 时，排队请求会先超时释放；这是 b251 之外的服务端/网络异常场景，
  由 60s 上限保底。
- HMR dispose 用 `HMR` 错误清队列；模块重载后 `isRelogin.show` / `reloginPromise` 随新模块实例
  重建，不复用旧状态。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 **313 枚**，逐枚 `rev-list` 核对通过。
- 本批前端提交 `e94ca72` 时 lint-staged 留下备份 `3854c29`（WIP on main: `f0e579c`）：
  `3854c29^{tree}` 与 `e94ca72^{tree}` 同为 `711dd376…`，`git diff --name-only 3854c29 e94ca72`
  为 0 文件；以旧归档 tip `d8484a4` 与本枚为父生成包装 `f28d02a`，
  `refs/archive/lint-staged-backups` 前移，`merge-base --is-ancestor 3854c29` 核对可达。
  基线 `archived` / `dispositions` 登记数 313 → **314**，提交后审计仍为 **40 枚、无新增**，
  引用 tip 为 `f28d02a`。
- `graphify update .`：**44195 nodes / 92644 edges / 1681 communities**；产物在
  `graphify-out/`（被 `.gitignore` 忽略，不入库）。warning 仍是 2 个 `.sql` 缺解析器、
  55 个非符号文件跳过；不影响 TS/Vue 图。

## 8. 文件清单

- 修改：`stepby-vue/src/utils/request.ts`（队列单一收口、删除 resolve 死分支）
- 修改：`stepby-vue/src/utils/request.relogin.test.ts`（新增 b497 回归用例）
- 修改：`CHANGELOG.md`
- 新增：`docs/optimization/quality-batch-497-2026-12-15.md`

## 9. 后端

- 零改动；后端仍为 `459c3ac`。会话失效与 401 队列都在前端请求层，后端契约不变。