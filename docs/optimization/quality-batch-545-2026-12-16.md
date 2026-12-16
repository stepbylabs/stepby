# 质量批次 b545 — 分片上传入站字段边界与前端搜索高亮/外链协议相对地址修复

- 日期：2026-12-16
- 起点：根 `2296a21173994679156426f3df998ae839d2fd81` / 后端 `affc2470249778cd75d2920aed97b1e5647b0ba9` / 前端 `0cd9b6e7f1970276630418976d1b0c5147b6297c`（三仓 clean，b544 终态）
- 性质：分片上传 `sessionId`/`partIndex` 仍用无字段上限的 `field.text().await`，原始文件名可借 10 MiB JSON/请求体在会话与结果中放大存储并携带控制字符；前端两处 `v-html` 高亮先转义再对转义结果跑正则，关键词命中 HTML 实体名时会拆坏实体并误高亮；HeaderSearch 外链打开仍按 `indexOf('http')` 截断，主机名以 http 开头的协议相对地址会被截成站内相对路径。P2 可靠性/安全/UX

## 1. 扫描取证

本轮继续扫描后端入站上传链路与前端 `v-html` 高亮/外链打开链路，并复核既有加固面：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `handler/upload_chunk_handler.rs::chunk_part` | `sessionId` 与 `partIndex` 仍用 `field.text().await`，无字段级字节上限；整个 multipart 请求虽有 10 MiB body 上限，但单个字段可被整段读入内存后才做 36 字节会话号或 u32 解析 | 确认真实缺陷（P2 可靠性/安全） |
| `common/upload_chunk.rs::validate_init` 与 `common/upload.rs::save_upload_bytes` | 原始文件名仅校验扩展名，无长度与控制字符边界；分片初始化 JSON 最多 10 MiB 可携带近 10 MiB `file_name` 写入上传会话并回显，单文件上传也把原始名原样回显 | 确认真实缺陷（P2 可靠性/安全） |
| `components/HeaderSearch/index.vue::highlightText` | 先 `escapeHtml(text)` 再对转义结果用 `escapeRegExp(escapeHtml(keyword))` 全局替换，关键词 `amp`/`lt`/`gt` 等会命中原文本转义出的 `&amp;`/`&lt;` 实体内部 | 确认真实缺陷（P2 UX/输出正确性） |
| `views/tool/changelog/index.vue::highlightSearch` | 与 HeaderSearch 同源的先转义后正则实现，存在同样的拆实体问题 | 确认真实缺陷（P2 UX） |
| `components/HeaderSearch/index.vue::change` | `isHttp` 已在 b514 锚定为仅匹配串首协议，但外链分支仍执行 `p.slice(p.indexOf('http'))`；协议相对地址 `//httpbin.org/x` 会命中 index 2 并截成 `httpbin.org/x`，丢失 `//` 被当作站内相对路径 | 确认真实缺陷（P2 正确性/UX） |
| `utils/externalLink.guard.test.ts` | HeaderSearch 仍登记在偏移量豁免表，且 `HeaderSearch` 单测保留与 b514 锚定判据矛盾的 `/proxy/http://...` 旧期望，当前基线测试失败 | 确认真实缺陷（既有测试腐烂，同步修复） |
| `views/tool/changelog/index.vue` 与 `HeaderSearch` 之外的前端搜索高亮 | 全仓 `highlightHtml`/`highlightText`/`highlightSearch` 调用仅这两处自定义实现；生成代码预览 `v-html="highlightedCode"` 走 highlight.js 转义，不在此缺陷族 | 不扩大改动面，记录为对照 |
| 其余 multipart 读点 `common_handler.rs` / `file_handler.rs` / `sys_user_handler.rs` | 文件字段均走 `read_field_limited` 限长流式读取，无 `field.text()`/`field.bytes()` 整段读；原始文件名统一经 `save_upload_bytes` 校验 | 复用统一入口，横向补齐 |

## 2. 缺陷取证

