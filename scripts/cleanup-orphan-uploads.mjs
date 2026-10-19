#!/usr/bin/env node
/**
 * 上传目录残留清理 CLI（批六十六）
 *
 * 背景：e2e 的文件上传用例（F25 头像 / F26 通用上传 / F29 文件页 等）会在本地存储后端
 * 落盘真实文件且从不回收 —— 实测 `stepby-axum/uploads` 曾累积 1.3 GB / 1702 文件
 * （`uploads/0/file/` 下 ~754 个 11 MB 测试 zip）。属"测试产生的系统数据不合理"的典型
 * 形态：磁盘无限增长，且与业务数据混放。
 *
 * 核心逻辑见 `scripts/lib/cleanup-uploads.mjs`（CLI 与 e2e 共用，避免子进程派生）。
 *
 * 用法：
 *   node scripts/cleanup-orphan-uploads.mjs                      # dry-run：窗口=全部
 *   node scripts/cleanup-orphan-uploads.mjs --since 2026-10-15T00:00:00Z --apply
 *   node scripts/cleanup-orphan-uploads.mjs --before 2026-10-12 --apply
 *   node scripts/cleanup-orphan-uploads.mjs --older-than-hours 24 --apply
 *   node scripts/cleanup-orphan-uploads.mjs --limit 50 --apply    # 分批（受限沙箱）
 *   node scripts/cleanup-orphan-uploads.mjs --prune-dirs --apply # 顺带删空目录
 *
 * ⚠️ 安全边界：默认排除 `audit-archive`（审计链归档锚 = 应用自有产物，见 lib 内注释）。
 *    可用 `--exclude <子串>` 追加排除项，`--exclude-none` 关闭默认排除（不推荐）。
 *
 * 退出码：0 = 正常（含 dry-run）；1 = 参数/环境错误。
 */
import path from 'node:path'
import process from 'node:process'
import fs from 'node:fs'
import { planCleanup, applyCleanup, fmtMB, DEFAULT_EXCLUDES } from './lib/cleanup-uploads.mjs'

const args = process.argv.slice(2)
const getArg = (name) => {
  const i = args.indexOf(name)
  return i >= 0 ? args[i + 1] : undefined
}
const has = (name) => args.includes(name)

const collectExcludes = () => {
  const out = []
  for (let i = 0; i < args.length; i++) {
    if (args[i] === '--exclude' && args[i + 1]) out.push(args[i + 1])
  }
  return out
}

const repoRoot = path.resolve(import.meta.dirname, '..')
const dir = path.resolve(getArg('--dir') || path.join(repoRoot, 'stepby-axum', 'uploads'))
const apply = has('--apply')
const pruneDirs = has('--prune-dirs')
const sinceRaw = getArg('--since')
const beforeRaw = getArg('--before')
const olderThanHours = getArg('--older-than-hours')
const limitRaw = getArg('--limit')

const excludes = has('--exclude-none') ? collectExcludes() : [...DEFAULT_EXCLUDES, ...collectExcludes()]
const limit = limitRaw === undefined ? 0 : Number(limitRaw)
if (!Number.isInteger(limit) || limit < 0) {
  console.error(`[cleanup-uploads] --limit 非法：${limitRaw}`)
  process.exit(1)
}

const parseDate = (raw, label) => {
  if (!raw) return null
  const t = Date.parse(raw)
  if (Number.isNaN(t)) {
    console.error(`[cleanup-uploads] ${label} 不是合法时间：${raw}`)
    process.exit(1)
  }
  return t
}
const since = parseDate(sinceRaw, '--since')
const before = parseDate(beforeRaw, '--before')
let olderThanMs = null
if (olderThanHours !== undefined) {
  const h = Number(olderThanHours)
  if (!Number.isFinite(h) || h < 0) {
    console.error(`[cleanup-uploads] --older-than-hours 非法：${olderThanHours}`)
    process.exit(1)
  }
  olderThanMs = Date.now() - h * 3600 * 1000
}

if (!fs.existsSync(dir) || !fs.statSync(dir).isDirectory()) {
  console.error(`[cleanup-uploads] 目录不存在：${dir}`)
  process.exit(1)
}

const plan = planCleanup(dir, { since, before, olderThanMs, excludes, limit })

console.log(`[cleanup-uploads] 根目录: ${dir}`)
console.log(
  `[cleanup-uploads] 窗口: since=${sinceRaw || '-'} before=${beforeRaw || '-'} older-than-hours=${olderThanHours ?? '-'} limit=${limit || '不限'}`
)
console.log(`[cleanup-uploads] 排除目录: ${excludes.join(', ') || '(无)'}（预跳过 ${plan.skipped} 个文件）`)
console.log(
  `[cleanup-uploads] 命中 ${plan.matched} 个，本次处理 ${plan.files.length} 个，合计 ${fmtMB(plan.totalBytes)}（模式：${apply ? 'APPLY' : 'DRY-RUN'}）`
)
if (!apply) {
  console.log('[cleanup-uploads] dry-run 结束。确认无误后加 --apply 执行。')
  process.exit(0)
}
if (plan.files.length === 0) {
  console.log('[cleanup-uploads] 无可删除对象。')
  process.exit(0)
}

const r = applyCleanup(plan.files, { pruneDirs, root: dir })
console.log(`[cleanup-uploads] 已删除 ${r.deleted} 个文件，释放 ${fmtMB(r.freedBytes)}`)
if (r.failures.length) console.warn(`[cleanup-uploads] 失败 ${r.failures.length} 个：${r.failures[0].p}`)
