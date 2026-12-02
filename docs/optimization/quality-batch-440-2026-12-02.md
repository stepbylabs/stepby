# b440（2026-12-02）变化面轮 —— 「同一个字段，站内有两套词」

## 本轮真正的课题

b439 修的是"字典英文列被折叠"，收尾时我沿着那条线问了一个更一般的问题：
**还有哪些地方，同一个字段在站内有多套文案来源？**

b439 只在 `MyLoginPanel` 抓到一处（同页下拉走字典、表格列手写分支）。本轮把
「页面 + 导出」、「status + noticeType」、「status 的 15 处 vs 5 处」一起扫，
发现这不是孤例，而是一种**会持续复发的写法**——而且每条都自带"看起来没问题"的外表。

## 一、`status` 字典判据：5 处手写分支（已修）

### 立案取证

`sys_normal_disable` 字典（0 正常 / 1 停用）是全站 `status` 字段的唯一事实源，
15+ 个列表页都走它。但下列 5 处手写了等价二元分支：

| 文件 | 原写法 |
|---|---|
| `report/dataset/index.vue` | `status === '0' ? t('common.enabled') : t('common.disabled')` |
| `system/dataRule/index.vue` | 同上 |
| `system/dict/detail.vue` | `status === '0' ? t('dict.detail.normal') : t('dict.detail.disabled')` |
| `system/user/view.vue` | `status === '0' ? t('common.normal') : t('common.disabled')` |
| `system/tenant/nav/index.vue` | `status === '1' ? t('tenantNav.statusDisabled') : t('tenantNav.statusNormal')` |

后端三处各自的校验都指向同一值域：
- `report_dataset_service` 三处 `ensure_yn_status`（0/1）
- `sys_tenant_nav_service::STATUS_DISABLED = "1"`
- 数据权限走 `sys_data_rule.status`

后果：管理员在字典页把"正常/停用"改成语境更贴切的词（如"启用/冻结"）后，
这 5 页不跟随——同一个 `status` 在站内出现两套措辞。
**注意这 5 页是同时存在的**（不是历史孤例），说明"手写等价分支"在持续复发。

### 落法

五处统一改成 `selectDictLabel(sys_normal_disable, …)`，各自补 `useDict('sys_normal_disable')`。

### 一个必须记录的坑：`selectDictLabel` 未命中返回**原值**

```ts
if (actions.length === 0) actions.push('' + value)  // 不是 ''
```

所以 `|| '-'` 只兜 `undefined`/空串；字典**没加载出来**时单元格显示 `0`/`1`。
这比显示空更可诊断（用户与技术支持能看出"字典没加载"而不是"数据缺失"），
是既有约定，全站 8 处一致，本轮沿用。为了让"没加载"这件事可见，
确认了 `DictFailureNotice` 在 `App.vue` 全局挂载（带状态码与重试）。

**因此形状锁必须同时断言两件事**：调了 `selectDictLabel`，**并且**调了 `useDict`。
少了后者，`selectDictLabel` 拿到空数组 ⇒ 退化成显示原始 `0`/`1`，而第一条断言照样绿。

## 二、`noticeType` 字典判据：3 处手写分支（已修）

`sys_notice_type` 字典值域 = 后端 `NOTICE_TYPE_VALUES = ["1","2"]`（1 通知 / 2 公告），
库内实测只有 1/2 两档（6 条通知 + 1 条公告）。但三处手写：

| 文件 | 原写法 |
|---|---|
| `system/notice-center/index.vue`（列表） | `noticeType === '1' ? 通知 : 公告` |
| `system/notice-center/index.vue`（详情） | 同上 |
| `workbench/index.vue` | `noticeType === '1' ? 通知 : 公告` |

**二元分支比字典更糟**：它把任何未知值都说成"公告"。字典版在未命中时显示原始值，
不再冒充某一档——这是顺带的行为改进，不是纯重构。

### 判断：`HeaderNotice` 两处**不改**

`layout/components/HeaderNotice/DetailView.vue` 与 `index.vue` 有真三档语义：
通知 / 公告 / **未知类型的 `typeMessage` 兜底（各带图标）**。
字典表达不了"未知类型该显示什么"，故保留手写分支。
这一条写进判据的反向控制组——若哪天有人"顺手统一"掉它，未知类型会退化成显示原始值，
而那段兜底与图标就是专门为此存在的。

### 连带清理

`workbench.typeNotice` / `workbench.typeAnnouncement` 改用字典后成为**死键**，已从
zh-CN/en-US 的 `dashboard.ts` 删除（`noticeCenter.type*` 仍被 `HeaderNotice` 使用，保留）。
`i18n` 守卫 72 例全绿（双语一致）。

## 三、导出口径：`jobGroup` 输出原始 code（已修）

### 立案取证

界面上"任务组名"走 `sys_job_group` 字典（`DEFAULT`→默认、`SYSTEM`→系统），
但两处导出的列都只写 `r.job_group.clone()`：

```rust
ExcelColumn {
    key: "jobGroup",
    header: ("任务组名", "Job Group"),
    getter: |r: &JobVo| CellValue::Text(r.job.job_group.clone().into()),  // ← DEFAULT
}
```

