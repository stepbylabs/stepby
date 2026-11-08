# b163 定向批台账（2026-11-08）：租户供给全链路判据 + 豁免表错理由修正（对账缺口 3→1）

## 0 读数一览

| 面 | 读数 | 证据 |
|---|---|---|
| F166（租户供给全链路，F166+F0 = **4 项判定 / 4 通过**、EXIT=0） | ① 开租户 `code=200 tenant_id=2645 管理员=t65b4ce54_admin 初始密码已返回一次`；② `清单内能力泄漏=[]`、tenant-space 目录在场、路由数 54；③ `用户5188删除=200 租户删除=200 本租户仍在列表=false` | `D:/tmp/b163_f166_r4.log`（权威）/ r1（422）/ r2（②误判泄漏）/ r3（③被探针残留污染）为首跑迭代存证 |
| 新页单页取证（a11y ×2 + cw ×2） | **my-domain：a11y 10/10、cw 11 类信号全 0；my-nav：同**——两页健康，补清单即被三套采集面覆盖 | 本节 + 终端留痕（`b163` 后台链输出） |
| actgate 全量（清单 69→71） | update（首两轮被棘轮拒绝——§5 根因）→ 权威轮 **463 动作 / 覆盖 462（99.8%）/ 点击 395 / backlog 42 / stateLocked 26**；对账行 `后端页面 60 / 清单 71 ⇒ 缺口 1（豁免 1）/ 冗余 12（豁免 12）`；gate **71:71 页落定 / 99.8% ≥ 99.8% / backlog 42→42 / stateLocked 26→26 / 行内面 98.5%（分母 65）/ `✅ 逐页明细与基线完全一致`** | `D:/tmp/b163_act_update3.log` + `D:/tmp/b163_act_gate2.log` |
| 文档族 34 把 | **PASS 34 / FAIL 0 / UNRUN 0**（65s；`docnum` ✅ JSON 22 项 + 派生 1 组——首轮 3 处漂移是我把 AGENTS actgate 行首段写超锚正则的 120 字上限并让首个冒号提前，按锚重构行首段后过；`prettier` 848 / 0；`mdtable` 172 份；`plan` 现打 **166 功能**；`docdelta` 采集面 4 份 `.md` ⇒ `R1 0 / R2 0`） | `D:/tmp/b163_doc_family2.log`（权威轮；§8 是它之后唯一的 `.md` 写入） |
| 悬挂提交审计 | lint-staged 备份 d155bb4 差 1 文件 ⇒ **语义等价尺**（blob json.loads 逐值相等）⇒ 归档 `2cbe17e`，dispositions 102→103（首版登记误写已自纠），复跑 0 枚新增 | `docs/optimization/dangling-audit-baseline.json` |

## 1 立项与第一假设被推翻（两段式甄别）

- **立项假设**：豁免表最后两条"真实但从未被采集面扫过"的租户侧页面（/tenant-space/my-domain、/tenant-space/my-nav）只出现在租户会话 ⇒ 计划 F166 = 建租户 → 租户管理员登录 → 租户会话访问两页。
- **实测推翻**：平台管理员的 getRouters **就有**这两条（菜单 3900/3627 挂在目录 3950 下，component 指向 system/tenant/{domain,nav}/index；租户管理员登录后 getRouters 的 /tenant-space 节点 `children: null`）。b158 豁免理由"平台管理员的菜单树不出现，租户会话才可达"**与事实相反**——b158 的对账差集本来就是从平台树展平的，两页从未被扫过只是清单编制时漏了。
- **设计依据查证**：租户树 children=null 是设计内行为——`system:tenant:domain:` 在平台专属 perms 前缀清单（`sys_tenant_service.rs:104`），租户初始化按清单剔除菜单，防"菜单可见但请求一律 403"的假入口。
- **重定向后的更优解**：两页直接补进共享清单（平台会话可达 ⇒ 三套采集面自然覆盖），豁免表删两条错理由（缺口 3→1）；F166 改判**租户供给业务流本身**（开通/凭据/平台页不泄漏/清理闭环）——这条业务流此前零覆盖，且含安全语义。

