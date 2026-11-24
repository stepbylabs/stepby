# 质量优化台账 b302（2026-11-24，第73轮变化面轮）

## 1 起点与基线

- 起点：根仓 `465b771` / stepby-axum `a07bca6` / stepby-vue `42ba63e`（b301 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 73 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。上轮已确认"判据副本漂移"专项收口，本轮**转向前 6 轮未覆盖的新面**。
- 基线门禁：`_b302_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 196.0s / vuetsc 36.7s / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（深审新面逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（前 6 轮未覆盖新面，逐条回码判定）

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| CSV 公式注入双端口径 | 后端 `audit/handler::neutralize_formula/is_plain_number`（f64 parse + is_finite）、前端 `utils/csv.ts` 的 `DANGEROUS_PREFIX`+`NUMERIC`（正则） | 24 组合成输入逐对比对，发现**唯一差异** `-1e999`（超 f64 范围）：前端正则按纯数字放行原样、后端 is_finite 拒绝加前缀。经查证 Excel 把 `-1e999` 当数字（超范围显示科学计数/#NUM!）而非公式，**两端都安全**——无安全后果的口径差异，按 G1 不立项；两端测试各自覆盖 inf/NaN/危险前缀——闭合 |
| SSE / 流式输出 | 全仓扫 `text/event-stream`/`StreamBody`/`ReadableStream`/AI stream | 项目无 SSE 流式输出（AI 同步返回）；stream 命中均为文件下载/上传分块——无此面 |
| 大文件下载 Range/断点续传 | `common/http_download.rs`、`sys_backup_handler:418` | 无 Range 实现（整文件流式下载）；备份下载走 `try_unfold` 64KB 分块、内存有界；文件名走 `content_disposition_header` 单一出口（清洗 CRLF/NUL/控制字符/引号/反斜杠 + RFC5987）+ egress 审计——成熟 |
| 前端 Blob URL 生命周期 | `utils/saveBlob.ts` 走 file-saver `saveAs`；全 src createObjectURL×2 / revokeObjectURL×3 | saveAs 内部管理 URL 生命周期；无裸 `a.download`/`createElement('a')` 下载（全部走 saveBlob 单一出口）——无泄漏面 |
| 备份下载文件名注入 | `sys_backup_handler:418-419` `content_disposition_header(&file_name, "backup.sql")` | 单一清洗出口 + egress 审计（oper_param/detail 记录）；b139 已修"`HeaderValue::from_str` 失败静默回落固定名"——成熟 |

**结论**：5 组新面逐条回码闭合，均为成熟 / 无此面 / 无安全后果的口径差异。按 b238 G1 判例 0 立项——不因"必须产出"制造假修复。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 「CSV `-1e999` 双端口径差异」曾列候选，经 24 组合成输入比对 + Excel 行为查证证伪为无安全后果——非挂账，直接闭合（台账留痕供后续避免重复）。
- 全量断面仍 b284；用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b302_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293/b296/b298/b299/b300/b301 零立项轮同口径）。
- **横查结论留痕**：5 组新面逐条回码闭合，0 新立项。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
