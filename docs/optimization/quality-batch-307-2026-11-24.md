# 质量轮 b307（2026-11-24）：前端资源上限与安全纵深收敛轮

## 1 本轮定位

b306 后端可靠性 14 面收敛后，本轮转前端资源上限与安全纵深 8 面。**结论：全部闭合，零新坐实项**
（其中 1 项判定为设计内权衡如实记录）。零代码改动轮（仅台账）。

## 2 扫描面与逐面证据（8 面）

| # | 面 | 证据（回码） | 结论 |
|---|---|---|---|
| 1 | tagsView keep-alive 缓存无界增长 | cachedViews 随访问累积，但**关标签→同步回收缓存实例**（delView 先解析 keepAliveName 再删，194-201）、prune 过滤孤儿名（277）、b151 注释链完整 | **设计内权衡**：加 LRU 上限会静默丢弃用户打开的标签上下文（每页筛选条件），破坏更大不变量——不动，判定入台账 |
| 2 | axios 请求悬挂 | request.ts 三档超时（CONTROL_REQUEST_TIMEOUT 默认/FILE_DOWNLOAD_TIMEOUT/LONG_TASK_TIMEOUT）+ TransportFailureKind 分类（network/timeout/statusText）+ GET 自动重试（622） | 闭合 |
| 3 | 上传大小双端校验 | 前端 ImageUpload/FileUpload `file.size < props.fileSize` + shouldChunk 分片闸（fileSizeGate.test.ts）；后端 upload_chunk.rs body_limit + validate_init 容量闸（b255：`hint × parts ≤ total + body_limit` 防磁盘/OOM DoS） | 闭合 |
| 4 | iframe postMessage 攻击面 | 全仓 grep 无 `addEventListener('message')` 监听——无接收面即无伪造面；iframe 页仅展示 | 闭合（空面） |
| 5 | Swagger 生产暴露 | router/mod.rs:324 `if state.config.server.docs_enabled` 配置门控 + 注释声明生产关闭方式；位于 fallback 之前防被 SPA 吞掉 | 闭合 |
| 6 | 调度器错峰补偿 | scheduler/mod.rs:262 b73 `catch_up_retention_if_stale` 启动补跑 + `misfire_policy='1'/'2'` 补执行语义（1018-1028）+ 任务错峰排布（03:00/04:30/04:40） | 闭合 |
| 7 | e2e 断言质量 | e2e_assertion_scan.py 实测：23 个含记录点 .mjs，恒真断言/异常即通过 **0 处**（35,276 行 main.mjs + 22 模块） | 闭合 |
| 8 | AI 问数 SQL 注入/越权 | ai/sql_guard.rs：仅单条顶层 SELECT、白名单表逐表校验、非平台调用者强制逐表租户谓词（形状校验拒括号包裹/IS NULL 运算/数字前缀冒充/OR）、LIMIT 钳制改写、危险函数按调用形状拒绝、b186 `#` 注释剥离防谓词伪造；执行点 execute_rows 只收 post-guard SQL；残余风险（文本级守卫非行级安全）模块头如实登记 | 闭合 |

## 3 工具核查附带结论

- `e2e_assertion_scan.py --json` 输出契约健康（banner 在 stderr、JSON 在 stdout——流分离正确）；
  此前两次"解析失败"均为调用方式问题（`2>&1` 合流 / Git Bash `/tmp` 与 Windows Python 路径映射），
  非工具缺陷，无修复动作。
- e2e 主体在 `stepby-vue/tests/e2e/main.mjs`（35,276 行）+ modules/，根仓 `tests/e2e/` 空目录仅余 `_tmp`
  （b83 cwd-split 后的真实载体在 vue 仓）——首次探查差点误判"套件已删"，定位过程记入台账。

## 4 验证

零代码改动 ⇒ 无变化面测试义务（b305 vitest 全量 329 文件 3077 条全绿、b304d clippy 绿，
HEAD 未变 ⇒ 验证状态延续有效）。本轮实测工具：e2e_assertion_scan.py EXIT 0（23 文件）。

## 5 改动面

- vue 0 文件；axum 0 文件；根仓仅本台账。
- 无悬挂提交新增。
