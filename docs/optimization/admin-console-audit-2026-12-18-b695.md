# 管理台审计 b695：前端依赖告警治理（pnpm audit 27 → 1 low + 有界 overrides 守卫 + CI 性能预算闭环 + 全链路真实构建/测试复验）（2027-01-01）

> 批次：b695 ｜ 范围：`stepby-vue/package.json`、`stepby-vue/pnpm-workspace.yaml`、`stepby-vue/pnpm-lock.yaml`、`stepby-vue/scripts/check-duplicate-deps.mjs`；根仓文档 README/deploy/CHANGELOG/TESTING/路线图/主台账 §104。
> 结论：以 npm 官方 registry（`https://registry.npmjs.org`）实测为准，`pnpm audit` 全量公告从 **27 条**（5 low / 17 moderate / 4 high / 1 critical）降到 **1 条 low**（`quill =2.0.3` 无上游补丁）；生产依赖（`--prod`）从 **8 条 low/moderate 降到同 1 条 low**，high/critical/moderate 全清零。直接升级 `axios 1.21.1→1.23.0`、`js-beautify` 保持 `2.0.3`（仅把其 `glob@13`/`minimatch` 传递链收敛到修复版），`pnpm-workspace.yaml` 新增/更新跨依赖链 override 并给全部 **36 条** override 补 major 上界；`pnpm-lock.yaml` 重新解析并以 `pnpm install --frozen-lockfile` 复验。首次升级 `js-beautify 2.1.0` 在远端 CI 触发性能预算门禁 `R102-PERF-006`（1952.1 > 1950KB），按真实分包差值（build chunk +3.3KB、axios 链 chunk +1.6KB）回退 js-beautify 2.0.3 并补 `glob@13` override 后，预算回到 **1948.9 / 1950KB** 全绿；构建、lint、typecheck、deps:check、守卫负控、定向 build 测试与真实美化冒烟全部通过。

## §1 问题与方案比选

### 1.1 现状与根因

- b694 收尾时前端生产依赖剩余 8 条 low/moderate，非 prod 22 条（含 dev 传递链 `cross-spawn` 1 critical+2 high、`domutils` 1 high+3 moderate 等）；当时 `ci.yml` security(node) 与 `security.yml` 以 `--audit-level=high` 为阈值通过但告警仍挂账，vue 单仓 `security.yml` pnpm-audit 作业同时保持 `continue-on-error`。
- 基线实测（`_logs/b695_audit_before_all.json`）：27 条公告分布在 8 个包——`cross-spawn`（1 critical+2 high）、`domutils`（1 high + 5 moderate 分项）、`css-what`（2 moderate 条目/3 条公告）、`minimatch`（7 条 moderate + 3 条 low）、`glob`（2 moderate+1 low）、`@isaacs/nonrecursive-glob-match`（1 moderate）、`axios`（1 moderate）、`terser`（1 moderate）、`quill`（1 low）；`_logs/b695_audit_before_prod.json` 为生产树 8 条（`axios`、`glob`/`minimatch` 传递链、`terser`、`quill` 等）。
- 直接依赖与锁定链是两层问题：`axios` 可直接升级；`js-beautify 2.0.3` 自身无公告，但其 `glob@13`/`editorconfig@3`/`minimatch@10` 传递链属于 27 条中的 glob/minimatch 告警，需通过依赖升级或 overrides 收敛；`cross-spawn`、`domutils`、`css-what`、`terser`、`minimatch`、`@isaacs/nonrecursive-glob-match`、`glob` 属 eslint/vite 插件/js-beautify/workbox-build 的传递依赖，需要 pnpm overrides 重写；`quill 2.0.3` 为 npm latest 且 GHSA-v3m3-f69x-jf25 的 `patched=None`。
- **CI 性能预算实证（`_logs/b695_vue_ci_failed.log`、run `53065241419`）**：先把 `js-beautify` 升到 `2.1.0` 并提交 `301be352` 后，单仓 CI `Frontend (Vue)` 在 `node scripts/check-perf-budget.mjs --dir dist` 报 `R102-PERF-006 全部 JS chunk 之和 1952.1 / 1950KB(gzip)` 失败（Security job `53065241408` success）。对比两次 CI artifact（`_logs/b695_ci_perf_prev/perf-budget-report.json` 为 `d38ef28e` 的 1947.27KB，`_logs/b695_ci_perf_failed/perf-budget-report.json` 为 `301be352` 的 1952.14KB）：`build-*.js` 由 32.0→35.3KB（js-beautify 2.1.0 源码增长）、`timeouts-*.js`（axios/请求共享块）由 26.4→28.0KB（axios 1.23.0 安全修复），合计 +4.87KB 超出原 2.73KB 余量。