- 分片文本字段：`read_field_limited` 已用于 `file` 分片字节限长，但同函数的 `sessionId`/`partIndex` 分支仍是 `field.text().await`，axum 会把字段全部读成字符串后才进入校验；并发构造大字段请求时每请求可占近 10 MiB，且 `partIndex` 超出 u32 解析范围会静默回落成 `None` 导致错误定位为缺字段。
- 原始文件名放大：`ChunkInitDto` 的 `file_name` 是 JSON 字符串，`validate_init` 只取最后扩展名并做白名单；一个合法 `.zip` 结尾的 10 MiB 文件名可完整写入上传会话（本地/Redis 共享存储），并在完成响应中再次回显。控制字符（换行、NUL）还可污染日志与展示。单文件上传的 `original_filename` 同样原样进入 `UploadedFile` 响应。
- 高亮拆实体：原文 `"amp & more"` 经 `escapeHtml` 得到 `"amp &amp; more"`；关键词 `amp` 经全局正则替换得到 `"<span>amp</span> &<span>amp</span>; more"`，浏览器渲染为字面 `&amp;` 且错误高亮原文本不存在的 `amp`。搜索 `lt`/`gt`/`quot` 与含 `&` 的菜单或更新日志同理。
- 外链截断：`isHttp` 的 `^` 锚定意味着进入 `window.open` 分支的路径必然以 `http://`、`https://` 或 `//` 开头；旧 `p.indexOf('http')` 只在协议相对地址中命中 `http` 片段（如 `//httpbin.org`）并截掉 `//`，导致新标签页打开站内相对地址；`/proxy/http://...` 则本就不属于外链，旧单测期望与当前判据矛盾。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅在读完 `field.text()` 后校验长度 | 加 `if len > N` 判断 | 不采用：内存已分配，攻击者仍可用大字段拉高瞬时占用 |
| B. 为每个文本字段复制手写 chunk 循环 | 在两个字段分支各写一份限长逻辑 | 不采用：两处重复且与 `multipart_rejected` 唯一出口易漂移 |
| C. 新增 `read_text_field_limited` 流式限长（采用） | 在 handler 内按 `field.chunk()` 逐段累加，用 `saturating_sub` 判剩余配额，超限立即返回 `TooLarge` 且不继续累积；UTF-8 非法与读取错误同样映射到既有 `multipart_rejected` 出口；`sessionId` 限 64 字节、`partIndex` 限 16 字节 | **采用**：沿既有三读点唯一出口形状锁，不扩大内存占用，错误文案点名字段与上限 |
| D. 原始文件名仅在 JSON DTO 反序列化层截断 | serde 自定义 deserialize 截断或拒绝 | 不采用：分片初始化与单文件上传两条入口口径会分叉，且截断会静默改写用户文件名 |
| E. 统一原始文件名判据 `original_filename_is_acceptable`（采用） | `common/upload.rs` 定义 255 字符上限与空串/控制字符拒绝，先用 `len() <= 255*4` O(1) 拒绝超长字节串，再按 chars 计数；`save_upload_bytes` 覆盖单文件四类调用方，`validate_init` 在写会话前提前拒绝 | **采用**：单一判据覆盖单文件与分片链路，合法 255 字符含 4 字节 emoji 与中文名通过，超大 JSON 文件名不逐字符扫描 |
| F. 前端各保留一份转义后正则替换，单独打补丁 | 在命中实体时跳过或改正则 | 不采用：两处同源缺陷会继续漂移，且难以覆盖所有实体名 |
| G. 新增共享 `highlightHtml` 先原文匹配再分段转义（采用） | `utils/index.ts` 导出 `escapeRegExp` 与 `highlightHtml`，在原文上用字面关键词做大小写不敏感匹配，普通段与命中段分别 `escapeHtml`；HeaderSearch 与 changelog 共用，标签限 `mark`/`span` | **采用**：既保留 XSS 转义，又不会拆实体或把正则元字符当模式；两处调用点统一 |
| H. HeaderSearch 外链直接 `window.open(p, ...)`（采用） | 删除失效的 `indexOf('http')` 截断并撤下 externalLink 守卫对 HeaderSearch 的豁免 | **采用**：`isHttp` 已锚定并通过整串，协议相对与大小写协议头均原样打开；扫描守卫恢复为真实树零旁通 |

