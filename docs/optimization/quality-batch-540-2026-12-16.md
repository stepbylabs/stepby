# 质量批次 b540 — Windows 网络共享磁盘余量匹配、容量单位与前端工具边界修复

- 日期：2026-12-16
- 起点：根 `8df7bbc2d183ab6029d922046c6cd3aae542bfc3` / 后端 `188e3353d6e86a0290d9976a5cfc02f70ec120a8` / 前端 `2a8072cddac1d114acb6f4dbe59943eb139e94b7`（三仓 clean）
- 性质：Windows verbatim UNC 路径归一遗漏 `\\?\UNC\`，网络共享备份目录的磁盘余量匹配会静默 fail-open；容量格式化在 TB 封顶，大容量读数不可读；Cron 预览对 5 年窗口外的显式年份误报无触发；数组字典标签在自定义分隔符下被拼成未知 token；错峰动效对负值/非有限输入产出负延迟或 NaN。P1 可靠性、P2 正确性/UX

## 1. 扫描取证

本轮扫描后端 `common/`、`utils/`、`service/`、`handler/` 与前端 `utils/`、`composables/`，逐模块复核小工具与边界函数，重点检查 Windows 路径归一、容量单位表、时间/表达式预览、字典与数组入参、动效参数清洗：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `common/disk_space.rs::mount_key` | 先统一分隔符后仅剥离 `\\?\`；`Path::canonicalize` 在 Windows 上对 UNC 路径返回 `\\?\UNC\Server\Share`，剥离后留下 `UNC\Server\Share`，与 sysinfo 的 `\\server\share` 挂载点前缀不匹配 | 确认真实缺陷（P1 可靠性）：网络共享备份目录余量检查静默 fail-open |
| `common/disk_space.rs::human_bytes` 与前端 `utils/index.ts::formatFileSize` | 后端单位表仅到 TB、前端也仅到 TB；PB/EB 级容量被显示为超大 TB 数值（如 `u64::MAX` 显示 `16777216.0 TB`） | 确认真实缺陷（P2 UX）：大容量监控与备份余量文案不可读，且注释声称两端同口径 |
| `utils/cronPreview.ts::nextFireTimes` | 预览循环固定 `endYear = startYear + 5`；7 字段表达式显式指定 5 年后的年份（如 2032）时返回空数组，误报无触发 | 确认真实缺陷（P2 正确性）：合法计划被预览层错误判为未来无触发 |
| `utils/stepby.ts::selectDictLabels` | 数组入参先 `join(',')`，再按 `separator` 切分；数组配自定义分隔符 `-` 时变成单个 `'1,2'` token 查不到字典而原样回显 | 确认真实缺陷（P2 正确性）：文档声明支持的数组入参与自定义分隔符组合失效 |
| `composables/useMotion.ts::staggerChildren` | `Math.min(index * base, maxDelay)` 未清洗输入；负索引/负步长产出负 `transition.delay`，`NaN` 污染整份动效配置 | 确认真实缺陷（P2 可靠性/UX）：异常参数下动画从中间态起播或配置失效 |
| 其余已复核模块（后端 `atomic_write`、`shutdown`、`alive`、`http_status`、`page`、`url_check`、`ssrf`、`dataset_scope`、`dataset_sql`、`fold_scan`、`write_guard`、`sql_funcs`、`soft_delete_key`、`soft_delete_policy`、`outbound_error_body`、`breaker`、`db_error`、`tenant`、`redact`、`audit_snapshot`、`order_num`、`yn_status`、`perm_format`、`query_norm`、`text_limit`、`sort`、`clear_fields`、`webhook`、`image`、`datetime`、`batch_ids`、`risk_control`、`log_file`，前端 `validate`、`auth`、`clipboard`、`confirm`、`sessionToken`、`crossTab`、`crossTabHandlers`、`wsSessionEvents`、`reloginHandler`、`requestError`、`apiError`、`retryAfter`、`webStorage`、`queryUrl`、`paging`、`tableColumnPersist`、`sessionExpiry`、`progress`、`persistResult`、`recordingCommandScope`、`saveHttpBlob`、`reportBoard`、`recyclePolicy`、`uploadRequest`、`webauthn`、`faviconBadge`、`recentViews`、`menuFavorites`、`visibilityPause`、`visiblePolling`、`sessionTimeout`、`motion` 等） | 未发现与上述同等强度且可复现的真实缺陷；`useVisibilityPause` 初始隐藏无回调不影响唯一消费者 `useVisiblePolling`（其 `shouldPoll` 直接检查 `document.hidden`），`selectDictLabels` 生产调用已移除仅保留导出与测试 | 不扩大修改面 |

## 2. 缺陷取证

- UNC 余量匹配 fail-open：`free_bytes_for` 先用 `abs.canonicalize()` 得到 `\\?\UNC\Server\Share\backups`，`mount_key` 仅剥离 `\\?\` 后得到 `UNC\Server\Share\backups`；sysinfo 挂载点是 `\\Server\Share`，`starts_with` 永远为假 ⇒ `pick_most_specific_mount` 返回 `None` ⇒ 磁盘余量闸放行。与 b420 修复的盘符 verbatim 前缀属同一类 Windows 路径归一缺口。
- 容量单位截断：`human_bytes(u64::MAX)` 在 TB 停止换算输出 `16777216.0 TB`；前端 `formatFileSize(1024 ** 5)` 输出 `1024 TB`，`1024 ** 7` 输出 `1048576 TB`；后端注释写明与前端同口径，但两端单位表都止于 TB。
- Cron 预览窗口误报：`nextFireTimes('0 0 0 1 1 * 2032', 2, new Date(2026, ...))` 固定扫描至 2031 年，返回 `[]`；表达式语法合法且 2032-01-01 真实触发，用户会误以为计划无效。
- 数组字典标签失效：`selectDictLabels(datas, ['1','2'], '-')` 先将数组拼成 `'1,2'`，再按 `-` 切分仍是一个 token `'1,2'`，字典未命中后原样返回 `"1,2"`，而单值路径 `'1-2'` 返回 `"A-B"`；同一函数对数组与字符串的语义随分隔符分叉。
- 错峰动效异常参数：`staggerChildren(-3)` 产出 `delay: -150`，`staggerChildren(Number.NaN)` 产出 `delay: NaN`；负延迟会让 CSS 过渡从中间进度开始，NaN 会让浏览器丢弃该过渡配置。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅在 `mount_key` 剥离 `\\?\` 后把 `UNC\` 改写成 `\\`（采用） | 先识别 `\\?\UNC\` 与 `\\?\unc\`，将正文 `Server\Share` 还原为 `\\Server\Share`；盘符 verbatim 保持既有剥离逻辑；Windows 下继续统一小写 | **采用**：覆盖 canonicalize 真实输出，保留既有盘符与正斜杠归一；配合新增 Windows 单测钉住 UNC 与盘符双向不回归 |
| B. 放弃 canonicalize 直接用原始绝对路径匹配 | `free_bytes_for` 不再 canonicalize | 不采用：会失去 `..` 统一与相对路径规范化，容器 bind mount 与符号链接场景匹配退化 |
| C. 在 `pick_most_specific_mount` 内做多形态候选匹配 | 同时保留原 key 与 UNC 变体尝试 | 不采用：把路径语法归一散落到比较器，且每条挂载点都需重复尝试；在 `mount_key` 单点收敛更清晰 |
| D. 容量单位仅前端扩展到 PB/EB | 只改前端 `formatFileSize` | 不采用：后端拒绝文案仍输出超大 TB，且注释声明两端同口径；应两端同步扩展单位表到 EB |
| E. 两端单位表扩展到 PB/EB（采用） | 后端 `UNITS` 与前端 `sizes` 都改为 `B..EB` 七档；超过 EB 继续以 EB 显示；补 PB/EB/极大值测试 | **采用**：不改变 EB 以下任何既有输出，修正 PB/EB 级可读性并保持两端同口径 |
| F. Cron 预览固定窗口直接放宽到 100 年 | 只把 5 年改为 100 年 | 不采用：仍无法覆盖 2999 等合法显式年份，且无年份限制时白白增加扫描范围 |
| G. 显式年份时延伸窗口并按年跳过非匹配年份（采用） | `nextSelectedYear` 取不早于起始年的最近显式年份，`endYear = max(startYear + 5, nextSelectedYear + 1)`；循环中当前年不在 `years` 时直接跳到下一年 1 月 1 日 | **采用**：2032/2999 等显式年份可正确预览，跨多年时不按天空转；无年份或年份在 5 年内时扫描范围与旧实现一致 |
| H. 数组字典标签先转字符串再按分隔符切分 | 数组也 `join` 成字符串后切分 | 不采用：元素本身含分隔符时仍会被二次拆分，且自定义分隔符组合仍错 |
| I. 数组按元素直接取值，字符串才按分隔符拆分（采用） | 数组分支 `map(String)` 生成 token 列表，非数组分支保留 `split(separator)`；输出用同一分隔符连接；补数组加自定义分隔符用例 | **采用**：数组元素不经过 join 往返，字符串既有语义与未命中回显保持不变 |
| J. 动效仅在调用点保证非负索引 | 不改 composable | 不采用：多处消费且参数可来自动态列表/外部配置，应在单一工厂函数内清洗 |
| K. 工厂内统一清洗索引、步长与上限（采用） | 非有限/负索引归 0；非有限步长/上限回落默认 50/500；负步长/负上限归 0；补负值、NaN、非法上限断言 | **采用**：输出延迟恒为有限非负数，既有默认行为与边界（等于上限）不变 |

## 4. 落地

### F1 Windows verbatim UNC 挂载点归一与容量单位扩展（`common/disk_space.rs`）

- `mount_key` 先处理 `\\?\UNC\` / `\\?\unc\` 前缀并还原为 `\\server\share`，再走原有 `\\?\` 盘符剥离、分隔符统一与 Windows 小写归一；doc 注释补充 UNC 原因说明。
- `human_bytes` 单位表由 5 档扩展为 7 档 `B/KB/MB/GB/TB/PB/EB`，超过 EB 保持在 EB 档显示。
- 新增 `#[cfg(windows)] mount_key_normalizes_windows_verbatim_unc_paths` 验证 `\\?\UNC\Server\Share\backups` 归一为 `\\server\share\backups`、与 `\\server\share` 挂载点前缀匹配，并对照盘符 verbatim 与正斜杠路径不回归；扩展 `human_bytes_is_readable` 增加 TB/PB/EB/`u64::MAX` 断言。

