# 质量批次 b507 — 时间解析入口统一与字典/路径工具口径收敛

- 日期：2026-12-16
- 起点：根 `15e61e4` / 前端 `fe204d1` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享工具层（时间解析、字典选行、路径规范化、时区墙钟）口径统一；后端零改动

## 1. 扫描取证

b506 收口页面级 query 读取后，本轮转向页面共用工具层，重点检查 `utils/stepby.ts`、
`utils/index.ts` 与 `utils/zonedWallclock.test.ts` 覆盖的解析/选择/规范化函数：

| 扫描面                                       | 结果                                                                                       | 判定                                                                                                  |
| -------------------------------------------- | ------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------- |
| `parseTime` 字符串分支                       | 仅用 `/\.[\d]{3}/` 去掉 3 位毫秒；1/2/6/9 位小数秒保留残片                               | 6 位小数秒（PostgreSQL/chrono 常见）解析为 Invalid，时间列静默空白                                    |
| `parseTime` 时区分支                         | 只认大写 `T`；空格 + `Z` 落入本地分支被替换 `-` 为 `/`；带偏移空格串同样被破坏             | 绝对时刻与本地串混淆，且首尾空白导致 `Z` 判定失效                                                     |
| `formatDate` / `formatTime`                  | 各自维护一份 `includes('T')` + 补 `Z` 逻辑；`formatTime` 非 T 串直接 `+time`               | 与 `parseTime` 三套口径漂移；`formatTime('2026-10-14 08:00:00', pattern)` 返回空串                     |
| `formatZonedWallclock`                       | 判定只写 `includes('T')` 或偏移后缀正则，不含空格 + `Z`；输入未 trim                      | `2026-12-03 19:00:00Z` 被当成调度时区墙钟而非绝对时刻                                                 |
| `selectDictLabel` / `selectDictLabels`       | 均未判 `null`，运行期回落成 `'null'`；多值版未走 `pickDictRow`，重复 `dict_value` 输出多份 | 与 b445/b446 收口的单值/tag 选行规则不一致；空串分隔符按字符拆分后 `substring` 截尾                     |
| `getNormalPath`                              | `replace('//', '/')` 只替换首个、尾斜杠只删一个                                            | 多段连续斜杠与多尾斜杠路径未归一化                                                                    |

后端 `common/datetime.rs` 的自定义序列化固定输出秒级 `YYYY-MM-DDTHH:MM:SSZ`，不会产生小数秒，
本轮无需改后端；前端仍需兼容外部/数据库 6 位微秒与任意小数秒输入。

## 2. 缺陷取证

先补判据再跑修复前基线：`npx vitest run` 4 个测试文件得到 **8 failed / 126 passed**，逐条复现：

1. `parseTime('2024-01-01T12:30:45.123456Z')`、带偏移/空白/小写 `t` 均返回 `null`（时间格空白）。
2. `formatDate(1704067200)` 输出 `1970-01-21 01:21:07` 而不是 `2024`（10 位秒级戳被当毫秒）。
3. `formatTime('2026-10-14 08:00:00', '{y}-{m}-{d}')` 返回 `''`（空格本地串无法解析）。
4. `selectDictLabel(datas, null)` 返回 `'null'`；`selectDictLabels(datas, null)` 同形。
5. 重复 `dict_value` 两行时 `selectDictLabels` 输出 `'正常(旧行),正常'`，与 `selectDictLabel`/
   `selectDictTagType` 只取信息更全那一行不一致。
6. `getNormalPath('/system//user///list//')` 返回 `'/system/user///list/'`，未折叠完。

## 3. 方案比较

| 方案                                                              | 做法                                         | 结论                                                                 |
| ----------------------------------------------------------------- | -------------------------------------------- | -------------------------------------------------------------------- |
| A. 只把 `{3}` 改成 `+` 继续各写一份                               | 三处解析分别修补                             | 不采用：口径继续漂移，空格/小写/偏移仍需三处同步                     |
| B. 新增 `parseDateInput` 作为唯一解析入口，`parseTime`/`formatDate`/`formatTime` 共用 | 一行时间串只解析一次                         | **采用**：行为一致、测试面集中，修一处三处受益                       |
| C. 直接把原始串交给 `new Date`                                    | 不再预处理                                   | 不采用：空格本地串、小写 `t`、无冒号偏移在跨引擎不稳定               |
| D. `selectDictLabels` 复用 `pickDictRow` 并补 `null`/空分隔符边界 | 与单值/tag 同尺                              | **采用**：同 `dict_value` 多行时三函数选同一行                       |
| E. 删除全仓无调用的 `selectDictLabels`                            | 减少死代码                                   | 不采用：公共工具被单测与外部引用，保留 API 并修正语义更稳             |
| F. `getNormalPath` 全局折叠连续斜杠并去全部尾斜杠                 | `/\/{2,}/g` + `/\/+$/`                       | **采用**：覆盖多段连续/多尾斜杠，单斜杠与根路径语义不变               |
| G. `formatZonedWallclock` 复用绝对时刻判定                        | 复用 `isIsoDateTimeText` 并 trim             | **采用**：含 `Z` 的绝对时刻不再误当墙钟                               |

