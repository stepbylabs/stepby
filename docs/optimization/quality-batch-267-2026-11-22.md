# 质量优化台账 b267（2026-11-22，第40轮·全量触发轮）

## 1 起点与基线

- 起点：根仓 `f57a437` / stepby-axum `772dde6` / stepby-vue `eada57e`（b266 终态），三仓 tracked 干净、无 stash、悬挂 18 枚、无残留进程。
- 本轮性质：**第 40 个质量轮（全量触发轮，距 b257 第30轮全量恰好 10 轮）**——按「每十轮一次全量」规则跑全量。四路限时深审（三路 15 tool turns + 主审独立回码）+ 全量门禁/libtest/vitest 三套并行基线。
- 全量起点基线：
  - 全量 vitest（起点）：321 文件 / **2993 passed / 0 failed**（比 b257 断面 2988 增 5 例，无回归）。
  - 全量 libtest（起点）：**2477 passed / 7 failed / 1 ignored**（7 例均为 `共享态后端操作失败: timed out` 的 Redis 高并发争用——详见 §4 环境甄别）。
  - 全量门禁：见 §5（本批唯一代码改动为前端 ExcelImportDialog，门禁侧无 FAIL）。

## 2 四路深审与主审复核裁决

### 2.1 前端深审（fe267）：1 项坐实

上传/下载进度错误态（FileUpload/ImageUpload 在飞计数 + 失败项扣减）、表格全选语义（EP 当前页 selection，所见即所得）、表单联动重置（watch(open) reset + destroy-on-close）、keep-alive 刷新不覆盖未提交表单、通知已读乐观更新幂等+回滚、错误边界（ErrorBoundary + 全局 errorHandler）——均已有守卫，证伪。

**坐实**：`ExcelImportDialog` 部分成功结果被紧随 `on-success` 的 `on-change` 清空（详见 §3 F1）。

### 2.2 后端深审（be267）：0 立项

事务边界（批量导入单事务、撤权/outbox 在提交后）、批量部分成功语义（结构错误逐行回显不落库、有效行原子提交）、定时任务重叠（LOCK_TTL=超时×1.5 + lock_renew 心跳续期 + JobLockGuard Drop）、配置热更新 C.7（启动只读是文档化取舍）、缓存 DB 双写（先提交 DB 后删缓存 + cache-aside 自愈）、存储删除孤儿（shared_store/gc.rs 独立 GC + 失败留痕）——全部有守卫或属明确取舍，证伪。

### 2.3 门禁/部署深审（gate267）：0 立项

GATE_ENV/env_absence 归因四约束、`--only` 子串配对（本体+自检同源）、CI if/needs（无跳过门禁的 if）、Helm values↔模板双向 U/D/E/V、--gate/--selftest 退出码链路、文档写死派生数字（门禁数/N-claim/N-ref/基线/指标覆盖均有守卫）——逐项回码，全部证伪。

### 2.4 主审独立回码

合成复现坐实 F1：写临时探针测试模拟 EP use-handlers 的真实回调链（`onSuccess` → `nextTick(onChange, status='success')`），修复前红、修复后绿；回读 EP 源码 `node_modules/element-plus/es/components/upload/src/use-handlers.mjs:47-54` 确认回调顺序。

## 3 坐实修复与四维度横查

### F1（P1）Excel 导入部分成功结果被 on-change 回调清空

- **事实**：`ExcelImportDialog/index.vue` 的 `handleFileChange` 无条件清空 `successCount`/`errorList`。但 EP `use-handlers.mjs` 在上传成功时先设 `file.status='success'` + 调 `props.onSuccess`（我们的 `handleSuccess` 写入部分成功结果），再 `nextTick(props.onChange)` 把**同一个 success 文件**再回调一次 → `handleFileChange` 把刚写入的结果抹掉。用户可见：数据已入库、`emit('success')` 已刷新列表，但对话框里成功数、失败明细表、「勾选覆盖更新」引导整块消失（模板 `v-if="result"` 依赖这两个值），用户无法修正失败行、搞不清成没成。
- **方案对比**：① 在 handleSuccess 里 nextTick 后重设——竞态脆弱、多一处状态写入；② 引入额外标志位区分来源——多一个状态机、易再漏；③ **按 `file.status === 'ready'` 判定"用户新选文件"才清空**——ready 是 EP 文件选择生命周期的唯一状态，success/fail/uploading 都是同一次上传的回调，结果归 handleSuccess 管。选③。
- **四维度横查**：
  - ① 同一判据：全 src `on-change` 上传回调仅此组件有结果清空逻辑；其余组件 FileUpload/ImageUpload/Editor 虽用 `uploadViaRequest` 但无 successCount/errorList 结果块，无同族漏网。
  - ② 同一入口：`handleFileChange` 全仓唯一定义，调用方仅模板 `:on-change` 一处。
  - ③ 同一渲染分支：`errorList` 结果块在 src 另见于 monitor/observability（不同业务、无上传回调），非同族。
  - ④ 共享工具调用方：`uploadViaRequest` 四个调用方（Editor/ExcelImport/FileUpload/ImageUpload）逐一核对，其余三者不维护导入结果状态，无需连带。
- **验证**：临时探针红→绿坐实；正式回归测试写入 `importResult.test.ts`（6/6 PASS）；变异实证（回退为无条件清空）⇒ 仅 b267 新测试转红、其余 5 例仍绿，证明测试有牙齿且未误伤既有断言。临时探针文件已删除。

### D1（P2，预先存在，全量轮才暴露）b264 台账身份区含外项目名触发 cfgstruct FAIL

