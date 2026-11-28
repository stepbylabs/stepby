# 质量优化批次 b380（2026-11-29）

## 一、本轮定位：十轮节点全量验证 + 依赖安全审计 + 全语义面复核

b374–b379 六轮把「判据面」语义全部收口（排序号/联系方式/URL/yn 状态与旗标/menu_type）。
本轮为 b370 后第 10 轮，按节奏约定执行**全量测试**，并对历轮未覆盖的语义面做一轮
系统性复核扫描（每面给出判定与证据）。

## 二、全语义面复核结果（逐面判定）

| 语义面 | 判据/证据 | 判定 |
|---|---|---|
| 枚举分发行（sex/notice_type/data_scope/op 等） | b379 台账盘点表 | ✓ 全收口 |
| yn 状态/旗标 | `status_enum_guard` 29 入口 9 文件（b377/b378） | ✓ |
| menu_type | b379 白名单闸 + 形状锁 | ✓ |
| 分页参数 | `page.rs` MAX_PAGE_SIZE=100 / MAX_PAGE_NUM / `page_args_capped` | ✓ |
| 前端 pageSize 选项 | Pagination 默认 `[10,20,30,50]`，无页面覆写、无 URL query 注入面 | ✓ 与后端上限无漂移 |
| LIKE 通配符 | `common::like_escape` 单源（b309），60+ 处统一 | ✓ |
| ORDER BY 注入 | b379 §一排除面复核：白名单映射零拼接 | ✓ |
| 导入行数/字节 | `MAX_IMPORT_ROWS`=10000 + `MAX_IMPORT_SIZE`=5MiB + UserImport 闸 | ✓ |
| 导出行数 | `EXPORT_MAX_ROWS` + N5 截断探测 | ✓ |
| i18n 键完整性 | `i18n_keys.rs` 双语文件存在性总锁 + 中间件本地化行为测试 | ✓ |
| 上传安全 | 扩展名白名单（UploadConfig）+ 路径穿越防护 + `../it-evil.txt` 集成测试 | ✓ |
| 密码策略 | `validate_password_complexity` 单源；创建/重置/修改/注册四入口同判据 | ✓ |
| 部门树 ancestors | 事务 + `update_children_ancestors_conn` 单 SQL 前缀交换（方言分支+参数化）+ 写闸 | ✓ |
| cron 展示时区 | b335 已闭环（`next_valid_time_with` 纯函数 + 形状锁） | ✓ |
| 前端定时器泄漏 | setInterval/clearInterval 10/10 配对（逐处核对了清理路径） | ✓ |
| 前端监听器泄漏 | 逐文件 add/remove 对比：不平衡点全部核实（全局生命周期无需移除 ×2、注释行误计 ×1、toolbar 随实例 DOM 回收 ×1） | ✓ |
| console.log 残留 | 生产源码 0 处 | ✓ |
| fs 阻塞面 | `fs_outside_blocking` 17 处逐点核实：全部为「同步 fn 由调用方 spawn_blocking 包裹」的误报或 fd 交接（File::create 交子进程 stdout，tokio 标准模式） | ✓ |
| 生产 panic 面 | `rust_hygiene_scan` unwrap_expect 75 处全部为穷尽匹配不变量（`unreachable!`）/启动期/迁移期 expect，扫描器 docstring 明示可保留 | ✓ |

## 三、依赖安全审计（cargo audit + pnpm audit）

### cargo audit（690 依赖）

- **vulnerability：0 条**。
- warnings 15 条，全部为间接依赖的 unmaintained/unsound：
  - `arrow-data`/`heapless`/`rustix`：datafusion 传递依赖的 unsound 公告，
    本项目攻击面（报表 SQL 查询）不触达 arrow 内部数组编码路径，随 datafusion 升级自然消解——记档不立案。
  - `chrono`/`chrono-tz` unmaintained（RUSTSEC-2026-0543/0555）：系作者维护状态声明
    （0.4.45 仍在发布，仓库实际活跃），本项目 60+ 文件的时间语义全部建立在 chrono 上
    且被历轮测试钉死；全仓替换 time/jiff 属高风险重构而非缺陷修复——记档不立案，
    待生态状态明朗再评估。

### pnpm audit（官方 registry；npmmirror 镜像无 audit endpoint）

- **39 条：16 high / 16 moderate / 7 low**。修复分三档：

| 档 | 处置 | 明细 |
|---|---|---|
| 运行时大版本升级 | 直接升 | `vue-i18n ^10.0.8 → ^11.4.24`（`=10.0.8` 被精确点名、10.x 分支无补丁；v11 破坏点=Legacy API/v-t 弃用与 tc/$tc 移除——项目 `legacy: false`、0 处 `$tc`/`v-t`，零破坏） |
| devDependencies 补丁版 | `vitest` 族 `4.1.10 → 4.1.12`（修 `@vitest/mocker`） | |
| 传递依赖补丁钉版 | `pnpm.overrides` 带范围 selector（只升老版本、不动已达标解析） | `follow-redirects ^1.16.3`（axios 链 high）、`markdown-it ^14.3.3`（md-editor-v3 链 high）、`braces ^3.0.3`、`postcss ^8.5.23`、`micromatch ^4.0.8`、`decode-uri-component ^0.5.1`、`undici ^8.12.2`、`fast-uri ^4.2.3`、`serialize-javascript ^7.1.3`、`postcss-selector-parser ^6.1.5` |
| 不强升（跨 2-3 个大版本，overrides 会破坏 callback API 工具链） | 记档 | `glob`（eslint 树，7→14）、`minimatch`（eslint/test-utils 树，9→11）——均为 devDependencies 不进产物 |
| 上游无修复版 | 记档 | `quill 2.0.3`（=2.0.3 即最新，patched `?`；low 且经 @vueup/vue-quill 包装） |

