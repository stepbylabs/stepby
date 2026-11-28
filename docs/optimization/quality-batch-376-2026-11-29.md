# 质量优化批次 b376（2026-11-29）

## 一、立案：OAuth 提供商 URL 字段——全仓最后一个无格式闸的 URL 出口

**方法论延续**：b374（同语义异判据的通道盘点）施加到 **URL 语义**。全量盘点
service 层 `pub *_url/*uri` 写侧字段（四维检索第一维"同一判据"），现状：

| 出口字段 | 修前判据 | 消费链路 |
|---|---|---|
| webhook `target_url` | SSRF 双层（静态+DNS，写侧接线 ×2） | 事件出站投递 |
| im_robot `webhook_url` / sms `gateway_url`/`endpoint` | `ssrf::validate_gateway_url_static` + 发送时动态闸 | 消息出站 |
| http_debug `url` | 完整 SSRF 双层（含重定向链逐跳） | 管理工具出站 |
| SSO `redirect_uris`/`logo_uri`/`sector_identifier_uri` | scheme http(s) + `Url::parse` host + 长度 | 浏览器重定向/同意页渲染 |
| **oauth provider `authorize_url`/`token_url`/`user_info_url`/`redirect_uri`** | **仅 garde 长度** | 登录时浏览器重定向 + 服务端外呼 |

缺陷：`javascript:alert(1)`、`ftp://x`、纯文本、内嵌空白全部能存——配置期无法
发现，直到登录时 `begin_oauth` **原样拼接** `authorize_url` 给浏览器重定向、
`token_url`/`user_info_url` 服务端外呼、`redirect_uri` 非空时原样发 IdP 才炸。
前端只有 `required` 规则，无任何格式承诺。

## 二、修复（全部真实实现）

### 后端

1. **`SysOauthService::validate_provider_urls`**（add/edit 共用唯一判据）：
   - trim 归一化**回写 dto**（`begin_oauth` 拼接取原值无 trim，带首尾空白的
     存储值会产出垃圾重定向地址）；
   - `authorize_url`/`token_url`/`user_info_url` 必填（与前端 required 同承诺）；
     `redirect_uri` 可空（空 = 按请求 host 自动解析，`resolve_redirect_uri` 路径）；
   - 判据：scheme ∈ {http, https} + 无内嵌空白 + `Url::parse` host 非空，
     与 SSO `logo_uri` 同口径；错误 400 点名字段（`%{field}`）；
   - **刻意不做 SSRF 主机限制**：自托管内网 IdP（`http://192.168.1.10:8080`）是
     合法能力——b375 教训「校验收口不得砍掉自托管路径」。
2. **i18n**：`error.oauth.provider_url_invalid` 双语键（zh/en）。
3. **单测 3 组**（用例表先行）：放行侧（https 公网 / http 自托管 / trim 归一 /
   redirect_uri 仅空白→空串 / 裸主机名归一化）；拒绝侧 8 例（javascript:/ftp:/
   纯文本/内嵌空白/`https://` 空 host/redirect_uri 坏值 ×2，逐例断言点名字段）；
   必填留空逐个点名。

### 前端

- `oauth/provider/index.vue`：authorizeUrl/tokenUrl/userInfoUrl 加 `type: 'url'`
  规则（async-validator 要求协议前缀，与后端 scheme 判据同口径）；redirectUri
  选填 url 规则；`oauth.tip.urlInvalid` 双语键。

### 形状锁 `handler/url_format_guard.rs`

- **判据①接线**：add/edit 函数体各含 1 次 `Self::validate_provider_urls`
  （`fn_body` 切片法，b341 先例）；闸本体存活锁（定义恰一份 + trim/scheme/
  `Url::parse`/redirect_uri 可空语义四个关键字样在函数体内——防"函数改名后
  判据整体空转"与"闸被改弱"）。
