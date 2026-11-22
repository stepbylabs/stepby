# 质量批次 b274（2026-11-23）

- **轮次**：第 47 轮·变化面轮（全量断面 b267；全量触发点 b280/第 50 轮）
- **扫描方式**：三路并行深扫（Explore×3，very thorough），本轮轮换新缺陷族 V–AA：
  V 错误信息泄漏 / W' 幂等重放 / X' 敏感数据落日志 / Y' 配置环境假设 / Z' 导出下载边界 /
  AA 上传处理边界 / W 响应形状假设 / V' 硬编码魔法数 / Z 下载剪贴板存储边界。
  前序批次已修族（A-U）不再扫描。

## 1. 落地项

### 后端（stepby-axum）

| 编号 | 模式 | 缺陷 | 修复 | 危级 |
|---|---|---|---|---|
| V-1 | V | `oauth_callback` 把上游**攻击者可控** `error` 参数拼进错误消息，经 handler 302 到前端登录页展示（公开端点不可信字符串直出 → 登录页任意文案钓鱼面） | RFC 6749 §5.2 白名单映射：`access_denied`/`invalid_scope` 映射用户可自救文案（新增 i18n 键 ×2×2 语言），其余折叠 `unknown_error`；原始串只进 tracing | 低 |
| W-1 | W' | SSO consent 票据 GET→校验→DEL 三步分离：并发同票双通过 ⇒ **同一票据签发两张授权码**（破坏"一次性消费"不变式；原 DEL 失败仅 WARN） | 改 `store.consume` 原子取删（对齐 RT 链路范式）；副作用：校验不匹配也烧票——**更紧**的方向（封堵"拿票无限试参数"探测旁路） | 中低 |
| W-2 | W' | WebAuthn finish 的 state 为 GET→DEL 非原子（passkey-server 0.1.4 内部），断言窗口期重放 ⇒ 登录双会话（注册有凭据唯一索引兜底） | 校验通过后本仓 `set_nx_ex` **断言包指纹占用票**（`id‖cdata‖authdata` SHA-256；同包重投必同键，正常重试新 challenge 不受影响）；存储故障 fail-closed | 低 |
| Y'-1 | Y' | `/metrics` token 缺省**匿名开放**（版本/DB 连通/连接池/HTTP 指标/资源闸余量可被未认证拉取），与 DOCS_ENABLED、PERMISSION_DENY_BY_DEFAULT 的 fail-closed 缺省不一致，唯一信号是文档 | release 构建下 token 为空启动即 WARN（debug 构建保持本地 curl 文档化意图，不刷屏） | 低 |

### 前端（stepby-vue）

| 编号 | 模式 | 缺陷 | 修复 |
|---|---|---|---|
| W-1 | W | ai/panel `replay()` 原样赋值 `resp.data`（ask 分支有字段归一），契约漂移缺 `rows/columns` 时模板 `.length` TypeError **卸整页**、exportCsv 同炸 | 与 ask() 同口径归一（7 字段 `?? []` 族） |
| W-2 | W | `user.ts getInfo` 的 `res.user` 未判空（契约漂移 TypeError → 守卫落通用 /500 无精确诊断）；`permissions` 未验数组 | `user` 判空 fail-fast 明确报错；permissions 归一 `Array.isArray ? : []` |
| W-3 | W | `permission.ts getRouters` 的 `res.data` 未判空直接 structuredClone+filter | `Array.isArray` fail-fast |
| W-4 | W | ip-location `elapsedSeconds.toFixed(2)` 可选字段直调，TypeError 被 catch 吞 ⇒ **对话框不关、状态不刷新、零提示**（catch 注释假降级） | `newSize`/`elapsedSeconds` 判空归一（`'-'` 回落） |
| W-5 | W | FileUpload/ImageUpload `res.fileName` 当必有，缺字段 push `url=undefined` 被 `listToString` 过滤 ⇒ **上传成功但提交后静默丢附件** | 200 分支契约断言（非 string 即走失败分支可见报错）；`res.msg` 空回落固定文案 |
| V'-1 | V' | `tenantId === 0` 平台哨兵 **6 处两种写法**无共享常量 | 新建 `constants/identity.ts`（PLATFORM_TENANT_ID + `isPlatformTenant()` 归一函数）；6 处调用点统一 |
| V'-2 | V' | `'admin'`/`'*:*:*'` 超管哨兵 4 处重复（模块 const/局部 const/裸字符串） | 同上（SUPER_ADMIN_ROLE + ALL_PERMISSION 导出）；横向检索另揪出 4 处漏网（utils/permission.ts 局部 const ×2、PAT 展示判断 ×2）一并替换，合计 10 个文件 12 处 |

