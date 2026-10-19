# 参与贡献

Stepby 是一个 **根仓 + 两个子仓** 的多语言项目：根仓只放治理资产（`AGENTS.md`、`docs/`、
`scripts/`、`deploy/`、`.github/`），业务代码在 `stepby-axum/`（Rust / Axum / SeaORM）与
`stepby-vue/`（Vue 3 / Vite / Element Plus）两个独立 git 仓库里。动手之前请先读
[`AGENTS.md`](AGENTS.md)——它是本仓的口径来源，本文件只写"怎么把改动交进来"。

> 本文件与 `CODE_OF_CONDUCT.md`、根 `CHANGELOG.md` 的正文在 2026-10-18 的工作区丢失中无法复原
> （`$MFT` 里记录仍在、数据分片已被复用），现按仓内既有约定**重建**，与"恢复"的区分记录在
> `docs/optimization/` 的批次台账里。

## 环境

- Rust（stable）、Node.js + pnpm、Docker（跑 PostgreSQL / MySQL / Redis 三档矩阵）、Git Bash（Windows）。
- 后端零配置起步：`stepby-axum` 默认回退 SQLite（`sqlite://./data/stepby.db?mode=rwc`）。
- 前端两份产物不能混用：**嵌入式**（`pnpm run build:embedded`，`baseURL=''` 同源）用于
  `EMBEDDED_FRONTEND=true` 的后端内嵌服务；**prod**（`baseURL=/prod-api`）用于 vite preview 代理。
  顺序与配方见 `stepby-vue/tests/e2e/RUN-RECIPE.md`。

## 提交规范

沿用既有历史事实（`git log` 为准）：Conventional Commits + 批次号。

```
fix(quality): b71 六族收口 + 守卫 fail-closed 第二波（分页/热路径/N+1/吞错/出站闸/契约）
test(shared-store): LocalStore 全 trait 面 15 例 + 建表 DDL 抽取同源（b68 覆盖增量）
docs(rustdoc): intra-doc 链接纪律治理 107 警告归零 + CI Doc check 门禁（b70）
```

- 标题写**做了什么 + 为什么**，不写"更新代码"；批次号 `bNN` 与 `docs/optimization/quality-batch-NN-*.md` 对应。
- 一次提交必须自洽：改了判据就同时改被它约束的东西（豁免表、台账、文档基线、测试脚本），
  不许留"下一步再补"的半成品。
- 提交前本地跑门禁；**推送需维护者明确指示**（根仓当前无 remote，`ci.yml` 不会替你把关）。

## 必跑门禁（改动后）

| 范围 | 命令 |
| --- | --- |
| 后端单测 / 治理锁 | `cargo test --lib`、`cargo test -p governance` |
| 静态与格式 | `cargo clippy --all-targets -- -D warnings`、`cargo fmt --check` |
| 文档 | `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` |
| 热路径 | `cargo bench --bench hot_paths`（新增高 QPS 入口须附 criterion 基准） |
| 前端 | `pnpm vitest run`、`pnpm vue-tsc --noEmit`、`pnpm eslint .` |
| 端到端 | `node main.mjs --headless --feature=a-b`（分段跑，全量在前台阻塞监控） |
| 常驻扫描器 | `scripts/e2e_assertion_scan.py`、`view_reachability_scan.py`、`db_state_audit.py`、`md_table_guard.py`、`tenant-audit.mjs --full --gate`，以及各自的 `--selftest` |
| 种子一致性 | `stepby-axum/scripts/seed_diff.py`（PASS = 零漂移） |
| 交付前自检 | `deploy/scripts/preflight-check.sh --strict`（含按 `deploy/README.md §7` 的核对清单） |

本机实测约束：`cargo` 必须 `-j 4` 分段跑，否则在 20 核 / 16 GB 机器上并行缺省会 OOM，
并报出 `E0786` / `E0463` 这类**级联假错误**；判断 clippy/test 是否真跑，要看有没有 `Checking` 行。

## 判据纪律（本仓最容易翻车的地方）

1. **禁止占位 / TODO / 假功能 / mock 冒充实现**。测试夹具可以造数据，但被测路径必须是真的。
2. **回归锁必须变异证伪**：写一把锁就故意破坏一次，确认它转红，再恢复。"跑绿了"不等于"会红"。
3. **对照组必须真的受约束**：判据的正例与反例都要能被同一把尺量到，否则是虚锁。
4. **少报比报错更危险**：解析失败、时间格式不匹配、路径腐化这类"静默跳过"会让门禁看起来通过。
   发现即修，并把修正值写进台账（例：`db_state_audit` 曾因 9 位小数秒解析失败而漏报 4/5 行）。
5. **不要把判据错误洗成白名单**：豁免条目必须带理由、带被补偿的锁，能数得清。
6. 业务流程与链路要"每一步都能真的执行成功"，不能只断言"接口可达"或"页面不报错"。

## 文档与台账

- 批次台账：`docs/optimization/quality-batch-NN-YYYY-MM-DD.md`，逐条写"缺陷 → 根因 → 处置 → 证据"。
- 表格里若含字面 `|`（正则、Rust 闭包、枚举串）用 `\|` 转义，`md_table_guard.py` 会拦住列错位。
- 区分三类文字：**恢复**（有通道证据的原文）、**重建**（按仓内约定重写、正文非原件）、
  **重写**（原文已得但换形态）。不得把后两类当恢复发布。

## 提问与评审

- 提交问题请先用 `.github/ISSUE_TEMPLATE` 里的缺陷模板，附最小复现与"门禁输出原文"。
- 安全漏洞请按 [`SECURITY.md`](SECURITY.md) 的私享渠道上报，不要开公开 issue。
- 评审关注点顺序：正确性 → 判据是否可证伪 → 是否影响既有链路 → 台账与文档是否同步。

## 许可

贡献即表示同意你的贡献以 [MIT](LICENSE) 随本项目发布。
