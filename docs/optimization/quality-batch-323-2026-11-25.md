# 质量批次 b323（2026-11-25，第 94 轮·变化面轮）

起点：根仓 `e866c66` / axum `3f3000a` / vue `9fe9e18`（b322 终态）。三仓干净。
本轮主题：**最后两个未探测域**——后端性能与数据访问面（N+1/索引/深翻页/内存放大）、前端 e2e 脚本健康度与共享层。Explore×2 双路深审。

## 1 深审发现与分诊（8 项落地 / 3 项记档）

### 1.1 e2e 脚本健康度（e2e-audit 报 6，全落地）

| # | 级别 | 问题 | 修复 |
|---|---|---|---|
| E1 | **P1** | deep-e2e.mjs（24598 行）87 处裸 fetch 无超时——后端卡死时脚本无限挂起 | 模块作用域 fetch 包装（10s AbortSignal，一处覆盖全部调用点，显式 signal 可覆盖）；同款包装落 5 个小脚本（check-menu-i18n/check-routers/ensure-b4-clean/reportboard-smoke/route-coverage-check） |
| E2 | P1 | 4 脚本凭据默认值 `env \|\| 'admin'/'admin123'` 绕开 test-config fail-fast 纪律 | action-inventory/route-coverage-check 改单源 import；run-rounds×2 的 runner env 硬注入改透传 + 入口预检（子进程 test-config 自带 fail-fast，runner 提前给可读错误） |
| E3 | P1 | URL 环境变量三重漂移（TEST_BASE / BACKEND_URL / 私有名） | browser-visual-check/perf-throttle-check 归一 `STEPBY_UI_URL`+`UI_URL`；ensure-b4-clean 的 `/prod-api` 前缀显式化（单源 BASE_URL 拼接 + 注释语义） |
| E4 | P2 | full-visual-audit 硬编码 `127.0.0.1:8080` + 登录失败只打一个词（无状态码/响应体/原因） | URL 走单源 BASE_URL；失败路径 exit(1) 并打印 status/msg/err 与 BASE_URL |
| E5 | P2 | main.mjs 改密回路 6 处硬编码 `admin123`——env 改 TEST_PASS 时回路漂移 | 回路两端与 secondary 登录全部引用 `TEST_PASS`/`secondaryPassword`（5 处字面量清零，余 5 处均为注释） |
| E6 | P2 | 截图目录硬编码机器绝对路径（`D:/桌面/stepby/...` 旧机残留、`.ux-responsive-screens` 私有目录） | 两脚本归仓 `tests/e2e/screenshots/`（import.meta.url 定位，跨机器 mkdir 语义正确） |

### 1.2 性能与数据访问面（perf-audit 报 6，落地 3、记档 3）

| # | 级别 | 问题 | 处置 |
|---|---|---|---|
| P1-1 | **P1** | SCIM 组成员同步 **M×T 串行往返**：create/PUT 全量 diff 每成员单行 INSERT + grant 每 target 单行 INSERT——IdP 全量同步 300 人组 ≈ 2400 次串行往返，事务持锁时间线性放大 | **批量化**：① `insert_members_batch`（一条 INSERT…ON CONFLICT DO NOTHING，语义与单条逐字一致）；② `validate_members_batch`（一次 is_in 取回，缺失 400/跨租 403 明细全列；替代单条版并删除死代码）；③ `grant_member_targets` 两分支 per-target 循环 → `insert_many`（b283 ON CONFLICT 语义保留；用 SeaORM 2 `TryInsert` 非弃用 API）；④ create/diff_members/PATCH add/replace×2 四路径接线。SCIM 30+6+10 全绿 |
| P2-1 | P2 | 角色批量授权（cancel_all/selectAll）垂直越权校验每用户 2 次点查（operator 侧恒定重复）——M 用户 2M 次往返 | repo 新增 `effective_roles_by_user_ids`（3 条语句与 M 无关，过滤口径与单条版逐字同源：del_flag/status/role_grant_is_consistent）；两路径 operator 档位提循环外 + 目标档位聚合预取；语义逐字同源（双方有档位才比较） |
| P2-2 | P2 | `sys_msg_send_log.send_time` 无索引（投递窗口过滤/管理页筛选/排序随表增长全表扫） | 新迁移 `m20261125_000002`（`execute_index_ddl_ic` 幂等，IF NOT EXISTS 双保险）；migtest/dialect 绿 |
| P2-3 | P2 | 深翻页 4 处漏网（audit_change/notice/logininfor/operlog 无 keyset 游标） | **记档 defer**：改动面 4 repo + 4 handler + 4 前端页，且排序稳定性族（b286/b311）已修、纯性能深翻缺实证受害场景（管理端分页器可达深度有限）；翻案需先有慢查询实证 |
| P2-4 | P2 | 消息重试串行投递（200 行 20-100s） | **记档 defer**：投递是外部事实（SMTP/HTTP），并发度需渠道 QPS 实测支撑——拍脑袋 buffer_unordered(8) 有打爆下游的风险；claim 版本号防重虽安全，保守起见待渠道配额数据 |
| P2-5 | P2 | 批量停用 revoke_many 串行 | agent 自评"影响有限，保持现状可接受"——记档不动 |

