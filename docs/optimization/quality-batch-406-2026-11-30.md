# 质量批次 406（2026-11-30，专项链路轮：任务 / 录制 / 执行 / 右键命令 / 工作台）

## 一、链路侦察结论（本轮范围）

链路全貌：HTTP 边界采集（`X-Record-Into` 中间件）→ `sys_op_recording(_step/_run)` 存储 →
录制页管理（`/tool/recording`，支持 `?recordingId=` 预填详情）→ JSON 导出（可回导）与
shell 脚本导出（带 `$(...)` 防注入）→ `sys_recording_command` 快捷命令（context / workbench /
both 三档放置 + scope 路由匹配）→ 全局 `RecordingCommandMenu`（`data-recording-command-zone`
区域激活，触屏长按兜底）与工作台任务卡 → `useCommandRun`（在途互斥 + 有界轮询 700s 兜底）。

**用户问的"api 方式或脚本方式保存并再次执行"**：两条通道都已存在且成链——
① JSON 导出 `/export?format=json` 与 `/import` 同形状（导出 → 导入 → 真跑闭环）；
② shell 脚本导出（运维 `sh this.sh` 直接按录制顺序重放）。本轮不新增第三种形态
（PowerShell 导出边际收益低——shell 在 Windows 经 WSL/Git Bash 亦可执行），按实登记。

**既有防线确认（多轮深审过的面不再动）**：采集边界三条硬约束（body 上限 / 凭据不采集 /
敏感脱敏）、回放目标写入侧+回放侧双查、b320 的闸/互斥/PAT scope、b352 的 z-index 取号、
菜单的 a11y 全套（roving tabindex / 触屏长按 / IME Esc）。

## 二、立案与结论

### B406-1 归档录制的执行/绑定面三层失守——状态机一致性缺口

- **取证**：`archived` 是用户显式退役标记（create 初始即 `ready`，draft/archived 只能经
  update 显式置入）；编辑面早已拒绝归档录制的步骤修改（append/update_step 两处 400），
  但执行面全线放行：
  - `op_recording_replay::start` 只查 tenant_scope 可见性 + 空步骤——**归档录制照样逐步出网**；
  - `recording_command_service::ensure_recording_visible` 只查存在——**归档录制可绑成右键命令**；
  - 前端菜单/工作台对 `recordingStatus` 无感知——**点了才 400 是伪装可执行**。
- **修法（三层收口，与"写入侧可能被历史数据绕过，回放侧是真正出网的那一刻"哲学一致）**：
  1. `replay::start` 拒 archived（400 点名"请先恢复为就绪"；draft/ready 可跑——试跑草稿
     是正常工作流，语义歧义取现状等价）；
  2. `ensure_recording_visible` 拒 archived 绑定（不给用户"绑了才发现"的配置）；
  3. `names_by_ids` 升级为 `(name, status)` 双列回填（唯一调用方同步），`CommandVo` 带
     `recordingStatus`；前端菜单项/工作台卡片对 archived **禁点**（aria-disabled +
     灰化 + `title`/提示行点名归档），`useCommandRun` 编排层再拦一道（store 缓存滞后于
     录制状态时兜底，400 文案一致）。
- **判据**：集成 2 测（绑定面 400 点名归档；**先绑后归档的历史数据** execute 400——
  第二道校验的独立取证）+ 前端 `useCommandRun` 3 测（archived 拦截不发 execute /
  终态通知单源 / success 不走通知）。

### B406-2 终态反馈断链——失败后"逐步明细/失败原因/响应摘录"一步不可达

- **取证**：命令执行终态只弹 toast（菜单与工作台**各一份逐行同款映射**——同一渲染分支
  的副本）；`TaskProgress` 浮层不带跳转。要查"哪一步失败、为什么"，得自己走到
  `/tool/recording` 手动找录制开详情——失败排查的最短路径被切断。
- **修法**：终态通知收敛进 `useCommandRun::notifyOutcome` **单源**（消费方删掉本地映射）：
  success 保持轻量 toast；failed / timeout / error 改 `ElNotification`——title 带命令名、
  message 固定提示"点击查看回放明细"、**整卡可点**跳 `/tool/recording?recordingId={id}`
  （录制页 query 预填并打开详情抽屉）。message 一律纯文本（`name` 是用户输入，禁
  `dangerouslyUseHTMLString`）；duplicate / startFailed / archived 的启动阶段提示同批收敛
  进 `runAndWatch`（消费方零提示逻辑）。
- **判据**：`useCommandRun` 3 测（failed → ElNotification 含明细提示 + onClick 可调不炸；
  success → 不走通知）+ 两消费方 vitest 全绿。

## 三、同类横向检索（铁律三）

| 维度 | 命中点 | 判定 |
|---|---|---|
| 同一判据（archived 消费面） | 编辑面（append/update_step 拒）/ 绑定面（本轮）/ 执行面（本轮）/ 前端展示面（本轮） | 四面全收口；下载导出保留（导出归档件供留档无害，回放才出网） |
| 同一入口（终态提示） | 菜单 `onRun` / 工作台 `runCommand` 两份逐行同款映射 → `notifyOutcome` 单源 | 副本删除 |
| 共享工具全部调用方 | `names_by_ids` 唯一调用方同步签名；`useCommandRun` 的 3 个消费方（菜单/工作台/录制页 pollRun 独立未动） | 全量复验 ✓ |
| 渲染分支 | 菜单 li / 工作台卡两处禁点态样式各按容器惯例实现（scoped scss / utility class） | 判定一致 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 后端录制族 + 归档行为 | `cargo test --lib -- recording_command op_recording archived names_by` | **63 passed / 0 failed** |
| 后端四门禁 | fmt / clippy(-D warnings) / doc | 全绿 |
| 前端类型 / lint / vitest | vue-tsc / eslint / `useCommandRun`+`workbenchRender` | 13 passed，零类型债 |

**变异实证（两向）**：

1. 摘 `replay::start` 的 archived 拦截 ⇒ `test_recording_command_execute_rejects_archived_recording` 红
   （`execute 必须 400`，实际 `{"code":200,...runId:1}`——归档录制照常启动回放被抓回）；
2. 摘绑定面的归档拦截 ⇒ `test_recording_command_rejects_archived_recording_binding` 红
   （绑定 200 成功，且响应可见 `recordingStatus` 字段在位）。

**取证工具教训**：负路径断言初版用 `ctx.post_json` —— 它内部经 `send_json` 对非 200
**直接 panic**（取证断言拿不到响应体，报错形态自相矛盾）；改用本文件既有的
`send_with_token`（"专用于应被拒的非快乐路径取证"，注释明示）。

## 五、五维之外（本轮不立项项，按实登记）

- **PowerShell / OpenAPI 集合导出**：第三种导出形态边际收益低（shell 经 WSL 可跑），
  "大而全"由现有 JSON+shell 双通道覆盖，按实登记。
- **菜单项临时改回放选项**（长按/Shift 进选项面板）：编辑器已支持 options 配置，
  菜单内临时改属低频路径，登记 UX backlog。
- **draft 录制的绑定**：试跑草稿是正常工作流，保持允许（现状等价）——若产品口径要求
  "draft 不可绑定"，加一行值域判断即可（本轮默认实现 = 现状）。

## 六、终态

- 提交：`stepby-axum`（三层收口 + 2 集成测试）、`stepby-vue`（类型/菜单/工作台/编排单源
  + 3 vitest）、根仓（本台账 + CHANGELOG + 子仓指针）。