## 2. 同类横向检索（四维度铁律）

- **V 族**（`dto.error`/回调错误串消费点）：全仓唯一命中 `sys_oauth_service.rs:795`；handler 侧 `OAUTH_LOGIN_PAGE?error=` 唯一构造点已收口；前端 `oauthlogin.vue` 文本插值（Vue 默认转义）无 XSS 面。登录反枚举/注册披露/健康探针经侦查逐点核实均有防线。
- **W' 族**（GET 后 DEL 一次性消费旁路）：全仓 5 处 `store.get(&key)` 逐点判定——auth 失败计数 ×2（读后 incr 非消费）、SSO introspection ×2（校验型不消费）、webauthn get_state ×1（本轮修复）。OAuth state/handoff/授权码/RT 已是原子 GETDEL；SCIM 唯一约束、flow 状态机条件更新、webhook 重试闸、备份 running 过滤均核实有防线；路由层统一 idempotency 中间件在位。
- **V'-1 族**（tenantId===0）：复查残留仅剩 constants 定义本体；TenantColumn 的行归属函数与 `isPlatformTenant` 是**两个判据**（行归属 vs 操作者身份），不可合并——共享 PLATFORM_TENANT_ID 单一来源并注明；oauth provider/online 的行归属判断同口径处理。
- **V'-2 族**（'admin'/'*:*:*'）：复查残留仅剩 constants 定义本体；QuickEntryPanel 裸字符串、utils/permission.ts 两处局部 const、PAT 展示判断 ×4 全部替换。
- **X' 族**（敏感数据落日志）：侦查全维度取证**零命中**（tracing 宏无敏感字段插值、oper_log 中间件递归脱敏在位、Debug 落日志均为红测断言）——治理水平良好。
- **Z'/AA 族**（导出/上传边界）：侦查确认 CSV/XLSX 公式注入、Content-Disposition 注入、行数上限/流式、扩展名大小写、路径穿越、服务端限长、魔数 fail-closed 全部已有防线且被形状锁/测试钉死——零修复需求。

## 3. 验证断面

| 项 | 命令 | 结果 |
|---|---|---|
| OAuth 集成（含 V-1 新用例） | `cargo test --lib integration_tests::sys_oauth` | **6 passed** |
| SSO 集成（W-1 消费点全链） | `cargo test --lib integration_tests::sso` | 后台验证 |
| WebAuthn 集成（W-2） | `cargo test --lib integration_tests::webauthn` | 后台验证 |
| fmt/clippy/vue-tsc | 全量静态 | 后台验证 |
| 前端 prettier | 20 个修改文件 | 后台验证 |

## 4. 豁免记录（侦查判定非缺陷，留痕备查）

- V-2 族：管理端 internal 错误透传（oper_log 24 处/dict/upload/gen 等）——RBAC 内管理员可见，豁免；未来权限映射漏配时是泄漏面，已记观察项。
- Y'-2~7：0.0.0.0 缺省（文档化反代部署）、127.0.0.1 回放基址（设计意图 fail-closed）、get_local_ip 兜底、SMS/GeoLite2 固定端点、弱口令黑名单字典、feature 双分支——均非缺陷。
- Z'-1~5 / AA-1~5：导出与上传边界全部有防线且被测试钉死。
- Z-2/3/4：剪贴板/存储配额/window.open 拦截——已系统性收编，零命中。
