# 质量批次 423（2026-12-01 · 变化面轮）

> 承接 b422。本轮三个落点全部来自"**已有一条判据只在半边落地**"的同族检索，
> 不是凭空挑的候选：① 后端 i18n 有双语占位符对等判据、前端只有键集对等；
> ② `Content-Disposition` 有"只能由单一模块构造"的锁，`download-filename` 没有；
> ③ `/getRouters` 与两条下载端点、全局搜索共 3 条链路在 285 条 openapi 操作里
> **零真机断言**（由 `_b423_cov.py` 对比 openapi 与探针源码派生，非人工挑选）。

## 一、本轮立案

| # | 缺陷 | 取证 | 判定 |
|---|---|---|---|
| 1 | **`GET /common/download` 与 `/common/download/resource` 只发自定义头 `download-filename`，不发标准头 `Content-Disposition`** | 真机（b423 修复前）：`GET /common/download?fileName=<真实文件>` 响应头只有 `download-filename`；`build_download_response` 是这两个端点的**唯一**构造点 | 缺陷。SPA 读自定义头 ⇒ 界面上完全看不出来；`wget -OJ` / `curl -OJ` / 第三方集成读 `headers` 拿不到文件名，只能从 URL 猜。而这条链带 `delete=true` 时是**边下边删**，猜错就再也取不回来 |
| 2 | **前端 i18n 缺"双语命名占位符对等"判据**（后端早已有同类判据） | 回码：`stepby-axum/src/common/i18n.rs` 的 `placeholder_problems` 把"④ 双语占位符集合不等 ⇒ 中文正常、英文带字面量（或反之），只在切换语言时暴露"列为硬判据；`stepby-vue/src/i18n/i18n-keys.test.ts` 只有**键集对等**与**禁位置占位** | 缺陷（同类判据半边落地）。`t('k', { count })` 只要一侧写成 `{total}` 或漏写，另一侧就渲染出少一个数字的句子——键在、值也在、vue-i18n 不报警 |
| 3 | **3 条链路零真机覆盖**：`/getRouters`（每次登录/刷新必打）、两条下载端点的**路径穿越拒绝**、`/common/global-search` 的**通配符净化** | `_b423_cov.py`：openapi 285 条路径 vs 探针源码，未覆盖 36 条操作；其中 `/getRouters` 是唯一**每会话必打**的端点，而穿越拒绝与搜索净化这两类安全判据此前**只存在于单测** | 覆盖缺口。`/getRouters` 吐的是派生结构：name 重名（Vue Router 静默丢弃后注册的那条 ⇒ 菜单点得动但内容区空白）、叶子缺 component、meta.title 为空，服务端全都 200 |

## 二、修法（全部真实现）

