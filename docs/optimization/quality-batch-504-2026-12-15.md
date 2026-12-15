# 质量批次 b504 — URL 查询边界、保存搜索恢复与签名碰撞

- 日期：2026-12-15
- 起点：根 `2186e0d` / 前端 `422f7d4` / 后端 `459c3ac`（三仓 clean）
- 性质：前端 URL query / 本地保存搜索的读、写、判定与签名；后端零改动

## 1. 扫描取证

b503 收口了用户偏好、布局和本地关闭记录；本轮沿同一类“用户可改输入面”继续查 URL 与
保存搜索，发现四个互相独立的边界问题：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `utils/queryUrl::readUrlQueryInto` | 用 `k in target` 判断“本页认识这个键” | `toString`/`constructor` 等继承属性被当成自有查询键，URL 可把无关键注入查询对象 |
| `utils/queryUrl::hasOwnUrlQuery` | 同一个 `k in target` | 深链只带 `?toString=x` 时被判定为“本页认识”，触发 apply 而不是回落到保存搜索 |
| `utils/queryUrl::buildUrlQuery` | `!(k in src)` + 原样 `String(v)` | 已有 query 里的原型键会被搬回地址栏；重复读取时再制造一次脏状态 |
| `composables/queryUrlAuthority::urlQuerySignature` | 直接用 `=` / `&` / `,` 拼签名 | 值里的分隔符可与另一组键值同形，真正的外部深链被判成自写而 skip |
| `useSearchPersistence` 读回 | `loadQuery` 返回 `raw.data` 原对象 | 保存条件里的 `__proto__`/`constructor` 可被调用方展开；非 JSON 值也能进入内存镜像 |
| `useSearchPersistence` 保存 | `{ ...data }` 只做顶层快照 | 嵌套 `params` 的原型键、`NaN` 等值会原样落盘 |
| `useSearchPersistence::updateQueryField` | 字段名直接写入副本 | `updateQueryField('__proto__', …)` 改的是副本原型，不是数据项 |
| `views/system/user::restoreFromLocation` | `Object.assign(queryParams, savedQuery)` | 已下线字段会被复活并进入请求；原型键也会随 Object.assign 写入目标 |

影响面：用户点开分享链接、刷新页面、切换页签回来、重复打开用户列表时，筛选条件可能被
错误注入、被旧字段污染，或真正的 URL 变化被签名碰撞吞掉；保存搜索还跨账号保留在
localStorage 中，属于需要按不可信输入处理的边界。

## 2. 缺陷取证

1. **继承属性被当成业务键**：`readUrlQueryInto({userName:''}, {toString:'x'})` 旧实现返回 1，
   并把 `toString` 写成自有字符串；`hasOwnUrlQuery` 同样返回 true。用户只要打开
   `?toString=x`，页面就会走“按 URL 完整重读”分支，而不是回落到保存搜索。
2. **原型键没有在三个入口统一拒绝**：读侧、写侧和“有没有本页键”的判定各自用 `in`，
   三处严格度相同但都错；只在读侧补一个 `hasOwnProperty` 会留下写侧继续搬运脏键。
3. **签名碰撞**：`urlQuerySignature({name:'a&b=c'})` 与
   `urlQuerySignature({name:'a', b:'c'})` 旧实现都得到 `b=c&name=a`；数组
   `['a,b']` 与 `['a','b']` 也都得到 `tag=a,b`。这类值在搜索框里完全可能出现，碰撞后
   `authorityDecision` 会返回 `skip`，地址栏已经变了但页面不重新取数。
4. **保存搜索恢复是第二份宽松实现**：用户页先用 `resetQueryDefaults` 复位，再
   `Object.assign` 保存值；保存值里已下线的键、`__proto__` 都不经过 `readUrlQueryInto`
   的自有键闸门。b502 只修了“写失败不推进镜像”，没有修“读回时注入哪些键”。
5. **保存值没有值域收敛**：`loadQuery` 返回 `raw.data` 原对象，`saveQuery` 只做浅拷贝；
   `NaN`/函数/嵌套原型键可以进入 `savedQuery.value`，再被下一次保存写回存储。
