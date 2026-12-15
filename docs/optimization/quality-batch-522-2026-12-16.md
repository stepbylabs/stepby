# 质量批次 b522 — 路由兜底窗口名、原子写临时名、映射 CIDR、查询空白码位与 IPv4 解析

- 日期：2026-12-16
- 起点：根 `208f6e0e` / 前端 `b6bc294b` / 后端 `e4fde660`（三仓 clean）
- 性质：`window.name` 备份通道把宿主页面任意文本误判为损坏标记并永久抑制自动刷新；原子写临时名只靠 pid 与纳秒，同进程同刻并发会互相截断；IPv4 映射 CIDR 未扣 96 位映射前缀导致可信代理/黑名单网段失效；查询空白归一漏 VT/FF；xdb IPv4 解析接受非标准文本

## 1. 扫描取证

本轮继续扫描前端共享 utils 与后端 common/utils 公共模块，重点核对“兜底通道在真实宿主环境是否可被外来值污染”“临时文件创建是否真的独占”“IPv4 映射归一是否覆盖 CIDR 前缀”“查询空白口径是否覆盖 ASCII 空白全集”“自写 IP 解析是否与标准库同口径”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `stepby-vue/src/utils/routerError.ts::windowNameFlag`、`writeWindowNameFlag` | 直接把整个 `window.name` 当作时间戳标记读取和写入；`shouldSuppressAutoReload` 对任意非数字非空字符串 fail-closed 返回 true | 宿主页面、`window.open` 目标名等非本模块文本会让每次 chunk 加载失败都“像刚刷过”，且没有时间戳永不过期，部署更新后自动刷新失效 |
| `stepby-axum/src/common/atomic_write.rs` 三个写入入口 | 临时名仅 `.{file}.{pid}.{nanos}.tmp`，以 `File::create` 或 `truncate(true)` 打开；同一进程并发写同一目标时同刻纳秒可重名 | 两个写方打开同一临时文件互相截断，rename 结果可能混合或失败；创建前也不检查旧残留 |
| `stepby-axum/src/utils/ip.rs::ip_in_cidr` | 先对 IP 与 CIDR 地址两侧调用 `canonical_ip` 折成 IPv4，但 `prefix_len` 原样保留 | `::ffff:10.0.0.0/104` 的前缀仍为 104，大于 IPv4 上限 32 直接 false，可信代理白名单与登录黑名单的映射网段条目全部失效 |
| `stepby-axum/src/common/query_norm.rs::raw_value_is_blank` | 只认 `%20`、`%09`、`%0A`、`%0D`，漏 `%0B`（VT）与 `%0C`（FF） | 与 Rust `trim()` / JS `trim()` 的 ASCII 空白集不一致；`?status=%0C` 未被归一，仍进入精确等值过滤导致空列表或解析失败 |
| `stepby-axum/src/utils/xdb_reader.rs::parse_ipv4_to_u32` | 手写 `split('.')` 后逐段 `u8::parse` | Rust 整数解析接受 `+1` 与前导零，`+1.2.3.4`、`01.2.3.4` 等非标准文本被当作合法 IPv4 进入归属地查询 |
| `stepby-axum/src/service/ip_location_service.rs::update_now`（同类复核） | 仍使用固定 `{mmdb_path}.tmp` / `.bak` | 手动更新与定时任务都有 `IP_LOCATION_UPDATE_LOCK_KEY` 跨入口锁且 handler 与 scheduler 两处均已接线，非未保护缺陷，不改 |
| `stepby-axum/src/utils/password.rs`、`common/page.rs`、`common/clear_fields.rs`、`common/session_owner.rs`、`common/write_guard.rs`（候选复核） | 密码策略、分页钳制、显式清空、会话归属和写闸均有边界注释与测试 | 未发现确定缺陷，不改 |

## 2. 缺陷取证

