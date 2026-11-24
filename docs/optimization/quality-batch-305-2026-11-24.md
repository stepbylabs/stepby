# 质量轮台账 b305（2026-11-24）：登出/切换账号状态清理完整性

> 指令：扫描分析全部代码找质量/可靠性/UX 提升点。本轮开新面：**登出链的状态清理完整性**（安全 + UX 双相关）。

## 1 立案事实（回码坐实）

`useUserStore().clearLocalSession`（b122 设计的"登出要清哪些东西"**单一清单**）已覆盖：通知 WS/通知/公告、动态路由、token/角色/权限/用户信息/租户/部门名/开关位、字典缓存、API 缓存、SW Cache Storage、tagsView、token。对照全仓持久化键清单逐项核对，坐实 **2 处漏项**：

| # | 漏项 | 泄漏形状 | 危害 |
|---|---|---|---|
| L1 | `search-persist:{pageKey}`（useSearchPersistence，localStorage） | 键**不含 uid**（按页面 path 拼），登出链不清 → 下个登录账号打开同页自动恢复**上一个账号的筛选条件**（`queryParams = {...savedQuery}`） | 跨账号操作上下文泄漏（搜索词/筛选状态属上个账号的操作历史）+ UX 错乱 |
| L2 | `opRecordingCapture`（sessionStorage） | recordingId 是**会话绑定**态（归属发起录制的账号），登出链不清 → 残留"在录"徽标与步数 | 下个账号看到旧账号录制状态；对它的后续请求全部 403/404（后端 fail-closed 防住数据面），界面只错不炸 |

**判定不动的键**：`menu-favorites-{uid}`/`recent-views-{uid}` 键带 uid 天然跨账号隔离（旧键残留为不可见垃圾，属存储卫生非缺陷）；`user-prefs`/`layout-setting` 是设计上的跨账号 UI 偏好；锁屏键是本地行为。

## 2 修复

1. **`webStorage.removeByPrefix(prefix, kind)`**：登出链需要清"按页面 path 动态生成的键族"（pageKey 由调用方传入，模块外无法枚举，逐键 removeItem 做不到）。实现先对 `s.length/s.key(i)` 取快照再逐个删（遍历中删除索引位移的标准规避）；前缀不匹配的键一个不碰（不是 clear()）；返回实际删除数；存储不可用返回 0（与 removeItem 同口径）。
2. **cache 插件透传** `removeByPrefix`（接口 + makeCache 两档，null 短路）。
3. **`useSearchPersistence.clearAllSearchPersistence()`**：放在模块层而非 clearLocalSession 写死键名（pageKey 动态性），供清单调用。
4. **`opRecordingCapture.resetCaptureForLogout()`**：与 `disarmCapture` 的语义差异——**不写 `lastDisarm` 落点**（登出不是"停录动作"，详情抽屉不该为它弹"已停止"提示），直接清空 + `persist()` 删键（幂等）。
5. **`clearLocalSession` 清单扩展两行**（单一清单纪律，两消费方 logOut/crossTab session-ended 自动同享）。

## 3 测试（四层）

- webStorage.test +3：前缀匹配只删匹配键（其它键原样保留）/两套键空间隔离/不存在键族幂等返回 0；
- opRecordingCapture.test +1：登出重置**不留 lastDisarm 落点**（与 disarm 语义区分）+ 键删除后模块重载不恢复；
- user.test +2 断言：logOut 成功路径必须调用两个新清理（与既有"清理链完整性"断言同族）；
- 首轮 vue-tsc 抓出 vitest `toBe` 不接受消息参数（Jest 语法残留）→ 改为注释承载。

## 4 验证

| 项 | 结果 |
|---|---|
| vitest 变化面（webStorage/opRecordingCapture/user/cache/useMenuFavorites/useRecentViews） | 112/112 |
| 守卫类（webStorage.guard/layoutSnapshot.guard/persistResult.guard/crossTabWiring.guard） | 35/35 |
| vitest 全量 | 见 `_b305_vitest_full` 落盘 |
| vue-tsc --noEmit | EXIT 0（首轮抓出 1 处 vitest 语法误用） |
| eslint（8 改动文件） | EXIT 0 |

## 5 改动面

- vue 8 文件：`utils/webStorage.ts`（removeByPrefix）、`plugins/cache.ts`（透传）、`composables/useSearchPersistence.ts`（clearAllSearchPersistence）、`utils/opRecordingCapture.ts`（resetCaptureForLogout）、`store/modules/user.ts`（清单扩展 + 导入）、三测试文件。
- axum 0 文件；根仓台账 + CHANGELOG + gitlink。
- 提交序：vue → 根仓。