6. **`updateQueryField` 的原型键入口**：`current[field] = value` 在 `field='__proto__'`
   时走 setter；即使随后调用 sanitize，原型已经被改，`Object.entries` 也看不到这次写入。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在 `readUrlQueryInto` 改 `hasOwnProperty` | 修读侧 | 不采用：`hasOwnUrlQuery` 仍会把继承键判成“本页认识”，写侧仍会搬运原型键 |
| B. 读、写、判定三处共用同一把自有键/原型键闸门（采用） | `queryUrl.ts` 导出 `isQueryPrototypeKey`，三处统一 | **采用**：一个事实源，避免“修一处、漏两处” |
| C. 签名改用 JSON 元组 | `JSON.stringify([k, v])` 排序 | 不采用：会改变既有可读签名与测试口径；百分号编码已能消除分隔符碰撞 |
| D. 百分号编码键和值（采用） | 数组元素先编码，再用 `,` 连接 | **采用**：保留 `tag=a,b` 的可读形状，同时让 `&`/`=`/`,` 不再有结构含义 |
| E. 保存搜索继续 `Object.assign`，只清洗 `savedQuery` | 读侧消毒后合并 | 不采用：已下线字段仍会进入请求；必须复用“只注入目标自有键”的读侧闸门 |
| F. 保存搜索复用 `readUrlQueryInto`（采用） | 用户页恢复分支改走同一读侧 | **采用**：URL 与保存搜索共享“目标自有键 + 数值/分页校验”一套语义 |
| G. 保存/加载都做 JSON 形状收敛（采用） | `sanitizeQueryRecord` 递归清洗，拒绝非 JSON 值 | **采用**：内存镜像、落盘数据和调用方看到的是同一个形状 |
| H. 只拒绝 `__proto__`，不拒绝 `constructor`/`prototype` | 单键判断 | 不采用：三者都是原型链入口；b503 的嵌套记录已按同一组键收口 |

## 4. 落地

### F1 URL 查询读、写、判定统一闸门（`utils/queryUrl.ts`）

- 新增 `PROTO_KEYS` 与 `hasOwn()`；`buildUrlQuery`、`readUrlQueryInto`、`hasOwnUrlQuery`
  全部改为只看自有键，并跳过 `__proto__`/`prototype`/`constructor`。
- `readUrlQueryInto` 的注释与返回语义同步更新：URL 里带了继承属性不再算“注入成功”，
  也不再把 `toString` 写成查询对象的数据项。
- `buildUrlQuery` 不再把已有 query 里的原型键搬回地址栏。

### F2 URL 签名不再被分隔符碰撞（`composables/queryUrlAuthority.ts`）

- 键与值先 `encodeURIComponent`，数组元素逐个编码后再用 `,` 连接；`tag=a,b` 的可读
  形状保留，`a&b=c` 与 `{a,b}` 不再同签名。
- 原型键不参与签名，避免 `?__proto__` 一类 URL 影响“是否同一份条件”的判断。
- 对孤立 UTF-16 代理项（`encodeURIComponent` 会抛 `URIError`）回退到 U+FFFD，
  签名派生失败不得打断 `router.replace`。

### F3 保存搜索的读回与写入（`composables/useSearchPersistence.ts`）

- `isPlainRecord` 收紧为“原型是 Object.prototype 或 null 的对象”，拒绝 Date/Map 等
  非 JSON 形状；新增 `sanitizeQueryRecord` 递归清洗：跳过原型键，丢弃 `NaN`/函数/
  symbol 等不可 JSON 表达的值，保留合法嵌套对象与数组。
- `loadQuery` 返回清洗后的副本，不再把 `raw.data` 原对象交给调用方；`saveQuery` 先清洗
  再落盘，保证内存镜像与 localStorage 同形。
- `updateQueryField` 在入口拒绝原型字段名，返回 `false` 表示没有落盘，不触碰副本原型。

