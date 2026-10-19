# 批七十五质量台账（工作区误删恢复收口 · 2026-10-18/19）

> 三类文字口径按 `CONTRIBUTING.md` 要求严格区分：**恢复**（有通道证据的原文）/ **重建**（按仓内
> 契约新写，正文非原件）/ **订正**（原文已在，改的是它的错误表述）。本轮没有"占位"类交付。

## 1. 恢复完整度：把"还剩什么没恢复"变成可判据

| 判据 | 命令 | 本轮实测 |
|---|---|---|
| A 基线覆盖（删除前最后一次提交 vs 恢复树逐文件） | `python scripts/recovery_gap.py --gate` | `stepby-axum 缺失 0 / stepby-vue 缺失 0`（基线 = `origin/main` f9e21a1，10-17） |
| B 引用悬挂 | 同上 | 代码级 **0**；文档级 44 条中 **32 条已定性**（`scripts/recovery_gap_allow.json` 带理由），**12 条为真待办** |
| C 根级清单 | 同上 + `$MFT` 索引 | 根层从来没有 `package.json`/`pnpm-lock.yaml`/`pnpm-workspace.yaml`/`.nvmrc`（早先的"应有"预期被 MFT 证伪） |
| D bundle 备份增量 | `python C:/stepby-restore/bundle_diff.py` | 17 refs 并集 648 文件，差集仅 4 个：3 个在 10-12 整理提交里就已删除，1 个是死副本 ⇒ **无增量** |

### 取证通道的边界（写下来免得下一轮重复试）
- `$MFT` 只能给"记录号当前承载的名字"：删除后一旦有写入复用记录，文件名永久消失（实测 17164 条
  stepby 记录里 `docs/`、`deploy/`、`.github/` 零命中）。
- 删除名单的权威源只有 `$UsnJrnl`；`fsutil usn readjournal` 需管理员（`queryjournal` 不需要，
  窗口未滚出）。本轮无提权，未取。
- WorkBuddy `file-tree-manifests` 是**每请求上下文子集**（本项目最多 141 条、最后 10-16），
  不是全量树盘点；`workspace/sessions/*` 是 editor-sdk 沙箱，也不是树快照。

## 2. 本轮抓出并修掉的真缺陷（多数与恢复无关，是恢复后照出来的存量问题）

1. **`deploy/docker-compose.db.yml` 缺失导致两个生产编排不可用**——
   `stepby-axum/docker-compose.prod.yml` 的 `include: ../deploy/docker-compose.db.yml` 指向
   不存在的文件，`docker compose config` 直接失败（已用改名法证伪：改名后 exit=1）。
   **重建** `deploy/docker-compose.db.yml` 与 `deploy/docker-compose.prod.yml`，按 CI
   `compose-config` 的 5 个编排逐个 `config --quiet` **全绿**；并在真实 Docker 上跑通：
   PG 17.10 + Redis 7 起来且健康、redis 无口令连接被 `NOAUTH` 拒、119 条迁移在全新 PG 库上
   `待执行 119 → 0`、复跑幂等 `0 → 0`、`seaql_migrations` 计数 119、public 表 67 张、
   `sys_user=2 / sys_menu=250`。
2. **`deploy/helm/stepby/` 三条模板正文是别的项目的文件**（hpa.yaml = 外库 memory 索引、
   ingress.yaml = Tauri 测试 JSON、serviceaccount.yaml = TS 桶文件），且 `Chart.yaml` /
   `values.yaml` / deployment / service / pvc 全缺。**整套图表按仓内契约重建**，四道真校验：
   `helm lint --strict` 0 失败；`scripts/helm_render_matrix.py` 10/10（7 正向形态 +
   3 条**必须渲染失败**的反例：S3 缺凭据、既无 database.url 又无 existingSecret、只设
   webauthn.rpId）；`scripts/helm_values_audit.py --selftest` 三类注入全被抓到且干净基线不误报，
   正式跑三条判据各 0 条；`scripts/helm_nginx_conf_render_check.py` 渲染出的 `default.conf`
   与 `stepby-vue/nginx.conf` **71 条指令逐条一致**且 `nginx -t` 通过。
3. **`stepby-vue/Dockerfile` 根本构建不出镜像**：钉 `node:20`，而 `packageManager` 是
   pnpm 11（要求 node ≥ 22.13，内部用 `node:sqlite`）⇒ `ERR_UNKNOWN_BUILTIN_MODULE`；
   `.npmrc` 又没进依赖层 ⇒ `build:prod` 抛 `ERR_PNPM_ABORTED_REMOVE_MODULES_DIR_NO_TTY`。
   **订正**为基础镜像 node:22、`.npmrc` 同层 COPY、`ENV CI=true`，并把约束固化为单一事实源：
   `package.json` 新增 `engines.node >= 22.13` + `.npmrc engine-strict=true`。
   实测：`stepby-vue:prod` 镜像已真实产出（112MB）。