## 4. 落地

### F1 分片上传入站字段与原始文件名边界（`common/upload.rs`、`common/upload_chunk.rs`、`handler/upload_chunk_handler.rs`）

- `common/upload.rs` 新增公开常量 `MAX_ORIGINAL_FILENAME_CHARS = 255` 与 `original_filename_is_acceptable`：拒绝空串、超过 255 字符或含任意控制字符；先按 UTF-8 每字符最多 4 字节做 `len() <= 255 * 4` 快速拒绝，再逐字符计数。
- `save_upload_bytes` 在扩展名/类型校验前统一校验 `original_filename`（存在时），非法返回既有 `error.file.invalid_name`；覆盖 `common_handler`、`file_handler`、`sys_user_handler` 与分片完成四处调用。
- `upload_chunk.rs::validate_init` 在扩展名提取前复用同一判据，空文件名、超 255 字符、换行/NUL 等在写入上传会话前即被 400 拒绝；避免 10 MiB JSON 文件名写入共享会话与回显。
- `upload_chunk_handler.rs` 新增 `LimitedTextFieldError` 与 `read_text_field_limited`：`field.chunk()` 流式累加，`sessionId` 上限 64 字节、`partIndex` 上限 16 字节；超限立即返回且不继续累积，读取与 UTF-8 错误保留原因；两处分支继续 `.map_err(multipart_rejected)?`，保持唯一出口与形状锁。
- 新增 3 条单测：`original_filename_bound_accepts_255_chars_and_rejects_oversize_or_control`、`test_validate_init_bounds_original_filename`、`text_field_limited_enforces_boundary_and_rejects_oversize`。

### F2 前端共享高亮与 HeaderSearch 外链整串打开（`utils/index.ts`、`components/HeaderSearch/index.vue`、`views/tool/changelog/index.vue`）

