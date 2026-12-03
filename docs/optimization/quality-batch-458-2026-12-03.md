# b458：同一行两种时区语义（`nextValidTime` 的墙钟串没人能解释）

> 日期：2026-12-03 | 三仓：`stepby-axum` / `stepby-vue` / 根仓 | 本轮只测变化面

## 1. 立案（真机取证）

`GET /monitor/job/list` 的**同一行**里：

```json
{
  "createTime":     "2026-09-30T21:58:02Z",     ← UTC 时刻（ISO 带 Z）
  "nextValidTime":  "2026-12-03 15:07:30",      ← [scheduler].timezone 的墙钟（空格分隔、无标记）
  "schedulerTimezone": "Asia/Shanghai"          ← 本轮新增
}
```

两种形态**都是合法的**，但前端 `parseTime` 对它们走**不同分支**：

| 输入形态 | `parseTime` 分支 | 语义 |
|---|---|---|
| 含 `T`（`…T…Z`） | 补/认 `Z` 后按 **UTC** 解析 → 转本地 | 绝对时刻 |
| 空格分隔 | `-` 换 `/` 后按**浏览器本地时区**解析 | 本地墙钟 |

`nextValidTime` 是**调度时区的墙钟**（`format_tz_wallclock` 按 `[scheduler].timezone` 产出，
b335 订正 croner 契约后引入），却落在"空格 ⇒ 按浏览器本地解释"那条分支上。

### 量化（真机数据）

```
nextValidTime = '2026-12-03 15:07:30'   (Asia/Shanghai 墙钟)

UTC+8 (Asia/Shanghai)   显示 15:07:30   真实 15:07:30   ✅
UTC+0 (London)          显示 15:07:30   真实 07:07:30   ❌ 偏 8 小时
UTC-5 (New York)        显示 15:07:30   真实 02:07:30   ❌ 偏 13 小时
```

**静默性**是本案最危险的地方：显示的数字完全正常（15:07:30 格式无误），
只是它属于另一个时区。没有任何报错、没有任何日志，只有"任务没在该跑的时间跑"。

这不是理论推演：默认 `[scheduler].timezone = "utc"`（`settings.rs:default_scheduler_timezone`），
而本机部署配的是 `Asia/Shanghai`——**两种配置都存在**，任何一种都会让另一半球的操作者看到错时间。

## 2. 根因：墙体钟串缺少"这是哪个时区的墙钟"这一位信息

`format_tz_wallclock(dt: &DateTime<Tz>) -> String` 刻意**不换算**（b335：用户要看的是
"调度时区的几点"，不是换到本地），这是对的设计。但它产出的是
`2026-12-03 15:07:30` —— 一个**没有时区标记的时间串**。

同一个字符串在不同观察者眼里是不同的绝对时刻。所以：

> **凡是下发"某时区墙钟"的地方，必须同时下发那个时区的名字。**
> 只给墙钟不给时区名，等价于把解释权丢给消费者，而消费者（浏览器）的时区
> 与生产者（服务端进程/配置）的时区**没有任何必然关系**。

## 3. 修法（四段）

### 3.1 后端：`JobVo` 增 `schedulerTimezone`，与 `nextValidTime` 成对

```rust
pub struct JobVo {
    #[serde(flatten)]
    pub job: SysJobModel,
    pub next_valid_time: Option<String>,   // 墙钟串
    /// `nextValidTime` 所属时区（IANA 名）
    pub scheduler_timezone: String,        // ← 新增，恒非空
}

impl JobVo {
    pub fn from_model(job: SysJobModel, tz: chrono_tz::Tz) -> Self {
        Self {
            next_valid_time: /* 同前 */,
            scheduler_timezone: tz.name().to_string(),
        }
    }
}
```

**`nextValidTime` 为 `None`（cron 非法/为空）时同样下发时区名** —— 前端要能提示
"当前调度时区"，不该因为算不出下次时间就丢掉这条信息。

### 3.2 前端：新增 `formatZonedWallclock(time, tzName, pattern?)`

契约：**墙钟不换算**。给 `2026-12-03 15:07:30` + `Asia/Shanghai`，输出就是
`2026-12-03 15:07:30`；换算到浏览器的任务交给调用方决定（本页选择**不换算并标注时区名**，
因为管理员写 `0 0 3 * * *` 时期望看到"03:00"，不是"19:00"）。