4. **根 `ci.yml` 4 个 job 同样钉 node 20**（与子仓 workflows 的 22 冲突）⇒ **订正**为 22。
5. **`stepby-axum/Dockerfile` 的依赖缓存层一直是废的且无人知晓**：workspace 成员 `governance`
   与显式 `[[bench]] hot_paths` 未 stub，`cargo` 报 `failed to load/parse manifest` 被
   `|| echo "[warn] ..."` 洗成一行警告 ⇒ 每次构建都退化为无缓存全量编译。
   **订正**为逐个 COPY + stub，并把"负向兜底"换成**正向断言**（预编译没出现 `Finished` 就 exit 1）。
6. **假旋钮两类**：
   - compose 设的 `STEPBY_METRICS_TOKEN` 后端从不读（真实名 `MONITOR_METRICS_TOKEN`，
     `settings.rs` 的 `apply_env_overrides`）⇒ 两个 prod compose **订正**为真名，
     并由 `helm_values_audit.py` 的 E 判据长期核对（chart env 名 ↔ settings.rs）。
   - `trusted_proxies` / `docs_enabled` 在容器形态**没有任何注入口**，而 `deploy/README.md`
     §7.1 把"必须配置 trusted_proxies"列为上线硬要求（MT-4：不配则多租户域名链路静默回落平台租户）。
     **新增** `TRUSTED_PROXIES` / `DOCS_ENABLED` env 覆盖 + 回归测试
     `test_trusted_proxies_and_docs_env_override`（含空白不清空、垃圾值按 fail-closed 关闭）。
     变异证伪：分别删掉两处覆盖，测试**都转红**；还原后 28 passed / 0 failed。
7. **恢复树里的未追踪 scratch 含活凭据**：10 个 `_gc_priv*.py` 硬编码 gitcode API token
   （已确认不在任何提交历史里、也未被引用）。55 个根级未追踪 scratch **移出**交付面
   （`C:/stepby-restore/_quarantine_scratch/`，可逆；保留基线追踪的 `_start_server.py`），
   并在三个 `.gitignore` 加 `/_*.py`、`/_*.ps1`、`/_*.mjs`、`/_*.cjs`、`/_*.sh` 防再犯。
   ⚠️ 待人工：该 token 应吊销轮换。
8. **扫描器自身的两处判据缺陷**（都会制造假阳性淹没真问题）：
   - `recovery_gap.py` 的扩展名交替把 `x.json` 截成 `x.js` ⇒ `scripts/tenant-audit-allow.json`、
     `stepby-vue/perf-budget.json`（都在）被报"缺失"，而真缺的 `tenant-audit.json` /
     `e2e-assertion-baseline.json` 反而以假名出现。**订正**为长名优先 + `(?![\w.])` 边界，
     三条 import/read/路径正则同改。
   - 迁移文件头注释口径：09-30 目录重组把文件搬进 `migrations/` 却漏改 75 个文件首行的
     `// stepby-axum/migration/src/<name>.rs` ⇒ 每个文件都成"指向不存在路径的引用"。
     **订正** 75 个头注释（逐字节保留 LF/CRLF），并把这类"自称路径 ≠ 实际路径"沉淀成
     新门禁 `scripts/config_structure_audit.py`（`--selftest` 6 类损坏全抓、干净对照不误报；
     全树复跑 FINDING 收敛到 3 条 = 已修的 helm 模板）。
   - `recovery_gap.py` 还会扫到判据工具源码里写着的合成样本名（`bad.yaml`/`x.rs`…）自造
     5 条假悬挂 ⇒ 加 `SELF_SOURCE_SKIP`。

## 3. 基线文件补齐（原先文档写着、文件却不存在 ⇒ 文档承诺的门禁其实没在跑）

`scripts/e2e-assertion-baseline.json`（`--json` 真跑生成，`--baseline` 自比对 **+0**，total 0）、
`docs/optimization/tenant-audit.json` 与 `docs/optimization/tenant-filter-matrix.generated.md`
（`node scripts/tenant-audit.mjs --full` / `--matrix` 真跑生成；`--full --gate` **PASS**，
583 文件 / 候选 8 条 / 无新增）。三者原本都在根仓 `git ls-files` 残档里被证明"曾经存在"。

## 4. 未定性 12 条 = 下一轮的真待办（`--strict-docs` 现在会持续报红直到做完）

真重建：`deploy/prometheus/rules.yml`（4 个规则组：核心可用性 + `stepby-sso` 4 条告警 +
`stepby-slo` 10 记录规则/6 告警 + `stepby-frontend-vitals` 4 条；指标名**必须**用 `/metrics`
真实暴露的 `stepby_*`——文档里的 `stepby_frontend_vital_p95_ms`、`stepby_frontend_error_rate`
是不存在的名字，需一并订正）、`scripts/bench/wrk-smoke.sh` + `k6-smoke.js`（数值需自定并回写
README）、`scripts/build-all.ps1`（`build:embedded` → 拷 `frontend-dist` → `build:prod` →
`cargo build`）、`scripts/rollback.sh`、`scripts/verify/mt6-tenant-index-plan-pg.sql`。
引用订正：`docs/testing-deepening-2026-09-22.md`、`docs/code-audit-2026-08-06.md`、
三份 `topic-*-final-2026-09-23.md`（正文确认丢失且通道无副本 ⇒ 把指向改成现存汇总文档，
不得伪造正文）、`stepby-axum/docs/checklist.md` 等 3 处仍写 `migration/src/m<…>.rs` 旧路径。