- `utils/index.ts` 新增并导出 `escapeRegExp` 与 `highlightHtml`：在原始文本上按字面关键词做 `gi` 匹配，逐段拼接 `escapeHtml` 后的普通文本与命中文本；支持 `tag` 仅 `mark`/`span`、`className` 默认 `highlight`，空关键词仅转义，XSS 载荷不会被注入。
- `HeaderSearch/index.vue::highlightText` 改调 `highlightHtml(text, search.value, { tag: 'span', className: 'highlight' })`，删除本地 `escapeRegExp` 与多余 `escapeHtml` 导入；`change` 的外链分支改为 `window.open(p, '_blank', 'noopener,noreferrer')`，删除失效的 `indexOf('http')` 截断。
- `views/tool/changelog/index.vue::highlightSearch` 改调 `highlightHtml(text, searchKeyword.value.trim(), { tag: 'mark', className: 'changelog-highlight' })`，删除本地 `escapeRegex` 与 `escapeHtml` 导入。
- 测试更新：`utils/index.test.ts` 新增 `highlightHtml` 三组断言（防拆实体、正则元字符字面匹配/大小写不敏感、XSS 与空关键词）；`HeaderSearch/index.test.ts` 增加防拆实体回归，改写协议相对 `//httpbin.org/docs`、大写 `HTTP://` 与站内 `/proxy/http://...` 三条对照，移除与当前 `isHttp` 锚定矛盾的旧期望及失效的本地 `escapeRegExp` 测试；`externalLink.guard.test.ts` 撤下 HeaderSearch 豁免并记录理由。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `common::upload::tests` | 32 passed，0 failed（含新增 1 条） |
| 后端模块单测 `common::upload_chunk::tests` | 36 passed，0 failed（含新增 1 条） |
| 后端模块单测 `handler::upload_chunk_handler::tests` | 5 passed，0 failed（含新增 1 条） |
| 后端模块单测 `handler::sys_user_handler::tests` | 3 passed，0 failed |
| 后端 `handler::file_handler::tests`、`handler::common_handler::tests` | 无匹配单测（各 0 tests）；上传公共链路由 `common::upload` 与分片 handler 测试覆盖 |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0） |
| 前端变化面测试 `src/utils/index.test.ts`、`src/components/HeaderSearch/index.test.ts`、`src/utils/externalLink.guard.test.ts` | 3 文件 73 passed，0 failed |
| 前端外链/noopener 守卫 `windowOpenNoopener.guard.test.ts`、`blankNoopener.guard.test.ts` | 2 文件 13 passed，0 failed |
| 前端 `npm run typecheck`、`npm run lint`、改动文件 `prettier --check` | 全部 EXIT=0 |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端 multipart 字段整段读取 | 全后端 `field.text().await`、`field.bytes().await`、`read_field_limited`、`read_text_field_limited` 检索 | 生产代码原仅 `upload_chunk_handler.rs` 的 `sessionId`/`partIndex` 两处 `field.text().await`，本批均改为流式限长；其余 multipart 文件字段在 `common_handler.rs`、`file_handler.rs`、`sys_user_handler.rs`、`upload_chunk_handler.rs` 均走 `read_field_limited`；剩余 `.text().await` 命中仅为出站错误体测试/注释 |
| 后端原始文件名入口 | `save_upload_bytes`、`original_filename`、`validate_init`、`file_name` 检索 | 四处 `save_upload_bytes` 调用方与分片 `validate_init` 全部覆盖同一判据；图片/文档/头像上传在落盘与响应前均校验；分片初始化在写会话前拒绝，横向无绕行入口 |
| 前端 `v-html` 搜索高亮 | `highlightHtml`、`highlightText`、`highlightSearch`、`v-html` 检索 | 自定义高亮仅 HeaderSearch 三处绑定与 changelog 一处绑定，均已切到共享 `highlightHtml`；生成预览 `highlightedCode` 走 highlight.js 转义，公告等富文本走既有 `sanitizeHtml`，不在本缺陷族 |
| 前端外链打开 | `window.open(`、`externalLink.guard.test.ts` 检索 | HeaderSearch 改为整串打开且保留 `noopener,noreferrer`；其余 `window.open` 站点均带 `noopener,noreferrer`，`windowOpenNoopener.guard` 扫描面 604 文件、真实 `_blank` 10 处、豁免 1 处、违规 0 处；`externalLink.guard` 豁免撤下 HeaderSearch 后真实树 0 违规 |
| 既有边界 | `isHttp`、`isExternal` 与测试期望 | `isHttp` 已锚定串首，`change` 简化后与守卫口径一致；旧 `/proxy/http://...` 期望同步改为站内路由对照，并新增 `//httpbin.org/docs` 与 `HTTP://` 正控 |

## 7. 已知边界

- 原始文件名上限按字符数 255 与 UTF-8 4 字节快速上界校验，不强制按字节数 255 截断；这允许 255 个中文字符或 4 字节 emoji 的合法短文件名通过，同时 O(1) 拒绝任意超大字节串。合法 255 字符边界与超限、空串、控制字符均有单测。
- 分片文本字段上限为 `sessionId` 64 字节、`partIndex` 16 字节，留足首尾空白与未来格式余量；若后续会话号格式扩展超过 64 字节需同步调整常量与测试。
- `save_upload_bytes` 的文件名校验发生在请求体读取之后（单文件上传字段本身受 `read_field_limited` 与 body 限制约束）；分片初始化因 `file_name` 来自 JSON 而需在 `validate_init` 提前拒绝，防止会话存储放大。
- 前端高亮仍为 `v-html` 消费，但所有输出段均经 `escapeHtml`，命中段内容也先转义再包标签，标签名仅允许 `mark`/`span`，不引入富文本能力。
- 既有 `isHttp` 仅识别 `http:`/`https:` 与协议相对 `//`，`mailto:`/`tel:` 仍走 `isExternal` 系统处理分支，不在本批改动面。