用户对着界面筛"默认"，在导出文件里得去找 `DEFAULT`。

**这不是设计选择**：同一个 `columns` 数组里，紧邻的 `misfirePolicy` 与 `concurrent`
都有 `tr!` 翻译（`common.job.misfire_default` 等），只有 `jobGroup` 漏了。

### 为什么不能直接在 getter 里查

```rust
pub getter: for<'a> fn(&'a T) -> CellValue<'a>,   // 函数指针，不能捕获环境
```

编译期拿不到字典表。所以在**导出前**把 code 换成 label。

### 为什么不能用静态映射

`sys_job_group` 是**可被管理员编辑的展示字典**（不是后端枚举）：改一行字典，
界面立刻变，导出必须跟着变。写死 `DEFAULT => 默认` 会在字典改名后让两边再次分裂
——那正是本项要消灭的东西。

### 落法

`common/excel.rs` 新增两个函数：

- `dict_label_map(service, dict_type, tenant_scope)` —— 一次性读字典成 `HashMap`，
  英文优先、缺失回退中文（与前端 `resolveDictOptions` 同一判据）。
  **读失败不中止导出**：退回原始 code + WARN。导出是只读报表，
  因为标签查不到就让用户拿不到文件，比标签退回 code 更糟。
- `dict_label_or_code(map, code)` —— 未命中返回**原值**（不是空串）。
  单独成函数是为了让"未命中语义"只定义一次：多个导出各自
  `map.get(..).unwrap_or_default()` 迟早有一个写成 default，那会让未知 code 变成空白单元格。

两个 handler（`sys_job_handler` / `sys_job_log_handler`）在导出前改写行数据。

## 四、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `status === '0/'1' ? t(` | 全站 23 处 | **5 处是字段渲染**（已修）；其余 13 处是**动作语义**（"将设为启用/停用"的确认对话框），字典改名不应影响动作描述 ⇒ 不同，登记白名单 |
| 同一判据 | `noticeType === '1' ? t(` | 3 处 | **同缺陷** ⇒ 已修 |
| 同一判据 | `HeaderNotice` 的 `noticeType` 分支 | 2 处 | **不同**：真三档语义（含未知类型兜底 + 图标），字典表达不了 ⇒ 保留，写反向控制组 |
| 同一入口 | `jobGroup` 的两处导出 | 2 处 | **同缺陷** ⇒ 全修 |
| 同一入口 | 其它字典字段导出（`status`/`misfirePolicy`/`concurrent`） | 8 处 | **不同**：都有 `tr!` 翻译，口径正确 |
| 共享工具 | `selectDictLabel` 全部调用方 | 8 处 | 修后**全部同尺**（统一带 `-` 兜底 + 都已 useDict） |
| 共享工具 | `useDict` 的 mock 消费点 | 6 个测试文件 | 三处缺 `sys_normal_disable` / 一处缺 `sys_notice_type` ⇒ 已补 |

## 五、判据（19 条，5 处变异验证）

| 位置 | 条数 | 内容 |
|---|---|---|
| `statusDictSameRuler.guard.test.ts` | 16 | 5 处 status × 2（取字典 / 已 useDict）+ 全站扫描锁 + 2 处 notice × 2 + HeaderNotice 反向控制组 |
| `sys_job_handler::b440_dict_export_tests` | 3 | 两 handler 的导出函数必含 `dict_label_map` + `sys_job_group` + `dict_label_or_code`；`fn_body` 反向控制组；未命中回退原值 |

变异验证（逐条确认"判据有牙"，全部精确还原未用 `git checkout`）：

| 变异 | 期望 | 实测 |
|---|---|---|
| `dict/detail.vue` 改回手写分支 | 单页判据 + 全局扫描双双红 | **红 2 条** |
| `dataRule` 去掉 `useDict` | 加载判据红 | **红** |
| `workbench` 改回手写 | notice 判据红 | **红** |
| 字典标签对调 | "不得显示公告"红 | **红** |
| 撤销 `job_log` 导出翻译 | 导出判据红 | **红** |

## 六、验证

| 项 | 结果 |
|---|---|
| 新增守卫 `statusDictSameRuler` | **16 passed** |
| `b440_dict_export_tests` | **3 passed** |
| 受影响页面（user/dict/dataRule/tenant/report） | **18 文件 / 106 例全绿** |
| 通知相关（notice-center/workbench/HeaderNotice） | **5 文件 / 48 例全绿** |
| i18n 守卫 | **5 文件 / 72 例全绿** |
| `vue-tsc --noEmit` | 零错误 |
| 真机接口 | `sys_normal_disable` 返回 `正常→Enabled / 停用→Disabled`（en-US） |

## 七、挂账

**无。**

## 八、提交

| 仓 | 内容 |
|---|---|
| `stepby-axum` | `dict_label_map` / `dict_label_or_code` + 两处导出翻译 + 3 条守卫 |
| `stepby-vue` | 5 处 status + 3 处 noticeType 收敛字典 + 16 条守卫 + 死键清理 + 4 个测试 mock 补齐 |
| 根仓 | 台账 + CHANGELOG + TESTING + 记忆 |
