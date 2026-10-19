//! 第56轮：工作台子表（widgets / 布局版本）的生命周期清理。
//!
//! # 缺陷背景（真实"有增长无清理"泄漏）
//!
//! `auto_dashboards` 的删除是**软删**（`delete_dashboard` 置 `is_deleted=1`），而两张子表
//! （`auto_dashboard_widgets`、`auto_dashboard_layout_versions`）既无 FK 级联、也无任何
//! 按父状态清理的路径，`dashboard_id` 只是普通 INTEGER 列：
//!
//! - 子表的读取端点全部经 `require_dashboard_ownership`（过滤 `is_deleted=0`），
//!   因此父行一旦软删，其子行**在 API 上永久不可达**，但**永远留在库里**；
//! - 布局版本更是"每次保存布局都插一行"的高频写路径（`save_layout_version` 被
//!   `update_layout` / `replace_widgets` / `rollback_version` 调用），一个被反复编辑后再删除的
//!   工作台可留下几十条不可达审计快照；
//! - 历史版本代码曾物理删除父行 ⇒ 库里还存在"父行整条不存在"的子行。
//!
//! 实测（`e2e_work/automation_center.db`，第54轮收尾盘点）：`auto_dashboard_widgets` 518 行中
//! 471 行的父工作台已软删或不存在。生产环境同等路径 ⇒ 删除工作台成为纯粹的存储放大器。
//!
//! # 本模块提供的两级治理（与第24轮 pipeline step 孤儿日志同构）
//!
//! 1. [`delete_dashboard_children`]：**写路径就地清理**，`delete_dashboard` 在同一事务内
//!    随软删除一并清掉子行（确定性与用户动作同步，不受清理周期影响）；
//! 2. [`purge_orphan_dashboard_children`]：**保留清理兜底**，回收"父已软删或父不存在"的子行，
//!    覆盖就地清理上线前的历史遗留，以及任何绕过写路径产生的残余（升级旧库自愈）。
//!
//! 判据用 `dashboard_id NOT IN (SELECT id FROM auto_dashboards WHERE is_deleted = 0)`：
//! 子查询列是父表主键（非空、唯一），`NOT IN` 无 NULL 吞噬风险；两张子表的 `dashboard_id`
//! 自身为 NOT NULL，故该条件恰好圈定"不可达子行"，live 工作台的子行绝不会被误删
//! （见 `tests/dashboard_retention.rs` 的反向断言）。

use sea_orm::{ColumnTrait, ConnectionTrait, DbErr, EntityTrait, QueryFilter};

use crate::automation_entities::{dashboard_layout_version, dashboard_widget};

/// 一次子表清理的删除行数（两表分列，便于日志与断言精确到表）。
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct ChildPurge {
    /// `auto_dashboard_widgets` 删除行数
    pub widgets: u64,
    /// `auto_dashboard_layout_versions` 删除行数
    pub layout_versions: u64,
}

impl ChildPurge {
    /// 两表删除行数之和（用于"是否有清理动作"的判定）。
    pub fn total(&self) -> u64 {
        self.widgets + self.layout_versions
    }
}

/// 写路径就地清理：删除指定工作台的全部 widget 与布局版本行。
///
/// 由 `delete_dashboard` 在其软删除事务内调用（`C` 传 `&DatabaseTransaction`），
/// 因此"父行置为已删"与"子行清掉"是原子的：不存在父已删而子尚存的中间态。
pub async fn delete_dashboard_children<C: ConnectionTrait>(
    db: &C,
    dashboard_id: i32,
) -> Result<ChildPurge, DbErr> {
    let widgets = dashboard_widget::Entity::delete_many()
        .filter(dashboard_widget::Column::DashboardId.eq(dashboard_id))
        .exec(db)
        .await?
        .rows_affected;
    let layout_versions = dashboard_layout_version::Entity::delete_many()
        .filter(dashboard_layout_version::Column::DashboardId.eq(dashboard_id))
        .exec(db)
        .await?
        .rows_affected;
    Ok(ChildPurge {
        widgets,
        layout_versions,
    })
}

/// 保留清理兜底：回收"父工作台已软删或父工作台整行不存在"的子行。
///
/// 表驱动（两张子表同构判据），裸 SQL 走标准 `NOT IN`（子查询列为主键，非空 ⇒ 语义安全）。
/// 无时间窗口：这类行按定义已不可达（读取端点一律过滤 `is_deleted=0`），留存只有成本没有收益；
/// 就地清理（[`delete_dashboard_children`]）在同一个事务里写子行/删子行，
/// 不存在"父未提交而子先可见"的窗口，故兜底扫描不会与新建工作台并发写互相踩踏。
pub async fn purge_orphan_dashboard_children<C: ConnectionTrait>(
    db: &C,
) -> Result<ChildPurge, DbErr> {
    const LIVE_PARENT_SUBQUERY: &str = "SELECT id FROM auto_dashboards WHERE is_deleted = 0";
    let mut out = ChildPurge::default();
    for (table, count) in [
        ("auto_dashboard_widgets", &mut out.widgets),
        ("auto_dashboard_layout_versions", &mut out.layout_versions),
    ] {
        let sql = format!("DELETE FROM {table} WHERE dashboard_id NOT IN ({LIVE_PARENT_SUBQUERY})");
        *count = db.execute_unprepared(&sql).await?.rows_affected();
    }
    Ok(out)
}
