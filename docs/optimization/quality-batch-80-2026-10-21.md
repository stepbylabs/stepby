# 批八十（2026-10-21）：公告可见性口径统一 + 租户导航重挂载

> 本批起点是上一轮遗留的两组未提交改动（P-A / P-B）与一批"改了没验证"的 e2e 判据。
> 收口时把**真缺陷、判据缺陷、文档基线**三件事分开记账：产品缺陷 5 个（P-A 1 + P-B 4），
> 测试自身缺陷 3 个（横幅恒真判据、列表负向断言随修复失效、EP 弹窗关闭选择器失效），
> 另有一条集成测试自己的基准写错（关闭公告后仍拿关闭前快照比对）。

## 1. P-A：租户自建导航"卸载后重新挂载"必 500

**现象与根因**

- `sys_tenant_menu` 的唯一索引 `uk_sys_tenant_menu (tenant_id, ref_menu_id)` **不含 `del_flag`**，
  而重复检查 `SysTenantMenuRepository::exists_ref` 只看 `del_flag='0'`。
- 卸载是软删（`del_flag='2'`），再次挂载时 `exists_ref` 返回 false ⇒ 直接 INSERT ⇒ 撞唯一索引 ⇒ 500。
- `/system/tenant/menu/options` 恰恰把该菜单标成 `selected=false` 供用户点选，
  所以这不是边缘路径，是页面上的必经操作。

**修复**

- 新增 `find_revivable_ref(tenant_id, ref_menu_id)`：按 `del_flag='2'` 取回那一行。
- `add` 在重复检查之后、父级校验之前取出待复活行（父级校验需把**自己**排除，避免自环误判）；
  命中则原地更新 `parent_id/order_num/visible/status/del_flag/update_*`，保留 `l3_id` 与创建信息。
- 失败路径保持不变：活跃行重复挂载仍 400（`error.tenant.nav_ref_duplicate`）。

**回归锁**：`src/integration_tests/tenant_nav_mount.rs::test_tenant_nav_remount_after_unmount`
（① 取候选 → ② 首次挂载 → ③ 重复挂载 400 对照组 → ④ options 标记已挂载 →
⑤ 卸载且库中仅剩一条 `del=2` → ⑥ 重新挂载复用原 `l3_id` 并覆盖属性 →
⑦ 收尾后不得留活跃行）。实测 1 passed。

## 2. P-B：公告可见性四处自相矛盾

### 2.1 管理页「状态」是假控件

`NoticeQueryDto` 没有 `status` 字段，前端 `queryParams.status` 被 serde **静默丢弃**：
下拉选了值、请求照发、列表一条不少。修复：DTO 增加 `status`，查询侧白名单解析
（`"0"/"1"` 放行，空/缺省不过滤，非法值 400 且回显原值），repository 增加 `status` 谓词。

### 2.2 通知中心「只看未读」只过滤当前页

前端 `noticeList.filter(!isRead)` 只处理当前页，而分页 `total` 仍是全量 ⇒
"未读 3 条 / 共 20 条 / 第 2 页空页"三个结论同时成立。修复：新增 `?isRead=0|1` 服务端筛选
（对 `sys_notice_read` 做 `IN / NOT IN` 半连接），通知中心改传参，`total` 即筛选后总数。

### 2.3 未读角标用算术差，关闭已读公告会少计

旧实现 `COUNT(status=0) − COUNT(已读行)`：一条**已读**公告被关闭后，它从前者消失却仍在后者 ⇒
未读数被低估，`max(0)` 再把负数洗成 0。修复：`unread_filter`（`status=0 + read=false + user`）
成为唯一谓词；`count_unread`、`list?isRead=0` 的 `total`、`mark_all_unread_read` 标记集合
三条路径共用 `SysNoticeRepository::base_query`，结构上不可能分家。

### 2.4 公告横幅从来没有内容

`AnnouncementBanner` 查询 `noticeType='F'`，而公告类型只有 `'1'/'2'` ⇒ 永远 0 行；
且缺排序 ⇒ 若真有数据会取到"最旧"一条。修复：改为 `noticeType='2'` + `status='0'` +
`orderByColumn=createTime&isAsc=desc`。`status` 真正生效也依赖 2.1 的 DTO 修复。

### 2.5 通知中心三张卡片分母错误

列表 `total` 随筛选变化（未读档下它就是未读数），拿它减 `unreadCount` 得"已读 0"。
修复：`/listTop` 在同一次往返新增 `totalCount`（`status=0` 的可见总数）；
前端 store 新增 `totalCount` 与 `readCount = max(0, totalCount - unreadCount)`，
字段缺失 fail-safe 为 0。

## 3. 判据修复（测试自身缺陷）

