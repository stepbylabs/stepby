# 质量批次 b322（2026-11-25，第 93 轮·全量测试轮）

起点：根仓 `5fecf09` / axum `6d23185` / vue `2d886ab`（b321 终态）。三仓干净。
本轮主题：**全量测试兜底**——b320/b321 连续两轮动了横切基础设施（permission 单一事实源、WS 写路径、调度器时区、is_due），按"每十轮全量"约定（第 91/92 轮均为变化面）本轮双端全量。

## 1 全量战果与修复清单

| 端 | 首轮全量 | 根因分类 | 修复后 |
|---|---|---|---|
| 后端 | 2598 passed / **1 failed**（`schema_equivalence_lock`：`sys_recording_command` 兜底缺失且未登记白名单——"存量库将 500"） | b319 立表时漏登记 `MIGRATION_ONLY_TABLES`（变化面轮只跑 `--lib recording` 不覆盖 initialize 模块——**全量轮价值的直接实证**） | 与同模块 `sys_op_recording` 三表同款处置登记白名单（整模块迁移管理、表与菜单同进同退）；锁 8/8 绿；**全量复跑两次 2599 passed / 0 failed**（另有一次单枚无名失败为瞬态 flake，两次复跑均绿） |
| 前端 | 3095 passed / **21 failed**（13 文件，含 detailDrawer 6 例） | 三类：① b319/320 新组件触发既有静态守卫（变化面轮从未跑过它们）；② b321 改了两个形状锁所钉的旧形状；③ i18n 占位符误用 | 全部修复（见下）；复跑 **337 文件 / 3116 用例全绿** |

### 1.1 前端 21 失败的逐项修复

| # | 文件 | 问题 | 修复 |
|---|---|---|---|
| F1 | RecordingCommandManager | `el-dialog` 缺 `:before-close`（Esc/遮罩/X 静默丢弃未保存表单） | 接 `useDialogDirtyGuard` 单一实现（openForm 设基准快照、保存成功 markSaved、取消按钮走 `cancel`） |
| F2 | RecordingCommandManager | 两处裸 `required`（假必填星号） | el-form `:rules` + form-item `prop`（真校验；提交前 toast 保留为 TS 收窄 + 兜底） |
| F3 | RecordingCommandManager | `pageSize: 200` 超服务端钳制上限 100（b134：请求 500 只回 100，"拉全量"意图永远落空） | 改 `SERVER_MAX_PAGE_SIZE` 单一事实源 |
| F4 | RecordingCommandManager | 删除确认后直接出网、无同步占闸（连点双确认双删除） | `useRowActionGuard`（同步占闸 + 确认 + 动作三段；按钮接 loading） |
| F5 | RecordingCommandManager | `onSubmit` 占闸晚于 `await validate`（busyGateOrder 守卫：连点各提交一次） | `submitting` 同步占闸提前到函数体首句 + 整函数 try/finally 化 |
| F6 | RecordingCommandMenu | document 级 `onKeydown`（Esc 关菜单）未判输入法组合态（b114 判据） | `isImeComposing(e)` 前置（组合态 Esc = 取消候选） |
| F7 | RecordingCommandMenu | resize 监听手写 add/remove（b155：KeepAlive 缓存后失活期照常执行） | 走 `useWindowResize` 单一通道（全局常驻组件下透明） |
| F8 | RecordingCommandMenu | 2 处孤儿 `.then` 链（load 拒绝会逸出未认领） | 终端 `.catch(() => {})`（拦截器已提示，守卫要求认领） |
| F9 | TaskProgress | `open` 订阅未经 useActivatedEvents 守卫生成器（b154 形状锁） | 与 taskProgress 同条豁免（同组件、同结构位置：layout 直渲染不在缓存分支内，"迟到一轮由后续帧兜底"） |
| F10 | activatedEvents 豁免表 | layout 的 forceLogout/sessionExpired 豁免条目在处理器迁走后"未命中 ⇒ 撤销" | 撤销两条 + 新增 `src/utils/wsSessionEvents.ts` 两条（b321 全局单例同理由） |
| F11 | workbenchRender/detailDrawerFailure | b319 起两页挂载命令组件 → setup 期取 store → 夹具无 pinia 全炸（6+2 例） | 夹具补 `@/store/modules/recordingCommand` 模块级 mock（与既有 store mock 同风格）；workbench 侧另 stub 掉 Manager 子组件（其对话框 info 提示条搅浑"正常取数无告警条"断言）；Manager 作用域插槽防御式读取（stub 环境无表格上下文时 slot 以 undefined 调用） |
| F12 | i18n（**运行时真 bug**） | `recordingCommand.varsInvalid` 文案含 `{"deptId":"12"}`——被 vue-i18n 当**命名占位符**解析 ⇒ 编译失败，运行时该提示文案必然异常（b320 引入，变化面轮的 i18n 门禁没覆盖报文编译） | 两语言改写去花括号（"应为键值对，如 deptId 对应 12"）；46/46 绿 |
| F13 | request.sessionExpired.test | 断言 /lock 401 **不带** httpStatus（旧语义：无 token 时组件层自行提示）——b321 改为恒带 401 走守卫链 | 测试更新到新语义（理由：unlockscreen 需 Operator，401 恒=会话失效；强退后本地 token 残留使旧判定死循环） |
| F14 | sessionExpiry.test 形状锁 | 钉"layout 层接线"——处理器已迁 wsSessionEvents | 采集面更新为 wsSessionEvents + main.ts 装配断言（接线真值不变，落点换了） |