### F2 Cron 预览显式年份窗口延伸与整年跳过（`utils/cronPreview.ts`）

- 起始年单独记为 `startYear`；`nextSelectedYear` 从已排序的 `years` 中找不早于起始年的最近年份；`endYear` 取 `max(startYear + 5, nextSelectedYear + 1)`，未显式限制年份或年份在 5 年内时与旧窗口一致。
- 日期循环改为显式推进：当前年不在 `years` 时直接跳到 `new Date(y + 1, 0, 1)`（整年跳过），其余每个不匹配日期分支与正常日尾统一 `d.setDate(d.getDate() + 1)`，避免 continue 漏推进或重复推进。
- `cronPreview.test.ts` 新增用例覆盖 2032 年单次触发、2032-02-29 闰日、5 年内 2027 年既有行为对照。

### F3 数组字典标签不再 join 后按分隔符二次切分（`utils/stepby.ts`）

- `selectDictLabels` 先归一 `currentSeparator`（`undefined`/空串仍回退 `,`）；数组入参直接 `map` 成 token（`null`/`undefined` 归一为空串），非数组仍按 `currentSeparator` 拆分；查表、未命中回显与连接逻辑保持原样。
- `stepby.dictTree.test.ts` 新增数组配 `-`、`|` 以及部分命中用例，断言 `['1','2']` 配 `-` 返回 `A-B`、未命中项保留原值。

