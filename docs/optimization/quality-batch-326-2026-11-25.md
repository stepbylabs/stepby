# 质量轮台账 b326（2026-11-25）

## 一、起点与基线

- 起点：根仓 `2fefe47` / axum `6f38ef3` / vue `d91959c`（b325 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**第 99 个质量轮（变化面轮，全量断面仍 b325 第 98 轮）+ 三路深审 + 主审处理 b325 挂账**。
- 悬挂：23 枚全在基线，无新增。
- 深审报告：前端 1 项（userPrefs 跨用户串配置，主审回码坐实立项）；后端 0 立项（1 个观察项 `change_status` 未失效 code 缓存，但其自述"未启用/无受害者"，按 b238 判例不立项）；门禁 2 项 SSO/内存告警**主审回码证伪**（rules.yml 实际用 `outcome!~"ok|login|consent"` 排除法、内存阈值实为 `>1.5e9`，报告给的字面量不存在于真码——深审幻觉噪声）。

## 二、落地项与四维度横查

### T1（P2）回放启动测试并行 flaky：全局重活闸被测试对照组占满（b325 挂账）

**缺陷**：b325 诚实登记的既有可靠性问题，本轮修复。`RecordingReplay` 全局重活闸（`permits=2`，`static OnceLock` 单例）在 `replay_service::start` 取闸并**持至后台执行结束**。`write_guards.rs` 里 4 个回放测试并行跑时，`test_replay_start_rejected_while_guard_held` 与 `test_replay_start_reclaims_stale_running_run` 的对照组各启动一次真实回放、占满 2 个许可；另两个只测 409 判重的请求在 handler 入口就被全局闸挡成 429（期望 409）⇒ 并行 7/8、单跑/串行 8/8 的 flaky。

**更优方案判定**：不放宽生产闸容量（agents 建议"permits 提到 4"会削弱"整机最多 2 个回放在跑"的契约，违反 AGENTS「不放宽门禁消化」）；不改生产取闸顺序（"全局背压优先于业务判重"是合理设计，否则大量注定失败的请求能绕过背压）；不引入 serial_test 新依赖。正解是**测试夹具层用一个 `static tokio::sync::Mutex` 串行化这 4 个回放测试**（等价于 b325 验证过的"串行 8/8 绿"），零生产改动、不放宽判据、确定性消除竞争。

**修法**：`integration_tests/write_guards.rs` 加 `REPLAY_START_TEST_LOCK`，4 个回放测试开头 `lock().await`；`test_active_run_unique_index` 不发 replay 不需锁。

**四维度横查**：①同一判据——其它用 `ResourceGate` 的集成测试在 `integration_tests/resource_gate.rs`，用 `ComplianceReport` 等不同槽位、不共享 `RecordingReplay` permit，无竞争 ✓；②同一入口——4 个发 `/tool/recording/{rid}/replay` 的测试全覆盖，唯一不发 replay 的相邻用例已排除 ✓；③前端无涉及；④未改生产代码，无调用方级联 ✓。**无同族漏网**。

**验证**：并行连跑 3 次均 **8/8 passed**（b325 是 7/8 偶发红），格式化后复验 8/8；cargo fmt/clippy 0。

### F1（P2）用户偏好跨账号串配置：user-prefs 全局单键在会话边界未清（b305 同族漏网）

**缺陷**：`USER_PREFS_KEY = 'user-prefs'` 是不含 uid 的全局单键；`settings` store 的 `userPrefs` 是模块级 const（首次 import 时从 localStorage 读一次，整个 SPA 生命周期不再重载）。`clearLocalSession()` 清了 search-persist / apiCache / dict / 录制态等，**唯独漏了 user-prefs**——账号 A 设置列显隐/水印/密度/时区/快捷键后登出，账号 B 登录会沿用 A 的偏好（同 SPA 切号直接读内存旧 state；跨会话读 localStorage 旧存档）。这是 b305「跨账号操作上下文泄漏」的同族漏网。