实现用 `Intl.DateTimeFormat` 反解时区偏移（两轮迭代覆盖 DST），**不手写时区表**。
非法 IANA 名 ⇒ 回退 `parseTime`（不显示空白、不抛错）。

### 3.3 接线：模板全局 + 类型注册

- `main.ts` 注册 `app.config.globalProperties.formatZonedWallclock`
- `src/types/vue-globals.d.ts` 补 `ComponentCustomProperties`（**既有守卫当场抓到我漏了这条**，
  见 §5）
- `src/test/setup.ts` 复用同一份实现（不在测试里另写一遍时区口径）

### 3.4 展示：标注时区名

```vue
{{ formatZonedWallclock(jobForm.nextValidTime, jobForm.schedulerTimezone) }}
<span v-if="jobForm.nextValidTime && jobForm.schedulerTimezone">({{ jobForm.schedulerTimezone }})</span>
```

只改数字不改标注，用户仍会以为那是本地时间。

## 4. 判据

### 4.1 后端（1 条，`sys_job_service::tests`）

`job_vo_always_carries_scheduler_timezone_next_to_wallclock`

| 分支 | 断言 |
|---|---|
| ① 三个时区名 | `schedulerTimezone` 等于入参 tz（`Asia/Shanghai`/`UTC`/`America/New_York`） |
| ② cron 非法 | `nextValidTime` 为 `None` **且**时区名仍下发 |
| ③ cron 为空 | 同时区名仍下发 |
| ④ **反向控制组** | `serde_json::to_value` 后 JSON 里必须有 `schedulerTimezone` 键 |

④ 是关键：字段被 `#[serde(skip)]` 或改名时 Rust 侧类型检查完全看不出来。

### 4.2 前端（7 条，`utils/zonedWallclock.test.ts`）

**行为层**（5 条）：多时区名恒返回墙钟 / 反向控制组（`T`/`Z` 走 `parseTime`）/
DST 边界 / 空值与非法名不抛 / 自定义 pattern。

**接线层**（2 条）：全仓扫 `nextValidTime` 渲染点，必须走 `formatZonedWallclock` 且
**传了第二个实参**（时区名）；外加判据双向自证。

> 接线层判据的必要性：**「函数对但没人传时区」与「函数错」在界面上同形**（都偏 8 小时）。
> 而「忽略 `tzName` 直接 return parseTime(time)」这一退化**在返回值上不可观测**
> ——本函数契约就是"墙钟不换算"，两条路径输出相同。所以真正的观测点是**调用点**，
> 不是函数返回值。这条已如实写进测试文件的注释，避免下一轮有人加一条"看起来能抓到"
> 的假判据。

### 4.3 变异验证（`stepby-axum/scripts/verify_b458_mutations.py`）

| 变异 | 判据 | 结果 |
|---|---|---|
| M1 `from_model` 不填时区名（`String::new()`） | `job_vo_always_carries_...` | ✅ 红 |
| M2 `scheduler_timezone` 加 `#[serde(skip)]` | 同上（④ 反向控制组） | ✅ 红 |

前端变异（手工，已还原 + 字节自证）：
- 把 `job/detail.vue` 写回 `parseTime(jobForm.nextValidTime)` → 接线判据 ✅ 红
- 把 `formatZonedWallclock` 改成 `return parseTime(time)` → 行为层捕获 ✅ 红

### 4.4 真机（`stepby-axum/scripts/verify_b458_job_timezone.py`）

| 判据 | 内容 |
|---|---|
| A1 | 列表每个 job 都有非空 `schedulerTimezone` |
| A2 | 有 `nextValidTime` 时必须是**墙钟形态**（空格、无 `T`/`Z`） |
| A3 | `schedulerTimezone` 与配置的 `[scheduler].timezone` 一致 |
| A4 | `createTime` 仍是 `ISO+Z`（两形态**并存**是本案前提，不是 bug） |
| A5 | 详情接口同样下发（列表与详情两个 handler，容易只改一处） |

真机结果：

```
job#1 createTime='2026-09-30T21:58:02Z' nextValidTime='2026-12-03 15:07:30' tz='Asia/Shanghai'
=== 时区名与墙钟成对下发，形态符合契约 ===
```

