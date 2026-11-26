# 质量轮台账 b340（2026-11-26）

本轮性质：**变化面轮**（全量断面在 b327 第 100 轮、b326 并行全量）。起点 root `fef76ae` / axum `9d11cf1` / vue `888ee65`，三仓干净、悬挂 23 枚无新增。

三路深审 + 主审独立回码：前端 2 项坐实（P1 键盘导航不跟随滚动、eslint warning 挖出 P2 取消信号漏传）、后端 2 项坐实（P1/P2 RBAC 批量写闸漏登记）、门禁 2 项坐实（P2 README 环境/安装契约漂移）；前端另 1 项（IconSelect 跨窗口焦点）回码证伪（组件是 inline 常驻，无开窗逻辑）。全部当轮闭环，无挂账（铁律 4）。

## 一、落地项

### F1（P1）combobox 键盘导航不跟随滚动——盲按执行屏外项

- **缺陷**：`CommandPalette/index.vue` 与 `HeaderSearch/index.vue` 的焦点刻意留在 input（combobox + `aria-activedescendant` 模式），方向键改 `activeIndex` 时浏览器不会像 `RecordingCommandMenu`（靠 `element.focus()` 自动滚动）那样跟随。用户按 ↓↑ 走到屏外项——`aria-activedescendant` 指向它、Enter 会执行/跳转它，但屏幕上看不到高亮 ⇒ "盲按执行"。
- **修法（单源化）**：新增 `src/composables/useListboxActiveScroll.ts`——watch `activeId`，对列表内对应 option 调 `scrollIntoView({ block: 'nearest' })`（只在越界时滚动、不抖动，与 `IconSelect.revealCursorRow` 同口径）；两组件各一行接线。
- **关键技术点**：watch 必须在 `onMounted` 里建——建链时即取 activeId 初值，若在 setup 期接线会沿 `activeId → filteredCommands → isSearchMode/searchResults` 链撞 TDZ（实测 CommandPalette 12 例全红）。`onMounted` 时所有 setup 变量已初始化且列表 DOM 已挂载。
- **证伪**：`useListboxActiveScroll.test.ts` 3 例（真 mount 宿主：有效 id 滚动 / 空 id 与外部 id 不误伤 / 只跟随最新值），变异实证去掉 `scrollIntoView` 后 2 例精确红。

### F2（P2）分片上传取消信号在合并请求漏传——用户取消后服务端仍在合并

- **缺陷**：`api/upload.ts` 的 `completeChunk(sessionId, signal?)` 声明了 signal 却没传给 axios config。调用方 `uploadFileChunked` 在合并长任务期间传了 signal，但请求不响应取消——用户点取消后，前端 catch 里 `abortChunk` 删除服务端会话与暂存分片，而后端合并任务仍继续跑，可能写出最终对象 ⇒ 孤儿对象 / 会话已删但对象已落盘的中间态。同时 `isUploadAborted` 重复 import（eslint warning）。
- **修法**：signal 透传 axios（与 `initChunk`/`uploadChunkPart`/`getChunkSession` 口径对齐）+ 删重复 import。
- **证伪**：`upload.test.ts` 加形状锁（声明 signal 的四个请求函数必须透传，剥函数签名防参数喂饱判据）+ 行为级测试（spy axios config 的 signal 同一性）；变异实证去掉传参后双红，精确点名 completeChunk。

### B1（P1）批量授权写闸漏登记——授权 200 但从未生效

- **缺陷**：`sys_role_service.rs` 的 `select_all_auth_users`(1736)、`cancel_all_auth_users`(1595)、`update_data_scope`(1268) 都写 RBAC 关联行（`sys_user_role`/`sys_role_dept`），但函数体无 `acquire_rbac_bind`。闸门本体已覆盖单条绑定与角色删除（b338），批量版漏网 ⇒ 并发删除角色时「校验读到父行→写入」窗口无互斥，写侧造行而读侧 `role_grant_is_consistent` 静默丢弃，用户看到"授权成功"但授权从未生效。
- **修法**：三个入口各补一把 `acquire_rbac_bind`，抢闸置于父资源归属校验之后、其它校验读之前（b337「闸只串行化写、不串行化读的时点」+ b338「抢闸早于父行校验」）。形状锁 `rbac_binding_integrity.rs` 登记 18→21 条。
- **证伪**：变异实证摘掉 `select_all_auth_users` 的抢闸，形状锁精确点名「完全没抢 RBAC/引用闸」。

### G1（P2）README 环境/安装契约漂移——按文档装环境启动失败/依赖分叉