### F4 错峰动效延迟参数清洗（`composables/useMotion.ts`）

- `staggerChildren` 输入归一：索引非有限取 0、负数取 0 并向下取整；步长非有限回落默认 50、负值取 0；最大延迟非有限回落默认 500、负值取 0；`delay = Math.min(safeIndex * safeBase, safeMaxDelay)`。
- `useMotion.test.ts` 新增负索引、负步长、NaN 索引、NaN 步长、NaN 上限五条断言，原有默认/自定义/边界断言保持通过。

### F5 前端容量单位表与后端对齐（`utils/index.ts`）

- `formatFileSize` 的 `sizes` 由 5 档扩展为 `B..EB` 七档，单位下标上限随表长度自动延伸；`< 1` 字节与非法值处理保持不变。
- `index.test.ts` 将 `1024 ** 5` 从“非 undefined”收紧为精确 `1 PB`，并增加 `1024 ** 6` 为 `1 EB`、`1024 ** 7` 为 `1024 EB` 的封顶断言。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `common::disk_space::tests` | 9 passed，0 failed（含 1 条新增 Windows UNC 用例与扩展的容量断言） |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 前端变化面测试 `cronPreview.test.ts`、`stepby.dictTree.test.ts`、`useMotion.test.ts`、`index.test.ts` | 4 文件 88 tests passed（cronPreview 13、stepby.dictTree 30、useMotion 15、index 30） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（eslint `.` `--max-warnings=0`） | EXIT=0 |
| 前端改动文件 `prettier --check` | EXIT=0，All matched files use Prettier code style |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| Windows verbatim 路径前缀 | `strip_prefix` 与 `\\\\?\\`、`verbatim` 全仓检索 | 仅 `common/disk_space.rs::mount_key` 做挂载点比较键归一；`common/redact.rs` 的 verbatim 路径仅用于日志脱敏正则，`sys_backup_service.rs` 的 verbatim 字符串为展示路径脱敏测试夹具，均不做前缀匹配；无第二处挂载点匹配实现 |
| 容量单位表 | `human_bytes`、`UNITS`、`formatFileSize`、`sizes = ['B'` 全仓检索 | 后端仅 `disk_space.rs::human_bytes` 一处字节格式化；前端已由 b233 收敛到 `utils/index.ts::formatFileSize` 单一实现，6 个监控/备份消费点全部复用该函数，两端同步扩展后口径一致；未发现第三份单位表 |
| 显式年份 Cron 预览 | `nextFireTimes`、`endYear`、`years.includes`、`cronPreview` 全仓检索 | 前端预览唯一实现在 `cronPreview.ts`；后端 `common/cron_compat.rs` 与 croner 负责真实调度，只做 Quartz 周字段归一，不维护 5 年预览窗口；`views/monitor/job/index.vue` 的预览调用复用本函数，修复自动生效 |
| 字典多选回显 | `selectDictLabels`、`pickDictRow`、`selectDictTagType` 全仓检索 | `selectDictLabel` / `selectDictTagType` 为单值路径不涉及数组与分隔符；`selectDictLabels` 唯一数组+分隔符实现已修复；`main.ts` 已标注该函数无全局调用，仅保留导出与测试，不影响其它字典组件 |
| 错峰动效延迟 | `staggerChildren`、`transition:.*delay` 全仓检索 | `useMotion.ts::staggerChildren` 是唯一错峰延迟工厂；各页面 `StatCards` 等直接消费返回值，工厂内清洗覆盖全部调用点；未发现其它手写 `index * base` 延迟计算 |
| 显式隐藏/其它边界工具 | `Math.min(index *`、`Number.isFinite`、`Math.max(0` 复核 | 现有 `progress`、`retryAfter`、`useNetworkStatus`、`paging` 等已有单独清洗；本轮只修确认缺陷，未扩大改动面 |

