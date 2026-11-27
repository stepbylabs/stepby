# b352 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面轮（b347 全量，下一全量 b357）。双 Explore 扫描 + 逐条回码核实立项。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| F1 | **38 处 `label-width="Npx)"` 非法 CSS**（b348 "52处浮层宽度收口" 正则误伤 el-form 的 label-width，回退未覆盖 vue 仓；浏览器丢弃 `width: 100px)` 声明 ⇒ 全部编辑对话框标签宽回退 auto，因"全员失效"互相掩蔽） | 高 | **已修**（blame 实证 c9bdfe4 引入；精确正则 `label-width="(\d+)px)"` 还原 33 文件 38 处，`width="min(...)"` 合法形态不受扰） |
| B1 | ai chat/replay 错误原文进响应体（`bad_request(&format!("…{e}"))`；execute_rows/build_schema/replay 读侧裸 DbErr 上抛，Display 携带 SQL/表名；b351 sweep 只清了 `internal(&format!)` 族，bad_request 形态漏网） | 中 | **已修**（构造点折 context：execute_rows/`schema 探测×3`/`历史读取` 五处 + 注释钉口径；handler 的 format! 保留——Display 此时恒为用户可读 context） |
| B2 | **Excel 导出时间列 UTC 裸串**（excel.rs 唯一构造点 `dt.format` 直出，16 条导出端点东八区整体早 8 小时） | 中 | **已修**（`format_utc_naive_local` 单点接线；测试期望改走同一换算，时区不再钉死断言） |
| B3 | 变更留痕 CSV operated_at UTC 裸串 | 中 | **已修**（同 B2 单源） |
| B4 | tenant domain remark 超长裸放行（b351 B3 只滤零长度；>500 字 MySQL STRICT ⇒ 500） | 中 | **已修**（服务侧 `chars().count() > 500` ⇒ 400 + i18n；同款补 DashboardUpsertDto.remark `garde(skip)`→length(500)、SSO client remark 校验 ×2（migration 实证列宽 500）） |
| B5 | report 快照/推送 generated_at ×4 UTC 裸串（VO 注释自称"UTC 语义"却按展示串直出） | 中 | **已修**（`format_utc_naive_local` ×4；VO 注释同步改为"展示串，已按本地墙钟换算"） |
| B6 | flow 路由节点缺失 `internal(&format!("路由节点缺失: {nid}"))`（用户输入回显 + 500 错分类） | 低 | **已修**（→ `bad_request(tr!("error.flow.route_node_missing"))` + 双语言键） |
| B7 | raw_cell `cell_json` NaiveDateTime 裸 format（AI 问数表格/数据集预览的时间列 UTC 裸串，前端按本地解析 ⇒ 早 8 小时） | 中 | **已修**（唯一解码点换 `format_utc_naive_local`；NaiveDate/NaiveTime 无时区语义不动） |
| B8 | webauthn passkey VO `fmt_dt` UTC 裸串 | 低 | **已修**（同单源） |
| F2 | 表单缺 maxlength（前端放行后端 garde 拒绝）×11：dict data dictLabel/dictLabelEn/dictValue/cssClass(100)、post postName(50)、job invokeTarget(500)/cronExpression(64)、rateLimit routePattern(200)、aiConfig baseUrl(300)/apiKey(200)/model(100) | 中 | **已修**（cssClass 为同判据连带：garde skip 但列宽 100，前端 maxlength 兜住） |
| F3 | i18n 裸拼接 18 处（en 拼出 "Please inputUsername"/"AddMenu Management"/"EnabledOperation succeeded"；zh 汉字相连恰好成立故只在英文暴露） | 中 | **已修**（新参数化键 `common.form.inputRequired`/`common.addTitle`/`common.editTitle`/`common.statusChangeSuccess`（zh 与原拼接逐字一致）；10 文件 18 处替换） |
| F4 | WsReconnectNotice/SwUpdateNotice **挂载时取号**（b347 同案残留：setup 早于任何弹窗，长会话先开弹窗后通知，通知条被压住，"重试恢复"不可见） | 低 | **已修**（watch(visible) 显示时取号，TaskProgress 同范式） |
| F5 | ContextMenu(3000)/RecordingCommandMenu(3100)/DictFailureNotice(3000)/NetworkStatusBanner(3000) 硬编码 z-index（EP 弹层池单调递增，长会话累计超阈值后被压） | 低 | **已修**（四处全部改弹层池显示时取号，删 CSS/类内硬编码；BatchActions z-[2000]/Tour 9998+/sidebar 1001 为有意分层，判定不动） |

## 二、同类横向检索（铁律 3，逐项）