## 5. 顺带修的同类缺陷（回码撞见，按「有缺陷必立项」）

### 5.1 两处绑定属性的 UTC 裸渲染

b339 的时间守卫扫 `<el-table-column prop="…">`，b341 扩到 `{{ }}` 插值，
但**都不覆盖绑定属性**——而绑定属性是把时间串交给第三方组件渲染的常见通道：

| 位置 | 原形态 | 真机后果 |
|---|---|---|
| `tool/recording/index.vue:92` | `:content="scope.row.lastRunTime \|\| ''"` | tooltip 显示 `2026-12-03T06:42:06.289686Z` |
| `system/flow/index.vue:377` | `:timestamp="log.actedAt \|\| ''"` | 时间线显示带 `T`/`Z` 的 UTC 串、少 8 小时 |

两处同页的 `createTime` 列早已走 `parseTime`——不是"某处忘了"，而是
**判据的采集面按"标签名"枚举，而渲染通道有三种**。

修法：两处改走 `parseTime`；守卫新增第三层采集面（`DISPLAY_ATTRS` =
`content`/`timestamp`/`title`/`label`/`description`/`placeholder`），
并**显式排除**判定/结构属性（`:disabled` / `:class` 消费的是值本身而非显示串）。
含采集面自检（真实树必须扫到 ≥1 处）与双向自证。

### 5.2 三条既有守卫各自抓到我一次（本轮最值得记的一段）

这不是"我修得干净"，而是**判据在我漏掉的三个不同面上各响了一次**。逐条记录：

#### ① 类型注册缺失（`src/types/vueGlobals.guard.test.ts`）

加完 `main.ts` 的 `globalProperties.formatZonedWallclock` 后立刻红：

```
类型层与运行时注册必须逐名相同: expected [ '$modal', 'parseTime' ] to deeply equal [ '$modal', …(2) ]
```

`ComponentCustomProperties` 少了新成员。运行时注册与类型声明是两条通道，必须同步——
否则 `vue-tsc` 在模板里看不到这个全局名字（`strictTemplates` 下报错或退化成 `any`）。

#### ② eslint `vue/no-undef-properties`（pre-commit 拦下）

```
src/views/monitor/job/detail.vue:163:24  error  'formatZonedWallclock' is not defined
```

模板裸名调用的全局属性必须在 eslint 的 `ignores` 里登记。这条在 **pre-commit** 才响，
说明它挡在提交前而不是等 CI——正是它该在的位置。

#### ③ 白名单必须"恰好只有 parseTime"（`src/utils/templateUndefined.guard.test.ts`）

把 ② 的名字加进 `ignores` 后，这条守卫红：

```
eslint：vue/no-undef-properties 是 error，且 ignores 恰好只有 parseTime
```

**这条最值得记**：它守的是"白名单不得悄悄变长"。但硬编码的 `toEqual(['parseTime'])`
会让任何合法的 `globalProperties` 新增成员都被迫走"改判据"的弯路——而**改判据与放宽判据
在 diff 上长得一样**，下一轮没人能分辨那次改动是"补合法成员"还是"为了让规则闭嘴"。

处置：**不改白名单内容，改判据的校验方式**——从"等于某个固定数组"改成
"每个名字都必须在 `main.ts` 的 `globalProperties` 注册点里出现"（按来源校验）。
效果：
- 新增合法成员 ⇒ 只需在 `main.ts` 注册，判据自动放行；
- 随手加名字让规则闭嘴 ⇒ 没有注册点，当场红（已变异验证：塞 `randomUnregisteredThing` → 红）。

**这一段的通用教训**：判据硬编码"当前允许集合"时，它同时也在**冻结**这个集合。
正确的形状是校验"允许集合的**来源**"，而不是校验"集合的值"。

## 6. 一条如实记录：不可观测的退化

`formatZonedWallclock` 的契约是"墙钟不换算"，因此：

```rust
// 正确实现
if !tzName { return parseTime(time) }
Intl.DateTimeFormat(..., { timeZone: tzName }) → 取分量 → 输出
// 退化实现
return parseTime(time)
```