- 路由兜底：`reloadOnChunkError()` 的 `readMarkers()` 同时传入 `sessionStorage` 与 `window.name`。`window.name` 是浏览器跨刷新保留的通用窗口名，页面被 `window.open(..., 'my-app')` 打开或被别的脚本赋值后会是非数字文本；`windowNameFlag()` 原样返回它，`shouldSuppressAutoReload` 把它当成“损坏标记”返回 true，并且在后续 60 秒窗口检查之外永久返回 true，chunk 404 后一次自动刷新都不会发生。同时旧实现写入裸时间戳会覆盖宿主的窗口名。
- 原子写：临时名由 pid 与 `SystemTime::now()` 纳秒段组成。Windows 时钟粒度较粗，同一进程内高并发写同一目标可能拿到相同纳秒；两方都以 `create(true).truncate(true)` 打开同一路径，后开者截断先写者，双方写入交错，最终 rename 出去的可能是混合内容，且先完成的一方还把另一方的临时文件移走。模块文档只声明“不负责跨进程互斥”，未覆盖同进程临时名碰撞。
- 映射 CIDR：b520 把 `::ffff:a.b.c.d` 归一为 IPv4，但只处理了单个地址。`is_trusted_proxy` 与 `ip_matches_entry` 都先 `canonical_ip` 把 IP 和 CIDR 地址都变成 IPv4，前缀长度却在 IPv6 语义下保持 `/104` 或 `/120`；进入 IPv4 分支后被 `prefix_len > 32` 拒绝，运维配置映射网段“显示已生效”但实际零命中。
- 查询空白：`query_norm` 的设计目标是“值为空视同未提交”，按 ASCII 空白编码序列整段跳过。旧实现枚举了空格、TAB、LF、CR，漏了垂直制表 `%0B` 与换页 `%0C`；这两个码位在 Rust 与 JS 的 trim 语义中都算空白，`?status=%0C` 会被当成真实筛选值，精确等值命中空集，数字字段还可能落到 400 解析失败。
- xdb IPv4：`u8::parse` 遵循 Rust 整数语法，允许前导 `+` 和前导零；`01.2.3.4` 与 `+1.2.3.4` 被解析成 `1.2.3.4` 查询归属地。该函数是查询入口的 IP 文本边界，应与 `IpAddr` / `Ipv4Addr` 的标准文本口径一致，拒绝非标准写法，避免同一 IP 多种畸形表示绕过上游输入校验。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. `window.name` 使用专用前缀并忽略外来文本 | 写入 `__stepby_router_chunk_reload__:<stamp>`；读取时前缀内层交回判定（损坏仍 fail-closed），纯数字兼容旧标记，其余字符串视为宿主窗口名不计入标记 | **采用**：既保留禁用 sessionStorage 时的跨刷新防护，也不再被宿主 `window.name` 污染；旧版本写入的裸数字在升级窗口内仍可去重 |
| B. 在 `shouldSuppressAutoReload` 中把所有非数字标记改为放行 | 纯函数遇不可解析值返回 false | 不采用：会破坏“脏 sessionStorage 标记按刚刷过处理”的防循环契约，测试有明确断言 |
| C. 移除 `window.name` 兜底，只依赖 sessionStorage | 删掉备通道 | 不采用：隐私模式/站点数据被禁时两条通道都无记忆或只剩无保护刷新，失去 b113 设计的存储不可用兜底 |
| D. 原子写临时名加进程内单调序号并以 `create_new` 独占创建，重试换名 | 名称保留 pid 与纳秒并追加 `AtomicU64` 序号；三个同步/异步入口统一独占创建、失败清理，最多 64 次重试 | **采用**：同进程永不重名，跨进程/陈旧残留碰撞由 `create_new` 原子拒绝后换名；不引入新依赖，清理器仍按 `.tmp` 后缀识别 |
| E. 只用 UUID 随机临时名但继续 `create` 截断 | 换随机名后直接打开 | 不采用：随机名仍不保证独占，碰撞或恶意预置同名文件时仍会覆盖；`create_new` 才是互斥原语 |
| F. 仅加一把全局进程锁串行所有原子写 | 全局 mutex 保护写路径 | 不采用：不同目录/不同目标也被串行化，吞吐下降，且跨进程与旧残留碰撞仍未解决 |
| G. 映射 CIDR 前缀在前缀不少于 96 时减去 96 | 仅当 CIDR 地址是 `::ffff:0:0/96` 映射且 `prefix_len >= 96` 时折成 IPv4 前缀 `prefix_len - 96` | **采用**：`::ffff:10.0.0.0/104` 等价 IPv4 `/8`，`/120` 等价 `/24`；前缀小于 96 的网段覆盖非映射 IPv6 区域，不强行折算 |
| H. 把映射 CIDR 一律视为非法条目拒绝 | 不做前缀换算 | 不采用：合法运维配置被静默忽略，黑名单/代理白名单仍可被绕过 |
| I. 查询空白补全 ASCII 空白六码位 | 新增 `%0B` 与 `%0C`，十六进制大小写不敏感 | **采用**：与 trim 口径一致，仍保持“只识别编码序列、不解码不改写其它字节”的零漂移设计 |
| J. 查询归一先解码再 trim 再重编码 | 复用 `UrlQuery` 解码器 | 不采用：`+` 与 `%2B` 会互相改写，破坏非空白参数逐字节透传与签名兼容 |
| K. xdb IPv4 改为标准库 `Ipv4Addr::from_str` 再取大端字节 | 用标准解析器替换手写四段解析 | **采用**：严格拒绝 `+`、前导零、空白、非 ASCII 数字等畸形文本，减少一份自写语法 |
| L. xdb 保留手写解析并逐段加字符检查 | 自己判纯数字与前导零 | 不采用：重复实现标准库已有规则，未来边界易再次分叉 |

