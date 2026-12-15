# 质量批次 b503 — 偏好存档字段级消毒、布局脏值回落与死旋钮清退

- 日期：2026-12-15
- 起点：根 `084fffe` / 前端 `d7a587b` / 后端 `459c3ac`（三仓 clean）
- 性质：前端 localStorage/sessionStorage 读取链、用户偏好与布局设置；后端零改动

## 1. 扫描取证

b502 已收口搜索缓存、数组缓存、列显隐布尔和日期出口；本轮继续沿“用户可改的本地状态”向内查，
覆盖 b502 没扫到的三类存档：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `sanitizeUserPrefs` | 只按 `USER_PREFS_KEYS` 做键白名单，字段值直接复制；名字叫 sanitize，实际没有字段级校验 | `"false"`、`"30"`、`NaN`、数组、字符串列显隐全部可穿透 |
| `updateUserPrefs` | 写方向直接 `{ ...userPrefs, ...prefs }`，只清洗读方向 | 宽类型表单值可先写进内存，再随下一次保存落盘 |
| `UserPrefs.customHotkeys` | 只做顶层对象展开 | `help: 3` 进入快捷键表；`__proto__` 可成为自有脏键 |
| `UserPrefs.tableColumns` / `tableColumnWidths` | 页面键、列名、宽度值均未逐项校验 | 字符串列名、非法宽度进入 `resolveTableColumns`/StepTable |
| `layoutSnapshot` 读回 | `as Partial<SettingsStorage>` 后直接赋给 store | `"false"` 变 truthy、`navType: 0` 变非法布局、`tagsViewStyle: 'bogus'` 进类名 |
| `UserPrefs` 死旋钮 | `defaultPageSize`/`defaultSortOrder` 只在对话框与类型里出现，0 个运行时消费点；`timezone` 于 b355 已移除 UI 但仍留在形状里 | 界面以为有、实际永不生效 |
| `opRecordingCapture` 恢复 | `baseStepCount` 只判 number、`armedAt` 只判 number | `NaN`/小数/负数/远期未来时间进入录制徽标 |
| `AnnouncementBanner` 关闭记录 | `as { noticeId, at }` 后直接算 elapsed | `at` 为字符串/0/未来时，公告反复弹或永久隐藏 |
| `sanitizeColumnWidths` | 列名没有原型键闸门 | `__proto__` 赋值会改原型而不是落成数据项 |

## 2. 缺陷取证

1. **字段白名单不等于字段类型正确**：`sanitizeUserPrefs({ mobileTableCards: 'true' })` 返回
   字符串；`followSystemDark: 'false'` 是 truthy，用户明明关过系统暗色，刷新后仍按开启处理。
2. **写方向绕过消毒**：`UserPrefsDialog` 的 `el-switch`/`el-input-number` 回调值域比字段宽；
   `updateUserPrefs` 直接展开，脏值先进入 store，随后被 `setJSON` 落盘。
3. **嵌套记录可被原型键污染**：`customHotkeys`/`tableColumns`/`tableColumnWidths` 都是
   “用户可改对象”，`__proto__` 键在赋值时可以改原型；守卫要求这些键永远不成为自有数据。
4. **布局读回只做了类型断言**：`layout-setting` 的 `tagsView: 0`、`fixedHeader: 'false'`、
   `navType: 0` 会让布局状态与 UI 分叉；`navType` 只允许 1/2/3，`tagsViewStyle` 只允许
   card/chrome。
5. **死旋钮是假功能**：`defaultPageSize`/`defaultSortOrder` 在对话框里有控件，但全仓没有
   读取点；而分页/排序属于 URL 权威状态（深链、分享、保存搜索各自携带），全局默认不能
   在不覆盖这些状态的前提下生效。`timezone` 同样没有运行时消费。
6. **录制恢复只判 number**：`baseStepCount: '3'` 会回落 0 尚可，但 `armedAt: 未来` 会让
   “已录时长”恒为负，`baseStepCount: 1.5`/`-2` 会进入步骤计数。
7. **公告关闭记录可永久吞公告**：`at` 为远期未来时 `Date.now() - at` 为负，恒小于时效，
   公告永不显示；`at` 为字符串时 `NaN`，同一条公告反复弹。
8. **列宽消毒器自身有原型键缺口**：`sanitizeColumnWidths` 对键只限长，不做危险键判断；
   `{"__proto__": 180}` 不会落成数据项，而是改到结果原型。