## 8. 提交、悬挂提交与 graphify

- 代码提交已完成：
  - 后端 `8e54bd07e6e4f5b5aa60d1ead6fadc903fc58618` `fix(backend,b545): bound chunk upload fields and original filename`（3 文件 +193/−3，树 `d7a1f5bac1e58a36be917547046e2884a1091163`）。
  - 前端 `e543bbed8aaa8be248514de0f783ae0731bec5e6` `fix(frontend,b545): make search highlight entity-safe and fix protocol-relative links`（6 文件 +118/−43，树 `9789187927ad9a4afcd13eec3d4db8246973bfc9`）。
- 前端 pre-commit 备份合并：lint-staged 留下备份 `efc31d0d089b2d2e603bd3df664449b85601f3a5`（WIP on main: 0cd9b6e），两父为提交前 HEAD `0cd9b6e7` 与 index `11e90050`；其树 `9789187927ad9a4afcd13eec3d4db8246973bfc9` 与提交后前端 HEAD 树逐字符相同，`git diff --name-only efc31d0 e543bbed` 输出为空（0 文件），备份未携带任何未提交内容。已以旧归档 tip `00c52f528eb5b348a9c2135c18e266bad1effc6d` 与备份为父生成归档包装 `d4c316f4f9c361d5e2b8042a9b50edc320b4a263`（树=HEAD 树），前移前端 `refs/archive/lint-staged-backups`，`merge-base --is-ancestor` 核对归档包装可达；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚 dispositions 并运行 `python scripts\dangling_audit.py --update-baseline`（EXIT=0），archived 段从 358 枚更新为 359 枚。
- 悬挂提交审计：首次只读核查因上述新备份报 43 枚（根 11 / 后端 5 / 前端 27）；归档与基线更新后复跑 `python scripts\dangling_audit.py` 为 42 枚（根 11 / 后端 5 / 前端 26），EXIT=0，无新增不可达提交；前端归档引用逐枚覆盖 archived 段登记的 359 枚提交。
- graphify 已执行 `graphify update . *> _b545_graphify.log`（EXIT=0）：增量重提取 20/2737 个扫描文件，重建 45498 nodes / 94887 edges / 1698 communities（b544 为 45481 / 94867 / 1676）；保留 413 saved labels，270 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个测试数据文件无符号；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b545_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，204s）**；docgate 189.4s、dupdoc 1.2s、docdeltasynth 10.2s、docdelta 0.7s（采集本轮未提交 2 份 `.md`，新增 131 行）、metricsdoc 0.9s、docnumsynth 1.8s、docnum 0.3s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首次提交 `2cfe58d63f056c5981302c482c6e6f2afdeee2a2` `fix(b545): bound upload fields and fix search highlight/external links`（5 文件 +142/−4，树 `ba30322b7281e3f743623c2a95a20f62521113e1`），含本台账、`CHANGELOG.md`、悬挂审计基线更新与后端子模块/前端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b545_docgate2.log` 与最终差异门禁 `_b545_docgate3.log` 均确认 7 PASS / 0 FAIL / 0 UNRUN；11 项手工守卫在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 gitlink 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/common/upload_chunk.rs`
- 修改：`stepby-axum/src/handler/upload_chunk_handler.rs`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`
- 修改：`stepby-vue/src/components/HeaderSearch/index.vue`
- 修改：`stepby-vue/src/components/HeaderSearch/index.test.ts`
- 修改：`stepby-vue/src/utils/externalLink.guard.test.ts`
- 修改：`stepby-vue/src/views/tool/changelog/index.vue`
- 新增：`docs/optimization/quality-batch-545-2026-12-16.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 修改：`CHANGELOG.md`