## 7. 已知边界

- `mount_key` 的 UNC 前缀匹配依赖 sysinfo 在目标平台能列出对应网络挂载；若系统未暴露该挂载点，`free_bytes_for` 仍按设计 fail-open 并保留既有告警，本轮修复的是“挂载点存在但因前缀不匹配而永远选不中”的确定性缺口。
- `mount_key` 仅处理 canonicalize 输出的 `UNC` 正文大小写形态；Windows 网络映射盘（如 `Z:\`）仍按盘符路径匹配，不额外解析网络共享的真实 UNC。
- 容量单位表扩展到 EB 后，超过 `u64::MAX` 的前端 JS 安全整数或超大字符串仍由既有数值解析与封顶规则处理；本轮不改变非法值、负值、空串返回 `—` 的语义。
- Cron 预览在显式年份跨越极大范围且表达式永不触发时仍会逐日检查所选年份（非匹配年份整年跳过），与后端真实调度语义一致但属于纯前端预览计算；5 年窗口外仅延伸至最近一个显式年份，不改变无年份限制表达式的 5 年窗口。
- `selectDictLabels` 的数组元素类型按签名限定为字符串或数字；运行时 `null`/`undefined` 元素归一为空 token 并保留未命中回显，不扩展支持嵌套对象。
- `staggerChildren` 的非法步长/上限回落默认值而不是 0，避免调用方传入 `NaN` 时整份过渡退化为无延迟；负值按 0 处理，延迟始终不超过清洗后的上限。

## 8. 提交、悬挂提交与 graphify

- 三仓代码/文档首次提交已完成：
  - 后端 `4c373fcf81891d5740450aaed496adced4f04146` `fix(backend,b540): normalize verbatim UNC mount keys and extend capacity units`（1 文件 +35/−2，树 `ed3d697e08363b8fbd8b0ac5fd9365baaeb1af16`）。
  - 前端 `080cd81aeac52b29a15f3e7e178ef98e0327f9a0` `fix(frontend,b540): extend cron year preview, dict labels, motion delay and size units`（8 文件 +77/−21，树 `72e3fe2bc7660c75dec1204176b72f2ae04158c7`）。
  - 根仓 `201c90224c565a15637aa0f0d3176762c56df265` `fix(b540): normalize UNC disk headroom, capacity units and frontend tool boundaries`（4 文件 +146/−2，树 `9d4e2f17c2b02f48e6bb62c7a05309a1bd245eb7`），含本台账、`CHANGELOG.md` 与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b540_docgate1.log`：**6 PASS / 0 FAIL / 1 UNRUN（共 7，120s）**；docgate 109.2s PASS（`cargo doc` 在 `RUSTDOCFLAGS=-D warnings` 下零告警）、dupdoc 1.0s PASS、docdeltasynth 7.8s PASS、metricsdoc 0.7s PASS、docnumsynth 1.3s PASS、docnum 0.2s PASS；docdelta 0.2s UNRUN 因首次提交后本轮无未提交 `.md` 差异（其采集面要求提交前差异，已在收尾门禁复跑覆盖）。
