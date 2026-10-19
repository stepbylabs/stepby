# 批六十七 —— 覆盖率工程冲刺：layout 与全局搜索组件（补齐 src 最大缺口）

> 日期：2026-10-15　范围：`stepby-vue` / 根仓文档
> 主题：**提升测试域的广度和深度**；把 `src` 覆盖率从 62.61% 推到 **67.96%**（超注册 65% 目标）。

---

## 一、深度分析：src 覆盖率的真实缺口在哪？

用 `@vitest/coverage-v8` 实测并按"语句数加权未覆盖量"排序，发现缺口**高度集中**：

| 文件 | 语句数 | 治理前覆盖 | 未覆盖语句（加权贡献） |
|---|---|---|---|
| `layout/components/TagsView/index.vue` | 218 | 0% | 218 |
| `components/HeaderSearch/index.vue` | 159 | 8% | 146 |
| `layout/components/Navbar.vue` | 122 | 3% | 118 |
| `layout/components/TopNav/index.vue` | 99 | 0% | 99 |
| `layout/components/Settings/index.vue` | 135 | 21% | 107 |
| `layout/components/HeaderNotice/index.vue` | 88 | 5% | 84 |
| `layout/components/TagsView/ScrollPane.vue` | 89 | 0% | 89 |
| `components/UserPrefsDialog/index.vue` | 63 | 8% | 58 |
| `layout/index.vue` | 91 | 2% | 89 |

**结论**：`layout/*`（框架壳层）+ `HeaderSearch`（全局搜索）这两个"**与业务解耦、逻辑密度高**"
的模块合计贡献了约 **60% 的总未覆盖量**，而 b65 补的 CommandPalette/Tour/TaskProgress
已把其余洼地基本清掉。⇒ 本批主攻 layout 三组件 + HeaderSearch。

**选择标准（为什么选这 4 个）**：
1. **纯逻辑可测**：滚动计算、路径合成、事件路由、防抖、XSS 转义都能在 jsdom 里真实执行，
   不需要 mock 组件自身逻辑；
2. **重依赖可隔离**：只 mock Pinia store / router / api / EP 组件，业务规则 100% 真实；
3. **用户价值直接**：TagsView 与 TopNav 是每次操作都走的壳层，HeaderNotice 是通知入口，
   HeaderSearch 是全局搜索——**覆盖率低 = 这些路径长期没有回归保护**。

---

## 二、逐项真实处置（4 套，60 例，全部通过）

### 1. `layout/components/TagsView/ScrollPane.test.ts`（9 例）
- scroll 监听**挂载注册/卸载移除成对**（防内存泄漏回归）；
- 滚轮 `deltaY → scrollLeft` 换算（`-deltaY*40/4`）；
- `smoothScrollTo` **rAF 分步推进**并在超过 `duration(300ms)` 后**精确落位**；
- `scrollToEnd`（`scrollWidth - clientWidth`）、`getScrollState` 左右边界（含 `-1` 容差）；
- **无 `wrapRef` 时各 API 早退守卫**（返回全 false / 不 emit）；
- `defineExpose` 四方法契约。

> 踩坑记录：`computed(() => ref?.wrapRef)` 有**缓存**，测试里动态置空 wrapRef 不生效 ⇒
> 改用"独立挂载一个 wrapRef=null 的桩"来覆盖守卫分支。

### 2. `layout/components/TopNav/index.vue`（12 例）
- `topMenus`：hidden 过滤 + **"路径为 `/` 时取首个子路由"兼容**；
- `childrenMenus`：`parentPath` 前缀合成（根路径拼接、http 外链过滤）；
- `activeMenu` 激活归一（多级降一级、`hideList` 保持原样、`meta.link` 不归一）；
- `activeRoutes`：按 `parentPath` 收集 + **空结果时收起侧栏**；
- `handleSelect` 三分支（http 新窗口 / 无子路由内部跳转 / 有子路由展开联动）+
  **`routeMenu.query` JSON 解析（合法/非法回落）**；
- `resize` 监听生命周期、`setVisibleNumber` 计算。

