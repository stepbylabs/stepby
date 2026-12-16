# 质量批次 b555 — 字典写侧默认值/部分更新/旗标值域与前端上传策略/排序生命周期收敛

- 日期：2026-12-17
- 起点：根 `1340028b9d2ab048bbbd0494b817a00ab97c500c` / 后端 `d5c3dec5b64fd7bd77f984cab76d87b0f3d751bd` / 前端 `7ec29076c94dec42d62d953c90ab2395cf63ab3f`（三仓 clean，b554 终态）
- 性质：字典类型新增未传 `status` 时显式写 NULL 绕过 DDL 默认值，导致按启用态过滤时新建类型隐身；字典类型/数据编辑把未传 `remark` 误当清空，破坏部分更新语义；字典数据 `is_default` 的 `char(1)` Y/N 值域在 SQLite 照存、在严格方言 500；前端三处上传入口对大小上限与扩展名判定各写一份，出现闭/开区间分叉、`fileSize=0` 语义分叉、扩展名大小写敏感与裸文件名误判；FileUpload/ImageUpload 的 Sortable 在 `nextTick` 重建窗口内缺少代次校验与挂载校验，禁用/卸载后可残留不可控实例。P1 数据正确性、P2 UX/可靠性

## 1. 扫描取证

本轮聚焦后台字典配置写侧与前端通用上传组件，并检查上一轮收尾后尚未覆盖的写侧默认值/部分更新/枚举值域及上传交互生命周期：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sys_dict_service.rs` | `add_dict_type` 将 `dto.status` 直接写入 `Set`，前端不传或传 NULL 时绕过列默认 `'0'` 落成 NULL；随后列表按 `status='0'` 过滤时该字典类型不可见，但数据已写入、唯一键占用 | 确认真实缺陷（P1 数据正确性：新建字典类型隐身） |
| `stepby-axum/src/service/sys_dict_service.rs` | `edit_dict_type` 注释声明“status 未传时保持现值”的部分更新语义，却把 `remark` 直接 `Set(dto.remark)`；只改名称/状态的前端提交会把既有备注清空。`edit_dict_data` 同样把 `remark` 直接覆盖 | 确认真实缺陷（P1 数据正确性：部分更新清空备注） |
| `stepby-axum/src/service/sys_dict_service.rs`、`common/yn_status.rs` | 字典数据写侧对 `status` 已有 `ensure_yn_status` 校验，但 `is_default`（DDL 为 `char(1)`，业务值 Y/N）只做长度 `garde` 放行任意单字符；SQLite 不拒超长/非法值，MySQL/PG 严格模式报 500 | 确认真实缺陷（P1 契约一致性：写侧值域缺口） |
| `stepby-vue/src/components/FileUpload/index.vue`、`ImageUpload/index.vue`、`Editor/index.vue` | 三处各自计算 `file.size / 1024 / 1024 < props.fileSize`：UI 文案是“不超过”但 `<` 把恰好等于上限的文件拒掉；Editor 粘贴分支用 `>` 又单独放行等号，且未处理 `fileSize=0` 表示“不限制”的约定，会以 0MB 上限拒绝全部图片 | 确认真实缺陷（P2 UX/一致性：大小边界与零值语义分叉） |
| `stepby-vue/src/components/FileUpload/index.vue` | 扩展名校验用 `split('.')` 末段与配置数组 `indexOf`，大小写敏感（`REPORT.PDF` 被拒）、配置带前导点（`.docx`）永不命中；无点裸文件名 `pdf` 会把整名当扩展名误放行 | 确认真实缺陷（P2 UX/输入校验：扩展名判定不可靠） |
| `stepby-vue/src/components/ImageUpload/index.vue` | 字符串列表归一用 `item.indexOf(baseUrl) === -1` 判定站内路径，并用 `replace(baseUrl, '')` 回写；当相对路径中间恰好含 baseUrl 片段时会被误加前缀，外链或嵌套路径在回写时也可能被错误替换中间子串 | 确认真实缺陷（P2 数据正确性：URL 前缀判定/剥离开错） |
| `stepby-vue/src/components/FileUpload/index.vue`、`ImageUpload/index.vue` | `setupSortable` 在 `nextTick` 回调里直接查询 DOM 并 `Sortable.create`，没有代次或当前 `drag/disabled` 校验；禁用/重建/卸载后过期回调仍可能创建实例，后续 `onEnd` 还直接 `splice(undefined, 1)` | 确认真实缺陷（P2 可靠性：拖拽实例泄漏与越界读写） |
| 已核查未定案的相邻候选 | 后端检索 `Set(dto.status)`、`am.remark = Set(dto.remark)`、字典写入口与 `ensure_yn_status` 全部调用点；前端检索 `file.size / 1024 / 1024`、`replace(baseUrl`、`Sortable.create`、`nextTick(` 上传链 | 其余命中为 `change_sub_status` 专用 DTO（已校验 YN）或全量更新语义的服务，未见同轮必须修复的确定缺陷；`views/system/file/index.vue` 无前端硬编码大小闸 |

## 2. 缺陷取证

- 字典类型隐身：`SysDictTypeActiveModel` 的 `status: Set(dto.status)` 在 `None` 时显式把列写成 NULL，DDL 的 `DEFAULT '0'` 只对“未提供该列”生效，因此显式 NULL 会绕过默认值。列表接口按启用状态过滤时 NULL 不命中，新建类型立刻从管理界面消失；而 `add_dict_data` 早已采用默认启用语义，类型与数据两入口口径不一致。
- 备注被静默清空：`edit_dict_type` 与 `edit_dict_data` 的 DTO 均为部分更新语义（`status`/`css_class`/`list_class` 都用 `or(existing_*)` 保留现值），但 `remark` 直接 `Set(dto.remark)`。前端编辑弹窗只提交发生变化的字段或未回填备注时，既有备注会变成 NULL。
- `is_default` 值域失守：`DictDataAddDto`/`DictDataEditDto` 的 `is_default` 是 `Option<String>`，服务层仅依赖公共长度护栏；单字符 `"X"`、`"1"` 在 SQLite 原样入库，而严格方言的 `char(1)` Y/N 约定与前端筛选逻辑只认 `Y`/`N`。
- 大小上限边界：FileUpload 与 ImageUpload 的提示文案是“不超过 N MB”，实现却为 `<`，恰好 N MB 的文件被拒；Editor 工具栏同一 `<`，粘贴分支为 `>`，三入口对同一文件给出不同结论。另有 `fileSize=0` 在 FileUpload/ImageUpload 表示不限制，Editor 粘贴分支却把 0 当成 0MB 上限。
- 扩展名判定：`const fileName = file.name.split('.'); const fileExt = fileName[fileName.length - 1]`；`REPORT.PDF` 末段 `PDF` 与配置 `['pdf']` 不命中；配置 `['.docx']` 与 `docx` 永不相等；`pdf` 裸名末段是 `pdf` 反而被当成有扩展名放行，`report.` 尾点也同样误放行。
- URL 前缀与剥离：`indexOf(baseUrl) === -1` 只能说明“整串某处没有 baseUrl”，不能说明“不是已带前缀的站内路径”；例如 baseUrl 为 `/api`，相对路径 `/files/api/nested.png` 会被误拼成 `/api/files/api/nested.png`。回写 `replace(baseUrl, '')` 又会替换 URL 中间第一次出现的位置，外链中若含同片段会被改坏。
- Sortable 过期回调：`setupSortable` 先销毁旧实例，再排 `nextTick` 创建；若回调执行前 `disabled` 变 true、组件卸载或再次 `setupSortable`，旧回调仍会创建实例并覆盖引用，旧实例既未销毁也无法被后续 `destroy` 命中。`onEnd` 直接 `splice(evt.oldIndex, 1)` 在索引缺失或列表已变化时插入 `undefined`。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在字典页面提交前补默认值/备注字段 | 前端每个表单都显式回填 `status` 与 `remark` | 不采用：其它调用方与开放 API 仍可触发，且把服务端数据契约散落到各前端表单 |
| B. 服务端写侧补默认值与部分更新快照并加 Y/N 值域闸（采用） | `add_dict_type` 未传 status 落 `"0"`；`edit_dict_type`/`edit_dict_data` 用 `or(existing_remark)` 保留未传备注；`ensure_yes_no_flag` 统一校验 `is_default` 只允许 Y/N | **采用**：不动迁移与已有合法数据，服务端单点兜底，可被单测直接证伪 |
| C. 放宽 `is_default` 为任意单字符只保 SQLite 兼容 | 保留现有 `garde` 放行 | 不采用：与 DDL 注释和前端 Y/N 语义冲突，严格方言仍会 500 |
| D. 严格方言直接拒收非 Y/N，SQLite 放行 | 按数据库方言分支 | 不采用：同一业务输入在不同部署上结论不同，测试与前端无法稳定依赖 |
| E. 前端三处各自改成 `>=` 并各自修扩展名 | 每组件内部小修 | 不采用：下一处上传入口仍会重新分叉；无法用同一组边界测试锁定三入口 |
| F. 抽 `uploadPolicy` 纯函数单源并让三入口共用（采用） | `isFileTooLarge`（0/负/空为不限制，字节闭区间）与 `isAllowedFileExtension`（空白名单不限制、大小写不敏感、去前导点、拒绝裸名/隐藏文件/尾点）；补纯函数测试与组件行为测试 | **采用**：语义一处定义，三入口同步收敛 |
| G. ImageUpload 仍保留 `indexOf` 作为兼容兜底 | 只把 `replace` 改 `startsWith` | 不采用：归一阶段仍会误拼中间含 baseUrl 的相对路径；两处必须共用前缀判定口径 |
| H. Sortable 改为同步创建并放弃 `nextTick` | 在 setup 阶段直接查询列表元素 | 不采用：TransitionGroup 列表 DOM 尚未挂载时查不到元素；应保留 `nextTick` 并加代次/状态/连接性校验 |
| I. Sortable 回调只依赖 `destroy` 后置空引用 | 不引入代次，靠 `if (sortableInstance)` 防御 | 不采用：过期回调在销毁之后才执行时引用为 null，仍会新建实例，必须同时校验代次与当前 `drag`/`disabled` |

## 4. 落地

### F1 后端子项 A：Y/N 旗标值域闸（`src/common/yn_status.rs`、`locales/zh-CN.yml`、`locales/en-US.yml`）

- 新增 `ensure_yes_no_flag(field, Option<&String>)`：`None` 放行（由调用点补默认值），`Some("Y")`/`Some("N")` 精确放行，其余返回 400 并在错误中点名字段。
- 新增双语错误文案 `error.common.yes_no_invalid`（zh-CN：仅允许 Y=是 / N=否；en-US：must be Y (yes) or N (no)）。
- 新增 `yes_no_flag_boundary_table` 单测覆盖 None、Y、N 与大小写/空串/空白/数字/布尔串等非法值。

### F2 后端子项 B：字典类型/数据写侧默认值与部分更新（`src/service/sys_dict_service.rs`）

- `add_dict_type`：`status: Set(dto.status.or(Some("0".to_string())))`，未传时落默认启用 `"0"`，不再显式写 NULL。
- `edit_dict_type`：在消费 `existing` 之前保存 `existing_remark`，赋值改为 `am.remark = Set(dto.remark.or(existing_remark))`；未传保留原值，显式 `Some("")` 仍可清空。
- `add_dict_data`/`edit_dict_data`：调用 `ensure_yes_no_flag("is_default", dto.is_default.as_ref())?`，且放在 `.or(...)` 移动值之前；`edit_dict_data` 同步保存 `existing_remark` 并保留未传备注。
- 新增 `b555_tests` 四条回归：`add_dict_type_defaults_omitted_status_to_enabled`、`edit_dict_type_preserves_remark_when_omitted`、`edit_dict_data_preserves_remark_when_omitted`、`dict_data_rejects_invalid_is_default_on_add_and_edit`。

### F3 前端子项 A：上传策略唯一实现（`src/utils/uploadPolicy.ts`、`src/utils/uploadPolicy.test.ts`）

- 新增 `isFileTooLarge(sizeBytes, maxMb)`：`maxMb` 为 0/负数/空值视为不限制；用字节比较 `sizeBytes > maxMb * 1024 * 1024`，恰好等于上限放行，避免 MB 浮点误差。
- 新增 `isAllowedFileExtension(fileName, allowedTypes)`：空白名单不限制；大小写不敏感；配置项可带前导点；无点裸文件名、以点开头的隐藏文件、以点结尾的文件均判不合法。
- 新增 5 条纯函数边界测试，覆盖正好上限/超 1 字节、0/负/空上限、扩展名大小写、带点配置、裸名/隐藏文件/尾点与空白名单。

### F4 前端子项 B：三入口大小闸与 FileUpload 扩展名收敛（`src/components/FileUpload/index.vue`、`src/components/ImageUpload/index.vue`、`src/components/Editor/index.vue`）

- FileUpload `handleBeforeUpload` 改用 `isAllowedFileExtension(file.name, props.fileType)` 与 `isFileTooLarge(file.size, props.fileSize)`。
- ImageUpload `handleBeforeUpload` 改用 `isFileTooLarge(file.size, props.fileSize)`。
- Editor 工具栏 `handleBeforeUpload` 与粘贴 `insertImage` 均改用 `if (isFileTooLarge(file.size, fileSize))`，统一闭区间与 `fileSize=0` 不限制语义。
- 更新 `fileSizeGate.test.ts`（新增“恰好 5MB 放行”与“大写扩展名/带点配置放行、裸文件名拒绝”）与 `uploadGuard.guard.test.ts`（静态断言两个 Editor 入口都调用 `isFileTooLarge` 且各自保留错误提示）。

### F5 前端子项 C：ImageUpload baseUrl 前缀判定与剥离（`src/components/ImageUpload/index.vue`、`src/components/ImageUpload/policy.test.ts`）

- watcher 归一改为 `!isExternal(item) && (!baseUrl || !item.startsWith(baseUrl))`，不再用 `indexOf` 误判路径中间含 baseUrl 的站内相对路径。
- 新增 `stripBaseUrl(url)`：仅在 `baseUrl` 存在且 `url.startsWith(baseUrl)` 时剥离开头一段，替换 `listToString` 的 `replace(baseUrl, '')`，外链与 URL 中间同片段不被改坏。
- 新增 `policy.test.ts` 5 条测试：5MB 闭区间与超 1 字节拒绝、`fileSize=0` 不限制、删除时外链及中间含 baseUrl 的站内路径不被改坏、Sortable disabled 竞态与正常销毁。

### F6 前端子项 D：FileUpload/ImageUpload Sortable 生命周期（`src/components/FileUpload/index.vue`、`src/components/ImageUpload/index.vue`）

- 新增 `sortableToken` 与 `destroySortable()`：每次销毁/重建递增代次并清实例，`onBeforeUnmount(destroySortable)`。
- `setupSortable` 在 `nextTick` 回调内校验 `token === sortableToken`、`props.drag && !props.disabled` 以及元素 `isConnected`，过期回调直接丢弃，避免禁用/卸载后补建实例。
- `onEnd` 防御性校验 `oldIndex`/`newIndex` 是否存在、是否相等，`splice` 后判空 `movedItem` 再插入并 emit。
- `fileSizeGate.test.ts` 增加 `sortablejs` mock 与两条生命周期用例：disabled 后过期回调不建实例、切换 disabled 销毁旧实例。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib common::yn_status::` | 3 passed，0 failed，3331 filtered out（含 `yes_no_flag_boundary_table`） |
| 后端 `cargo test --lib sys_dict_service::b555_tests` | 4 passed，0 failed，3330 filtered out（默认启用、类型/数据备注保留、is_default 非法值拒绝） |
| 后端 `cargo test --lib sys_dict_service::` | 8 passed，0 failed，3326 filtered out（b339 1 + b439 3 + b555 4） |
| 后端 `cargo test --lib status_enum_guard` | 5 passed，0 failed，3329 filtered out |
| 后端 `cargo fmt --manifest-path stepby-axum/Cargo.toml -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，编译与检查零 warning |
| 前端 `npx vitest run src/utils/uploadPolicy.test.ts src/components/FileUpload/fileSizeGate.test.ts src/components/ImageUpload/policy.test.ts src/components/Editor/uploadGuard.guard.test.ts` | 4 files / 22 tests passed，0 failed |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端改动 8 文件 `npx eslint`、`npx prettier --check` | 均 EXIT=0，无告警 |
| 完整集成测试 `cargo test --lib integration_tests::sys_config_dict::` | 本机未运行通过：fixture 在 `integration_tests/mod.rs` 重建隔离库后连接 `127.0.0.1:6379` Redis，当前环境 Redis 端口未开放、Docker daemon 未启动 ⇒ 9 条均在 Redis 初始化处 panic，非业务断言失败；本轮字典写侧由 `b555_tests` 在隔离 SQLite `migrated_db()` 上直接验证，集成测试留待具备 Redis 的环境或全量轮复跑 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 字典写侧默认 status | 后端检索 `Set(dto.status)`、`add_dict_type`、`status.or(` | 仅 `sys_report_service.rs` 的 `change_sub_status` 专用 DTO 仍直接 `Set(dto.status)`，该字段已由 `ensure_yn_status` 校验且接口语义要求显式状态；字典类型/数据已对齐默认值口径 |
| 部分更新 remark | 后端检索 `am.remark = Set(dto.remark)`、`existing_remark` | `edit_dict_type`/`edit_dict_data` 已改保留快照；其余命中为明确全量更新语义的服务（新增/覆盖式编辑），未做无条件扩散修改 |
| Y/N 旗标值域 | 后端检索 `ensure_yes_no_flag`、`ensure_yn_status`、`is_default` 写入口 | `is_default` 新增与编辑两入口已接入；其余 Y/N 字段已有 `ensure_yn_flags` 或 `ensure_yn_status` 覆盖，无第二套值域实现 |
| 上传大小计算 | 前端检索 `file.size / 1024 / 1024`、`isFileTooLarge`、`fileSize` | FileUpload/ImageUpload/Editor 三处已改为共享 helper；`views/system/file/index.vue` 仅展示字段无前端大小闸；无剩余内联 MB 换算判据 |
| 扩展名判定 | 前端检索 `.split('.')`、`indexOf(fileExt)`、`isAllowedFileExtension` | FileUpload 已改用共享 helper；其它上传组件使用显式 accept 或文件名正则，无同族 `split('.')` 末段比较 |
| baseUrl 前缀与剥离 | 前端检索 `indexOf(baseUrl)`、`replace(baseUrl`、`startsWith(baseUrl)`、`stripBaseUrl` | ImageUpload 两处已改前缀判定与剥离开头；其余 `replace(baseUrl` 命中已在前轮收敛，无第二套中间替换实现 |
| Sortable 生命周期 | 前端检索 `Sortable.create`、`sortableInstance`、`nextTick(()`、`onBeforeUnmount(` | FileUpload/ImageUpload 两处均加入 `sortableToken`、`destroySortable`、`isConnected` 与 `onEnd` 边界校验；未发现第三处 Sortable 拖拽实例 |

## 7. 已知边界

- 后端字典写侧的 `remark` 保留按“字段未出现在请求 JSON 中 ⇒ `None`”判断；若调用方显式发送 `"remark": null`，反序列化结果同样是 `None`，当前 DTO 无法区分“未传”与“显式 null”，此时按未传保留原值；清空备注应发送空串。
- `is_default` 仅接受大写 `Y`/`N`；小写 `y`/`n` 与 `"0"`/`"1"` 按 400 拒绝，与库表 `char(1)` 和既有数据口径一致，调用方需使用大写枚举。
- 上传大小上限以字节闭区间判断，`maxMb` 支持小数时按浮点乘 1024*1024 计算，极端小数存在常规 IEEE-754 精度边界；`maxMb` 为 0/负数/空值语义一律是“不限制”，但 `FileUpload` 的分片阈值仍由 `shouldChunk` 独立按 8MB 判定。
- `isAllowedFileExtension` 仅处理最终扩展名，不识别复合扩展名（如 `.tar.gz` 只按 `gz` 判定），也不做 MIME 嗅探；本轮不改变既有“扩展名白名单 + 服务端校验”的契约。
- ImageUpload 的 `stripBaseUrl` 只剥离出现在开头的 `baseUrl`；若同一站内有多个等价前缀（如绝对域名与相对路径混用），仍需调用方统一使用 `VITE_APP_BASE_API` 口径。
- Sortable 生命周期修复覆盖 `drag`/`disabled` 切换、卸载与重复 setup 的过期回调；Sortable 自身在拖拽过程中的 DOM 操作未改，键盘可达与移动端触控仍取决于弹层/组件既有设计。
- 本轮按每十轮一次全量测试的约定只跑变化面/影响面测试，未跑全量测试；改动无数据库迁移、路由变更或新增依赖，但完整后端集成套件依赖外部 Redis，当前机器未具备该环境。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `1340028b9d2ab048bbbd0494b817a00ab97c500c`、后端 `d5c3dec5b64fd7bd77f984cab76d87b0f3d751bd`、前端 `7ec29076c94dec42d62d953c90ab2395cf63ab3f`。
- 后端代码提交 `bed2a08d6251b18a5128f90585c7c3e69e0db357` `fix(backend,b555): default dict status, preserve remark on partial edit and validate is_default`（4 文件 +271/−6）。
- 前端代码提交 `f52ce6d111393342258cb4bac3bd012cc0f72cb7` `fix(frontend,b555): unify upload size and type policy and guard sortable lifecycle`（8 文件 +376/−61；pre-commit 钩子对 8 文件执行 `eslint --fix` 与 `prettier --write` 成功，提交后复跑变化面 vitest 22 passed）。
- 悬挂提交审计：首次只读审计基线 43 枚无新增；前端提交产生 1 枚 lint-staged 自动备份 `0a06e6ded959f5e92782af1969108d9a17ddfdf3`。按树哈希尺核对：`0a06e6d^{tree}` 与 HEAD `f52ce6d^{tree}` 逐字符相同（`27d1ec1ce0fee696835058da654e2b9435b4d83a`），`git diff --name-only 0a06e6d HEAD` 为空 ⇒ 无独有内容缺失；以旧归档 tip `5bbd4d901e4f16c2a2c75f781e8907cd6212b485` 与备份枚为父生成包装 `b8cf807bf6a0ac2b61d74d2a86f95a4e6fac696d`（tree=HEAD^{tree}）并前移 `refs/archive/lint-staged-backups`，两枚 `merge-base --is-ancestor` 核对通过。证据已写入 dispositions，`--update-baseline` 后 archived 段由 368 增至 369，只读审计维持 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b555_graphify.log`（EXIT=0）：增量重提取 26/2753 个扫描文件，重建 45823 nodes / 95563 edges / 1667 communities（b554 为 45758 / 95459 / 1673）；保留 402 saved labels，267 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个 `uploadPolicy.test.ts` 无可提取符号；`graphify-out` 已被 ignore，不纳入提交。
- 文档门禁（`python scripts\run-gates.py --only doc --log _b555_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 230s，EXIT=0；docgate 204.5s、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum 全 PASS）。
- 11 项手工守卫逐项运行并打印 EXIT：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 全部 EXIT=0（日志 `_b555_guard_*.log`）。
- 根仓首提交 `0b8a306d32195d7d891f73e0c2bff0a6bdd543fa` `docs(b555): record dict write contracts, upload policy unification and dangling audit`（本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针）。
- 收尾文档门禁（`_b555_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 179s，EXIT=0）；收尾 11 项手工守卫逐项 EXIT=0（日志 `_b555_guard_final_*.log`）；终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/common/yn_status.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/sys_dict_service.rs`
- 修改：`stepby-vue/src/components/Editor/index.vue`
- 修改：`stepby-vue/src/components/Editor/uploadGuard.guard.test.ts`
- 修改：`stepby-vue/src/components/FileUpload/index.vue`
- 修改：`stepby-vue/src/components/FileUpload/fileSizeGate.test.ts`
- 修改：`stepby-vue/src/components/ImageUpload/index.vue`
- 新增：`stepby-vue/src/utils/uploadPolicy.ts`
- 新增：`stepby-vue/src/utils/uploadPolicy.test.ts`
- 新增：`stepby-vue/src/components/ImageUpload/policy.test.ts`
- 新增：`docs/optimization/quality-batch-555-2026-12-17.md`
- 修改：`CHANGELOG.md`