### 1.2 部署与一致性面（infra-audit）

| # | 问题 | 处置 |
|---|---|---|
| D1 | b321 新增 `[scheduler].timezone` 部署面零覆盖：deploy/README 无条目、容器形态不可设置 | deploy/README WF-2 清单补条目（含容器说明：chrono-tz 内嵌 tzdata 与镜像 TZ 无关，直接配 IANA 名） |
| D2 | b320 台账验证断面数字滞后（recording 55 → options 限额用例补齐后实测 56） | 台账回填实测值（标注 b322 全量轮回填） |

### 1.3 后端全量暴露项

schema_equivalence_lock 修复（见上表）。其余 2598 项全绿（含 b320 的 permission 单一事实源、b321 的调度时区/WS 写超时在真实全量下的级联验证）。

## 2 同类横向检索（四维度）

- **① 同一判据（RecordingCommandManager/Menu 的合规形状）**：两组件全部 form-dialog/slot/required/pageSize/keydown/resize/then 链形态逐处过守卫，七把静态守卫 54 用例 + busyGateOrder 全绿；`grep el-alert` 确认 manageTip 提示条只在 Manager 对话框内（test stub 定界正确）。
- **② 同一入口**：i18n 占位符误用是**编译期全域扫描**抓的（zh/en 两份全量编译）——除 varsInvalid 外无第二处（46/46 绿）。
- **③ 同一渲染分支**：Manager 作用域插槽 4 处全部防御式；workbench/录制页两消费方的夹具缺口同源于"b319 起组件树挂载"，两夹具同款修复。
- **④ 共享工具调用方**：`useDialogDirtyGuard`（+1 调用点，契约不变）、`useRowActionGuard`（+1）、`useWindowResize`（+1，透明性对非缓存组件有文档保证）、`SERVER_MAX_PAGE_SIZE`（+1）。

## 3 验证断面

| 项 | 命令 | 结果 |
|---|---|---|
| 后端全量 | `cargo test --lib` | **2599 passed / 0 failed**（连续两次） |
| 前端全量 | `npx vitest run` | **337 文件 / 3116 用例全绿** |
| i18n 编译完整性 | `vitest run i18n.test.ts` | 46/46 |
| 七把静态守卫 + busyGateOrder | `vitest run`（8 文件） | 67/67 |
| vue-tsc / eslint（全部变更文件） | `npx vue-tsc --noEmit` / `npx eslint` | RC=0 |
| 后端 fmt / clippy | `cargo fmt --all` / `cargo clippy --lib --all-targets` | 0 warning 0 error |

## 4 悬挂与提交

- 提交终态：vue `9fe9e18`（9 文件）· axum `3f3000a`（1 文件）· 根仓本提交（台账/CHANGELOG/悬挂基线/gitlink）。
- 悬挂：vue `9fe9e18` 提交时 lint-staged 留 WIP `5179f5a`（prettier 前形态），
  `git diff 5179f5a 9fe9e18` 仅 2 文件且全为 prettier 换行重排（语义逐字符相同），格式化后版本已随提交落地。
  以旧归档 tip `fcfac1b` 与本枚为父生成双父包装 `2c49d78`（tree=HEAD^{tree}=`40494f1`），
  `refs/archive/lint-staged-backups` 前移，dispositions 以完整 40 位 sha `5179f5a257dad7376de25abb71c78bbe32c7d5bf` 登记证据，`--update-baseline` 刷新。
  复审合计 23 枚全在基线、归档引用覆盖 206 枚、零新增。
- 提交顺序：vue → axum → root（台账/CHANGELOG/悬挂基线/gitlink）。