| 位置 | 缺陷 | 修复 |
|---|---|---|
| `deep-e2e` 25.8 横幅 | `bannerCount >= 0` 恒真；b79 的"有行才可见"被 `noticeType='F'` 喂成假绿 | 改为**构造状态**：建真实公告 ⇒ 请求形状为 `pageSize=1`、响应首行即夹具、横幅文本含夹具；删夹具后再采一次，必须换内容 |
| `deep-e2e` M28 列表 | 负向断言排除 `noticeType=F`，横幅修复后该形状不再出现（断言失效） | 排除形状改为 `pageSize=1&`（横幅唯一形状；`pageSize=10` 不会误排） |
| `main.mjs` F7 关弹窗 | EP `autoInsertSpace` 渲染成「取 消」，`has-text("取消")` 匹配不到 ⇒ 弹窗与遮罩不关，后续下拉点击被拦截（3 轮假红，失败截图才暴露） | 改点 `.el-dialog__headerbtn` 并 `waitFor(hidden)` |
| `main.mjs` F7 下拉定位 | EP 2.x 的 placeholder 在 `el-select__placeholder`，`getByPlaceholder` 永不可见 | 按 `.el-form-item__label:text-is("状态")` 作用域定位，点 `.el-select__wrapper` |
| `sys_notice.rs` 集成测试 | "标记已读不得改变可见总数"拿**关闭 A 之前**的快照比对；关闭本身就该 −1 | 新增 `visible_after_close` 基准并断言 `visible_after_close + 1 == visible_0` |

## 4. 落地清单