影响面：偏好脏值不是“显示不好看”，会直接影响暗色模式、快捷键、列显隐、表格列宽、
会话超时与录制开关；布局脏值会让导航模式/标签页样式整片不渲染。死旋钮则让用户以为设置
被保存，实际下次查询完全不受影响。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅在对话框提交时校验 | 表单层窄化 `$event` | 不采用：存档可被手改，且 `updateUserPrefs` 还有其它调用方 |
| B. 读方向字段级消毒（采用） | `sanitizeUserPrefs` 逐字段验证类型/值域，嵌套记录逐项清洗 | **采用**：脏值在进入 store 前被拦掉，所有消费者共享同一形状 |
| C. 只在写方向校验 | `updateUserPrefs` 做 sanitize，读方向信任存档 | 不采用：隐私模式/手改存档仍能把脏值带进来 |
| D. 读写双向同一消毒器（采用） | 读、写都调用 `sanitizeUserPrefs` | **采用**：单一规则，避免读严写松 |
| E. 布局设置只修布尔 | 给 `tagsView` 等加 `typeof` | 不采用：`navType`/`tagsViewStyle` 同属值域问题，必须一起收口 |
| F. 在 `settings.ts` 内联一段 normalize | 只服务 store | 不采用：不可独立单测，且容易与快照写入规则分叉；放到 `layoutSnapshot` 纯函数 |
| G. 接线 `defaultPageSize`/`defaultSortOrder` | 全局覆盖各页 pageSize/sort | 不采用：分页/排序是 URL 权威状态，全局默认无法不覆盖深链与保存搜索；会制造新的状态冲突 |
| H. 清退无消费旋钮（采用） | 从类型、默认值、白名单、对话框、i18n 删除 | **采用**：与 b354 时区同口径；存量旧键由 sanitize 丢弃，不迁移脏状态 |
| I. 数值字段 clamp 而非拒绝 | 允许 `'30'` 自动转 30 | 不采用：宽类型不是用户输入，静默猜测会掩盖表单/存档错误；只收真实有限 number，再 clamp 值域 |
| J. 录制/公告只修当前读取点 | 各自加 `Number.isFinite` | 不采用：同类问题要横向收口到“安全整数/未来时钟容忍”判据，并加恢复测试 |

## 4. 落地

### F1 用户偏好字段级消毒（`utils/userPrefs.ts`）

- `sanitizeUserPrefs` 现在逐字段验证：
  - `autoRefreshInterval`：有限 number，四舍五入后钳 0–600；
  - `followSystemDark` / `watermarkEnabled` / `mobileTableCards`：只收真实布尔；
  - `tableDensity`：只收 comfortable/default/compact；
  - `sessionTimeout`：有限 number，四舍五入后钳 0–240；
  - `customHotkeys`：动作名/组合键均非空限长字符串，保留空字符串用于显式解绑；
  - `tableColumns`：页面键安全，列名去重、非空、限长；
  - `tableColumnWidths`：页面键安全，复用 `sanitizeColumnWidths` 的 40–2000 值域。
- 所有嵌套记录跳过 `__proto__`/`prototype`/`constructor`；非空输入若没有任何合法项，
  按“没存过”返回 `undefined`，避免写入空壳脏键。
- 空对象 `{}` 仍保留，表示“用户明确清空”，不能被当成缺省值。

### F2 写方向同源消毒（`store/modules/settings.ts`）

- `updateUserPrefs` 先 `sanitizeUserPrefs(prefs)`，再合并、再落盘；`followSystemDark`
  的 watcher 判断改用消毒后的值，避免 `'false'` 被记成“用户显式开启”。
- 写失败仍沿用 `reportPersistWrite` 单一出口与 `commitIfPersisted` 口径，不新增提示路径。

### F3 布局设置读回值域（`utils/layoutSnapshot.ts`、`store/modules/settings.ts`）

- 新增 `normalizeLayoutSettings(raw, defaults)`：布尔只认真布尔；`navType` 只收 1/2/3；
  `tagsViewStyle` 只收 card/chrome；`theme`/`sideTheme` 只保证字符串，分别交给既有
  `normalizeThemeColor` / `isSideThemeOption` 收口。
- store 初始化先 normalize 再赋 state，删掉原来的 `=== undefined` 分支；存档缺字段、
  非对象、脏值一律回落出厂值。

### F4 死旋钮清退（`utils/userPrefs.ts`、`components/UserPrefsDialog`、i18n）

- 删除 `timezone`（b355 已移除 UI 的残留形状）、`defaultPageSize`、`defaultSortOrder`。
- 删除对话框两个控件、`handleSortOrderChange`、双语言 5 个孤立文案键。
- 旧存档中的这些键由白名单直接丢弃；不迁移、不猜测用户意图。
- 新增 `userPrefs.deadKnobs.guard.test.ts`：遍历 `USER_PREFS_KEYS`，除形状属主、
  偏好对话框、i18n 和测试外，生产源码必须至少有一个真实消费点。以后再加“只出现在
  对话框里的开关”会直接红灯。

### F5 录制会话恢复收口（`utils/opRecordingCapture.ts`）

- `recordingId` 必须是正安全整数；`recordingName` 去空白后非空并截断 200 字符。
- `baseStepCount` 必须是非负安全整数，否则归 0；`armedAt` 必须是正安全整数且不超过
  当前时间 5 分钟，否则按当前时间重建，避免未来时间让已录时长变负。

### F6 公告关闭记录收口（`components/AnnouncementBanner/index.vue`）

- 关闭记录必须是 plain record、`noticeId` 与当前公告一致、`at` 为有限正数，且
  `elapsed >= 0` 才生效；`at` 在未来/为字符串/为 0 时按“未关闭”处理，宁可再显示一次，
  不无声吞掉新公告。

### F7 列宽消毒器原型键（`utils/tableColumnPersist.ts`）