- 修复后以 vue-tsc + 全量 vitest + vite build 三验证兜底（§五）。

## 四、全量测试（十轮节点）

后端：`run-gates.py` 全量 127 把（结果见 §五）。前端：全量 vitest + vue-tsc + vite build 三验证。

**全量 vitest 抓出 3 个既有失败文件**（stash 实验证实与本轮改动无关——b376 干净树上同样红，
属历轮变化面测试漏抓），全部修复：

1. **`flowEdgeForm.guard.test.ts` L3（判据被注释长度决定）**：固定 600 字符窗口被
   b366 补的占闸注释挤爆，`await validateForm(addEdgeFormRef.value)` 恰落切片边缘被截断
   ⇒ 判据的成立与否由注释长度而非代码决定。修法：改用**花括号配平函数体切片**
   （与 `uploadGuard.guard.test.ts` 同款 fnBody），结构性消除窗口脆弱性。
2. **`externalLink.guard.test.ts`（websocket.ts 旁通判定）**：真实树扫描抓出
   `utils/websocket.ts:67` 的 `/^https?:\/\//i.test(base)`。回码定性：resolveWsUrl 判定的
   是「WS base 配置是否显式 http(s) 绝对地址」——与豁免清单里 http-debugger 同族
   （入参配置校验语义，刻意排除协议相对 `//`，`//` 回退页面 host 是设计行为）；
   isHttp（indexOf 宽松）与 isAbsoluteUrl（含 `//`）语义均不等价，硬套会改变行为。
   修法：**入豁免清单带理由**（豁免腐化自检要求条目仍命中，锚定正则在此是唯一正确判据）。
3. **`fieldLimits.guard.test.ts`（对账正则失配多子句形态）**：后端 `user_name`/`password`
   的 garde 已改为**两个并列 length 子句**（`length(chars, max = N), length(min = M)`
   ——max 走 chars、min 走字节的混合语义），旧正则要求单子句内同时出现 min/max
   ⇒ 匹配失败误报"后端无约束"。修法：正则改抓整个 `#[garde(...)]` 属性体（允许一层
   嵌套括号），多子句 AND 语义合并取 min 最小值/max 最大值。修复后对账通过
   ——**前端 FIELD_LIMITS 常量本身无漂移**（userName 2-30 / password 5-20 与后端一致）。

## 五、全量门禁结果与收尾

- **门禁电池**（`run-gates.py` 全量 127 把，1704s）：首跑 **PASS 117 / FAIL 3 / UNRUN 7**（FAIL 短路致 UNRUN）。三把 FAIL 逐把定性并全部闭环：
  1. `libtest`：2833 passed / 1 failed——`sys_role::test_role_list_create_time_filter` 时区伪缺陷（§四补叙：`parse_query_end` 本地日语义 vs 测试拿 UTC 日期段当窗口；修 day 派生为 Local，**在失败时段内单跑通过**——旧代码+凌晨=红有门禁日志、新代码+凌晨=绿，证据链完整）。横向检索其余 4 个时间窗口测试均为固定历史日期，无同款。
  2. `vitest`：门禁 20:41 启动早于测试修复（20:54–21:00）——修复后复跑 **357 文件 / 3234 用例全绿** ×2。
  3. `dangaudit`：本轮 lint-staged 新增 2 枚（`ac377d1` stash 实验残留 + `60d4571` 提交备份）——按流程 `commit-tree` 双父并入 `refs/archive/lint-staged-backups`（85fc6b1）+ dispositions 逐枚证据（树哈希尺对账）+ `--update-baseline`；复跑全绿（27 枚基线内无新增，archive 覆盖 244 枚）。
- **fmt / clippy -D warnings**：零警告（axum 改动后复验）。
- **vue-tsc**：0 error（vue-i18n v11 与测试修复后双次复核）。
- **vite build**：成功（16.3s；chunk 分包健康：pdf 915KB/echarts 624KB 独立懒加载 chunk，首屏 index 165KB 正常）。

## 六、提交

- stepby-vue `b4d1813`：依赖安全治理 + 3 个既有测试失败修复（6 文件）。
- stepby-axum：时区伪缺陷测试修复（sys_role.rs 单文件）。
- 根仓：台账 + CHANGELOG + 基线 JSON + 子仓指针。
- 悬挂：新增 2 枚已归档登记（见 §五），无遗留。