- **缺陷**：README 环境段写 Node.js ≥ 20，而 `package.json:121` engines `>=22.13`、CI 用 node 22/24；README 安装步骤写 `npm install`，而仓库只有 `pnpm-lock.yaml`、CI 用 `pnpm install --frozen-lockfile`。用户照抄 ⇒ Node 版本不满足引擎要求 / 忽略锁文件装出与 CI 不同的依赖树。
- **修法**：README 两处改对；`ci_lockfile_guard.py` 加 L4 判据——从 `engines.node`/锁文件/CI 命令三处事实源派生，钉 README 环境段 Node 下限与安装段 bash 块命令；**只判代码块内命令**（"不要用 npm install"是说明文字，纳入采集面会假红）。扩展在既有门禁内（不新增门禁数，避免计数漂移）。
- **证伪**：selftest 合成双向（正控绿 + Node 漂移/npm install/缺 frozen-lockfile 三个 victim 红），本体真树 PASS。

## 二、同一修复连带全部同类点（铁律 3）

| 触发 | 检索键 | 命中并连带 | 判定不同族（不改） |
|---|---|---|---|
| F1 combobox 滚动 | `aria-activedescendant` + `activeIndex` | CommandPalette / HeaderSearch 两个 combobox 全接线 | `RecordingCommandMenu` 靠 `element.focus()` 自动滚动（menuitem 焦点族）；`IconSelect` 自管 scrollTop + 开窗复位（虚拟滚动族，b339 已修搜索残留） |
| F2 signal 透传 | `signal?: AbortSignal` 的函数 | init/uploadChunkPart/getChunkSession/completeChunk 四处全透传；`uploadFileChunked` 5 处传参全覆盖 | 单文件上传走 EP 内置通道（不同判据） |
| B1 RBAC 闸 | `insert_many`/`delete_by_role` 关联写 + `acquire_rbac_bind` | sys_role_service 逐函数扫描无漏网；sys_tenant_service `add`、sys_oauth_service `auto_create_and_bind` 形状锁已登记 | — |
| G1 文档环境 | README Node/安装命令所有副本 | README 2 处改对；`docs/DECOUPLED-ARCHITECTURE.md` 已用 pnpm | — |

## 三、验证断面（变化面轮）

- **前端**：`useListboxActiveScroll.test.ts` / `upload.test.ts` / `CommandPalette` / `HeaderSearch` 共 **68/68 PASS**；全改动文件 vue-tsc 0、eslint 0、prettier 0（格式化 3 文件后复验 68/68）。
- **后端**：RBAC 形状锁单测绿（21 条登记）；cargo fmt --check 0、clippy --workspace --all-targets -D warnings 0。
- **门禁**：变化面 **24/24 PASS**（cilock/cilocksynth/docdelta/docnum/heading/mdtable/eolcheck/pcdisc/rusthyg/cfgstruct/placeholder/nclaim/linkaudit/recover/hygqualified）；起点基线 18 PASS / 1 UNRUN（docdelta 无未提交 md）。
- **真实冒烟**：重建后端并启动，`/health` 200；`PUT /system/role/authUser/selectAll?roleId=2&userIds=2` 返回 `{"code":200,"msg":"授权成功"}`，授权后 `allocatedList` 可见（幂等无重复行）——证明新抢闸不影响正常授权链路；无 ERROR/panic、无残留进程。
- **悬挂**：23 枚全在基线无新增。

## 四、教训

1. **watch 建链即取初值**：combobox 滚动跟随这类"读 computed 的 watcher"，若在 setup 早于依赖链声明处注册会撞 TDZ；放 `onMounted` 既避开 TDZ 又对齐"列表 DOM 已挂载"的真实时点。
2. **eslint warning 不是纯噪音**：`signal` 声明未使用，深挖是"取消信号漏传"的真实中间态缺陷——warning 应逐条回码判"死代码"还是"本应接线没接"。
3. **文档漂移守卫只判可执行代码块**：把散文里的"不要用 npm install"纳入命令判据会造假红；采集面必须按语义（fenced code block）收敛。
4. **扩展既有门禁优于新增门禁**：README 契约挂在 `ci_lockfile_guard`（同属"依赖与环境一致性"链），不新增门禁数、不动计数文档，避免为加一把锁引入新的漂移面。
5. **深审幻觉继续存在**：前端路 IconSelect "跨窗口焦点丢失"报告的函数 `handleOpen` 在真码不存在（组件是 inline 常驻）——候选必须回码 `file:line` 才进裁决。

## 五、终态

- 提交顺序：axum（B1 `7b9cbd0`）→ vue（F1+F2 `dd005b6`）→ 根仓（G1 + README + 台账 + CHANGELOG + 两个 gitlink，本批主提交）→ 回填。
- 终态哈希：axum `7b9cbd0` / vue `dd005b6` / 根仓主提交 `8dc4531`（其后的终态回填提交不再追记）。
- 悬挂：vue WIP `3384968` tree 与 HEAD 整树相同 `16210001`、diff 零输出 ⇒ 双父包装 `b388482` 归档 + 完整 40 位 sha disposition 登记，复审 23 枚无新增。