- `sanitizeColumnWidths` 跳过 `__proto__`/`prototype`/`constructor`，与 userPrefs 的嵌套
  记录同一判据；结果原型保持 `Object.prototype`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面 + 影响面测试（13 文件） | **13 files / 211 tests passed** |
| `npm run typecheck` | PASS |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 17.96s`，3676 modules） |
| `npm run check:budget` | PASS（首屏 JS 437.2/480KB、全部 JS 1906.2/1950KB、单 chunk 257.9/300KB、首屏 CSS 36.6/40KB、全部 CSS 114.3/120KB、单图 126.4/140KB） |
| 后端 | 零改动（`459c3ac` 不变） |

红灯取证：新增偏好判据在修复前实测 **18 tests / 6 failed / 12 passed**，失败覆盖
字符串布尔、字符串数字、越界枚举、`NaN`、数组快捷键和危险键；修复后同文件 18 tests
全绿，连同影响面共 211 tests 通过。

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 用户偏好读取 | `sanitizeUserPrefs` | 唯一入口；读、写都调用，无第二份规则 |
| 用户偏好消费 | `USER_PREFS_KEYS` 9 键 | 死旋钮守卫逐键检查生产消费点；9 键均有真实读取 |
| 布局读回 | `storageSetting` | 只此一处初始化；normalize 后直接赋 state |
| 录制恢复 | `opRecordingCapture` | 唯一 sessionStorage 恢复点；数值/名称/未来时钟全部收口 |
| 公告关闭 | `announcement-banner-dismissed` | 唯一读取点；统一 `isDismissedWithinWindow` |
| 列宽记录 | `sanitizeColumnWidths` | 两处消费（userPrefs 嵌套表、StepTable 单表）共用同一消毒器 |
| 死键文案 | `pageSizeUnit` / `sortAsc` / `sortDesc` | 双语言 grep 0 命中，未留孤立键 |

## 7. 已知边界

- 本轮按约定只跑变化面与影响面，不执行全量测试；全量周期按“每十轮一次”执行。
- 偏好字段只接受真实类型；旧存档里的数字字符串（如 `"30"`）会被丢弃并回默认，这是
  有意的 fail-safe，不做静默类型转换。
- `defaultPageSize`/`defaultSortOrder` 不是“以后可能接线”的占位：当前产品以 URL 查询状态
  为权威，全局默认会覆盖深链；如未来要做，必须先设计“仅在无查询参数时套用”的单一入口。
- 公告未来时间按脏数据丢弃，容忍窗口为 0（`elapsed < 0` 即视为未来）；宁可重复显示，
  不可永久吞掉新公告。
- 本轮没有真人浏览器/移动端手工验收；存档脏值、布局值域和公告关闭由单测锁定。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  前端提交 `422f7d4` 的 lint-staged 备份 `fc41b65` 与提交树逐字符相同
  （`tree=ea14700`，`git diff --name-only fc41b65 422f7d4` 为空），已包装归档为
  `9143f76`；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的
  **321 枚**提交（319 → 321；新增备份 `fc41b65` 与归档包装 `7b025b0`）。
- 修订台账时对根仓执行了一次 amend，旧号 `daed873` 成为不可达提交；其内容已被
  `84c3ced` 取代，已带逐枚证据登记，最终复审为 **41 枚**（40 + amend 旧号），
  无新增未说明的悬挂。归档段四枚缺证据的旧条目（`08a0ab3`、`20722ec`、`7b025b0`、
  `fc41b65`）一并补齐树哈希证据，`--update-baseline` 可正常重建。
- `graphify update .`：**44385 nodes / 93014 edges / 1715 communities**；
  增量重提取 32/2688 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`、55 个非符号文件跳过，3 个文件未产出
  符号（双语言 i18n 文案 + `tableColumnPersist.test.ts`，测试文件不是代码图节点，属预期）。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/userPrefs.ts`
- 修改：`stepby-vue/src/utils/userPrefs.test.ts`
- 新增：`stepby-vue/src/utils/userPrefs.deadKnobs.guard.test.ts`
- 修改：`stepby-vue/src/utils/layoutSnapshot.ts`
- 修改：`stepby-vue/src/utils/layoutSnapshot.test.ts`
- 修改：`stepby-vue/src/store/modules/settings.ts`
- 修改：`stepby-vue/src/store/modules/settings.test.ts`
- 修改：`stepby-vue/src/components/UserPrefsDialog/index.vue`
- 修改：`stepby-vue/src/components/UserPrefsDialog/userPrefsDialog.test.ts`
- 修改：`stepby-vue/src/components/AnnouncementBanner/index.vue`
- 修改：`stepby-vue/src/components/AnnouncementBanner/index.test.ts`
- 修改：`stepby-vue/src/utils/opRecordingCapture.ts`
- 修改：`stepby-vue/src/utils/opRecordingCapture.test.ts`
- 修改：`stepby-vue/src/utils/tableColumnPersist.ts`
- 修改：`stepby-vue/src/utils/tableColumnPersist.test.ts`
- 修改：`stepby-vue/src/utils/webStorage.test.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/system.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/system.ts`