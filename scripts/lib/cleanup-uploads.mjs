/**
 * 上传残留清理核心逻辑（批六十六）——CLI 与 e2e 共用，避免子进程派生。
 *
 * 背景：e2e 的文件上传用例会在本地存储后端真实落盘且从不回收
 * （实测 `stepby-axum/uploads` 曾累积 1.3 GB / 1702 文件）。
 *
 * 安全边界（务必保留）：`uploads/` 根下除"上传件"外还混有**应用自有产物**
 * （`uploads/<tenant>/audit-archive/anchor_*.jsonl` = 审计链归档锚，属业务数据），
 * 故默认排除目录名包含 `audit-archive` 的路径。
 */

import fs from 'node:fs'
import path from 'node:path'

/** 默认排除的目录名（应用自有产物，非测试上传） */
export const DEFAULT_EXCLUDES = ['audit-archive']

/** 递归收集文件（[{p, size, mtimeMs}]） */
function walk(root, acc = []) {
  for (const name of fs.readdirSync(root)) {
    const p = path.join(root, name)
    let st
    try {
      st = fs.lstatSync(p)
    } catch {
      continue
    }
    if (st.isDirectory()) walk(p, acc)
    else if (st.isFile()) acc.push({ p, size: st.size, mtimeMs: st.mtimeMs })
  }
  return acc
}

/**
 * 计算待清理文件清单
 * @param {string} dir 上传根目录
 * @param {{since?:number,before?:number,olderThanMs?:number,excludes?:string[],limit?:number}} opts
 * @returns {{files:object[], matched:number, skipped:number, totalBytes:number}}
 */
export function planCleanup(dir, opts = {}) {
  const { since = null, before = null, olderThanMs = null, excludes = [], limit = 0 } = opts
  const allExcludes = [...DEFAULT_EXCLUDES, ...excludes]
  let all = []
  try {
    all = walk(dir)
  } catch {
    all = []
  }
  const isExcluded = (p) => {
    const parts = p.split('\\').join('/').split('/')
    return allExcludes.some((seg) => seg && parts.includes(seg))
  }
  const candidates = all.filter((f) => !isExcluded(f.p))
  const matched = candidates.filter(
    (f) =>
      (since === null || f.mtimeMs >= since) &&
      (before === null || f.mtimeMs < before) &&
      (olderThanMs === null || f.mtimeMs < olderThanMs)
  )
  const files = limit > 0 ? matched.slice(0, limit) : matched
  return {
    files,
    matched: matched.length,
    skipped: all.length - candidates.length,
    totalBytes: files.reduce((s, f) => s + f.size, 0)
  }
}

/**
 * 执行删除
 * @returns {{deleted:number, freedBytes:number, failures:object[]}}
 */
export function applyCleanup(targets, { pruneDirs = false, root = null } = {}) {
  let deleted = 0
  let freedBytes = 0
  const failures = []
  for (const f of targets) {
    try {
      fs.unlinkSync(f.p)
      deleted++
      freedBytes += f.size
    } catch (e) {
      failures.push({ p: f.p, err: String(e).slice(0, 100) })
    }
  }
  if (pruneDirs && root) {
    // 自底向上删除空目录（保留根目录）
    const dirs = []
    ;(function collect(d) {
      let names
      try {
        names = fs.readdirSync(d)
      } catch {
        return
      }
      for (const n of names) {
        const p = path.join(d, n)
        try {
          if (fs.statSync(p).isDirectory()) {
            collect(p)
            dirs.push(p)
          }
        } catch {
          /* ignore */
        }
      }
    })(root)
    for (const d of dirs) {
      try {
        if (fs.readdirSync(d).length === 0) fs.rmdirSync(d)
      } catch {
        /* ignore */
      }
    }
  }
  return { deleted, freedBytes, failures }
}

export const fmtMB = (b) => `${(b / 1048576).toFixed(2)} MB`