### 1.2 方案比选

| 维度 | 候选 A：维持 audit high 阈值，只登记剩余 27 条 | 候选 B（采用）：axios 升级 + js-beautify 保持 2.0.3（只收敛传递链）+ 有界 overrides + 真实全链路复验 | 候选 C：保持 js-beautify 2.1.0 并上调 perf-budget | 候选 D：替换 quill 富文本编辑器 / 自打补丁 |
|---|---|---|---|---|
| 安全收益 | high/critical 不阻断门禁，但生产 6 条 moderate 与 dev 4 high+1 critical 长期暴露 | 27 → 1 low（生产 8 → 1 low），high/critical/moderate 清零；js-beautify 2.0.3 自身无公告且传递链被有界 override 收敛 | 同左，但性能预算承诺被放宽 | 消除唯一 low 或临时修 XSS，但需产品/补丁维护 |
| 兼容/回归风险 | 零改动，但问题留存 | 已用 prod/embedded 构建、lint、typecheck、定向 build 41 例、全量 4250 例与 guard 探针验证；CI 实测 perf 1948.9KB 通过 | 违背 `perf-budget.json`「后续优化应同步收紧预算而非放宽」与 b652 先例（1952 时通过移除未用 ECharts 组件降回 1935，而非上调预算） | 替换编辑器属产品/API 大改；自打补丁无上游背书、易冲突 |
| 工作量/可审计 | 零 | 中：override 解析、锁定、构建与 CI 预算闭环实测 | 低但把预算失真固化 | XL / M |
| 结论 | 不采用：违背真实治理与当轮闭环 | **采用** | 不采用：预算门禁应被真实修复而非放宽 | 暂不立项（残余风险已由 `sanitizeHtml` 缓解并登记） |

### 1.3 执行路径

1. 用 npm 官方 registry 保存 `pnpm audit --json` 全量/生产基线；查询各包 latest 与安全版本。
2. 升级直接依赖 `axios 1.23.0`；`js-beautify` 先试 `2.1.0` 后按 CI 预算证据回退 `2.0.3`，并在 `pnpm-workspace.yaml` 追加/更新跨依赖链 override（含 `glob@13` 指向 `>=15.0.14 <16`）。
3. `pnpm install --lockfile-only` 重新解析 `pnpm-lock.yaml`，复核残留仅 `quill =2.0.3`。
4. 横向清理同类隐患：把全部 override 的范围统一补上界；首次按 selector major 紧界时 `pnpm audit` 当场抓出 `svgo@2` 退回 2.8.4 带回 `domutils 2.8.0`/`css-what 6.2.2` 的 2 high+6 moderate 回归，遂改为按**重写后目标 major + 1** 设界（保持已验证的跨 major 修复版本）。
5. 扩展 `scripts/check-duplicate-deps.mjs` 校验 `pnpm-workspace.yaml` 每条 override 必须带 `<` 上界且解析面不得塌陷；正控 + 无上界/缺段两条负控实测。
6. 真实安装/构建/性能预算/测试/文档与三仓 Git 收尾。

## §2 落地内容

### 2.1 直接依赖升级与锁定结果