- graphify 已执行 `graphify update . *> _b540_graphify.log`（EXIT=0）：增量重提取 23/2732 个扫描文件（AST cache 0/62），重建 45362 nodes / 94658 edges / 1704 communities（b539 为 45341 / 94618 / 1718）；保留 415 saved labels，310 communities 按 hub 重命名；warning 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、2 个测试文件无发出符号（`stepby-vue/src/utils/index.test.ts`、`stepby-vue/src/utils/stepby.dictTree.test.ts`）；`graphify-out/graph.json` 50,349,646 bytes 已被 ignore，不纳入提交。
- 只读悬挂审计首次 `python scripts\dangling_audit.py`（EXIT=1）：根仓 11 枚、后端 4 枚、前端 27 枚合计 42 枚，基线 archived 段 354 枚；唯一新增为前端 `73a2b55c50c17ed1ffcd059b336d09863110fe78`（`WIP on main: 2a8072cd`），两父为 `2a8072cddac1d114acb6f4dbe59943eb139e94b7` 与 `007fad2e1d88e6ea508ad22273606b032cc93bd2`，其 `^{tree}` = `72e3fe2bc7660c75dec1204176b72f2ae04158c7` 与前端 HEAD `080cd81a` 的 `^{tree}` 逐字符相同，`git diff 73a2b55 HEAD --name-only` 输出为空（0 文件）⇒ 备份无未提交内容。
- 已以旧归档 tip `a46e78fa04813bccf598586eae2561064fbdf5a6` 与备份为父生成归档包装 `fb25340467832d2390eecdf43c530bc72fe65d2c`（tree = 前端 HEAD tree），`refs/archive/lint-staged-backups` 由旧 tip 前移至该包装；`merge-base --is-ancestor` 核对旧 tip 与 `73a2b55c50c17ed1ffcd059b336d09863110fe78` 均可达（EXIT=0）。在基线 `dispositions` 写入该枚完整证据后执行 `python scripts\dangling_audit.py --update-baseline`，archived 段自动并集登记至 **355 枚**。
- 基线更新后只读悬挂审计 `python scripts\dangling_audit.py`：根仓 11 枚、后端 4 枚、前端 26 枚合计 **41 枚**；`archived` 段 355 枚逐枚 rev-list 核对覆盖，`✅ 无新增不可达提交`，EXIT=0。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b540_docgate2.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，20s）**；docgate 5.2s PASS、dupdoc 1.0s PASS、docdeltasynth 10.6s PASS、docdelta 0.7s PASS（覆盖本轮未提交 `.md` 差异）、metricsdoc 0.7s PASS、docnumsynth 1.8s PASS、docnum 0.3s PASS。

## 9. 文件清单

- 修改：`stepby-axum/src/common/disk_space.rs`
- 修改：`stepby-vue/src/utils/cronPreview.ts`
- 修改：`stepby-vue/src/utils/cronPreview.test.ts`
- 修改：`stepby-vue/src/utils/stepby.ts`
- 修改：`stepby-vue/src/utils/stepby.dictTree.test.ts`
- 修改：`stepby-vue/src/composables/useMotion.ts`
- 修改：`stepby-vue/src/composables/useMotion.test.ts`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-540-2026-12-16.md`
- 修改：`CHANGELOG.md`