## 4. 落地

### F1 前端 `utils/routerError.ts` 兜底标记命名空间

- 新增 `WINDOW_NAME_PREFIX = '__stepby_router_chunk_reload__:'`；`writeWindowNameFlag` 写入带前缀的时间戳，不再覆盖宿主页面裸窗口名。
- `windowNameFlag` 读取带前缀值时剥离前缀后交给既有判定（时间戳损坏仍 fail-closed）；兼容旧版本裸数字标记；其余任意字符串视为宿主页面窗口名返回 null，不参与抑制判定。
- `routerError.test.ts` 更新兜底写入期望，新增宿主窗口名 `'my-app-window'` 不被误判、带前缀损坏时间戳仍抑制两条用例；测试文件从 18 条增至 20 条。

### F2 后端 `common/atomic_write.rs` 临时名唯一与独占创建

- 新增进程内 `TEMP_SEQUENCE: AtomicU64` 与 `temp_path()`，临时名固定为 `.{file}.{pid}.{nanos}.{seq}.tmp`；`open_temp_sync` 以 `create_new(true)` 打开，Unix 私有档同路径保留 `0600`。
- 同步公有档与私有档收敛到 `write_atomic_sync` 单一编排；写入/同步/rename 失败都清理临时文件；`AlreadyExists` 碰撞时换名重试最多 64 次，耗尽返回明确错误。
- 异步私有档 Unix 分支同样改用 `temp_path` 与 `create_next` 独占打开并重试；非 Unix 回退同步编排。
- 新增并发测试：8 线程各写 8 次 128KiB 不同负载到同一目标，最终文件必须严格等于某一份完整负载且目录内无 `.tmp` 残留；同步更新 `upload_chunk.rs` 与 `sys_backup_service.rs` 中清扫形状注释。

### F3 后端 `utils/ip.rs` 映射 CIDR 前缀换算

- 新增 `cidr_as_ipv4`：IPv4 网段原样返回；IPv6 映射网段在 `prefix_len >= 96` 时折成 IPv4 地址与前缀 `prefix_len - 96`；前缀小于 96 不折算。
- `ip_in_cidr` 仅对 IPv4 侧调用该换算，IPv6 侧仍按原始 IPv6 字节与前缀比较；映射 IP 经 `canonical_ip` 后与映射网段正确匹配。
- 测试在可信代理测试与黑名单 `ip_matches_entry_tests` 中新增 `::ffff:10.0.0.0/104`、`::ffff:10.0.0.0/120`、`::ffff:203.0.113.0/120` 命中与错网段不命中断言。

### F4 后端 `common/query_norm.rs` ASCII 空白全集