## 4. 落地

### F1 `utils/stepby.ts`：新增 `parseDateInput` 统一解析入口

- 支持 `Date`、数字/纯数字串（10 位按秒）、任意位数小数秒（1/2/3/6/9 位统一去掉）、首尾空白、
  小写 `t` / `z`、空格 + `Z`、`+0800` 无冒号偏移、空格本地串；非法输入统一返回 `null`。
- `parseTime` 保留原有 `!time` 边界（`parseTime(0)` 仍为 `null`）后委托 `parseDateInput`。

### F2 `utils/index.ts`：`formatDate` / `formatTime` 共用入口

- `formatDate` 改用 `parseDateInput`：10 位秒级时间戳与 `parseTime` 同口径，小数秒/时区一致。
- `formatTime` 改用 `parseDateInput`：空格分隔本地串与长小数秒 ISO 串不再返回空串，非法值仍返回空串。

### F3 `utils/stepby.ts`：字典选行与路径规范化

- `selectDictLabel` / `selectDictLabels` 的 `value` 类型补 `null` 并在入口返回空串；`selectDictTagType`
  虽已有运行期 `null` 守卫，类型签名同步补 `null`，消除调用方不必要的强转。
- `selectDictLabels` 改为逐 token 调 `pickDictRow`，删除 `Object.keys().some()` 全表扫描与
  `join().substring(0, len - 1)` 截尾；空分隔符回退默认逗号。

### F4 `utils/stepby.ts`：`formatZonedWallclock` 与 `getNormalPath`

- `formatZonedWallclock` 先 trim，再用共享 `isIsoDateTimeText`（含 `T`/`t`/`Z`/偏移）决定是否交给
  `parseTime`；纯墙钟仍按指定 IANA 时区输出原面值。
- `getNormalPath` 用 `/\/{2,}/g` 折叠全部连续斜杠、`/\/+$/` 去掉所有尾斜杠。

### F5 判据

- `stepby.time.test.ts`：1/6/9 位小数秒、偏移/空白/小写 `t`、空格本地串小数秒、空格 + `Z`。
- `stepby.dictTree.test.ts`：`selectDictLabel(null)`、`selectDictLabels(null / 空分隔符 / 重复值行)`。
- `stepby.test.ts`：多段连续斜杠与多尾斜杠归一化。
- `index.test.ts`：`formatDate` 10 位秒级戳与小数秒 ISO；`formatTime` 空格本地串与长小数秒 ISO。
- `zonedWallclock.test.ts`：空格 + `Z`、长小数秒绝对时刻走 `parseTime`。

## 5. 验证

| 命令                                        | 结果                                                                                                                                                                         |
| ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 修复前基线（4 文件）                        | **8 failed / 126 passed**（逐条命中 §2 缺陷）                                                                                                                               |
| 核心判据                                    | **6 files / 157 tests passed**（stepby.time 45、stepby.dictTree 29、stepby.test 32、index 28、zonedWallclock 8、selectDictTagType 15）                                  |
| 影响面（变化链路 + 相关守卫）               | **11 files / 212 tests passed**；字典选行守卫扩展 **6 files / 30 tests passed**，合计 **17 files / 242 tests passed**                                                         |
| 定向 `vue-tsc`（8 个纯 TS 文件）            | PASS（临时 tsconfig 仅纳入改动文件与判据文件，跑完已删除）                                                                                                                    |
| `npx prettier --check`（8 个改动文件）      | PASS                                                                                                                                                                         |
| `npx eslint --max-warnings=0`（8 文件）     | 0 errors / 0 warnings                                                                                                                                                        |
| `npx vite build`                            | PASS；**3676 modules transformed**，27.40s                                                                                                                                   |
| `node scripts/check-perf-budget.mjs`        | PASS：首屏 JS 437.5/480KB、首屏 CSS 36.6/40KB、全部 JS 1907.3/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0           |
| 文档门禁                                    | 写文档后 `python scripts\run-gates.py --only doc` 与手工守卫复跑，结果记录在 §5 与 §8                                                                                        |
| `npm run typecheck`                         | 整仓 `vue-tsc` 在当前 Windows 会话仍沿用 b505/b506 已复现的 OOM 环境限制；本轮所有改动均为纯 TS，定向 `vue-tsc` PASS                                                        |
| 后端                                        | 零改动（`459c3ac` 不变）                                                                                                                                                     |