- `stepby-vue/package.json`：`axios` `1.21.1 → 1.23.0`；`js-beautify` 最终保持 `2.0.3`（尝试 `2.1.0` 的构建产物与 CI 证据见 §1.1，回退避免 perf 预算超限）。
- `stepby-vue/pnpm-lock.yaml` 解析结果（`pnpm-lock.yaml` 已重新生成，`pnpm install --frozen-lockfile` 通过）：`axios 1.23.0`、`js-beautify 2.0.3`（`@vue/test-utils` dev 树仍解析 `js-beautify 2.1.0`，不进生产告警面）、`cross-spawn 7.1.2`、`domutils 4.1.2`、`css-what 8.1.0`、`terser 5.51.4`、`glob 15.0.20`、`minimatch 11.0.31`、`editorconfig 3.0.2/4.0.3`、`@isaacs/nonrecursive-glob-match 1.1.15`、`svgo 4.1.0`、`js-yaml 5.6.2`。
- `stepby-vue/pnpm-workspace.yaml` 新增/更新的 b695 组（均带上界）：
  - `'cross-spawn@7': '>=7.1.1 <8'`（清 1 critical + 2 high）
  - `'domutils@1': '>=4.0.3 <5'`、`'domutils@3': '>=4.0.3 <5'`（清 domutils 1 high + 5 moderate）
  - `'css-what@7': '>=8.1.0 <9'`（清 3 条 moderate）
  - `'terser@5': '>=5.51.3 <6'`（清 1 moderate）
  - `'minimatch@10': '>=11.0.25 <12'`、`'minimatch@11': '>=11.0.25 <12'`（清 7 moderate + 3 low）
  - `'@isaacs/nonrecursive-glob-match@1': '>=1.1.11 <2'`（清 1 moderate）
  - `'glob@11': '>=15.0.14 <16'`（由无上界 `>=11.1.0` 修正，清 2 moderate + 1 low）
  - `'glob@13': '>=15.0.14 <16'`（js-beautify 2.0.3 的 `glob ^13.0.6` 传递链收敛到修复版）
- 全仓 **36 条** override 上界统一核对（旧树跨 major 目标按目标 major 设界）：`ini@1 >=7.0.0 <8`、`nanoid@3 >=6.0.2 <7`、`nth-check@2 >=3.0.1 <4`、`css-what@5 >=8.1.0 <9`、`svgo@2 >=4.1.0 <5`、`js-yaml@4 >=5.5.0 <6`、`source-map-js >=1.2.4 <2`、`brace-expansion@5 >=5.0.11 <6` 等；`guard probe` 证明无上界条目会被 `deps:check` 拒绝。
- 残余 `quill 2.0.3` low（`GHSA-v3m3-f69x-jf25`，XSS via HTML export）：npm latest 仍 2.0.3；现有渲染链路 `DetailView`/`notice-center` 对公告富文本统一 `sanitizeHtml`（DOMPurify）后再 `v-html`，无裸渲染路径，维持已登记残余风险；不为此做无上游补丁的编辑器替换。

### 2.2 守卫与同类横向修复

- `stepby-vue/scripts/check-duplicate-deps.mjs` 增加第 3 项检查：读取 `pnpm-workspace.yaml` 的 `overrides:` 顶层段，校验 `overrideCount > 0`、每条范围含 `<` 上界、解析失败/未找到段均报错；最终输出为 `pnpm overrides 36 条均带 major 上界`。
- 真实负控探针（`_logs/b695_guard_probe` 独立副本，不改仓库字节）：把 `cross-spawn@7` 去掉 `<8` → exit 1 且点名 `cross-spawn@7 → >=7.1.1`；把 `overrides:` 改 `other:` → exit 1 且报 `未找到 overrides: 顶层段`。正控 `pnpm run deps:check` exit 0。
- 首次补上界时发现的回归（证据 `_logs/b695_audit_after_bounds.json`）：按原 selector major 紧界使 `svgo@2` 落回 2.8.4、`domutils 2.8.0`、`css-what 6.2.2`，audit 回弹 2 high+6 moderate；改为按重写后目标 major 后最终 audit 仅剩 1 low，说明“上界以目标 major 为准”的规则有真实反例支撑。
- 性能预算闭环：CI 失败后不提高 1950KB 上限，按两次 artifact 的逐 chunk 差值定位到 js-beautify 2.1.0（+3.3KB）与 axios 1.23.0（+1.6KB）；回退 `js-beautify 2.0.3` + 增加 `glob@13` override 后，本地 `check-perf-budget.mjs` 全项通过：首屏 JS 450.4/480、首屏 CSS 36.8/40、**全部 JS 1948.9/1950**、单 chunk 258.1/300、CSS 116.2/120、单图 126.4/140、两哨兵首屏 0。

## §3 同类横向检索（四维）