- **判据②闭合腿**：凡 `src/service` 内声明 `pub [a-z_]*(_url|_uri)s?:` 字段的
  文件必须在登记表（10 文件）：出口配置 ⇒ 校验 needle；VO 展示/入站上报 ⇒
  exempt + 理由。**闭合腿首战即抓到漏盘的 `sys_oper_log_service.rs`**
  （`oper_url` ×2 = 审计记录的**入站**请求路径展示/过滤字段，非出口配置，豁免登记）。
  采集面自证（登记表文件必须扫得到）+ 最少 6 文件防收缩 + 控制组双向。
- 采集面限 `src/service`（本仓 DTO 全部住服务层，handler 不定义 DTO）——已入档。

## 三、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同一判据 | `pub *_url/*uri:` 声明（service 层全量） | 10 文件见 §一表；oauth 缺闸已修，其余各有闸或合理豁免（webhook/im/sms/http_debug=SSRF、SSO=scheme+host、global_search/op_recording_replay/frontend_error/oper_log=展示/入站豁免） |
| ② 同一入口 | oauth provider 的全部写入口 | add/edit 两处均接线；**无其它写入口**（router 只挂这两个 handler；initialize 不种子 provider） |
| ③ 同一渲染分支 | 前端 URL 输入规则 | oauth provider 页三 URL 补 `type:'url'` + redirectUri 选填规则；**同族页面**：SSO 客户端页（后端已有 scheme 闸，前端规则在后端修复轮已带，本轮不改）；webhook 页 target_url（SSRF 闸在后端，前端提示已有）——判定：后端闸已齐的前端页不动 |
| ④ 共享工具调用方 | `ssrf::validate_url` / `validate_gateway_url_static` / `validate_redirect_uris` 的全部调用文件 | 已在闭合腿登记表逐文件钉 needle（webhook/im/sms/http_debug/sso），本轮零改动 ⇒ 无连带 |

## 四、验证（全部真绿）

- 后端：oauth 单测 3/3、形状锁 5/5、集成 2/0（坏 scheme 逐字段 400 点名 + 编辑
  回归；http 自托管/trim/redirect_uri 空过）、`fmt`/`clippy -D warnings` 零警告。
- 前端：vue-tsc 0 错、eslint/prettier 绿、i18n parity 4/4、vite build 绿。
- **变异实证**：删 add 接线行 ⇒ 集成红 **且** 形状锁红（双腿）；还原（cp+touch，
  防 mtime 假绿）后复绿。
- 用例表误判修正入档：`https:///only-path` 被 url crate 归一化为
  `https://only-path/`（裸主机名，自托管 /etc/hosts 同族）——判据不额外拒绝
  无点主机名（会砍掉自托管），用例移到放行侧并注明。

## 五、存量不钳制（与 b374 对比的取舍）

oauth provider 存量坏 URL **不做迁移钳制**：① URL 没有"合理的替身值"（排序号
可钳 0/999，IdP 地址无从捏造）；② 字段本身即待修对象——管理员编辑该行时 400
点名字段，替换地址即自愈（b375 contact 同款理由）；③ 存量坏地址的行为与修前
一致（登录时报错），无新增伤害。

## 六、提交与悬挂处置

- axum `0c9aaf4819c15ad55a3591031f0e05d78789c65b`；vue `0dc792a6bbd193d6d31740dacd38d25767933787`；
  根仓本提交（台账 + CHANGELOG + 子仓指针）。
- 悬挂处置：vue 提交时 lint-staged 留下 WIP `641dc379`（tree=d3e1c90a = HEAD 0dc792a
  整树，diff 空 ⇒ 无独有内容）；以旧归档 tip `a7d5ef7d` + 本枚为父生成归档提交
  `7163f006`，并入 `refs/archive/lint-staged-backups`；dispositions 写 40 位证据，
  基线 archived 242 → 243，`dangling_audit` 复绿（27 枚、无新增）。
