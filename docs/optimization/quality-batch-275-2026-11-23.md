# 质量批次 b275（2026-11-23）

- **轮次**：第 48 轮·变化面轮（全量断面 b267；全量触发点 b280/第 50 轮）
- **来源**：本轮开场时工作树已有 b275 遗留改动（标注 AI-2/AB-1/AG-1/AJ-1/AK-1，上一会话被 429 中断未收口）。主审接手后逐项回码坐实 + 端到端复现，并在验证过程中发现 b273/b274 引入的 4 处既存守卫假红，一并修复。
- **扫描方式**：遗留改动 5 组全量复核 + 变化面全量 vitest 门禁暴露既存回归 + 四维度同类横查。

## 1. 落地项

### 门禁脚本（根仓）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AI-2 | `ci_checkout_guard.py` 的 `SUBREPO_REF_RE` 强制尾随 `/` 且只扫 `run:\|` 块 ⇒ `working-directory: stepby-axum`（defaults/step 级，无斜杠）、run 内 `cd stepby-vue` 两种真实形态逃逸，"引用了子仓却没 checkout"假绿 | 正则放宽为词边界+可选尾斜杠；采集面从 run 块扩到整个 job body；排除 checkout with 块/strategy 矩阵/声明行/注释三类非引用形态，避免自证假红；补 3 组合成夹具 | 中低 |

### 后端（stepby-axum）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AB-1 | `data_rule_service::list` / `scim_group_service::admin_list` 两个 service 入口用 `offset_of(page, size)` + `.limit(size)`，size 未封顶 ⇒ 绕过 handler clamp 直接调（内部编排/未来复用）时 `size=u64::MAX` 退化为近全表读 | 两处改走 `page_args(page, size)` 单一事实源（offset 由封顶后 limit 派生）；新增 `service_list_entries_derive_limit_from_page_args` 形状锁（含真实源码采集面 + 裸 limit 反例活性） | 低 |

### 前端（stepby-vue）

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| AJ-1 | `passwordRule` 四处密码规则写死 `min:6`，与后端 garde `5..20` / `FIELD_LIMITS.password {min:5,max:20}` 漂移 ⇒ 5 位合法密码被前端误拦（前端拦后端放）；i18n 两语言文案同样写死 6/20 | 四处规则改从 `PWD_MIN/PWD_MAX`（源自 FIELD_LIMITS）取值；6 条文案参数化 `{min}/{max}`；补 L6 双守卫（规则不写死 + 文案参数化）与边界用例 | 中低 |
| AG-1 | `resetRoutes` 的 `constantRouteNames` 只 map 顶层 name，而真实 router 的 `Index`/`Profile` name 挂在 `extraConstantRoutes` 的 children 上、顶层无 name ⇒ 集合为空，getRouters 抖动失败时这两个具名路由被误删且不重注册，首页/个人中心塌成空 Layout（用户须整页刷新） | 新增 `collectRouteNames()` 递归收集全树 name；resetRoutes 改用它；旧 mock 的假绿形状改为真实 router 形状；新增 `routeNames.guard.test.ts` 直接引真实 router 定义（不经 mock）锁死嵌套具名 | 中 |
| AK-1 | `i18n-keys.test.ts` 的 `KEY_RE` 强制点分且只认 `t/tc` ⇒ 单词键 `t('submit')`、`$t('foo')`、`$te(...)` 全部逃逸，新增这类键漏定义时不报（渲染裸键） | 正则放宽为点分段可为 0 + 覆盖 `t/tc/te` 与 `$` 前缀；改用 `muteComments`（剔注释保字符串）避免放宽后注释示例假报；补可证伪夹具 | 低 |
| VUE-1（既存回归，b273/b274 引入） | 4 个守卫（`latestRequest`/`useCrudTable.stubApi`/`pageSizeLimit`/`loadBeforeWrite`）在 b273 引入的 `flow/designer` 本地 uiKey 与 oauth/provider 模板反引号插值上假红/假绿：①合法本地发号器被形状锁误报；②`muteNonCode` 直接扫完整 `.vue` 时模板属性反引号插值让状态机脱轨、吞掉整个 `<script>`，使真实违规与合成违规同时不可见；③差异法活性把合成违规追加到 `</script>` 之后（采集面外）恒不成立 | ①合法发号器入 `AD_HOC_ALLOW` 带理由；②新增共享工具 `maskVueForScan(src, isVue, opts)`（含成对 script 才剥模板、按扩展名判定而非文本猜），stubApi/pageSizeLimit/loadBeforeWrite 主判定复用；③活性测试改用 `plantInVueScript` 把合成站点插进 `<script>`，纯展示 SFC/代码片段跳过并计入适用分母；补工具自测夹具 | 中 |

## 2. 同类横向检索（四维度铁律）

