# 质量批次 b313（2026-11-24，第 84 轮·变化面轮）

起点：根仓 `69fcfa3` / axum `f212ea6` / vue `32a9f51`（b312 终态）。三仓干净、
悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），本轮第 84 轮
按约定只测变化面。

本轮打法：**跨端契约对账**——同一业务语义在后端枚举/前端 TS 类型/运维脚本/权威源
之间的漂移（前序批次较少系统扫这个维度）。三路深审各报候选，主审逐条回码坐实 2 项，
其余证伪；所有候选项均按用户"不设观察项、有问题即修"指令处理。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| AK-01 | P2 | `flow_definition.is_latest` 后端 String '1'/'0' 被前端 TS 声成 boolean ⇒ 全部历史草稿显示"最新版" | 跨端枚举对账 | 落地 |
| AL-01 | P3 | preflight JWT 弱密钥 deny-list 漏 2 项 ⇒ 预检报 OK 但后端拒绝启动 | 部署脚本对账 | 落地 |

## 2 落地项

### AK-01 `isLatest` 跨端类型漂移（P2，真实用户可见）

**取证链**：后端 `entity/flow_definition.rs:39` 是 `pub is_latest: String`，
`service/flow_definition_service.rs:242/347` 写 `"0"`/`"1"`，集成测试
`integration_tests/flow_definition.rs:126` 断言 `as_str() == Some("0")`。生成类型
`types/api/generated/FlowDefinition.ts:23` 正确写 `string`，但前端手写
`api/flow.ts:261` 声成 `boolean`。设计器 `index.vue:33/51/65/912` 四处用
`v-if="row.isLatest"` / `find(r => r.isLatest)`——字符串 `"0"` 为真值 ⇒
所有历史草稿挂"最新版"绿标、发布按钮出现在旧版本、`openDiff` 的基准取到历史行。

**修复**：
- `api/flow.ts` 类型改 `string`（附后端口径注释）；`index.vue` 四处判定改 `=== '1'`
- `graphDirtySave.test.ts::def` 夹具改产出真实形状 `'1'/'0'`（旧 boolean 夹具固化错误类型）
- 新增 `isLatestContract.guard.test.ts` 静态守卫：三源对账（后端 entity String / 前端 string /
  消费端无裸 truthy），合成双向（3 坏形状逐条点名 + 源消失 fail-closed）

**变异实证**：把前端类型改回 boolean → 守卫立即红（`expected 'boolean' to be 'string'`），还原绿。

**四维度横查**：
- ① 同一判据副本：全前端 boolean 标志字段 11 处（aiConfig/totp/gen/rateLimit/uploadConfig 等）逐
  一核后端真实类型——totp/gen/rate_limit/aiConfig 后端均为 `bool`（serde 出 JSON boolean），
  只有 is_latest 后端是 String，唯一同族点。
- ② 同一入口：生成类型（正确）vs 手写类型（错误）两份副本，本次统一到 string。
- ③ 同一 UI 模式：designer 4 处消费点全部改严格比较，无遗漏。
- ④ 共享工具：`graphDirtySave.test.ts` 夹具同步真实形状。无其它消费方。

### AL-01 preflight deny-list 漏项（P3，部署预检假绿）

**取证链**：`deploy/scripts/preflight-check.sh:379` 的 JWT_SECRET 弱模式 grep 只有 6 项
（`changeme|change_me|test_|stepby_local_test_|example|password`），后端权威
`config/settings.rs::is_weak_secret/WEAK_PATTERNS` 有 8 项——漏 `please-set`、
`strong-random-key`。后果：运维用 `JWT_SECRET=please-set-xxxx`（≥32 字符）时预检报 OK、
后端启动直接拒绝，部署在预检之后炸（预检失去提前拦截意义）。

**修复**：
- 脚本 deny-list 补齐 2 项
- `run_selftest` 新增 F 段：从后端 settings.rs 的 WEAK_PATTERNS 数组提取字面量，逐项验证脚本
  判据行包含它（8 条双向判定）；判据源缺失响亮失败

**变异实证**：从脚本删 `please-set`/`strong-random-key` → F 段 2 条红，还原绿。

**四维度横查**：
- ① 同一事实副本：后端 WEAK_PATTERNS（唯一权威）+ 脚本 grep 模式（消费方）+ 脚本注释（历史说明）三处，F 段以权威源逐条对账消费方。
- ② 同一入口：仅 JWT_SECRET 预检一处用该清单（config_enc_key 走后端启动校验，无预检副本）。
- ③ 无 UI。④ 共享工具：preflight 的 `run_selftest` 为唯一自检出口，已纳入。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | run-gates.py 18 把 | PASS 18 / FAIL 0 / UNRUN 0（314s，`_b313_baseline.log`） |
| AK-01 守卫+夹具 | vitest `isLatestContract.guard.test.ts` + `graphDirtySave.test.ts` | 2 文件 10 测试 PASS |
| AL-01 自检 | `preflight-check.sh --selftest` | 57 条双向 PASS（含 F 段 8 条） |
| 类型/lint | check-vuetsc.mjs / eslint 变化面 4 文件 | 全 PASS |
| clippy/fmt/eol | 本轮无 Rust 生产码改动，前端改动 | 全绿 |

## 4 排除方向（确无问题、无需修）

- **AM 前端类型/运行时契约**：除 isLatest 外，候选点均有守卫或属 ts 严格模式已覆盖；无额外坐实项。
- **AK/AL 其余候选**：config_version 三处一致（代码缺省 1 / 模板 1 / 校验仅支持 1）；其它 boolean 字段后端确为 bool；端点路径/端口映射无漂移。

## 5 悬挂/提交

- 起点悬挂 23 枚零新增；vue 提交后新增 1 枚 lint-staged WIP `f00e146`（diff 仅 prettier 把一条长 expect 拆行、语义一致 ⇒ 内容已落地），归档包装 `6ecc1be`（旧 tip `f6cae95` + WIP 双父、tree=HEAD），基线 196→197 枚，终验 PASS 无新增。
- 提交序：stepby-vue `3fb521d`（AK-01 四文件）→ 根仓 `139cf23`（AL-01 脚本 + 台账 + CHANGELOG + gitlink）；三仓干净、gitlink 逐字符一致、无残留进程。
