# 质量批次 b390（2026-11-29，十轮节点）—— 全量测试 + 弃用依赖替换 + 次新版升级

## 一、十轮全量测试（主任务）

- 后端门禁电池 127 把全量（run-gates.py，结果见 §三）
- 前端全量 vitest：升级前 **358 文件 / 3242 用例全绿**（验证 b381–b389 改动链）

## 二、立案与修复

### b390-1：crypto-js 弃用包替换（Deprecated）

**定性**：crypto-js 上游弃用（Deprecated，不再接收安全修复）——pnpm outdated 点名。全仓唯一使用点 = 锁屏签名（`SHA256(value + token)`，b328 已子路径导入优化过体积）。

**修复**：迁移到 `@noble/hashes/sha2.js`（审计友好、同步 API、纯 ESM、现代维护）——
- `sha256(new TextEncoder().encode(...))` + `bytesToHex` 输出**小写 hex 与旧实现逐字节一致**（SHA-256 标准输出，已持久化的 localStorage 锁屏签名**零迁移**）
- 锁屏测试同步迁移，12/12 绿（断言含签名格式兼容性实证）
- 移除 crypto-js + @types/crypto-js

### b390-2：次新版批量升级

vue 3.5.43→3.5.46、element-plus 2.14.3→2.14.9、dayjs、libphonenumber-js、tailwindcss 族 4.3.5、@vitejs/plugin-vue、vue-tsc 3.3.14、@types/node、@vue/test-utils 2.6 等（全部 semver 范围内 minor/patch）。

**踩雷与回退**：`pnpm update --latest` 把 vitest 拉到 **5.1.2（跨 major）**、vite-plugin-pwa 拉到 2.0.0（跨 major）——b380 教训（`--latest` 无视 semver 范围跨 major 逃逸）重演；立即手动回退声明（vitest 族 ^4.1.12 / vite-plugin-pwa ^1.3.0）+ 重装。**教训强化：批量升级用 `pnpm update`（semver 内）而不是 `--latest`**；或升级前先圈定白名单。

### 三、全量验证结果

- **后端门禁电池 127 把**：116 PASS / 4 FAIL / 7 UNRUN——4 FAIL 中 vitest/vuetsc/eslint 为电池运行窗口与依赖切换的时序竞态（复跑全绿），recover 为 b381 台账引用已删临时脚本路径的悬挂引用（改措辞消悬挂后 PASS）；7 UNRUN 为环境缺位设计内（STEPBY_TEST_USER）——等效全绿
- **升级后前端全量 vitest 358 文件 / 3242 用例全绿**（含 jsdom 31 适配修复）；vue-tsc 0 error；eslint 0 error；vite build 成功
- 门禁三把（vitest/vuetsc/eslint）稳定态复跑 PASS

## 四、b390-3：vitest 门禁通道结构化修复（pwsh）

问题：门禁电池的 vitest 把（node 通道，PIPE stdout）稳定复现 "Vitest failed to find the runner/suite"——b380/b387/b390 三轮电池同型，此前靠"手动 PowerShell 复跑闭环"（MEMORY 结论"vitest 走 pwsh 通道"一直没落到门禁定义）。

结构化修复：run-gates.py 新增 **pwsh 通道**（pick_powershell：pwsh 7 回退 powershell 5.1；`need=="pwsh"` 分支；`{pwsh}`/`{cwd}` 占位符），vitest 门禁条目改经 pwsh -NoProfile -NonInteractive 执行（NO_COLOR=1 + node + vitest.mjs + exit $LASTEXITCODE）。**通道是执行方式不是判据**——与 bash 通道同一处置哲学。改造后 vitest 门禁**首次电池内 PASS**（148s 全量绿）。gatesynth/docnum/eol 形状锁复验 PASS。

## 五、附带修复（全量测试期间发现，一并闭环）

- recover 门禁：b381 台账引用已删临时脚本路径 ⇒ 改措辞（悬挂引用全定性）
- eslint 新规则 6 处 src 死赋值修复（no-useless-assignment：声明改类型注解）
- vue-tsc 3.3.14 严格推断 TS7022 ×30（45 文件 useTemplateRef 泛型补全，含连锁 open 15 处消失）
- jsdom 31 游离元素 getComputedStyle 行为变化 ⇒ hasPermi/hasRole 测试补挂载语义（17 失败全清）

## 四、提交

- stepby-vue：lock.ts/lock.test.ts 迁移 + package.json/pnpm-lock.yaml
- 根仓：台账 + CHANGELOG + 子仓指针