| # | 落点 | 做法 |
|---|---|---|
| 1 | `stepby-axum/src/handler/common_handler.rs` | `build_download_response` 改为调用 `http_download::apply_download_headers(&mut headers, file_name, "download")`——两个头由**同一处**生成、指向**同一个**最终名（`apply_download_headers` 内部先补扩展名再生成两处，b421 已收口）。顺带删掉因此不再使用的 `HeaderName` 导入 |
| 1 | `stepby-axum/src/common/http_download.rs` | 在既有形状锁 `content_disposition_is_built_only_by_this_module` 的**活性正控**里补入 `src/handler/common_handler.rs`——它此前因为"没有裸拼 `attachment; filename=`"而从这把锁的视野里漏过，**正是它漏掉标准头长期无人发现的原因** |
| 1 | `stepby-axum/src/common/http_download.rs` | 新增形状锁 `download_filename_header_is_paired_with_content_disposition`：生产面里出现 `from_static("download-filename")` 的文件必须同时出现 `apply_download_headers(`（成对构造）**或** `.expose_headers(`（CORS 暴露清单，`router/mod.rs` 必须列出该头——相反方向的必需项）；并断言"出现该头的文件集合**恰好**是 `src/router/mod.rs`"（集合塌成空集 = 扫描面坏了，冒出第二处 = 新站点手插，两者都判红） |
| 1 | `stepby-axum/src/handler/common_handler.rs` | 新增 `download_header_tests` 两测：中文名 ⇒ `Content-Disposition` 走 RFC5987 变体且 `download-filename` 等于 `url_encode(原名)`（**两个头必须指向同一个名字**；只断言其一存在时，"补了标准头、自定义头却退化成兜底名"这种半修照样绿）；ASCII 名不得被凭空补扩展名 |
| 2 | `stepby-vue/src/i18n/i18n-keys.test.ts` | 新增"双语命名占位符集合必须对等"用例。口径两条：**字面量消息豁免**——`{'...'}` 是 vue-i18n 的 linked-message 字面量，里面的 `{{variable}}` 是给人看的占位示例（`msg.template.var.hint` 就是这条，不豁免会把它判成"英文多一个占位符"，本轮手工核对过）；**采集面下限 1000 个双语共有键**，语言包 import 塌成 `{}` 时"零处不一致"不得读成通过 |
| 3 | `scripts/realtime_probe.py` | 新增 `routers` 子命令（25 条断言，**只读不造数**，跑完无需清理）：`/getRouters` 的 9 条前端注册前提（name 全局唯一 / 每节点 name·path·meta.title / 叶子必须有 component / 路由树不得混入 perms / 顶级 C 必须被包装成 Layout+child）+ `/common/download` 6 条（上跳、正斜杠、反斜杠、空名、**URL 已编码上跳**、合法不存在 404）+ `/common/download/resource` 4 条（非 `uploads/` 前缀、上跳、段内上跳、不存在 404）+ `/common/global-search` 6 条（单字符 / `%` / `___` / `%_%` 净化后 0 条不打 DB、`limit=9999` 钳 20、`limit=0` 钳 1） |
| 3 | `scripts/realtime_probe.py`（`upload` 子命令） | 补两条**真机**断言把 #1 钉住：下载响应带 `Content-Disposition: attachment;`；`download-filename` 百分号解码后**等于**服务端文件名（与标准头同源） |

## 三、同类横向检索

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同判据 | `attachment; filename=` / `download-filename` | 生产面出现 `from_static("download-filename")` 的只有 `common/http_download.rs`（构造点，豁免）与 `router/mod.rs`（CORS `expose_headers`，**必须保留**）。后者已由新锁的"`.expose_headers(` ⇒ 豁免"分支覆盖并做了合成正控；本轮把唯一漏网的响应构造点 `common_handler.rs` 收口。**新增锁同时把这两处之外的任何新站点判红** |
| ① 同判据 | 双语占位符对等 | 后端 `i18n.rs::placeholder_problems` ④（已有）↔ 前端（本轮补齐）。前端另外两条既有判据（键集对等、禁位置占位 `{0}`）保持不变，三者互不替代：键集管"有没有"，位置占位管"风格"，本条件管"参数是否同源" |
| ② 同入口 | `apply_download_headers(` 全部调用方 | 8 处：`common/excel.rs`（16 条 xlsx）、`audit/handler.rs`、`op_recording_handler.rs`、`sys_backup_handler.rs`、`sys_user_handler.rs`、`tool_gen_handler.rs`×3、**`handler/common_handler.rs`（本轮新增）**。逐点核对扩展名来源：xlsx 族传的是同源 `tr!("excel.sheet.*")`（b422 已收口）、其余自带扩展名 ⇒ 本轮改动对它们**零行为变化**（`ensure_extension` 只在"名为基名且兜底名带扩展名"时补） |
| ③ 同渲染分支 | 前端下载名来源 | 三条通道：`utils/request.download()`（b422 已读 `download-filename` 并经 `preferServerName` 落地）、`plugins/download.ts`（早已 `useHeaderName` 读同头）、`api/system/auditChange.ts`（自取 Blob，CSV 归档名由后端给）——三条**都已**消费标准/自定义头，无第四条 |
| ④ 共享工具全部调用方 | `build_download_response(` | 2 处（`download` / `download_resource`），是**同一个**函数 ⇒ 一处修好两点继承；已由新单测 + 真机 `upload` 双证 |
| ④ 共享工具全部调用方 | `common::http_download` 全部公开构造点 | `content_disposition_header` / `download_filename_header` / `apply_download_headers` / `ensure_extension` / `url_encode`。既有锁 `content_disposition_is_built_only_by_this_module`（裸拼拦截）+ 本轮新锁（成对拦截）两者合起来覆盖"只插一半"与"两个都不插"两种漏法；本轮复跑两锁 + `common::excel::` 21 测全绿 |