- **事实**：全量门禁起点唯一 FAIL 是 `cfgstruct`（路径↔内容同源审计）——`docs/optimization/quality-batch-264-2026-11-22.md` 的**开头第 3 条非空行**（正文身份区 = 前 5 行）含 `tongzi_secure_manager`（外项目名）。该判据刻意只看身份区（扫全文会把合法历史叙述误判，如 b233 台账第 110 行同名词在正文、不命中）。b264 只跑变化面未跑 cfgstruct ⇒ 潜伏至本全量轮。
- **方案对比**：① 放宽 cfgstruct 的 FOREIGN 表/窗口——削弱"整份正文装错文件"的核心判据，为一条台账污点改刀口不可取；② 把 b264 台账移出作用域——掩盖问题；③ **去掉身份区括号里的外项目名、保留语义（"检出的 cargo/rustc 属另一项目，不干预"）**——外项目具体名字对台账无任何信息价值，改后判据原样。选③。
- **四维度横查**：① 同一判据：FOREIGN 表 9 个特征串，全仓命中仅 b233（正文第 110 行，窗口外合法）与 b264（身份区，本处）；② 同一入口：cfgstruct `--gate` 与 `--selftest` 双向，修复后两者全绿；③ 不适用；④ 共享工具：config_structure_audit 的窗口/特征表未改，无调用方级联。
- **落地**：b264 台账 1 行；cfgstruct `--gate` EXIT=0，真树零 FINDING。

## 4 全量 libtest 7 例失败的环境甄别（非缺陷，不立项）

- **现象**：起点全量 libtest `2477 passed / 7 failed`，7 例全是 `integration_tests::*`，失败现场统一是 `共享态后端操作失败: timed out`（TOTP 状态查询/登录 fail-closed 返回 503），断言 `left: 503 / right: 200`。
- **甄别**：全量 474s 高并发 burst 下 Redis 共享态操作超时（fail-closed 按设计返回 503，是正确的保护行为而非逻辑错误）。按 b266 经验 ㉬「先看失败名单是否全 integration_tests::*」处理：启动的 stepby-redis 健康、PONG 正常；分 4 组隔离复跑全部转绿——clear_fields 3/3、common_handler 7/7、ai_config 8/8、common_search 2/2（共 20 例），确认环境争用非代码缺陷，不改代码。

## 5 验证（全量触发轮）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 全量 vitest（起点） | `node node_modules/vitest/vitest.mjs run` | 321 文件 / 2993 passed / 0 failed |
| 全量 vitest（修复后） | 同上 | 321 文件 / **2994 passed / 0 failed**（+1 新回归） |
| 全量 libtest（起点） | `cargo test -j4 --workspace --lib` | 2477 passed / 7 failed / 1 ignored（环境争用，§4 隔离复跑 20 例全绿） |
| 全量门禁（起点） | `run-gates.py --log _b267_baseline.json` | 108 PASS / 1 FAIL(cfgstruct) / 7 UNRUN（1182s） |
| 全量门禁（终点） | `run-gates.py --log _b267_final.json` | **110 PASS / 0 FAIL / 6 UNRUN**（645s；cfgstruct 修复转绿、docdelta 因有未提交 md 转 PASS） |
| F1 回归测试 | `vitest run importResult.test.ts` | 6/6 PASS |
| F1 变异实证 | 回退无条件清空 | 仅 b267 新测试转红，其余 5 例绿 |
| D1 cfgstruct 复验 | `config_structure_audit.py --gate` | EXIT=0，零 FINDING |
| 前端类型/ESLint | check-vuetsc / eslint（改动面） | 2/2 EXIT=0 |
| 悬挂 | `dangling_audit.py` | 18 枚 red=[] 无新增 |

6 UNRUN 全为环境类（actgate/perfthrottle 需浏览器、backendlog/operlog/endpcov/clickfail 需在线服务或时间窗），按 b254「证不了」非 FAIL。

## 6 终态与经验

- **改动面**：`stepby-vue/src/components/ExcelImportDialog/index.vue` + `importResult.test.ts` + b264 台账（身份区 1 行）+ 悬挂基线 JSON（登记 2 枚 lint-staged WIP）+ 本台账 + CHANGELOG + 工作日志；无新增门禁/脚本（门禁数 116 不变）。
- **悬挂**：提交 vue 时 husky 首轮 commitlint `subject-case` 拒绝大写开头 subject（backup `ba0dd2b`），改小写 subject 后成功（backup `b86655c`）；两枚 WIP 树哈希均 = HEAD `338fa9ffb3`（逐字节一致、内容全落地），按 b86 §12 带 disposition 登记入基线，audit 复验无新增。
- **经验**：
  - ㉭ 「组件回调链被 stub 截断」是测试假绿的隐蔽形态：b201 测试直接调 `handleSuccess` 并 stub 掉 `el-upload`，于是 EP 真实的 `onSuccess → nextTick(onChange)` 顺序从未被覆盖——守住了数据刷新却丢了结果展示。**测组件回调必须在真实库源码里核实回调顺序**，不能只测自己直接调用的那个函数。
  - ㉮ 全量 libtest 的 `integration_tests::*` 成片 `timed out` 且 fail-closed 返回 503，是高并发 Redis 争用特征而非逻辑回归：按 b266 ㉬ 分组隔离复跑（按模块前缀 filter）全绿即可定性，不为凑绿改代码或调阈值。
  - ㉯ 全量轮的价值再次实证：b264 台账身份区的外项目名只被全量 cfgstruct 抓出（变化面包不含 cfgstruct）。写台账时正文身份区（前 5 行）不要出现外项目特征串——哪怕只是括号里的环境说明。