## 2 F166：租户供给全链路（三条判定）

- ① 开租户：POST /system/tenant（必填仅 tenantName；**入参/出参均 camelCase**——DTO/Vo 均 `serde(rename_all="camelCase")`，首跑按 snake_case 发 422 实证）——同事务开通返回一次性管理员凭据（`adminUserName` + `adminInitPassword`，仅此一次；`must_change_pwd='0'`：密码作为知识随初始化分发，sys_tenant_service.rs:1495 注释）。
- ② 租户管理员登录成功且 getRouters **不泄漏平台专属页**（/system/tenant、/system/user、/system/role、/monitor/cache、/tool/gen、tenant-space 两页）——能力位剔除的安全语义正面实证。
- ③ 清理闭环：租户 remove **拒绝带用户的租户**（`error.tenant.has_users`，:1872；软删用户 del_flag≠'0' 不计数）⇒ 先删管理员用户再删租户 ⇒ 断言租户列表回空。测试不留垃圾数据也是判据。

## 3 首跑自曝（都是判据的坑，产品无恙；三跑全绿）

1. **r1 → 422**：入参按 Rust 字段名 snake_case 发 `tenant_name`，而 `TenantAddDto` 是 `serde(rename_all = "camelCase")` ⇒ 422。修：`tenantName`；响应同（TenantVo camelCase：`tenantId` / `adminUserName` / `adminInitPassword`）。教训：**后端 DTO 命名以 serde 属性为准，不猜**。
2. **r2 → ② 误判泄漏**：把 /system/user、/system/role、/system/tenant 当"平台页泄漏给租户"——实测租户管理员本就有**租户域内**的用户/角色管理（多租户正常功能），/system/tenant 更是**功能性自视**（租户 token 实测 `get_info` 200；remove/add 才被 `ensure_platform_operator` 挡住）。修：② 改为断言 `PLATFORM_ONLY_PERM_PREFIXES`（tenant.rs:192）清单内能力的路由缺席（gen / httpDebug / cache / alert / tenant-space 两页）——设计文档钉住的契约是"清单内能力不出现在租户菜单（防假入口）"，不是"平台所有页对租户不可见"。
3. **r3 → ③ 被探针残留污染**：立项探针建过租户 2643 未清理，③ 断言"列表回空"红了。修：断言**本租户缺席**（`list.some(t => t.tenantId === tenantId) === false`）——断言要与环境中其它合法数据无关。探针残留当场清掉（删用户 → 删租户 → 列表回 0，手动链路同时验证了 ③ 的绕行路径）。

## 4 两页单页取证（平台管理员会话）

- `/tenant-space/my-domain`：a11y **PASS=10 FAIL=0**；collect-warnings **11 类信号全 0**（sig/console/pageErr/reqFail/http≥400/biz/toast/dialog/i18nLeak/brokenImg/404 全 0）。
- `/tenant-space/my-nav`：同上，**10/10 + 全 0**。
- 结论：两页健康，补清单即被三套采集面覆盖，无产品缺陷需要修。

## 5 actgate 基线刷新与第 4 条自曝（点击证据窗被 prettier 折行推出窗外）

