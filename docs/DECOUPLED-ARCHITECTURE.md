# 架构解耦说明 · 前后端独立仓库（2026-09-29）

## 定位

本工作区包含**两个完全独立的开源仓库**，可分别 clone / 修改 / 部署，互不依赖目录结构：

| 仓库 | 技术栈 | 独立性 |
|---|---|---|
| `stepby-vue/`（包名 `stepby-vue`） | Vue 3 + Vite + Element Plus | **src 运行时零依赖后端目录**——纯 HTTP 调用（baseURL 可配置指向任意后端实现） |
| `stepby-axum/`（包名 `stepby-axum`） | Rust axum + SeaORM | 独立提供 REST API——任意前端实现均可对接 |

**用户可选择不同的技术实现**：替换前端（React/Svelte 对接同一套 API）或替换后端（任意语言实现同一 REST 契约）均可行——前后端仅通过 REST 契约耦合。

## 命名规范（2026-09-29 固化，防再漂移）

- **仓库/本地目录/包名统一为 `stepby-<技术栈>`**：本地目录 = 远程仓库名 = 包名（前端 npm name / 后端 Cargo name）。
- 历史遗留名全部作废：`stepby-ui` / `frontend-vue` / `yebot-ui` → **`stepby-vue`**；`axum-backend` / `backend-axum` / `yebot-axum-backend` → **`stepby-axum`**。
- 未来新项目遵循同一规则：`stepby-react`、`stepby-actix` 等（组织 `stepby` 下并行多技术栈变体，框架后缀区分实现）。
- 后端 Rust crate 标识符（下划线形式）相应为 `stepby_axum`，新 bin 引用 lib 时使用该名。
- **改名纪律**：任何目录改名必须一次性同步「远程仓库名 + 本地目录 + 包名 + crate/npm 标识符 + TS_RS_EXPORT_DIR + Dockerfile 产物路径 + build-all.ps1 + CI workflows」八处，缺一处即产生陈旧引用（本项目已因此清理过三轮）。

## 运行/构建完全独立

- 前端：`cd stepby-vue && pnpm install && pnpm dev`（或 `vite build`）——无需后端源码
- 后端：`cd stepby-axum && cargo run`——无需前端源码（无前端时嵌入资源 404，API 正常）

## 跨仓引用（仅 3 处开发期增强工具，可选）

| 位置 | 用途 | 缺失时 |
|---|---|---|
| `stepby-axum/.cargo/config.toml` `TS_RS_EXPORT_DIR = ../stepby-vue/src/types/api/generated` | ts-rs 类型导出到前端 | 导出工具不可用（主功能不受影响）；或设 env 指向任意位置 |
| `stepby-axum/frontend-dist/` | 嵌入前端产物（单可执行部署） | 目录缺失时 API 正常、页面 404 |
| `stepby-vue/tests/e2e` 的 db 检查工具探测同级 `stepby-axum` | e2e 直连库断言 | 无同级后端时跳过相关检查 |

## 目录改名注意（WorkBuddy 占用）

主工作区目录被 WorkBuddy 文件监视锁定时无法改名——需**关闭 WorkBuddy → 资源管理器改名 → 重开 WorkBuddy 指向新路径**（`.workbuddy` 项目数据随目录迁移，不丢）。

## 集成编排（可选）

根目录的 `scripts/build-all.ps1` 为**双仓联动构建编排**（前端 build → dist 复制到 `stepby-axum/frontend-dist/` → cargo build），仅集成开发场景使用；两仓独立部署时不需要它。