## 6. 同类横向检索

| 维度             | 检索键                                                                 | 命中与判定                                                                                                   |
| ---------------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| 重复时区判定     | `includes('T')` / `endsWith('Z')` / `+ 'Z'`                            | 修复后生产代码 0 命中，三处统一收敛到 `parseDateInput` / `isIsoDateTimeText`                                 |
| 手写毫秒裁剪     | `\.\d{3}` / `.[\d]{3}`                                                  | 修复后 0 命中，仅 `parseDateInput` 使用 `/\.\d+/`                                                              |
| 路径双斜杠规范化 | `replace('//', '/')`                                                   | 仅 `getNormalPath` 一处，已改为全局折叠 + 全尾删除                                                           |
| 字典选行口径     | `pickDictRow` / `selectDictLabel` / `selectDictTagType`                | 单值、tag、多值均已走 `pickDictRow`；`dictRowSelection.guard` 等 6 文件 30 tests 全绿                         |
| 时区墙钟/页面接线 | `utils/zonedWallclock.test.ts` 模板接线反查                               | 模板 `nextValidTime` 必须走 `formatZonedWallclock()` 且传时区，8 tests 全绿                                   |
| 后端时间序列化   | `common/datetime.rs` 自定义 `serialize`                                | 固定 `%Y-%m-%dT%H:%M:%S` 无小数秒，无需后端改动；前端兼容外部 6 位小数秒                                      |

## 7. 已知边界

- 本轮按约定只跑变化面与影响面，不执行全量测试；全量周期按“每十轮一次”执行。
- `parseTime` 格式化占位符只到秒，`parseDateInput` 对输入统一丢弃小数秒；若未来需要毫秒展示，
  需扩展占位符并改为保留毫秒，不在本轮范围。
- `formatDate` 对纯数字短串（如 `20240101`）现在按毫秒时间戳解释，与 `parseTime` 同口径；
  生产代码未传入该形态的紧凑日期串。
- `formatTime` 在生产代码中无调用点，但作为 `@/utils` 公共导出与判据对象本轮一并收敛。
- `selectDictLabels` 全仓无调用点（`main.ts` 注释已记录），保留导出并修正选行/空值/分隔符语义。
- 未做真机人工验收；本轮改动均为纯 TS 工具函数，由单测、静态守卫与构建覆盖。
- 整仓 `vue-tsc` 在当前 Windows 会话 OOM 属 b505 已复现的环境限制，非本轮类型改动。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`a43dba5 fix(frontend,b507): unify date parsing and dictionary/path utilities`。
- 根仓提交：本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json`。
- 后端零改动，`459c3ac` 保持不变，工作树 clean。
- 悬挂提交：提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `9075ca1`（树 `b0d8620` 与最终提交
  `a43dba5` 逐字节相同）；已用归档 wrapper `ff41b33`（树同 HEAD，父提交为旧 wrapper `a79716c`
  与 `9075ca1`）接回 `refs/archive/lint-staged-backups`，并在 baseline `dispositions` 登记证据。
  最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；
  归档引用逐枚覆盖 **330 枚**；无新增不可达提交，审计绿灯。
- graphify：提交后 `graphify update .` 增量重提取 **22/2692** 个扫描文件，重建结果
  **44472 nodes / 93308 edges / 1654 communities**（b506 为 44451 / 93232 / 1664）；
  460 个已保存标签、1654 个社区，274 个按 hub 重命名；warning 仍是 2 个 `.sql` 缺
  `tree_sitter_sql`，另有 4 个无符号测试文件提示；`graphify-out/graph.json` 49,283,628 bytes，
  产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/stepby.ts`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/stepby.time.test.ts`
- 修改：`stepby-vue/src/utils/stepby.dictTree.test.ts`
- 修改：`stepby-vue/src/utils/stepby.test.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`
- 修改：`stepby-vue/src/utils/zonedWallclock.test.ts`
- 修改：`stepby-vue/src/utils/selectDictTagType.test.ts`
- 新增：`docs/optimization/quality-batch-507-2026-12-16.md`
- 修改：`CHANGELOG.md`