### F4 用户列表保存搜索恢复并轨（`views/system/user/index.vue`）

- `restoreFromLocation` 的保存搜索分支从 `Object.assign` 改为 `readUrlQueryInto`：
  只注入当前查询对象仍存在的自有键；已下线字段、原型键、无关键不会复活。
- 保留“URL 优先、无 URL 才回落保存搜索”的既有优先级与 `resetQueryDefaults` 复位顺序。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面 + 影响面测试 | **4 files / 189 tests passed** |
| `npm run typecheck` | PASS |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 1m 30s`，3676 modules） |
| `npm run check:budget` | PASS（首屏 JS 437.3/480KB、全部 JS 1906.6/1950KB、单 chunk 257.9/300KB、首屏 CSS 36.6/40KB、全部 CSS 114.3/120KB、单图 126.4/140KB） |
| 后端 | 零改动（`459c3ac` 不变） |

新增判据覆盖：URL 签名分隔符碰撞、数组元素逗号、原型键、孤立代理项；URL 读侧继承键与
原型键；保存搜索加载/保存/字段更新的原型键和值域；用户页保存搜索不再走 `Object.assign`
的接线反查。

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| URL 读侧 | `k in target` / `readUrlQueryInto` | 仅 `queryUrl.ts` 一处实现，已改自有键；测试反证旧形状 |
| URL 判定 | `hasOwnUrlQuery` | 与读侧共用 `hasOwn` + `PROTO_KEYS` |
| URL 写侧 | `buildUrlQuery` | 已有 query 与查询对象两侧都跳过原型键 |
| 保存搜索调用方 | `Object.assign(queryParams.value, savedQuery.value)` | 唯一调用点已改 `readUrlQueryInto`；静态反查钉住 |
| 保存搜索形状 | `raw.data` / `saveQuery` / `updateQueryField` | 读、写、单字段更新三处共用 `sanitizeQueryRecord` 与原型键入口 |
| 签名 | `urlQuerySignature` | 只有一个实现；编码与孤立代理项回退都集中在此 |

## 7. 已知边界

- 本轮按约定只跑变化面与影响面，不执行全量测试；全量周期按“每十轮一次”执行。
- `buildUrlQuery` 仍只同步 string/number/boolean；数组过滤没有接入 URL 序列化。
  当前页面查询对象没有数组字段，强行扩展会改变分页/多选页面的地址栏形状，留待有真实
  消费方时再做。
- `sanitizeQueryRecord` 丢弃非 JSON 值（函数、symbol、NaN）；保存搜索只应保存可序列化
  的查询条件，这属于有意的 fail-safe，不做静默转换。
- 没有做真人浏览器手工验收；签名碰撞、继承键注入、保存搜索恢复由纯函数/组合子判据锁定。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 41 枚；基线=有；无新增不可达提交**。
- 前端提交 `dff3c8c` 的 lint-staged 备份 `bf441af` 与提交树逐字符相同
  （`tree=aaa2d4b`，`git show -s --format=%T bf441af` 与 `dff3c8c` 一致），已包装归档为
  `8a49def`；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 **322 枚**
  提交（321 → 322）。基线 `generatedAt=2026-12-15T15:39:58Z`，提交后复审仍为 41 枚、
  无新增。
- `graphify update .`：**44410 nodes / 93093 edges / 1664 communities**；增量重提取
  **21/2689** 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`；464 个已保存社区标签、1664 个社区，
  230 个按 hub 重命名，属于 graphify 的既有标签刷新行为。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/queryUrl.ts`
- 修改：`stepby-vue/src/utils/queryUrl.test.ts`
- 修改：`stepby-vue/src/composables/queryUrlAuthority.ts`
- 修改：`stepby-vue/src/composables/queryUrlAuthority.test.ts`
- 修改：`stepby-vue/src/composables/useSearchPersistence.ts`
- 修改：`stepby-vue/src/composables/useSearchPersistence.test.ts`
- 修改：`stepby-vue/src/views/system/user/index.vue`