| 维度 | 检索键与命中点 | 判定与处置 |
|---|---|---|
| ① 同判据 | 全仓 `package.json`/`pnpm-workspace.yaml`/`pnpm-lock.yaml` 清单；`pnpm audit` 三处入口（根 `.github/workflows/ci.yml` security(node) `--prod --audit-level=high`、根 `security.yml` 非 prod `--audit-level=high`、`stepby-vue/.github/workflows/security.yml` `--prod --audit-level=high`）；`pnpm-workspace.yaml` 36 条 override；`perf-budget.json` 与 `check-perf-budget.mjs` 两处 CI 调用（根 `ci.yml` Frontend (Vue) 与单仓 `ci.yml`） | 前端唯一 pnpm 工作区与锁文件；三处 audit 阈值同口径（high）且最终命令退出 0；36 条 override 全带上界并由 `deps:check` 守卫；`quill` 渲染侧 `v-html` 全量核对均先经 `sanitizeHtml`；两处 CI 预算门禁同一脚本/同一预算，修正后 1948.9/1950 通过 |
| ② 同入口 | 根 `.github/workflows/ci.yml` 的 `frontend`/`frontend-dist` 安装入口、vue 单仓 `ci.yml` 安装入口、`deps:check` 在 root/vue 两处 CI 入口 | 全部使用 `pnpm install --frozen-lockfile` 锁定同一 `pnpm-lock.yaml`；`deps:check` 在两条 CI 管线均调用扩展后的脚本；本地 hoisted 安装与 CI isolated 的差异通过锁文件冻结与 CI 实际 job 复核 |
| ③ 同渲染分支 | 变更依赖的运行时/构建分流：axios（`src/utils/request.ts`/`blobRequest.ts` 等请求层）、js-beautify（`src/views/tool/build/index.vue`）、domutils/css-what/svgo（`vite-plugin-svg-icons` 构建期 SVG 精灵链）、terser（vite 构建）、minimatch/cross-spawn（eslint）、glob（workbox-build/vite-plugin-pwa） | 定向 vitest 27 文件 / 237 例（请求+上传+工具构建视图）与最终提交 build 目录 8 文件 / 41 例通过；`build:prod` 与 `build:embedded` 均 EXIT=0；`lint` 与 `typecheck` EXIT=0；js-beautify 2.0.3 用真实 `beautifierConf.html` 格式化 HTML+script+CSS 冒烟通过（`_logs/b695_jb_smoke.cjs`）；全量 vitest 471 文件/4250 例在 301be352 通过，最终提交由单仓 CI 复验 |
| ④ 共享工具全部调用方 | `check-duplicate-deps.mjs` 被 `package.json` 的 `deps:check` 调用（root/vue CI）；`pnpm-workspace.yaml` 作为 pnpm 唯一 override 来源被所有 install 入口消费；`check-perf-budget.mjs` 被 root/vue 两处 CI 与脚本调用 | 扩展后正控/负控实测；`deps:check` 输出与文档一致；所有 install 入口共用同一 lockfile；无第二份 npm/yarn lockfile 或第二处 override 配置；预算脚本两处 CI 同步生效 |

## §4 验证与证据

| 验证项 | 结果 | 证据 |
|---|---|---|
| 审计基线（全量） | 27 条 = 5 low / 17 moderate / 4 high / 1 critical | `_logs/b695_audit_before_all.json`、`_logs/b695_audit_before_prod.json` |
| 审计终态（全量） | **1 条 low**（`quill =2.0.3`，patched=None）；high=0 / critical=0 / moderate=0 | `_logs/b695_perf_jb203_audit.json`（`pnpm audit --json` exit 1 仅因存在 low）；早期 2.1.0 证据 `_logs/b695_audit_final2_all.json` |
| 审计终态（生产 `--prod`） | **1 条 low**（同 quill）；8 → 1 | `_logs/b695_perf_jb203_audit_prod.json` |
| high 门限命令 | 全量/生产 `pnpm audit --audit-level=high` 均 exit 0 | `_logs/b695_perf_jb203_gate_all.log`、`_logs/b695_perf_jb203_gate_prod.log` |
| 锁文件冻结安装 | `pnpm install --frozen-lockfile --node-linker=hoisted --store-dir D:/pnpm-store` exit 0 | `_logs/b695_perf_jb203_install.log`、`_logs/b695_install_final.log` |
| 生产/嵌入构建 | `pnpm run build:prod` EXIT=0；`pnpm run build:embedded` EXIT=0 | `_logs/b695_perf_jb203_build.log`、`_logs/b695_perf_jb203_build_embedded.log` |
| 性能预算 | **1948.9 / 1950KB(gzip)** 全项通过；首屏 450.4/480、CSS 36.8/40、单 chunk 258.1/300、CSS 总计 116.2/120 | `_logs/b695_perf_jb203_budget.log`；CI 失败/前次对比 `_logs/b695_ci_perf_failed/perf-budget-report.json`、`_logs/b695_ci_perf_prev/perf-budget-report.json`、`_logs/b695_vue_ci_failed.log` |
| 类型检查 / lint / 依赖检查 | `pnpm run typecheck` EXIT=0；`pnpm run lint` EXIT=0；`pnpm run deps:check` EXIT=0（66 个声明，overrides 36 条均带上界）；`prettier --check` 通过；`git diff --check` 通过 | `_logs/b695_perf_jb203_typecheck.log`、`_logs/b695_perf_jb203_lint.log`、`_logs/b695_perf_jb203_deps.log`、`_logs/b695_perf_jb203_prettier.log` |
| 定向 vitest | 工具构建器 8 文件 / 41 tests passed；此前 27 文件 / 237 例通过 | `_logs/b695_perf_jb203_vitest_build.log`、`_logs/b695_vitest_targeted.log` |
| 全量 vitest | 471 文件 / 4250 tests passed（388.40s，在 301be352 上） | `_logs/b695_vitest_full.log`；最终提交 bde055a6 由单仓 CI 复验 |
| 守卫负控 | 无上界 override / 缺少 `overrides:` 段均 exit 1 并给出点名 | `_logs/b695_guard_probe`（独立副本） |
| 四维检索 | 见 §3：审计三入口、安装三入口、渲染/构建分流、共享脚本调用方均已核对 | 本报告 §3 |