## 四、验证

| 项 | 结果 |
|---|---|
| 变异 ①（`build_download_response` 回退为只插 `download-filename`） | 三把判据同时转红：`pairs_standard_and_custom_filename_headers`、`ascii_name_keeps_its_own_extension`、`download_filename_header_is_paired_with_content_disposition`（点名 `src/handler/common_handler.rs` 裸插）。**关键旁证**：既有的 `content_disposition_is_built_only_by_this_module` 在同一变异下**保持绿**——证明"只插一半"确实不在这把旧锁的视野内，新锁不是重复建设。还原后 20/20 全绿 |
| 变异 ②（`zh-CN/common.ts` 的 `common.confirm` 追加 `{n}`） | 前端新判据转红并点名：`common.confirm  zh:[n]  en:[]`。还原后 `i18n-keys.test.ts` 5/5 绿 |
| 后端全量 libtest | 见 §五 提交说明（本轮改动落在 `common_handler` / `http_download`，属共享工具面，按 AGENTS"改共享工具必须跑全量"执行） |
| 真机探针 | `all`（16 子命令）：见 §五；`upload` + `routers` 逐条断言 PASS，含修复后 `Content-Disposition='attachment; filename="…png"'` 与 `download-filename` 解码后同值 |
| 静态门禁 | 变化面复跑（docnum / heading / mdtable / eol / cfgparity / pcdisc / placeholder / tenant / rusthyg / dialect / dang / probe） |

## 五、提交

- `stepby-axum` **28e8a3d**（2 文件，+178/-9）：`build_download_response` 改走
  `apply_download_headers` + 既有锁补活性正控 + 新形状锁 + `download_header_tests` 两测。
- `stepby-vue` **02702a0**（1 文件，+48）：双语命名占位符对等判据。
- 根仓 **a77cf48**（6 文件，+247/-3）：探针第 16 子命令 `routers`（25 条）+ `upload`
  补头对断言、TESTING 14→15、CHANGELOG、本台账。
- 悬挂处置：lint-staged 产生 WIP stash `03228f3`（tree == HEAD 整树、diff 空输出）
  ⇒ 并入归档链（链尾 `9cf16ec`，双亲 `85706aa` + `03228f3`）、逐枚证据写入 `dispositions`、
  基线已更新；复跑"合计 27 枚 = 基线、无新增不可达提交"。

## 六、本轮验证数字

- 后端全量 libtest：**2968 passed / 0 failed / 1 ignored**（439.02s；b422 为 2965，
  +3 = `download_header_tests` 2 + 新形状锁 1）。
- `cargo fmt -- --check` 0；`clippy --all-targets --all-features -- -D warnings` 0。
- 真机探针 `all`（16 子命令）：**225 PASS / 0 FAIL**，`EXIT=0`（b422 为 198，+27 =
  `routers` 25 + `upload` 头对 2）。
- 变化面静态门禁：**22 / 22 PASS**（含 docnum / cfgparity / tenant / dang / probe）。
- `test-data-audit`：**全部判据为 0**（残留清理 274 行后，等 2 分钟静默再判）。
- 前端：`prettier --check` / `eslint` / `vitest i18n-keys`（5 tests）全绿。