- `raw_value_is_blank` 增加 `%0B`（VT）与 `%0C`（FF），大小写不敏感；模块文档与判定注释同步列出六个 ASCII 空白码位。
- 测试补充 `%0B`、`%0C` 及小写 `%0b`、`%0c` 判定；`%2B`、`%00`、`a+b` 等仍保持有内容。

### F5 后端 `utils/xdb_reader.rs` IPv4 严格解析

- `parse_ipv4_to_u32` 改用 `ip.parse::<std::net::Ipv4Addr>()` 后取 `octets()` 转大端 `u32`，删除手写四段拆分与逐段 `u8::parse`。
- 测试保留原有合法与越界样例，新增 `+1.2.3.4`、`01.2.3.4`、前后空白、五段、空段、全角数字均返回 None 的断言。

### F6 判据与验证口径

- 前端变化面与守卫 3 文件 **34 tests passed**（`routerError.test.ts` 20、`fullPageReload.guard.test.ts` 5、`webStorage.guard.test.ts` 9）；提交后复跑仍 **34 tests passed**。
- 后端 5 组定向过滤 **26 tests passed**（atomic_write 8、utils::ip::tests 5、ip_matches_entry_tests 1、query_norm 6、xdb_reader 6）；无 warning/error。
- 整仓全量测试按“每十轮一次”约定本轮未跑，仅覆盖变化与直接影响面。

## 5. 验证