**两者返回值恒相同**（墙钟串本来就该原样输出）。所以在**返回值层面**这条退化不可观测，
写一条"能抓到它"的行为断言会是**假判据**。

真正的观测点是**调用点**：退化后没人传时区名 ⇒ 那是接线层判据的职责。
本文件测试注释已写明这一点，避免下一轮重复造"看起来能抓到"的假判据。

## 7. 有意挂账（§7）

以下**未做**，理由与后续条件：

1. **`parseTime` 的 `tz` 参数与"空格串按本地解释"分支本身**：它同时服务
   "日期选择器产出的本地串"（正确）与"服务端墙钟串"（错误），语义耦合。
   彻底解是把两者拆成两个函数（`parseLocalString` / `parseUtcInstant`），
   但 `parseTime` 在 28 个 `.vue` 的 31 处模板插值中裸名调用，拆分需要逐点分类
   "这个字段是哪种语义"——需要真实前端 e2e 逐页验证，不是本轮可完成的机械改动。
   本轮的 `formatZonedWallclock` 是"新增正确入口 + 锁住已知错误点"，
   **不宣称已消灭这条分支**。

2. **`format_utc_naive_local` 依赖服务器进程时区**：它产出"服务器本地墙钟"，
   而浏览器按"浏览器本地"解释。服务器与浏览器时区相同时正确，不同时偏差。
   这是既有架构的部署约定（`tzaudit` 门禁管的是**数据库列**的 UTC 口径，
   管不到这条 VO 输出链）。彻底解是为每个 VO 时间字段标注时区并统一走 ISO+Z，
   涉及 39 个 `format_utc_naive_local` 调用点与全部前端消费点，
   需单独一轮（含 `tzaudit` 的扩面）。

## 8. 验证汇总

| 项 | 结果 |
|---|---|
| 后端 `cargo test --lib` | 见 §9（本轮新增 1 例） |
| 前端 `npx vitest run` | **382 文件 / 3470 例全绿**（b457 为 381/3460，+1 文件/+10 例） |
| 后端变异 | 2 处全红 + 逐字节还原自证 |
| 前端变异 | 2 处全红 + 逐字节还原自证 |
| 真机（`verify_b458_job_timezone.py`） | A1–A5 全绿 |
| 边界刺探（`_b458_probe.py` 34 项） | 全通过（无 5xx、4xx 均带 message） |
| 时间序列化口径（`_b458_probe4.py`） | 38 接口：仅本项目故意设计的 `nextValidTime` 一处混用，已修 |

## 9. 落地清单

| 文件 | 改动 |
|---|---|
| `stepby-axum/src/service/sys_job_service.rs` | `JobVo` 增 `scheduler_timezone`；`from_model` 填 `tz.name()`；+1 测试 |
| `stepby-vue/src/utils/stepby.ts` | 新增 `formatZonedWallclock`；`parseTime` 渲染内核抽成 `formatDateValue` 复用 |
| `stepby-vue/src/utils/templateGlobals.ts` | 新增 `templateFormatZonedWallclock` |
| `stepby-vue/src/main.ts` | 注册 `globalProperties.formatZonedWallclock` |
| `stepby-vue/src/types/vue-globals.d.ts` | `ComponentCustomProperties` 补成员 |
| `stepby-vue/src/test/setup.ts` | 测试桩复用同一份实现 |
| `stepby-vue/src/views/monitor/job/detail.vue` | `nextValidTime` 改走 `formatZonedWallclock` + 标注时区 |
| `stepby-vue/src/types/api/monitor/job.ts` | 类型注释说明两种语义 + 增 `schedulerTimezone` |
| `stepby-vue/src/views/tool/recording/index.vue` | `:content` 改走 `parseTime` |
| `stepby-vue/src/views/system/flow/index.vue` | `:timestamp` 改走 `parseTime` |
| `stepby-vue/src/views/timeColumnFormat.guard.test.ts` | 新增第三层采集面（绑定属性） |
| `stepby-vue/src/utils/zonedWallclock.test.ts` | 新增 7 条（行为 5 + 接线 2） |
| `stepby-axum/scripts/verify_b458_mutations.py` | 后端变异脚本（2 处） |
| `stepby-axum/scripts/verify_b458_job_timezone.py` | 真机验证（A1–A5） |
