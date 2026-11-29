# 质量批次 b387（2026-11-29）—— b384 自伤违规修复（blocking 池包装）+ 自吞判据再踩再修

## 一、扫描面与结论

| 面 | 结论 |
|---|---|
| window.open tab-nabbing | 7 处全带 `noopener,noreferrer`（printTable 打印窗口空内容无外链）✓ |
| Cookie 安全属性 | auth.ts SameSite=Lax + Secure（注释在案）✓ |
| 前端错误上报风暴 | buffer MAX_BUFFER=50 + 2s debounce + 良性错误过滤；后端 report 带 Operator 登录态 + retention 清理兜底 ✓ |
| 后端 println!/dbg! 残留 | 6 处全部在测试区（prod 区间判定）✓ |
| 限流键 IP 伪造 | `extract_client_ip(headers, peer_ip, trusted_proxies)` 可信代理白名单——非白名单代理头不信任 ✓ |
| b383 冗余索引复核 | 15 张补索引表无 tenant_id 开头的既有复合索引，无冗余 ✓ |
| KeepAlive 内存面 | `:max="20"` 上限 ✓ |
| view_reachability | 150/150 可达、孤儿 0、断链 0 ✓ |
| **fs_outside_blocking 基线** | **17→19：b384 自伤（本轮立案）** |

## 二、立案与修复

### b387-1：日志文件清理接线缺 blocking 池包装（b384 自伤）

**缺陷链**：b384 引入 `common/log_file.rs::cleanup_expired_log_files`（同步清理体：read_dir 遍历 + remove_file 逐文件删除），scheduler `run_cleanup_expired_logs` 第六类在**异步上下文直接裸调**——同文件 `:826` chunk_cleanup 早有 `spawn_blocking` 同模式先例。目录条目多时（外置日志目录混入其它文件）会阻塞 Tokio worker。**b384 变化面没跑 rust_hygiene_scan 这把扫描器，漏掉自伤**（与 b385 cfgparitygate 同型：变化面选择缺口）。

**修复三件**：
1. 接线包 `tokio::task::spawn_blocking`（join Err → panic 转失败登记）
2. 豁免表登记 2 条（判据是**定义级**——同步 fn 内 FS 调用恒命中无法归零；调用方契约必须带证据显式登记，46→50 条，未命中 0 = 锚点全活）
3. `cleanup_inner` 形状锁追加断言：第六类必须经 blocking 池调用

### 自吞判据教训（再踩再修，AGENTS 明文在案又踩一次）

首版断言 `body.contains("spawn_blocking")` 被 b387 自己写的**生产注释**（含同字面量）满足——**变异实证恰好抓出**：拆掉包装后锁仍绿（假绿）。修复：判据字面量精确化 `tokio::task::spawn_blocking`（注释措辞改"blocking 池"）→ 二次变异红（点名失败消息）、还原复绿。

**教训强化**：变异实证不是可选项——它不只是证明"锁能红"，更是证明"锁真的在测你想测的东西"；判据字面量必须比同函数任何生产注释更具体。

## 三、验证

- hygsynth / hygqualified / rusthyg 三门禁 PASS；scheduler 49 / log_file 5 全绿
- 二次变异实证（拆包装 ⇒ 锁红点名；还原复绿）
- fmt / clippy 全 workspace 零警告

## 四、提交

- stepby-axum `5707fc3`（scheduler/mod.rs 1 文件）
- 根仓：扫描器豁免登记 + 台账 + CHANGELOG + 子仓指针
- stepby-vue 零改动