| 文件 | 变更 |
|---|---|
| `stepby-axum/src/repository/sys_notice.rs` | `NoticeFilter` + `base_query` 单一谓词出口；列表/计数/取 ID 三路共用；删掉无调用点的重复写入口 |
| `stepby-axum/src/service/sys_notice_service.rs` | `status`/`isRead` 白名单解析、服务端已读半连接、`count_visible`、`unread_filter`、`mark_all_unread_read` 改同源；+5 单测 |
| `stepby-axum/src/handler/sys_notice_handler.rs` | `/listTop` 新增 `totalCount`；计数失败不再回落 0（`?` 上抛） |
| `stepby-axum/src/repository/sys_notice_read.rs` | 删除被 `base_query` 取代的 `count_unread`/`mark_all_unread_read`/全量 `find_read_notice_ids` |
| `stepby-axum/src/repository/sys_tenant_menu.rs` | `find_revivable_ref` |
| `stepby-axum/src/service/sys_tenant_nav_service.rs` | 复活软删行而非 INSERT；父级校验排除自身 |
| `stepby-axum/src/integration_tests/tenant_nav_mount.rs` | 新增挂载/卸载/重挂载全链路 1 例 |
| `stepby-axum/src/integration_tests/sys_notice.rs` | 新增可见性一致性 1 例（状态/已读筛选、角标=未读 total=全部已读条数、关闭已读不改变未读、非法值 400） |
| `stepby-axum/locales/{zh-CN,en-US}.yml` | `error.notice.is_read_invalid` |
| `stepby-vue/src/views/system/notice/index.vue` | 接上「状态」筛选下拉（此前只有 `queryParams.status` 与 `hasQueryFilter`，没有控件） |
| `stepby-vue/src/views/system/notice-center/index.vue` | 服务端 `isRead` 筛选；卡片分母改 `store.totalCount`；行已读态取 `row.isRead ∪ store.readIds` |
| `stepby-vue/src/components/AnnouncementBanner/index.vue` | `noticeType='2'` + `status='0'` + 最新排序 |
| `stepby-vue/src/store/modules/notice.ts` | `totalCount` + `readCount` getter；登出清零 |
| `stepby-vue/src/types/api/system/notice.ts` | `isRead?`、`totalCount` |
| `stepby-vue/src/store/modules/notice.test.ts` | +2 例（合计 14） |
| `stepby-vue/tests/e2e/deep-e2e.mjs` | M25 横幅 5 条构造式判据；M28 排除形状；M87 87.18b 未读服务端筛选 10 条 |
| `stepby-vue/tests/e2e/main.mjs` | F7 状态筛选 3 条判据 + 弹窗关闭/下拉定位修正 |
| `stepby-vue/tests/e2e/residue-cleanup.mjs` | `E2E25%` 公告与已读记录兜底清理 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md` | 新增 §3.60.8：EP `autoInsertSpace` 文案坑（「取 消」）与 `el-select` 无 input placeholder 的定位法，并给出筛选判据"正反夹具 + 请求参数 + 响应集合"三侧模板 |

## 5. 实测凭证（本机、当前工作树）

| 项 | 结果 |
|---|---|
| `cargo test -j 4 --lib -- --test-threads=4` | **1561 passed / 0 failed / 1 ignored**（`--list` 1562；`integration_tests::` 307，341s）。**口径说明**：e2e 期间启动的 :8080 服务未停时，默认线程数（20）那一轮有 5 条以 `failed to spawn thread … os error 1455（页面文件太小）` 失败——这是本机 16GB / 页面文件上限的环境约束，不是断言失败；停服后 `--test-threads=4` 全绿。后续在本机跑全量应显式限线程，并把"停浏览器套件服务"作为前置 |
| `cargo test -j 4 -p governance --all-targets` | 16 passed |
| `cargo test -j 4 -p migration --all-targets` | 12 passed |
| `cargo fmt --check` | 0 diff |
| `cargo clippy -j 4 --all-targets -- -D warnings` | 0 warning（首轮 3 处：`useless_format` / `collapsible_if` / 可省略 lifetime，已修） |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | 0 warning（首轮抓到 3 处"公有文档链接私有项"：`Self::unread_filter` ×2、`Self::base_query` ×1；按门禁纪律改成代码 Span，未放宽 `-D warnings`） |
| `npx vue-tsc --noEmit` | 0 error（首轮 4 处 mock 缺 `code/msg`，按真实响应补全而非 `as unknown`） |
| `npx vitest run` | **100 文件 / 1255 例全绿** |
| `deep-e2e --feature=25,28` | 35✅ / 0❌ / 1 SKIP（82.4s） |
| `deep-e2e --feature=87` | **95✅ / 0❌ / 0 SKIP**（137.9s；唯一 400 为 SSRF 负路径断言） |
| `main.mjs --feature=7` | 8/8；`--feature=7,21,113` 合跑 40/40 |
| 服务身份 | `:8080` = 本仓 `target/debug/stepby-axum.exe`（`start-backend.mjs` 核对），`/health` db/redis UP，版本 0.3.0 |
| 静态/流程门禁 | `tenant-audit --full --gate` PASS（8 条既有候选、0 新增，扫 590 文件）；`md_table_guard` 57 文件 0 违规；`assertscan/actsynth/verdictsynth/skiprsynth/endpcovsynth/stormsynth/viewsynth/tsexport/linkaudit` 9/9 PASS；`capture-kit-selftest` 17 条、`page-state-selftest` 11 条 SYNTH_OK；`eslint .` 0 问题 |

**未跑项（明确不作为本批结论）**：main 六段全量与 deep-e2e 88 模块全量均未重跑。
主套件现行基线仍取 b79 的 1260；本批 F7 +3 条 ⇒ 全量预期 1263，待下一轮全量确认。

## 6. 遗留与观察

1. `mark_all_unread_read` 仍是"先读未读集合、再分批写已读"，两步之间公告被删除时可能写入
   指向已删公告的读记录。现状无害（读记录是用户态、查询以公告为主体），但若要严格闭合，
   需要把两步放进同一事务并接受 SQLite 写锁范围扩大——下一轮评估。
2. `sys_notice_read` 的 `NOT IN` 子查询已由 `notice_id` 非空 + 唯一约束保证无 NULL；
   若未来允许软删读记录（当前无 `del_flag`），必须同步改判据，否则三值逻辑会静默丢行。
3. 通知中心的卡片计数依赖 `/listTop` 成功返回；查询失败现在会让整个顶部接口失败
   （刻意 fail-closed），前端已有错误态，但未做"角标单独降级"——这与"不显示来路不明的数"
   的取舍一致，记录为设计选择而非缺口。

## 7. 悬挂提交核对（本批收口）

- 根仓、`stepby-axum`：`git fsck --no-reflogs --unreachable` 的 commit 集合为空。
- `stepby-vue`：6 个不可达 commit，全部是 `git stash` 产生的
  `WIP on main` / `index on main` 对（3 组）：
  - `2b636a8c` / `1f68c0b8`（base `1a88fbe`）→ 对应 b79 的 `3802c90`；
  - `e5cf0bfe` / `17f0e160`（base `3802c90`）→ 对应发布提交 `71807e7`；
  - `2de8f49f` / `c9285d97`（base `71807e7`）→ 对应发布提交 `466a253`，且其代码内容
    （公告/通知中心/banner/深链 e2e）**正是本批工作树的起点**。
- 核对方式：逐组比对 stash 树与其后提交/工作树；`2b636a8c` 的 `formValidate*`、`Editor`
  等文件已被 `3802c90` 的后继版本覆盖，`e5cf0bfe` 的 CHANGELOG 已被 `466a253` 的"升级指引"
  扩写，`2de8f49f` 的文件集合与当前工作树一致。结论：**没有未落地的独立内容，无需合并**。
- 处置：保留对象不动（`git stash list` 已为空；它们不影响引用与构建）。不在收口期执行
  `gc --prune=now`，避免与发布 worktree 并发时误删可回溯证据；如需清理，应在确认所有
  worktree 停止后单做一步并在此登记命令与 `git fsck` 前后计数。
