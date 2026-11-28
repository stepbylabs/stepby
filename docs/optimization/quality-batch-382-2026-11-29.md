# 质量优化批次 b382（2026-11-29）

## 一、本轮定位：b380 全量电池的 UNRUN 终态补全 + 警告清零 + 六面复核

### 1.1 七把 UNRUN 门禁补跑定性（b380 遗留疑点收口）

b380 全量电池 `PASS 117 / FAIL 3 / UNRUN 7` 的 7 把 UNRUN（actsynth/actgate/perfthrottle/
backendlog/operlog/endpcov/clickfail）当时因 FAIL 短路未获独立定性。本轮逐一补跑：

- **全部为环境缺位设计内 UNRUN**：`[e2e] UNRUN：缺少环境变量 STEPBY_TEST_USER（测试用户名）
  ——该判据需要真实后端与测试账号。按三态约定退出 2（本轮不作数）`（1 秒即返回，守卫前置）。
- 定性：**非漏跑、非缺陷**。b380 全量电池终态完备化表述 =「环境内可跑 120 把全绿
  + 7 把环境缺位 UNRUN（需运行后端 + 测试账号 + 浏览器的 e2e 族）」。

### 1.2 eslint 全量唯一警告修复

- `UserPrefsDialog/index.vue:81` `'computed' is defined but never used`——
  b355 移除 timezone 死旋钮时留下的孤儿 import。删除后 eslint 全量 **0 错误 0 警告**，
  该组件测试 3/3 绿。
- 后端 `cargo check --workspace --all-targets` 零警告零错误（migration/governance
  成员一并覆盖——b380 只验过 `--lib`）。

## 二、六面复核（逐面判定，均闭环）

| 面 | 判据/证据 | 判定 |
|---|---|---|
| EP 表格 DOM 依赖 | jsdom mount 真实 ElTable（2.14.3）：`<table class="el-table__header">` ✓——b381 `hasMergedHeader` 选择器在生产形态有效 | ✓ 良性 |
| b372 同族（装饰性日期控件） | 前端 15 个 addDateRange 页面 vs 后端 `params[beginTime]` alias 服务 15/15 全对上（frontendError/job/log×2/operlog/auditChange/backup/config/dict/msg/role/task/user/webHook/gen） | ✓ 无漏网 |
| 出站 HTTP 超时 | `common/outbound_client.rs` 单一构造点（connect_timeout + total timeout），形状锁钉"builder().build() 之后紧跟"判据 | ✓ 单源 |
| 导出截断提示接线 | 后端 `X-Export-Truncated` 头 → request 拦截器统一挂 Blob `_truncated`（request.ts:399）→ download() 统一弹（:729）+ CSV 特例（auditChange.ts）单独消费；双语键齐 | ✓ 16 端点全覆盖 |
| 前端 i18n 键完整性 | `i18n-keys.test.ts`：使用键双语存在 + 双语叶子集合一致 + 采集面自证 + 禁位置占位 | ✓ 已锁 |
| PWA 更新提示 | b117 `installSwUpdate` 收口 + 形状锁防回退裸 registerSW | ✓ 已收口 |

## 三、验证与提交

- eslint 全量 0/0；cargo workspace check 0/0；UserPrefsDialog 组件测试 3/3。
- vue 本轮提交（孤儿 import 一行）；根仓台账 + CHANGELOG 不涉及（无行为变更，仅工具卫生）。
- 悬挂：本轮无 lint-staged 备份（单文件提交），审计维持绿。
