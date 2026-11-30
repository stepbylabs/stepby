# 质量批次 b415（2026-11-30）：调度链路「结局不可见」立案与修复

轮次类型：**变化面轮**（全量 libtest + 真机探针；全量门禁电池于开轮已跑一遍）

## 一、立案（真机取证）

| # | 症状 | 取证 | 根因 |
|---|------|------|------|
| 1 | `POST /monitor/job/run` 只回「已受理」：任务失败（目标未注册、任务体报错）时界面照样弹绿色「执行成功」 | 真机：向坏 target 任务发 run，得 200 +「操作成功」，而 `sys_job_log` 里是失败 | `run_once` 只知派发、不知结局；handler 无条件 `AjaxResult::success` |
| 2 | 创建侧可存下「永远失败」的任务行 | 真机：`PUT /monitor/job` 传 `noSuchTask.run` 创建得 200 | `guard_invoke_target` 只校验白名单语法，add/edit 都没查注册表存在性 |
| 3 | 改 locales YAML 不重编：增量构建后运行时仍是旧文案 | 改 YAML 后 `cargo build` 直接 Finished，二进制里 grep 不到新文案 | rust_i18n 内嵌 YAML，build.rs 没声明 `rerun-if-changed=locales` |
| 4 | TS 导出漏登记 | 门禁 tsexport FAIL：声明 88 / 实出 87 | `JobRunReportVo` 有 `#[ts(export)]` 但没进 `export_ts.rs` 根清单 |
| 5 | WS 重连无抖动 | `websocket.ts` 重连 delay 为纯指数（1s,2s,...30s 封顶） | 服务重启后全员同一拍扎堆重连（thundering herd） |
| 6 | 探针每次重写、经验不沉淀（用户质疑成立） | `_scratch/` 堆积 b410~b415 七份一次性脚本 | 无入库、可复用的真机探针工具 |

## 二、修法（全部真实现，无占位）

| 项 | 落点 |
|---|------|
| ① 结局回传 | 调度器新增 `run_once_observed` + `TaskRunReport`（结局经 oneshot 通道回调用方，busy/failed/not_run 三态枚举）；service `run_job_once` 带 70s 等待窗口（< 路由层 120s 止损）；失败结局以 4xx + 原因返回；新 VO `JobRunReportVo`（completed/message） |
| ② 创建侧闸 | `guard_invoke_target_exists` 3 处接线（定义 + add + edit）；运行期兜底：未注册 target 执行也如实回 400（点名「未找到调用目标」）而非静默 |
| ③ locales 重编 | build.rs 增加 `rerun-if-changed=locales`（含两个 yml 具名声明） |
| ④ 导出登记 | export_ts.rs 登记 `JobRunReportVo`；复跑审计 88/88 通过 |
| ⑤ 形状锁抓出 guard 绕闸 | 全量 libtest 抓出：`guard_invoke_target_exists` 用 `registry::get_task(`（取函数体=分派点语义）没过档位闸。修法：registry 新增 `has(target)`（只查名字不取函数），存在性校验语义上不是分派路径，形状锁恢复全绿 |
| ⑥ i18n 键父级错位 | 全量 libtest 抓出：`run_still_running` 落在 `msg.scheduler` 下而代码引用 `msg.job.*`（`every_i18n_key_literal`/`all_tr_keys_exist` 双判据同报）。修法：代码引用对齐 `msg.scheduler.*`（调度器文案族本就在该子树） |
| WS 抖动 | 退避基值 + `0~1s` 随机抖动；测试桩 `Math.random` 双向断言（拆掉抖动在 advance 1000ms 处变红） |
| 探针沉淀 | 新 `scripts/realtime_probe.py`（入库）：`job`（16 判据：创建闸/执行结局/翻译文案/日志同源/坏 target 回 400）与 `fuzz`（5 判据：边界无 5xx）子命令，共享 login/check 框架，按 b410~b414 探针踩坑加固（登录失败即 FATAL、LIKE 误匹配、页长语义） |

前端消费：`handleRun` 改为按结局分弹窗——`completed=false` → 警告级「以任务日志为准」；成功 → 直接展示与服务端 job_log 同源的真实说明（含耗时）；失败 4xx 由 request 层统一弹错。`runJob` 类型接上生成的 `JobRunReportVo`。

## 三、候选排除（扫描后证伪，无缺陷）

| 候选 | 结论 |
|------|------|
| 消息待重试无自动执行器 | **不成立**：`msg_retry_job` 55s 周期已在调度器注册，认领并发保护齐备（b129/b130/b157 打磨过） |
| 导出截断头前端未消费 | **不成立**：`auditChange.ts` 拦截器已解析 `X-Export-Truncated` 并弹三语提示 |

## 四、验证

| 项 | 结果 |
|---|------|
| 真机探针 `job`+`fuzz` | **21 判据全 PASS / FAIL=0**（含新加「成功消息已翻译（不是原始 key）」——这条抓到过 YAML 嵌套被改坏的真缺陷） |
| 全量 libtest（**最终字节**） | **2916 passed / 0 failed / 1 ignored**（363.89s；较上轮 2913：+3 新判据）。首轮跑出 3 失败，全为既有判据当场抓出新改造缺陷（见二⑤⑥），修复后复跑全绿 |
| vue vitest（变化面） | websocket 25/25 + monitor/job 3 文件 19/19，`vue-tsc --noEmit` 无错误，eslint 干净 |
| 开轮全量电池 | PASS 119 / FAIL 1（tsexport，④ 已修）/ UNRUN 7（需在线服务或提交前判据）；eolsynth/eolcheck 本轮 PASS |
| ts-rs 导出审计 | 88/88 逐字比对通过 |

## 五、落地与收口

| 仓 | 提交 |
|---|------|
| stepby-axum | `09bded5` fix(scheduler,b415)：结局回传 + 存在性闸 + registry::has + locales 重编触发 |
| stepby-vue | `3f47dee` feat(monitor)：执行一次按结局分弹窗；`c43df85` fix(ws)：重连抖动 |
| 根仓 | `b30c3a7` 探针入库+台账；`abdfd47` submodule bump + 悬挂基线 |

- lint-staged 留下 2 枚 WIP（95d7ee2/157d5c3）：树哈希尺取证（tree=35eab4b = c43df85 整树，diff 空输出）→ 归档包装 `10e9326d` 并入 `refs/archive/lint-staged-backups` → dispositions 逐枚证据 → 基线更新。
- 悬挂复审：**无新增**（vue 存量 23 枚均在基线内）。
- 三仓工作树干净；无残留服务进程。

## 六、挂账

无。

## 七、过程插曲（判据有效性记录）

- 提交台账定稿时 `docdelta` 报 R1 红：「## 五、挂账」标题在本轮编辑中被改名为「## 六、挂账」（原「无」内容未丢）。红是**真实报警**，但我的调用管道 `docdelta | tail -1` 把非零退出码吞成了 tail 的 0 ⇒ 闸被绕过、提交照常执行。判据本体无缺陷，**缺陷在调用方式**：判据脚本的退出码不得经管道取尾，须用 `rc=$?` 直取。此处补记交代被改名标题，内容零丢失。