### 1.3 排除面（一句话）

树构建（一次全量+内存 build_tree 范式）、通知服务循环（按租户分组批量）、getRouters（b71 已治理）、历史索引迁移（add_indexes 两轮系统覆盖）、handler 层无裸 `.all()`。

## 2 同类横向检索（四维度）

- **① 同一判据（裸 fetch / 硬编码凭据）**：`grep -L AbortSignal` 全 e2e 扫描——5 个无超时脚本全部收口 + deep-e2e 巨文件一并；凭据字面量 `admin123` 在 main.mjs 清零至 5 处纯注释，其余脚本换单源。**判据穷尽**。
- **② 同一入口（SCIM 成员写入）**：create/apply_diff/PATCH add/replace×2 五路径全部走批量或保留单条（PATCH remove 走 delete_member 单行 DELETE，语义独立且量小）；validate 单条版无调用方 → 删除（无死代码）。
- **③ 同一渲染分支**：N/A（后端 + 脚本层）。
- **④ 共享工具调用方**：`effective_roles_by_user_ids`（新，2 调用点）、`useDialogDirtyGuard` 等 b322 新助手的调用方无变化；`TEST_PASS` 在 main.mjs 新增 6 处使用（import 已有）。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| SCIM 全链（批量化语义等价） | `cargo test --lib scim` / `scim_groups` / `integration_tests::scim` | 30 / 6 / 10 全绿 |
| 角色批量授权（含越权矩阵） | `cargo test --lib role` | 60 passed |
| 消息模块 | `cargo test --lib msg_send` | 3 passed |
| 迁移与方言门禁 | `run-gates.py --only migtest --only dialect` | 全 PASS |
| 后端 fmt / clippy | `cargo fmt` / `clippy --lib --all-targets` | 0 warning（含 SeaORM 2 弃用 API 清理：TryInsert 非弃用链） |
| e2e 脚本语法 | `node --check` × 13 | 全过 |
| e2e 脚本 eslint | `npx eslint` × 13 变更文件 | 0 问题 |
| test-config fail-fast 行为 | `node full-visual-audit.mjs`（无凭据环境） | 按设计拒绝（fail-fast 生效） |

## 4 悬挂与提交

- 提交终态：vue `0c29076`（11 文件）· axum `4f76aae`（6 文件，含新迁移）· 根仓本提交（台账/CHANGELOG/悬挂基线/gitlink）。
- 悬挂：vue `0c29076` 提交时 lint-staged 留 WIP `841d571`（prettier 前形态），
  `git diff 841d571 0c29076` 仅 5 文件且全为 prettier 换行重排（语义逐字符相同），格式化后版本已随提交落地。
  以旧归档 tip `2c49d78` 与本枚为父生成双父包装 `aa92632`（tree=HEAD^{tree}=`5decb45`），
  `refs/archive/lint-staged-backups` 前移，dispositions 以完整 40 位 sha `841d571f7b6a560c1d4f82312e348719296acddd` 登记证据，`--update-baseline` 刷新。
  复审合计 23 枚全在基线、归档引用覆盖 207 枚、零新增。
- 提交顺序：vue → axum → root（台账/CHANGELOG/悬挂基线/gitlink）。