- **首两轮 update/gate 双双被棘轮拒绝**：`补测队列新增（工具栏侧）/system/aiConfig：关闭此标签`——覆盖率/backlog 之外的**第三道守卫**（点击证据回归）拦下了基线放松。这不是抖动（两轮复现）。
- **根因**：`interacted()` 的点击证据是**源码静态判定**（动作名 ±3 行内出现真实 `.click(`，b153 契约）。b162 的 prettier --write 把 F165 ③ 的单行点击助手折成 5 行，`.click(` 距名称行从 2 推到 6 ⇒ 证据静默消失。b162 当时判"actgate 零变化"跳过复跑，漏检到本批。
- **修复三件套**：① main.mjs 证据行用 `// prettier-ignore` 钉住并实测 prettier 后行距仍 ≤3；② **actsynth 自检 +1 条真实源码看守**（`evidenceWindowGuards`：对已知依赖套件源码证据的动作名断言 ±3 窗在场——合成用例测不出排版破坏，真实源码断言能让它免凭据、在电池内就红）；③ 重跑权威轮全绿（aiConfig `bl=[]`、点击 395 恢复）。
- **新页动作面 a=0 的核实**：my-domain 唯一按钮是失败重试链（`v-if="isPlatform && tenantOptionsFailed"`，扫描时未触发）；my-nav 的 12 个按钮全在租户侧条件分支（`v-if="!isPlatform"` 等）⇒ 平台会话下 0 动作是诚实读数，非采集面盲区（页面本身 a11y 10/10 健康）。

## 6 验证与影响面

- **改动面**：`stepby-vue/tests/e2e/main.mjs`（F166 + 证据窗修复）、`route-list.mjs`（+2 页、豁免表 -2）、`action-inventory.mjs`（actsynth +1 真实源码看守）、`action-inventory-baseline.json`（69→71 页重生成）。产品源码零改动，嵌入产物未重建（入口 `index-C3LAVxzp.js` / 163287 字节）。
- **受影响面全部整跑**：F166（4/4）、两新页 a11y/cw 单页取证（各 10/10 + 全 0）、actgate update+gate 权威轮（全绿）、actsynth 自检（含新看守）。
- **对开发库的影响**：F166 的租户供给链路写入全部闭环清理（③ 断言本租户缺席）；立项探针残留（2641/2643 两租户及其管理员）已当场清掉，租户列表回空。
- **对账面现状**：豁免表仅剩 `/dashboard/index`（别名，理由成立）；缺口 1 = 该豁免自身。

## 7 按实登记

- **收口**：b158 豁免表的 2 条错理由（tenant-space 两页）删除——豁免表仅剩 dashboard 别名 1 条且理由成立；对账缺口 3→1。租户供给业务流（开通/凭据/能力位剔除/清理闭环）从零覆盖变为常驻判据。
- **新登记 N-163-A**：F166 ② 断言的能力位剔除清单（`PLATFORM_ONLY_PERM_PREFIXES`）与租户菜单的对应关系是**当轮实测**（children=null）；若后端将来给租户开启 domain 能力位，② 仍然绿（断言的是"清单内能力缺席"，届时清单项不变则仍成立）——但"租户开启能力位后的两页健康"属另一条链路，未测。
- **新登记 N-163-B**：点击证据窗的静态判定（±3 行）本质上是"测试源码排版是契约"——prettier-ignore 只钉住了已知的一处；将来新增跨文件证据动作时必须同步加 `evidenceWindowGuards` 条目（看守只保护已登记的名字）。
- **N-161-C 维持**：全量轮按十轮节奏顺延。

## 8 悬挂提交审计

本批前端提交 `ec9ad20` 留下一枚 lint-staged 备份 **d155bb4**：树哈希尺**不成立**（^{tree} 与提交后 HEAD^{tree} 差 1 个文件 = action-inventory-baseline.json，仅钩子 prettier 把展开数组折叠成单行）——改用**语义等价尺**（与 b160 的 9bc17da 同尺）：两棵树的 blob 各自 json.loads 后 dict 逐值相等（实测 True）⇒ 内容零缺失。并入归档引用（新 tip `2cbe17e`），`dispositions` **102 → 103 条**；复跑 `dangsynth` / `dangaudit` **PASS 2 / FAIL 0**。

**登记自纠**：首版处置误写成"树哈希逐字符相同"（照抄了上一枚的尺，没先量）——提交 dangaudit 前核对 diff 数时发现差 1 文件，当场实测语义等价后重写处置文本。教训同 b162 §2：**先量再写，结论跟着证据走**；本节是文档族权威轮之后唯一的 `.md` 写入，其后的字节由最终提交定版。
