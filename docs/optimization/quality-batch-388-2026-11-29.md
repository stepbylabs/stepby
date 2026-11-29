# 质量批次 b388（2026-11-29）—— WS 入站帧上限（内存放大面收口）

## 一、扫描面与结论

| 面 | 结论 |
|---|---|
| axios 超时 | 已收口：CONTROL/LONG_TASK/FILE_DOWNLOAD 三档分类常量（utils/timeouts）✓ |
| HTTP body 上限 | 已收口：DefaultBodyLimit + 上传边读边累计中止 ✓ |
| 上传 MIME 内容 | 扩展名白名单 + 路径穿越防护（历轮收口）✓ |

## 二、立案与修复

### b388-1：WS 入站帧无大小上限（认证用户内存放大面）

**缺陷**：axum（tokio-tungstenite）默认 max_message_size=64MiB / max_frame_size=16MiB——服务端收大帧时整帧读进缓冲再交处理循环；本端点**入站语义只有 4 字节心跳 "ping"**（其余一律忽略），64MiB 默认值 = 认证用户以 20 连接（MAX_WS_CONN_PER_USER）× 64MiB ≈ 1.28GB 内存放大。

**修复**：升级链 `.max_frame_size(4KiB).max_message_size(4KiB)`（合法心跳余量 1000+ 倍；异常大帧在 tungstenite 层直接断连，不进处理循环）。

**形状锁**：`ws_upgrade_pins_inbound_frame_limits`——以 `ws.protocols([p])` 为锚点取 600 字符窗口，断言两方法必须紧随链上（链式调用重排丢方法即红）；合成/真文件双向。

**变异实证**：删两方法 ⇒ 锁红（点名 b388）；还原复绿。

### 四维检索

| 维度 | 判定 |
|---|---|
| ① 同一判据 | HTTP body（DefaultBodyLimit ✓）/上传（边读边累计 ✓）均已收口，WS 是唯一裸奔点已补 |
| ② 同一入口 | WS 端点唯一（ws_handler）✓ |
| ③ 同一渲染分支 | 前端 WS 客户端只发 "ping"，4KiB 无影响 ✓ |
| ④ 共享工具 | 升级点单处无共享 ✓ |

## 三、验证

- ws_handler 13/13、ws 全组 118 全绿；fmt / clippy 零警告
- 变异实证红→还原绿

## 四、提交

- stepby-axum：ws_handler.rs（上限 + 形状锁）
- stepby-vue 零改动
