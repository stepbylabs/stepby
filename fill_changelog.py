import io

p = "CHANGELOG.md"
s = io.open(p, encoding="utf-8", newline="").read()

bs = chr(92)
entries = {
"- **模糊搜索「转义了却从不声明 ESCAPE」+ 裸 SQL 反斜杠转义**（b309）":
 "- **模糊搜索「转义了却从不声明 ESCAPE」+ 裸 SQL 反斜杠转义**（b309）：61 处 "
 "`.like(format!(\"%{}%\", like_escape(x)))` 只转义不声明转义符——MySQL/PG 的 LIKE 默认转义符恰好是"
 "反斜杠，所以「看起来正常」；而**默认部署档 SQLite 没有默认转义符**，被转义的 `%` 被当成"
 "「字面反斜杠 + 任意串」：搜 `50%` 命中 0 行，搜 `sys_user` 会命中 `sysXuser`（`_` 是单字符通配符），"
 "即**转义反而让默认部署档的搜索失效**。裸 SQL 侧另有方言坑：`gen_table` 的 `ESCAPE '"
 + bs + bs + "'`（源码字面量）在 MySQL 下 `'"
 + bs + "'` 是转义引号 ⇒ 字面量未终止、语句语法错误（代码生成页搜索在 MySQL 档必 500）。"
 "收敛：转义符统一取 `!`（三方言同字节、裸 SQL 与 sea-query 两条路径可共用），新增 `like_contains` "
 "让**转义与 ESCAPE 一次成对生成**，61 处（34 文件）全部收编；`global_search` 的私有转义副本删除；"
 "裸 SQL 8 处改 `ESCAPE '!'`。判据三把：跨方言渲染锁、SQLite 运行态锁（含「去掉 ESCAPE 必须命中 0 行」"
 "的反证）、形状锁升级（`.like` 必须用 `like_contains` + 裸 SQL 不得用反斜杠转义，采集面扩到"
 "全部生产文件）；两项真实树变异各自点名到文件。",

"- **时间口径两族漏网**（b309）":
 "- **时间口径两族漏网**（b309）：① VO 显示型时间字段的锁只认 `.map(|t| t.to_string())`，"
 "看不见同族的 `.format(\"%Y-%m-%d %H:%M:%S\")`（输出同一个 UTC 裸串）——sso 授权时间/client 创建时间、"
 "PAT `fmt_dt`、看板 create/update、定时任务「下次执行时间」5 处把 UTC 当本地串交给前端，"
 "+08 部署早 8 小时；新增 `format_utc_naive_local_opt` 收编，判据扩到第二种形态。"
 "② `naked_sql_time_source_banned_across_production_code` 只认「同一行有 DML 关键字」的裸 SQL，"
 "拦不住 `Expr::current_timestamp()`——它渲染出来就是同一句 `CURRENT_TIMESTAMP`，在 MySQL/PG 上"
 "按**会话时区**求值（+08 差 8 小时），而审批时间参与 SLA 截止比较；4 处审批写改显式绑定 "
 "`now_naive()`，判据补 `current_timestamp/current_date/current_time/cust` 第二入口。",

"- **会签聚合无互斥导致节点永不收敛**（b309）":
 "- **会签聚合无互斥导致节点永不收敛**（b309）：审批是「改本行 → 读同节点全部行 → 判节点完成 → "
 "写单据投影」的复合决定，b284 只把它收进同一事务却**没有互斥**；两个审批人各自的 task 行不同，"
 "MySQL（RR 快照）/PG（语句快照）下双方都读不到对方刚写的 approved ⇒ 双双判「未完成」⇒ "
 "节点卡死、单据停在 pending 且无待办（巡检只告警不回写，不可自愈；SQLite 单写者结构上无法复现，"
 "所以它长期没被发现）。修法按写闸纪律新增 `flow_act_key`（按**单据**分片，按任务行分片等于没互斥），"
 "两个入口拆「闸外壳 + `_locked`」，闸覆盖整个事务窗口、提交后立即释放；结构锁钉住两个入口必须在闸内，"
 "并发用例的契约从「落败只能 400」改为「恰一个成功，落败 400 或 429」。",

"- **授权选择器跨页勾选静默丢失**（b309）":
 "- **授权选择器跨页勾选静默丢失**（b309）：`selectUser`（给角色授权用户）与 `authUser`（批量取消授权）"
 "有 `row-key` 却无 `reserve-selection`，翻页/搜索即清空选中集，而提交只带当前页 ⇒ "
 "第 1 页勾 3 人、第 2 页勾 1 人，实际只授权 1 人且提示「成功」（零反馈）。两处开启跨页保留，"
 "`show()` 与「取消授权成功」后显式清空表格内部选中集（b135 只清 `userIds` 盖不住表格状态）；"
 "横查 35 个多选表格：列表页以当前页为作用域且按钮由选中数门控（可见约定），只修两处「选择器」"
 "语义的静默面。",

"- **AI 面板历史在请求前刷新**（b309）":
 "- **AI 面板历史在请求前刷新**（b309）：`ask()` 在 `aiChat` 之前调 `loadHistory()`，读到的是"
 "本次提问入库之前的快照 ⇒ 刚问的一条永不在列表，用户以为没记录再问一遍；改为请求结束（`finally`）"
 "后刷新——失败记录同样入库，所以成功/失败都刷。",
}

for ph, full in entries.items():
    assert s.count(ph) == 1, (ph, s.count(ph))
    s = s.replace(ph, full)

io.open(p, "w", encoding="utf-8", newline="").write(s)
print("changelog entries filled:", len(entries))