- **AB-1 族**（`offset_of(page, raw_size)` + `.limit(raw_size)`）：全 service/repository 扫描 30+ 处分页点，逐点判定——`page.offset()`（PageDomain 自带 clamp）、`page_args` 派生、函数参数 `offset/limit`（handler 已封顶）三类均同源，无第二处"service 入口裸收 size 又用它同时算 offset/limit"的形态；唯一命中即本批两处。
- **AJ-1 族**（前端密码长度写死）：`resetPwd.vue` 3 处 `:maxlength="20"` 与后端 max=20 一致且属 HTML 输入上限（防超长后提交才报错），非规则校验 min 漂移，判有意设计不立项；两语言 auth 文案全文扫描无残留写死 6/20。
- **AG-1 族**（只 map 顶层 route name）：全前端 `\.map(r => r.name)` 裸用点仅 `e2eSuiteScanKit.ts:696`（那是掩码块的 name，非路由），无同类点。
- **AK-1 族**（i18n 键正则形状）：`muteComments` 保字符串剔注释的语义经 `e2eSuiteScanKit.test.ts` 双向锁死；全树 `t()/tc()/te()` 调用 4000+ 处，新正则采集结果由可证伪夹具钉住。
- **VUE-1 族**（完整 `.vue` 直接过 JS 掩码器）：核查其它 `muteNonCode(readFileSync(.vue))` 点（`ajaxResultType`/`blobTimeout` 守卫）——其扫描文件无反引号插值模板、且判定不依赖"插入合成违规到 script"，当前无受害者；`maskVueForScan` 为**新增**函数、未改既有工具行为，对既有调用方零影响。关键教训：判断"是否 SFC"必须按扩展名由调用方给，不能靠文本里 `<script` 字样猜（`listPageSurface.ts` 文档注释里有成对 script 示例，靠文本猜会整份置空）。
- **AI-2 族**（CI 子仓引用采集面）：`ci_checkout_guard` 唯一入口；兄弟门禁 `cicheckout`/`cicheckoutsynth` 均 PASS；`working-directory`/`cd`/`path:` 三形态均由新夹具覆盖。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 最终门禁全集 | `run-gates.py --only vitest/vuetsc/eslint/docnum/dialect/pgscan/pcdisc/dangaudit/rusthyg/cfgstruct/linkaudit/tenant/cfgparity/eolcheck/cicheckout` | **PASS 23 / FAIL 0 / UNRUN 0** |
| 前端 5 相关测试文件 | `vitest run e2eSuiteScanKit + latestRequest + stubApi + loadBeforeWrite + pageSizeLimit` | **54 passed** |
| 前端 5 项 b275 原测试 | `vitest run i18n-keys + permission + routeNames.guard + passwordRule + fieldLimits.guard` | **48 passed** |
| 后端 page 守卫与编译 | `cargo test --lib common::page::tests` / `cargo check --lib` | **18 passed / EXIT=0** |
| ci_checkout_guard | `--selftest` / 本体门禁 | **SELFTEST_OK / 通过** |
| 行尾 | `eol_discipline.py` | 三仓全绿 |

> 验证中途发现 4 个既存 vitest 守卫失败（b273/b274 引入），修复后全量 vitest 门禁 PASS。
> 为确认失败是否本轮改动引起，曾临时 `git stash` 在干净 HEAD 复跑——确认既存后 `git stash pop` 完整恢复（blob 逐字符核对一致），该临时 stash commit `3faf36d` 已在 dangling 基线登记 disposition 证据。

## 4. 悬挂提交

- 起点审计 21 枚（b274 已登记，无新增）。
- 验证过程自造 1 枚临时 stash 悬挂 `3faf36d`，内容已完整恢复（`git hash-object` 逐字符核对 blob 一致），登记 disposition 并按 `--update-baseline` 并入基线。
- vue 仓提交时 husky lint-staged 生成 1 枚 WIP 悬挂 `01ffcce`。树哈希尺核对：WIP tree ≠ HEAD tree，差异仅 3 文件的 **prettier 纯格式改动**（引号统一/折行合并/对象展开，无逻辑变化），格式化后的 HEAD 已过 102 例测试 ⇒ 内容完整落地。双父包装 `fd046d9f` 前移 `refs/archive/lint-staged-backups`，写 disposition 证据并更新基线。
- 终点审计：合计 22 枚（含 2 枚本轮新登记），无新增不可达提交。

## 5. 提交

- 提交序：axum `418b9ef`（AB-1）+ `00b8475`（fmt 归一）→ vue `81e934a`（AJ-1/AG-1/AK-1/VUE-1）→ 根仓 `35df2e1`（AI-2 + gitlink + CHANGELOG + 台账 + 悬挂基线）。悬挂基线尾随提交。
- 三仓 tracked 干净、gitlink 一致、无残留临时探针文件。