**B1 同判据**（`bad_request(&format!` 全仓）：ai/config_service 8 处（b351 已证伪保留：SSRF 校验文案 + admin-only 诊断面）；upload_chunk 2 处（`{e}` 为自有会话 JSON 解码错误，serde Display 无用户输入/SQL，不同）；handler 117/537（本轮修后 Display 恒为构造点 context，安全）。`AppError::internal(&format!` 已由 b351 清零，本轮复扫零命中。

**B2/B3/B5/B7/B8 同判据**（UTC naive 裸 format 成显示串）：全仓 `\.format("%Y-%m-%d %H:%M:%S")` 逐点判定——raw_cell(修)、webauthn fmt_dt(修)、report ×4(修)、excel(修)、audit CSV(修)；`chrono::Local::now().format` ×5（auth/sso/ip_location/oper_log 合规报告——Local 语义正确，不动）；initialize/menu ×2 + oauth_sso（种子 SQL 字面量，UTC 语义刻意保留，不动）；file/monitor_log handler（文件系统 mtime→Local，正确不动）；sms_provider `%Y-%m-%d`（腾讯云验签协议参数，UTC 正确不动）；oper_log:2283（测试）。`format_utc_naive_local` 形状锁（≥13 命中）随新增接线自动增数，采集面无缺口。

**B4 同判据**（remark 写库点 vs 列宽）：全仓 `remark: Set(` 逐 DTO 判定——flow_definition/gen_table/report_dataset(主)/sys_config/sys_dict/sys_job 已有 garde 或服务校验；report_dataset **DashboardUpsertDto garde(skip)**（修）；sys_tenant_domain（修）；sso_client 无 garde derive（服务侧补校验 ×2）。

**F1 同判据**（`px)"` 形态）：label-width 全清 38 处；其余 `width="min(...)"` 为合法 CSS min() 值；ts 内零命中。

**F3 同判据**（`t('…') + t('…')` 拼接）：替换后全仓复扫仅剩注释；locale 守卫（i18n-keys 键完整性 + zh/en 叶子对齐 + 禁位置占位）全绿。

**F4/F5 同判据**（全局悬浮件非池 z-index）：`z-index: [0-9]{3,}`/`z-[Npx]` 全扫——Tour 9998+/10000（引导蒙层刻意置顶）、transition.scss 2147483646（页面过渡）、sidebar 1001（布局栈）、BatchActions z-[2000]（页面级，弹窗本应盖住）、TreePanel 100/Copyright 999（页内栈）——均有明确分层语义，判定不动。

## 三、机制取证

- F1 的来历：b348 c9bdfe4 批量正则对 `width="…"` 加 `)`（浮层宽度收口），el-dialog 的 width 是表达式形态合法，el-form 的 label-width 被误伤；台账"误伤 47 处已回退"实际未覆盖 vue 仓 38 处——**批量正则事故的"已回退"必须逐仓逐文件核销**，否则就是本轮这种潜伏 4 轮的回归。
- B1 的"构造点折 context"延续 b351 教训（脱敏修在构造点不是修在出口）：service 层裸 `?` 上抛的 DbErr 逐处补 `.context(用户可读文案)`，handler 层 format! 因此可以安全保留——任何一层"顺手全改成通用文案"都会丢掉 sql_guard 白名单提示这类 UX 交付物。
- B7：`cell_json` 是 AI 问数/数据集预览的唯一解码阶梯，一处接线双端生效；NaiveDateTime 换本地后前端 `new Date('YYYY-MM-DD HH:mm:ss')` 按本地解析恰好闭合。

## 四、验证（真值回填）

- axum：`cargo check --lib --tests` 绿；`cargo fmt --check` 干净；`cargo clippy --lib --tests` 0 warning（collapsible if 当轮收敛）；变化面 libtest **227 passed / 0 failed**（excel 21 含两处时区解耦改写、i18n 键解析、audit/report/flow/tenant_domain/sso/ai/raw_cell/webauthn）；集成用例 **489 passed / 0 failed**（首轮 23 红 = 测试 Redis 不可达环境缺位，WSL redis 拉起后全绿——非代码）。
- vue：`vue-tsc` 0 / `eslint` 0 / `prettier` 已应用；vitest：受影响组件（DictFailureNotice/NetworkStatusBanner/SwUpdateNotice/ContextMenu.focus）**16 例绿**，i18n 守卫（键完整性/叶子对齐/禁位置占位）**71 例绿**（本轮新增键曾错放 form 子层被键完整性守卫当场抓获并归位——守卫活性实证），login.captcha + timeColumnFormat 全绿。
- 悬挂处置：提交过程 lint-staged WIP 按既有流程归档；三仓提交前无既有悬挂。
- 终态哈希：见提交记录（基线回填提交另计）。