### 3. `layout/components/HeaderNotice/index.vue`（19 例）
- **按需拉取**：仅 `topNotices` 空且非 loading 才请求（避免重复请求）；
- `noticeTagType`/`noticeTagLabel` 三元分类（1=warning / 2=success / 其余与 undefined=info）；
- `toggleNotice` 可见性翻转 + **首次展开才请求浏览器通知权限**（Chrome 86+ user activation）；
- **Esc 关闭**、`markAllRead` 前置守卫（0 未读直接 return）/成功提示/失败静默；
- `previewNotice` 未读判定 + markRead 失败 toast 且**仍打开详情（不阻断）**；
- 未读角标渲染、`onNoticeLeave` 150ms 延时（可被 enter 取消）、**卸载清理监听器**。

> 踩坑记录：`el-popover` 的角标在 `#reference` 插槽里，桩必须**同时渲染 reference 与 default**
> 否则角标断言必然失败。

### 4. `components/HeaderSearch/index.vue`（20 例）
- `generateRoutes`：hidden 过滤、**http 外链保留原始路径**、`redirect=noRedirect` 不入结果、
  `title` 数组层级累积、`r.query` 透传、`basePath` 拼接；
- `querySearch`：path 子串 + Fuse 模糊**去重合并**、空查询回落全量池、
  **数据级搜索 250ms 防抖 + 最小关键词长度守卫 + 过期响应丢弃**；
- `searchData`：三级接口聚合 + **`allSettled` 隔离（单组失败不影响其他组）** +
  `rows=null`/缺字段/字段为 null 的 `?? ''` 兜底；
- 键盘导航 ↑↓ **循环钳制**、`selectActiveResult` 空结果不动作；
- `highlightText` **XSS 转义 + 关键字高亮**（`escapeRegExp` 转义正则元字符）；
- `activeStyle` 命中态、`locale`/`routes` 变化重建索引。

> 踩坑记录（**高价值方法轮**）：
> 1. `listType` 的真实路径是 `@/api/system/dict/type`（不是 `@/api/system/dict`）——mock 错路径
>    会让测试静默通过但覆盖为 0；
> 2. **mock store 的 getter 返回 plain object 时 computed 不会重算** ⇒ 必须在 mock 工厂里
>    建**真 Vue `ref`** 才能驱动 `watch(routes)`；
> 3. `<script setup>` 的 ref 在 setupState 上，VTU 的 `wrapper.vm` 赋值不稳定 ⇒ 用
>    `el-input` 桩的 `$emit('update:modelValue')` 走**真实 v-model 路径**驱动。

---

## 三、回归（全部真实执行）

| 门禁 | 结果 |
|---|---|
| `vitest run` | **82 文件 / 1126 通过 / 0 失败**（+4 文件 / +60 例） |
| `vitest run --coverage` | 语句 **67.96%** / 函数 **54.36%** / 分支 **61.52%** / 行 68.53% |
| `vue-tsc --noEmit` | **0 错误** |
| `eslint .` | **0 error / 0 warning** |
| 覆盖率对比 | 语句 62.61%→67.96%（**+5.35pp**）、分支 55.75%→61.52%、函数 49.17%→54.36% |

### 如实记录：两次"看起来没生效"的假象（都已定位）
1. 首次跑 `--coverage` 得数仍是 62.61%/1066 ⇒ 误以为覆盖率没涨。真因是**上一条命令的
   `rm -rf _cov_b67` 被沙箱安全护栏拦截失败**，导致 vitest 写进了**残留的旧目录**、
   而我读的是新路径 ⇒ 数据错位。**教训：覆盖率测量必须用"全新的 reportsDirectory"**。
2. 同一现象第二次出现（`rm -rf` 再被拦）后改用新目录名 `_covb67x`，一次得到真实值 67.96%。

### 纪律遵守
本轮**未**与 e2e/后端测试并行（b65/b66 两次踩坑后已固化），覆盖率与单测单独串行跑完；
e2e 全量在该提交后单独发起。