| 命令 | 结果 |
| --------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端变化面 `npx vitest run src/utils/routerError.test.ts src/utils/fullPageReload.guard.test.ts src/utils/webStorage.guard.test.ts` | **3 files / 34 tests passed**；提交后复跑 **3 files / 34 tests passed** |
| 前端 `npx prettier --write` / `--check` 与 `npx eslint --max-warnings=0`（2 个改动文件） | PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，24.81s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.8/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.7/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、图标目录与布局树首屏命中 0 |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib common::atomic_write::tests` | **8 tests passed**（含并发完整负载与无残留断言） |
| 后端 `cargo test --lib utils::ip::tests` | **5 tests passed**（映射代理与映射网段） |
| 后端 `cargo test --lib ip_matches_entry_tests` | **1 test passed**（黑名单精确/CIDR/映射网段） |
| 后端 `cargo test --lib common::query_norm::tests` | **6 tests passed**（ASCII 空白全集与透传） |
| 后端 `cargo test --lib utils::xdb_reader::tests` | **6 tests passed**（IPv4 严格解析与区域解析） |
| 后端定向测试日志 `_b522_backend.log` | 未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| ---------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 窗口名兜底 | `window.name`、`routerError` | 源码仅 `utils/routerError.ts` 使用 `window.name`；调用点仅 `router/index.ts` 的 `router.onError`；`fullPageReload` 与 `webStorage` 守卫共 14 tests 通过；测试文件更新后 20 tests 通过 |
| 临时文件与原子写 | `SystemTime::now()`、`\.tmp`、`create_new(true)` | 临时文件命名仅 `common/atomic_write.rs` 三处；`upload_chunk` 与 `sys_backup_service` 只按 `.tmp` 后缀清扫，不受新增序号段影响；`ip_location_service` 的固定 `.tmp`/`.bak` 已有 `IP_LOCATION_UPDATE_LOCK_KEY` 跨入口锁保护，判定非同类缺陷 |
| IP 映射与 CIDR | `to_ipv4_mapped`、`prefix_len`、`ip_in_cidr` | 映射归一仅在 `utils/ip.rs`（`canonical_ip`、`cidr_as_ipv4`）与 `ip_location.rs`（b521）使用；CIDR 前缀计算仅 `utils/ip.rs` 一处；`ssrf.rs` 使用独立阻断表，未受影响；代理白名单与黑名单两个入口共享同一 `ip_in_cidr` |
| 查询空白归一 | `raw_value_is_blank`、`normalize_query_pairs`、`extract.rs`、`query_normalize.rs` | 查询串中间件与表单提取器共用 `normalize_query_pairs`；补齐 `%0B`/`%0C` 后两条载体同时生效，无第二份空白判定 |
| IPv4 文本解析 | `parse_ipv4_to_u32`、`Ipv4Addr`、`split('.')` | 手写四段 IPv4 解析仅 `utils/xdb_reader.rs` 一处；其余 IP 解析均用标准库 `IpAddr`；`xdb_reader` 6 tests 通过 |

## 7. 已知边界

- `window.name` 仍兼容旧版本裸数字时间戳（升级窗口内避免多刷一次）；纯数字的宿主窗口名极少见且最多造成 60 秒内的抑制；带模块前缀但内容损坏的标记继续 fail-closed。
- 原子写临时名包含进程内单调序号与纳秒，跨进程碰撞由 `create_new` 兜底重试最多 64 次；该函数仍不提供跨进程“最后一次胜出”以外的业务互斥语义。
- 映射 CIDR 只对 `/96` 及更长前缀换算为 IPv4 语义；前缀小于 96 的映射 IPv6 网段仍按 IPv6 原始范围处理，不折叠到 IPv4。
- 查询空白仅补齐 URL 编码的 ASCII 空白全集，仍不做解码与重编码；`%00`、`%2B`、裸 `+` 的既有语义不变。
- xdb IPv4 解析改为标准库严格文本口径后，历史上依赖前导零或正号的畸形查询会返回未命中；这是输入契约收敛，不是兼容性回退。
- 按约定本轮不跑全量测试套件，前端跑变化面与守卫 3 文件，后端跑 5 组定向 lib 测试过滤。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`5e61ae7b96e49d553dbb5334b44f65586cc8dca5` `fix(frontend,b522): namespace chunk reload marker in window.name`（2 文件，+30/−3，树 `37a2aa22bdaf74d76af485d6e03523b00b2cac5f`）。
- 后端提交：`f738e55c1ee321d6867d8117dae77fea547aacdb` `fix(backend,b522): harden atomic temp names, mapped CIDR, query blank and IPv4 parsing`（6 文件，+227/−119，树 `3eab98b49cad24af20bfc084063680819ec62080`）。
- 悬挂提交：前端提交触发 `lint-staged` 备份 `ad126554d91e891ac1890381f3137416d0fb33e7`（树 `37a2aa22bdaf74d76af485d6e03523b00b2cac5f` 与最终提交 `5e61ae7b` 逐字节相同）；已造归档 wrapper `3db477f4e3806a484abb1a90e5162f56be399ee7`（父提交为旧 wrapper `f98afef4095a12443d1a019fefc736f51452ce9f` 与本备份）接入 `refs/archive/lint-staged-backups`；baseline `archived.stepby-vue.commits` 345 枚、`dispositions` 411 条，`python scripts\dangling_audit.py --update-baseline` 通过。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\run-gates.py --only doc` **7 把全 PASS**（docgate 54.8s、dupdoc 0.6s、docdeltasynth 7.4s、docdelta 0.5s、metricsdoc 0.5s、docnumsynth 1.5s、docnum 0.2s，共 66s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`cef10d03051be1b199e414fbf411a0d327d84a35` `docs(b522): record router reload marker, atomic write, mapped CIDR, query blank and IPv4 batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `5e61ae7b` + 后端子模块指针 `f738e55c`，5 文件 +165/−4，树 `0583ec246b1b2708ddf738ae974288cbfdb726e7`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2712** 个扫描文件（AST 缓存 0/55，55 枚未缓存文件全部重提取），重建 **44878 nodes / 94267 edges / 1641 communities**（b521 为 44851 / 94220 / 1615）；433 个已保存标签，270 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **49,822,113 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用逐枚覆盖 **345 枚**；baseline 已登记 b522 备份（archived 345、dispositions 411）；无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/routerError.ts`
- 修改：`stepby-vue/src/utils/routerError.test.ts`
- 修改：`stepby-axum/src/common/atomic_write.rs`
- 修改：`stepby-axum/src/common/query_norm.rs`
- 修改：`stepby-axum/src/common/upload_chunk.rs`
- 修改：`stepby-axum/src/service/sys_backup_service.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 修改：`stepby-axum/src/utils/xdb_reader.rs`
- 新增：`docs/optimization/quality-batch-522-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`