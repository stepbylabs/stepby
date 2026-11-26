# 质量批次 b343（2026-11-26）— 当轮闭环 b331 挂账 + 并发签发 CAS + 告警伪 code + 前端交互态四族

> 轮次定位：**变化面轮**（全量断面 b327 第 100 轮，按十轮节奏下一全量在 b347 前后）。
> 本轮起 AGENTS.md 铁律 4「当轮闭环」生效：台账不设挂账节，b331 遗留的 TEMP VIEW 项当轮落地收口。

## 〇、起点与深审

- 起点：根仓 `66c84da` / axum `1001f90` / vue `1163703`（b342 终态，三仓干净、gitlink 一致、悬挂 red=[]、门禁 124）。
- 三路深审共 10 候选：**5 成立落地、5 证伪**（含 4 处深审失准：把已修代码当未修、把设计行为当缺陷、把自检无害路径当编码漏洞）。
- 会话插曲：C 盘满（0 字节）导致编辑工具 checkpoint 失败——把 `%TEMP%\2a2cwpjo`（1.03GB 陈旧临时目录）整体**移动**到 `D:\tmp\`（可逆，非删除）释放空间后恢复。

## 一、后端落地

### P2→闭环　b331 挂账：报表列探针 TEMP VIEW 跨池化连接（铁律 4 当轮闭环）

`probe_columns_via_temp_view` 的三条语句（CREATE/读列/DROP）各自从连接池独立取连接——TEMP VIEW 是**会话级对象**，MySQL/PG 多连接下读列取不到视图 ⇒ 0 行 ⇒ 静默回退 `infer_columns`（`SELECT *` 只推出 `col1`），错误列清单还会写进 `columns_meta` 缓存。SQLite 单连接恰好掩盖前提（测试全绿、生产必坏）。

**修法**：`db.begin()` 开事务把三条语句绑同一连接；视图名加 UUID 后缀（并发试跑不撞固定名）；0 列时 `tracing::warn!` 留痕（与"合法空列"分开）。**守卫** `temp_view_probe_binds_all_statements_to_one_connection`：txn 调用计数=3 + 无裸 db 调用 + UUID + 0 列留痕；变异（一条语句改回裸 db）→ `实际 2` 红。

**横查**：全仓 `CREATE TEMP` 唯此一处（dataset_sql.rs 注释除外）；columns_meta 三消费者（cell_json/columns_meta 写回/响应）口径不变；`db.execute_raw` 其它调用点不涉会话级对象，不连带。

### P1　域名验证成功分支无 CAS → 并发双击重复投递 cert.issue

b342 的 CAS 只加在失败分支（防失败回退成功）；成功分支无条件推进，两个并发成功请求都读到 `0/2→'1'` 迁移、都发 `EVENT_CERT_ISSUE`——而 acme_service 的幂等性**完全依赖**"只在状态迁移时推送"（模块文档明载），接收端脚本会跑两次 certbot（外部事实重复 + ACME 频率限制）。

**修法**：两分支都带 `VerifyStatus.ne("1")` CAS；`affected > 0`（真正完成迁移者）才发事件；并发后来者 affected=0 且 DNS 已匹配 ⇒ 只留痕不发事件。**守卫** `cert_issue_is_emitted_only_by_the_cas_migration_winner`（花括号配对取体，b324 取体陷阱规避）：CAS 谓词存在 + 事件发射受 affected>0 约束；变异（条件改 true）→ "发射必须受 affected>0 约束"红。

**横查**：`EVENT_CERT_ISSUE` 生产点唯一（verify）；`EVENT_CERT_REMOVE` 走物理删除路径（第二次 find 不到直接返回，幂等无重复），不连带。

### P2　告警通知失败待重试行落伪 code（`id:{id}`）→ "配置修好后重试"从未成立

`resolve_notify_route` 失败落待重试行时，拿不到 code 就把 ID 编成 `id:{id}` 当 channel_code/template_code 落库。重试链按 code 查渠道 ⇒ 永远 orphan ⇒ 落终态失败。b332 注释承诺"配置修好后可手动重试"结构性不成立。

**修法**：落行前用 `find_by_ids`（不过滤 active/软删）取真实 code；行已物理删除才退回 `id:{id}` 兜底；DB 读失败 WARN 留痕（不静默折叠，但非授权边界、不违反 b146）。**守卫** `unresolved_failure_logs_use_real_codes`：立案注释→调用点取窗（原文版——masked 文本在字符串字面量抹除后锚点漂移，改用原文+相对位置）+ `find_by_ids` ≥2 + `unwrap_or_else(|| format!("id:{id}"))` 恰好 2 次（计数绑定形态，防兜底被换静默空串/防第二份伪 code 写入点）；变异（一处兜底换空串）→ "恰好 2" 红。

**横查**：全仓 `format!("id:{id}")` 伪 code 仅此两处（即本修复的兜底）；`record_unresolved_failure` 生产调用点唯一；第一版守卫用 masked 文本失准（锚点漂移）改原文——守卫自己也要"证据与真码同源"。

## 二、前端落地（4 项，均深审核实后修）

### P1　锁屏态跨页签 session-ended 卡死锁屏页

`clearLocalSession()` 清理清单缺 lockStore：页签 A 锁屏（isLock=true）+ 页签 B 登出广播 session-ended ⇒ A 走本函数清 token 后 goLogin，但锁屏守卫（permission.ts）**排在登录白名单之前**，isLock 残留 ⇒ 弹回 /lock，而 token 已清 ⇒ 解锁接口 401 ⇒ 卡死。全库 unlockScreen 调用 4 处（登录成功/锁屏页×2/oauth 回跳），唯一漏的正是本出口。

**修法**：`clearLocalSession()` 内补 `useLockStore().unlockScreen()`（单一出口；本页登出同走此路，登出后停锁屏页同样不合理）。**测试**：user.test.ts 的 clearLocalSession 用例补 unlockScreen 断言（变异注释写入）。

### P2　强制改密白名单 `startsWith('/user/profile/')` 过宽 → 兄弟页签假入口

守卫注释宣称"仅允许改密页签"，但前缀匹配放行 pat/oauth/pref/totp/userinfo 全部兄弟页签（后端 pwd_gate 拦 API 但页面照常渲染 = AGENTS 铁律 2 反对的假入口）。b247 注释的死循环担忧只针对"仅放行根路径"写法；精确匹配 `/user/profile` 与 `/user/profile/resetPwd` 两路径同样无死循环（重定向目标二次进入全等命中）。user.ts 三处引导全部指向 resetPwd，OAuth 回跳落根路径（全等覆盖）。

**修法**：白名单精确化两路径。**测试**：原"任意页签放行"用例改写——resetPwd 放行 + 六个兄弟页签一律重定向（缺 `.resolves` 首跑红自曝）。

### P2　工作台公告类型文案分支写反

`noticeType === '1' ? typeAnnouncement : typeNotice` 与全库基准（notice-center/HeaderNotice：'1'=通知）相反——同一条通知两页标签互相矛盾。修法对调文案分支（颜色分支本就正确，不动）。**测试**：workbenchRender.test.ts 单条 `noticeType='1'` 数据断言渲染 typeNotice 且不含 typeAnnouncement（单条才能钉方向，两种数据并存判不出反转）。

### P3　双 toast 存量三处（b324/b331 纪律同族）

HeaderNotice markRead、totp keyGen、file PDF 预览——request 层 errorHub 已弹（blob 通道同走 errorHub），页面 catch 再弹 = 双弹。三处改 DEV console（保留关闭预览等收尾动作）。**横查**：其余 msgError 命中逐个判定——copyFail/build.copyCodeFail（剪贴板本地）、CommandPalette.executeFail（本地 action）、webHook testFail（200+ok=false 业务分支）、editTable/TenantDomainPanel（本地校验/剪贴板）均非 request 路径，保留。**死键清理**：`noticeCenter.markReadFail`/`profile.totp.keyGenFail`/`tool.tip.previewFail` 三对键（zh+en）删除；HeaderNotice 测试断言同步反转（msgError not called）。

## 三、证伪与不立项（深审候选逐条回码）

**预存问题一并修（docgate）**：`sys_oper_log_service.rs:139` 的公共文档 `[`Self::from_model`]` 链接到私有 fn（`rustdoc::private_intra_doc_links` -D warnings 红）——非本轮引入（b326 链哈希批次遗留），链接改普通代码格式（语义保留），`cargo doc` 0 warning 后 docgate 复绿。

| 候选 | 结论 | 依据 |
|---|---|---|
| 后端：`--only`+`--log` 交互 | 证伪 | selftest/count 模式不跑门禁不产日志，静默忽略是合理设计 |
| 后端：args.log open("w") 覆盖 | 证伪 | 日志按轮命名是调用方契约（`_logs_b88_final10` 式），"保留上一轮"非本脚本语义 |
| 后端：selftest 绕过 stdout 编码守卫 | 证伪 | selftest 输出全 ASCII（SYNTH_OK），GBK 控制台不崩 |
| 后端：--only 大小写敏感 | 证伪 | help 文本与 1962 行明载"子串包含，不做模糊" |
| 门禁：7 把只跑 selftest 不跑本体 | 证伪 | 注释明载"本体在电池里"（b89 项 12 设计）+ LIVE_DB_GATES 说明 |
| 后端深审候选1域名/候选2告警 | 成立（见上） | — |
| 前端深审 4 项 | 成立（见上） | 深审本轮自证"已修不重报"（TaskProgress/布局键），质量显著提升 |

## 四、验证与终态

- axum：fmt 0 / clippy 0 warning / check 0；三项守卫 1+1+1 绿，变异实证 3 次（2→实际2红、条件改true红、兜底2→1红）全部精确转红并还原（备份一律 D:\tmp，/tmp 在 C 盘满时不可靠）。
- vue：vue-tsc 0 / eslint 0 / prettier 0；变化面 vitest 114 例全绿（5 文件）；i18n parity 46 例绿。
- 变异实证纪律升级：备份文件必须放 D 盘（本轮 C 盘满导致 /tmp 备份丢失、变异态滞留工作区 2 小时才发现——`else if true` 残留被 git diff 复查抓出还原）。
- 悬挂：提交后新增 1 枚 lint-staged WIP（53f834a，tree=HEAD 逐字相同）已 commit-tree 并入归档 ref（ac59ec73）+ dispositions 登记，red=[]。

## 4.5 终态

axum `4afb57c` / vue `4e3b2eb` / 根 `4cf5465` + `6848b54`（悬挂归档），三仓干净、gitlink 一致、悬挂 red=[]。

## 五、经验

- ㊺ **幂等性"只建立在状态迁移推送上"的外部事件，迁移判定必须 CAS 化**——声称幂等的地方（acme 文档）与实现（无条件 emit）之间正是深审最高产的缝隙。
- ㊻ **"配置修好后可重试"的承诺要求落库行携带可解析的真实键**——伪 code 行是"可见的死信"，与静默丢失一样违背承诺，只是多了一层可见性假象。
- ㊼ **守卫判据用计数绑定形态（恰好 N 次）而非 contains**——contains 判据在"删一处"变异下仍绿（另一处补位），假守卫比没守卫更危险（b312 同族教训再现）。
- ㊽ **masked 文本不适合做"相对位置取窗"**——字符串抹除让锚点漂移；原文 + 行号下限断言（防测试段抢先命中）更稳。
- ㊾ **变异实证的备份必须与工作区同盘**——C 盘满时 /tmp 备份先丢，变异态滞留工作区；git diff 复查是最后一道网。
