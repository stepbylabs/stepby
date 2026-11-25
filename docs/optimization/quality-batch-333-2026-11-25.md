# 质量优化台账 b333（2026-11-25）

## 1 起点与基线

- 起点：根仓 `3c39ac1` / axum `a20cac6` / vue `0dd8843`（b332 终态，三仓干净、gitlink 一致）。
- 本轮性质：**变化面轮**（全量断面 b327 第 100 轮，本轮第 106 轮）。
- 悬挂：23 枚全在基线，无新增。门禁数 124（AGENTS.md 同步）。
- 起点 10 门禁全绿、eol 合规；有其它项目的 cargo/rustc 进程在跑（未干预）。

## 2 复核方法

延续"同类副本专项横查"打法，两路 agent（前端跨账号/弱断言、门禁 e2e/单源）+ 主审独立回码。共 6 个候选，1 项坐实、5 项证伪/闭合。

## 3 逐项落地与四维度横查

### P2　layout-setting 模块级 const 跨账号不回滚 —— b326 同族孪生副本

**缺陷**：`settings.ts:47` 的 `storageSetting = getJSON(LAYOUT_SETTING_KEY)` 是模块级 `const`，首次 import 读一次 localStorage，SPA 生命周期不重载；`state()` 用它初始化 11 项布局设置（theme/sideTheme/navType/tagsView/fixedHeader/footerVisible…）。`clearLocalSession()` 清了 user-prefs(b326)/dashboard-layout(b332)/search-persist(b305)，**唯独漏了 layout-setting**。

**为何是同族漏网（而非已裁决的设计）**：b305 台账 line 14 把 `user-prefs`/`layout-setting` **并列**判为"设计上的跨账号 UI 偏好"；b326 已推翻 user-prefs 那一半（模块级 const 断面不清则同 SPA 切号沿用旧值），但 layout-setting 这一半从未回炉。同一句裁决的一半被证伪并修复，另一半必须连带。

**修法**：`settings.ts` 新增 `resetLayoutSettings()` action——11 项全部复位到 `defaultSettings` 解构值（theme 走 `normalizeThemeColor`、sideTheme 走 `DEFAULT_SIDE_THEME`，与 state() 初始化同口径）+ `cache.local.remove(LAYOUT_SETTING_KEY)`（内存与存档两断面都做，与 b326 resetUserPrefs 同形）；`user.ts::clearLocalSession()` 调用它。

**判据**：`user.test.ts` 登出链加 spy 断言；`settings.test.ts` 行为测试真注入 layout-setting 脏值 → load → reset → 断言 11 项全回默认 + remove 调用。变异实证：删掉 user.ts 的调用后 user.test 精确转红于新断言行（EXIT=1），恢复后绿。

**四维度横查**：① 同一判据：全仓模块级 localStorage 读取只有 settings.ts 两处（`persistedLayout`:47、`persistedPrefs`:55），分别由本轮 resetLayoutSettings 与 b326 resetUserPrefs 覆盖，闭合；无 uid 全局键清单其余（language 是设备级语言偏好、announcement-banner-dismissed 是公告已读态）与"个人 UI 偏好"不同族，不连带。② 同一入口：`clearLocalSession()` 被 logOut 与跨标签 session-ended 两处调用，单点覆盖。③ 同一渲染分支：11 项布局消费者读 store state，reset 后自动生效。④ 共享工具：`cache.local.remove` 既有通道、`LAYOUT_SETTING_KEY` 单源引用，未改工具本体。

## 4 证伪/闭合候选（不立项）

- **前端"e2e 弱断言未迁移"**（agent 候选）：`judgeApiSuccess` 是 main.mjs 内的本地函数、只 1 处调用（非导出单源）；4 处 `includes('success')` 中 2 处是 UI toast 文本，2 处是 `runDetail.status === 'success'` 业务状态机且同时判 `outcomes.every(o => o.ok)` + 步骤数，均非"HTTP 200 + code=500 假绿"同族。b325 E-2 横查已覆盖 F13/F14/F17/F18/F35，闭合。
- **CI selftest 无载体**：13 个脚本的 `--selftest` 未在 workflow 显式出现，但都通过 run-gates 电池的 `*synth` 条目有载体；b331 的两把 CI 结构守卫是"只在本地电池、CI 自身不跑"的自指盲区，已修且 L5 清单 6 把全部在 ci.yml 有本体调用，闭合。
- **匿名化口令元数据**：`pwd_update_time`/`must_change_pwd` 是内部口令策略字段（skip_serializing），非 PII，与 b328 清的 `login_date`/`country_code`（行为轨迹/地理位置）不同族。
- **Monaco 静态引入**：`CodeEditor/index.vue` 的 `import * as monaco` 无消费者（预备组件），无真实受害者。
- **共享态抢占**：全仓 8 处 `set_nx_ex` 生产点释放语义逐一核对（频率闸/nonce/幂等槽/一次性迁移标记/retention catchup/dedup），b332 已修 retention 唯一"抢锁+比对释放"副本；两处生产 `unwrap_or(false)` 命中均在测试夹具字符串内，生产已改三态 `acquire_window`。
- **WebHook 重试状态机**：有 b232 失败日志重试闸（按 log_id 分片），无"先推进后失败无痕"漏网。
- **e2e 切号回滚**：main.mjs:243 统一 finally 无条件 `restoreAdminStorageState`，不是逐 feature 副本结构；deep-e2e.mjs:11070 的 `login().catch()` 在会话过期测试的 finally 里恢复态，无后续身份假绿受害者证据。

## 5 验证断面（变化面轮）

- **前端**：`vitest run user.test.ts settings.test.ts` **54/54**（含新增 resetLayoutSettings 行为测试）；`vue-tsc --noEmit` 0 error。
- **门禁**：起点 10 门禁全绿；文档族提交前复跑；门禁数 124 不变。
- **eol**：三仓工作树/索引行尾全部等于 .gitattributes 声明。
- **本轮无后端生产码改动**，后端变化面测试不需要重跑（b332 已全绿）。

## 6 提交

- vue → 根仓（台账 + CHANGELOG），一次写对提交信息，无 amend。
- 悬挂：vue 若产生 lint-staged WIP，按树哈希纪律核对并归档（dispositions 用完整 40 位 sha）。
