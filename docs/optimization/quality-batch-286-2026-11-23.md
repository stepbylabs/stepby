# 质量优化台账 b286（2026-11-23）

## 1 起点与基线

- 起点：根仓 `95016f6` / axum `880b60a` / vue `758c4d6`（b285 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**第 59 个质量轮（变化面轮，全量断面仍 b284 第 57 轮）+ 三路深审（前端交互 / 后端 SQL 并发 / 门禁守卫）+ 主审独立扫描**。
- 悬挂：22 枚全在基线，无新增。
- 深审报告收取：前端路 0 立项、门禁路 0 立项（均已回读确认）；**后端路 task ID 会话中途失效、报告未回读**——按纪律不采信其摘要、不据其立项。本轮立项完全来自主审独立回码。

## 2 复核方法（深审项一律回码坐实）

- 主审独立扫描"分页排序稳定性"方向时，发现 b283 只修了 4 处动态排序 tie-breaker（sys_dict_data / sys_flow_task / sys_role / sys_user），仓库里另有**23 处同构分支长期遗漏**——这是本轮唯一立项，全程主审回码 + 全量脚本扫描 + 合成夹具 + 变异实证，不依赖任何 agent 摘要。
- 深审幻觉噪声：前端/门禁路报告的"路径与符号"经 grep 验证后才采信其 0 立项结论；后端路因报告未回读直接排除。

## 3 逐项落地与四维度横查

### S1（P2）动态排序缺主键 tie-breaker：23 处分页查询翻页重复/漏行

**缺陷**：21 个 repository 文件共 23 处动态排序分支形如：
```rust
let rows = match sort {
    Some(s) => query.order_by(s.column, s.dir),   // 只按用户指定列排序——非全序
    None => query.order_by_asc(Column::JobId),    // 默认分支有主键保底
}
.offset(offset).limit(limit).all(db).await?;
```
用户可选排序列白名单明确含**非唯一列**（如 `JOB_SORTABLE_COLUMNS` 含 `job_name`/`status`/`create_time`；同理 notice/dict/post 等白名单含标题类列）。只按非唯一列排序 + offset/limit 分页时，同值行在数据库返回顺序不确定 ⇒ 相邻页**重复显示或漏显**行。b283 已确立"全序唯一"原则并修了 4 处，但这 23 处同构分支漏网。

**加重项**：`op_recording.rs` 的默认（None）分支用 `order_by_desc(Column::CreateTime)` 作为唯一排序列——CreateTime 非唯一，**默认分页本身就不稳定**（连用户不传排序时都可能重复/漏行），需同时补 `RecordingId` 兜底。

**主审实证**：全量脚本扫描 `src/repository/*.rs`，逐行判定同 arm 是否有第二个 `.order_by_*(主键)`，精确命中 23 处缺失（sys_config/sys_rate_limit 各 2 处、其余各 1 处），非基于名单猜测。

**修法**（结构保证 + 单源守卫，不逐处补丁了事）：
1. 23 处 Some arm 追加同 arm 主键兜底（方向与默认分支一致；op_recording 用真实主键 `RecordingId` 而非 CreateTime）；
2. op_recording 的 None 分支补 `RecordingId`；
3. 在 `common/page.rs`（分页/排序单一事实源模块）新增形状锁 `dynamic_sort_arms_always_have_primary_key_tiebreaker`：用 `prod_scan::walk_rs` 扫整个 `src/repository`，逐行判 `.order_by(s.column, s.dir)` 后同 arm 必须有第二个 `.order_by_*(主键)`；带合成双向夹具（缺兜底必红、带主键不误报）与采集面下限断言（≥20 处，防扫描器失效导致恒绿）。这样**新增任何动态排序分支忘记带主键立刻红**，结构上不再可能再漏。

**四维度横查**：
- ①同一判据：全仓 `.order_by(s.column, s.dir)` 生产码 23 处全在 `src/repository`，全补；守卫扫整个目录覆盖所有现存与未来分支 ✓
- ②同一入口：service 层无动态排序（`grep order_by(s.column|order_by.*dir` 空），排序参数 `orderByColumn`/`isAsc` 唯一入口即这些 repository ✓
- ③同一渲染分支：前端只是传排序参数，无副本判据 ✓
- ④共享工具：未改 `page.rs` 生产码（仅加测试），`prod_scan::walk_rs/normalize` 为只读复用，无调用方级联 ✓
- **无同族漏网**。

**变异实证**：摘掉 `sys_job.rs` 的 tie-breaker，守卫立刻红并精确点名 `sys_job.rs:133`；还原后绿。

## 4 验证汇总（变化面轮，但共享数据访问层改动触发全量）

- 后端 `cargo fmt --all -- --check` 干净；`cargo clippy --workspace --all-targets -- -D warnings` 0 warning；`cargo check` 0 error/0 warning。
- **全量 lib 测试 2548 passed / 0 failed / 1 ignored**（EXIT 0，229s）——本轮改了 21 个共享 repository 文件，按 AGENTS「改共享工具必须全量级联」执行，实测零回归；比 b285 的 2547 多 1 条新守卫。
- 新守卫单测格式化后复验绿（rustfmt 把链式调用压回单行，判据 `matches("order_by")>=2` 同时覆盖单行与多行形态）。
- 门禁子集 13/13 PASS（rusthyg / cfgstruct / placeholder / pcdisc / eolcheck / docnum / heading / mdtable 及 synth）。
- 真实业务链路冒烟：`/health` 200；登录→token→按**非唯一列排序**的分页端点 7 组（dict/type、notice、operlog、user、gen、job 等）全 200，返回正常 rows/total；翻页 id 交集为空（无重复行）；启动逻辑无 panic，测完停进程无残留。日志中唯一 ERROR 是早期一次重复启动的端口占用（os error 10048），与有效实例无关。

## 5 教训

1. **b283 的"全序唯一"原则必须按形状扫全仓，不能只改当时发现的几处**：本仓 23 处同构分支长期漏网，靠人工记忆"修过 4 处"没用——守卫按生产源码形状扫目录才是结构上不漏的办法。
2. **默认排序也要检查唯一性**：op_recording 默认按 CreateTime（非唯一），比"用户排序时缺兜底"更隐蔽——用户不操作也会翻页错乱。兜底主键必须来自 entity 的 `#[sea_orm(primary_key)]`，不能想当然用"看起来像主键"的时间列。
3. **守卫的采集面必须能自证没塌**：本轮守卫加"扫描到 ≥20 处动态排序"的下限断言——若目录改名/抽取器失效导致 0 命中，守卫会红而不是假绿（本仓反复出现的"空集合当干净"反向错误）。
4. **深审报告可能中途丢失**：本轮后端路 task ID 会话内失效，按纪律不虚构、不采信摘要；主审独立扫描反而找到更彻底的全仓级缺陷（23 处 vs 报告若在的规模未知）——独立回码能力是兜底。

## 6 终态

- 提交顺序：axum（S1：21 repository + page.rs 守卫）→ 根仓（台账 + CHANGELOG + gitlink）→ 回填。
- 提交顺序：axum `efedb8f`（S1：21 repository + page.rs 守卫）→ 根仓（台账 + CHANGELOG + gitlink）→ 回填。
- 终态哈希：axum **`efedb8f`** / vue **`758c4d6`**（无改动）/ 根仓主提交（本台账提交，回填提交为其后一条，不再追记）。
- 悬挂审计：提交后复验（vue 无提交，无新增 husky WIP）。