**更优方案判定**：不按 uid 分键（那需把模块级 const 改成动态加载 + 登录 hook，大改造且偏离 b305 已确立的"会话边界清除"口径）；不简单删数据不说理由——与 `clearAllSearchPersistence` 同模式在登出链清除，符合项目一致口径。

**修法**：
1. `settings.ts` 新增 `resetUserPrefs()` action：内存 state 复位到 `DEFAULT_USER_PREFS` + `cache.local.remove(USER_PREFS_KEY)` + 清 `stepby_fsd_user_set` 迁移标记 + 摘掉系统暗色 watcher（残留 watcher 会拿旧 state 回写）；
2. `user.ts` 的 `clearLocalSession()` 调用 `useSettingsStore().resetUserPrefs()`（settings store 不 import user store，无循环依赖）；
3. `user.test.ts` 加 settings store mock + 断言登出链调用；`settings.test.ts` 加行为测试（真验 state 复位、存档删除、fsd 标记清除）+ cacheMock 补 `remove`。

**四维度横查**：①同一判据——`USER_PREFS_KEY` 唯一写入点 settings.ts:281、唯一读取点 :55、新增唯一清除点 :309，全收敛 ✓；②同一入口——`clearLocalSession()` 被 `logOut()` 与跨标签页 `session-ended` 两处调用，都走同一函数、自动连带 ✓；③同一渲染分支——列显隐/水印/密度消费者均读 `settingsStore.userPrefs` 内存 state，reset 后自动生效 ✓；④共享工具——未改公共工具函数 ✓。**无同族漏网**。

**验证**：user/settings store 测试 **53/53**、vue-tsc 0、eslint 0、prettier 0、前端生产构建 exit 0；变异实证（去掉 resetUserPrefs 调用）user.test 精确红并点名断言行，还原后绿。

## 三、验证断面（变化面轮）

- **前端**：改动 store 两文件 + 两测试文件，`vitest` 相关 53/53、`vue-tsc --noEmit` 0、`eslint` 0 warning、`prettier --check` 全通过、`vite build --mode prod` exit 0。
- **后端**：仅改集成测试文件（无生产码），`cargo fmt --all -- --check` 干净、`cargo clippy --workspace --all-targets -- -D warnings` 0 warning；回放测试组并行 4 次稳定 8/8。
- **门禁**：变化面子集 12 PASS / 0 FAIL / 1 UNRUN（docdelta 无未提交 md，按既定口径非 FAIL）；提交后写台账再复验转 PASS。
- **业务链路**：后端生产码零改动，变化面轮不做重复启动冒烟；前端构建验证交付链路完整。

## 四、教训

1. **全局 static 闸无法按测试注入时，测试侧串行化是正解**：为消除 flaky 去提生产闸容量＝削弱背压契约，去改取闸顺序＝让失败请求绕过背压——两者都是"为测试改生产"的反形状；一把测试级 Mutex 就够了。
2. **会话边界清理清单要按"键是否含 uid"逐项对账**：b305 清了 search-persist 却漏了同形态的 user-prefs——"清了几个"不等于"清全了"，按判据（无 uid 的全局单键）扫全仓才算闭环。
3. **模块级 const 初始化的 store state 不能被 localStorage 清除自动复位**：清存档只解决跨会话，同 SPA 切号必须从内存层 reset——两断面都要覆盖（本轮 action 同时做内存复位 + 存档删除）。
4. **深审报告的路径/字面量必须先 grep 验证再采信**：本轮门禁路两项的"SSO_OUTCOMES 常量""92% 阈值"在真码中都不存在（实际是排除法表达式与 `>1.5e9`），主审回码证伪后不立项；前端 userPrefs 项经代码验证才成立。

## 五、终态

- 提交顺序：axum（T1）`f63ead7` → vue（F1）`98ef421` → 根仓（台账 + CHANGELOG + 两个 gitlink）→ 回填。
- 终态哈希：axum **`f63ead7`** / vue **`98ef421`** / 根仓主提交（本台账提交，回填提交为其后一条，不再追记）。
- 悬挂：vue 提交产生 husky WIP `bf0dc11`，提交后按树哈希纪律核对与归档。