## §5 剩余项与后续顺序

- 前端依赖仅余 `quill 2.0.3` 1 条 low（无上游补丁；现有 `sanitizeHtml` 渲染缓解，登记残余；若未来产品要求彻底替换编辑器再单独立项）。
- 其余按 b694 优先级不变：E2 真实外部账号/平台凭据（业务方前置）→ E3 云托管 Redis CA 真实环境（外部凭据）→ R3/R4/R5（产品立项/外部密钥）→ R6 暂缓。
- 远端 CI 与三仓提交见 §6。

## §6 提交与远端验证记录

- `stepby-vue` 依赖治理首提交：`301be352`（`package.json`、`pnpm-workspace.yaml`、`pnpm-lock.yaml`、`scripts/check-duplicate-deps.mjs`，已推送 `stepbylabs/stepby-vue` main；单仓 CI run `53065241419` 在性能预算门禁失败，Security run `53065241408` success）。
- `stepby-vue` 性能预算修正提交：`bde055a6`（`js-beautify 2.1.0→2.0.3`、`glob@13` 有界 override、lockfile 更新），已推送 `stepbylabs/stepby-vue` main；单仓 CI run `53067702981` **success**（Frontend (Vue) 含全量 vitest/构建/性能预算全部通过）、Security run `53067702919` **success**。
- 根仓初始文档/gitlink 提交：`b482b26`（gitlink 指向 `301be352`）已推送，其 root CI run `53065825653` 因同一性能预算门禁失败后取消；随后根仓文档/gitlink 收尾提交 `2ebee79`（b695 完整报告、主台账 §104、README/CHANGELOG/TESTING/deploy README/MQ 路线图 + gitlink 指向 `bde055a6`）已推送，root CI run `53068527896` **success**（17 job 全绿，含 Frontend (Vue) 性能预算 1948.9/1950KB、全量 vitest、Backend (Rust) 单测、Migration 三库与 Release gate）、Security run `53068527982` **success**。本次 docs-only 回填提交（本报告所在提交，不自指 hash）只补齐 CI 证据与文档口径。
- lint-staged 备份悬挂：`fbf9bb13`（301be352 提交备份）归档包装 `6143d5b7`、`4053aac2`（bde055a6 提交备份）归档包装 `16dd19cb`，均已并入本地 `refs/archive/lint-staged-backups` 并写入 `docs/optimization/dangling-audit-baseline.json`（dispositions 528，archived 454）；`dangling_audit.py` EXIT=0。
- CI 远端证据：vue 单仓 CI `53067702981` / Security `53067702919` 随 `bde055a6` 均 success；根仓 CI `53068527896`（17 job 全 success）/ Security `53068527982` success 随 `2ebee79` 通过；最终 docs-only 收尾提交由自身触发的 CI 复验（见主台账 §104 与最终回复）。
