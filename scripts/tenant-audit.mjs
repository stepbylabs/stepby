#!/usr/bin/env node
/**
 * 多租户隔离审计器（流式扫描，候选问题采集）
 * ---------------------------------------------------------------
 * 目的：把"多租户隔离是否漏接"从人工抽查变成可重复、可增量、可门禁的自动扫描。
 *
 * 设计约束（与用户确认）：
 *   1. 流式逐文件读取 + 增量追加写产物，不把整仓读进内存；
 *   2. mtime+size 游标支持断点续扫（--full 强制全扫）；
 *   3. 输出"候选"而非"定论"——每条候选都必须回代码人工复核后才可写入文档；
 *   4. 白名单 tenant-audit-allow.json 显式记录"平台级共享/有意为之"的接受理由。
 *
 * 用法：
 *   node scripts/tenant-audit.mjs                # 增量扫描（跳过未变更文件；只写 .incremental 产物）
 *   node scripts/tenant-audit.mjs --full         # 全量扫描（唯一能产生/更新 CI 基线的模式）
 *   node scripts/tenant-audit.mjs --changed      # 仅扫 git 工作区变更文件（本地 PR 预检）
 *   node scripts/tenant-audit.mjs --full --gate  # CI 门禁：全量扫描 + 与 HEAD 基线差集比对，新增候选退出码 1
 *   node scripts/tenant-audit.mjs --selftest     # 判据双向自检（SYNTH_OK）
 *   node scripts/tenant-audit.mjs --matrix       # 生成"表 × 过滤接入矩阵"报告（不参与门禁）
 *   node scripts/tenant-audit.mjs --rule=R1,R4   # 只跑指定规则
 *
 * 产物：
 *   docs/optimization/tenant-audit-report.md   人读报告（**仅 --full 重写**）
 *   docs/optimization/tenant-audit.json        CI 机读基线（**仅 --full 重写**，含 `full: true` 标记）
 *   docs/optimization/tenant-audit.incremental.{md,json}  增量局部产物（不参与门禁，已 gitignore）
 *   scripts/.tenant-audit-cursor.json          断点游标
 *
 * 门禁纪律（b74 固化，违反即假绿）：
 *   `--gate` 必须与 `--full` 同用，且 HEAD 基线必须带 `full: true`——两者缺一律硬失败。
 *   实证：基线停在 2026-09-28，其后各批按增量口径跑（0 扫描文件 ⇒ R1/R2/R9 天然 0 候选），
 *   台账据此记"PASS（基线键 0 → 0）"，实际积压 30 条候选；同时 R4 因迁移/兜底文件路径腐化
 *   已连续数周"读不到输入"，只产一条固定 high 候选被基线消化——**双源一致性从未真跑过**。
 *
 * 规则：
 *   R1 查询过滤可达性：租户表 `Xxx::find()` 所在函数内是否有 tenant 过滤
 *   R2 写路径归属：租户表 ActiveModel 落库是否 Set(tenant_id)
 *   R3 Redis key 命名空间：租户相关前缀是否带 tid
 *   R4 迁移 ↔ AppInitializer::ensure_* 双源一致性
 *   R5 唯一域是否含 tenant_id（实体 #[sea_orm(unique)] / 迁移 CREATE UNIQUE INDEX）
 *   R6 前端租户感知普查（信息级）
 *   R7 会话/令牌结构体是否携带租户标识（online session 等非 DB 域）
 *   R8 Phase 3 就绪度断言（§27 五项决策 + 提权/门禁断言 ↔ 代码现状）
 *   R9 白名单函数的**调用点**复核锁：白名单按函数级豁免 R1（key = file::fn），会让这些
 *      函数永久免检 ⇒ 本规则枚举其全部调用点，凡调用方函数体内无 tenant 证据者产出 low
 *      候选（键含调用方 file::fn，故"新增调用点 = 新键"会被 CI 基线差集拦下）；
 *      已复核接受的调用点登记在 allowlist 的 `callSites`。
 */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(HERE, '..')
const BACKEND = path.join(ROOT, 'stepby-axum')
const FRONTEND = path.join(ROOT, 'stepby-vue')
const DOCS = path.join(ROOT, 'docs', 'optimization')

const REPORT_MD = path.join(DOCS, 'tenant-audit-report.md')
const REPORT_JSON = path.join(DOCS, 'tenant-audit.json')
// 增量跑的局部产物（不参与门禁、不覆盖权威基线，已 .gitignore）
const INCREMENTAL_MD = path.join(DOCS, 'tenant-audit.incremental.md')
const INCREMENTAL_JSON = path.join(DOCS, 'tenant-audit.incremental.json')
const CURSOR = path.join(HERE, '.tenant-audit-cursor.json')
const ALLOW = path.join(HERE, 'tenant-audit-allow.json')

const MIGRATION_PHASE2_NAME = 'm20260925_000001_multitenant_phase2.rs'
/** 迁移文件按目录约定解析，并允许在 `migration/` 子树内兜底搜索。
 *  实证教训：迁移曾从 `migration/src/` 迁到 `migration/src/migrations/`，硬编码单一路径
 *  **静默失配**了 3 周——R4 只会产一条"无法读取"的高候选，被基线消化成固定噪声，
 *  双源一致性校验实际上一次都没跑。输入缺失必须**响亮失败**，不得降级成候选。 */
function resolveMigration(name) {
  const direct = path.join(BACKEND, 'migration', 'src', name)
  if (fs.existsSync(direct)) return direct
  const stack = [path.join(BACKEND, 'migration')]
  while (stack.length) {
    const dir = stack.pop()
    let entries
    try { entries = fs.readdirSync(dir, { withFileTypes: true }) } catch { continue }
    for (const e of entries) {
      const p = path.join(dir, e.name)
      if (e.isDirectory()) stack.push(p)
      else if (e.name === name) return p
    }
  }
  return null
}
const ENTITY_DIR = path.join(BACKEND, 'src', 'entity')

// 已知"租户相关"的 Redis key 前缀（需要人工判定是否应带 tid）
const TENANT_RELEVANT_KEY_PREFIXES = [
  'online', 'blacklist', 'config', 'sso', 'captcha', 'login_fail',
  'user_pref', 'dict', 'msg', 'report', 'web_hook', 'job', 'notice',
  'ratelimit', 'rate_limit', 'frontend_error', 'oper_log', 'backup',
  'task', 'pat', 'scim', 'dashboard', 'notify',
]

// 租户过滤"已接"的证据 token（出现在同一函数体内即认为已接）
// 含"经 helper 间接接入"的形态：ensure_tenant_access / resolve_user_tenant 等
const TENANT_FILTER_TOKENS =
  /TenantId|tenant_id|tenant_scope|tenant_allowed|operator_tid|\btid\b|ensure_tenant_access|ensure_tenant_active|resolve_user_tenant/

const args = process.argv.slice(2)
const flag = (name) => args.includes(`--${name}`)
const opt = (name) => {
  const hit = args.find((a) => a.startsWith(`--${name}=`))
  return hit ? hit.slice(name.length + 3) : null
}
const FULL = flag('full')
const CHANGED = flag('changed')
const GATE = flag('gate')
const MATRIX = flag('matrix')
const ONLY_RULES = (opt('rule') || '').split(',').map((s) => s.trim()).filter(Boolean)

const findings = []
const redisKeyAgg = new Map()
/** 函数索引：用于 R1 "调用链上游是否有 tenant 过滤" 的二跳可达性判定 */
const fnIndex = []
let scannedFiles = 0
let skippedFiles = 0

// ---------------------------------------------------------------- 工具函数

function readText(p) {
  try { return fs.readFileSync(p, 'utf8') } catch { return null }
}

/**
 * 增量游标的"是否跳过 / 是否推进"决定（b185，纯函数供 selftest 双向钉住）。
 *
 * 关键不变量：**只有扫描成功（code !== null）才允许推进游标**。旧实现无条件先写
 * nextCursor，读失败时 continue 会把该文件永久标成"已审"⇒ 静默漏审（fail-open）。
 * 返回 { skip, advance }：skip=本轮是否跳过扫描，advance=本轮是否把 sig 写入游标。
 *
 * 【b185 修正】advance 必须 = (code !== null)，与 skip 正交：
 * - 未变化且可读（skip=true）：仍要 advance=true 保留游标条目。nextCursor 每轮**整体重建**，
 *   skip 时若 advance=false，该文件就不再出现在新游标里 ⇒ 下轮无法再判定"未变化"⇒ 游标逐轮
 *   塌缩成只剩变更文件（实测 567→1），增量退化为近乎全扫，且 skippedFiles 归零会误触发
 *   annotateCallers/ruleAllowlistedCallSites 全量副产物。
 * - 读失败（code=null）：skip=false 且 advance=false ⇒ 不登记，下轮自然重试（fail-closed）。
 */
function cursorDecision(cursorSig, sig, code, full, changed) {
  const unchanged = !full && !changed && cursorSig === sig
  // 读失败的文件即使 sig 与游标相同也必须重试：游标本不该为它推进过；这里显式不跳过，
  // 让"读不出来"永远走不到"当未变化跳过"的分支（双保险）。
  const skip = unchanged && code !== null
  // 推进与跳过正交：凡成功读到（含被跳过的未变化文件）都登记 sig；仅读失败不登记。
  const advance = code !== null
  return { skip, advance }
}

function rel(p) { return path.relative(ROOT, p).replace(/\\/g, '/') }

/** Markdown 表格单元格归一：折叠换行/连续空白 + 转义字面竖线。
 *  R8 的证据取自 Rust 函数签名，签名本身跨多行；不折叠就会把整段签名写进一个单元格，
 *  渲染时撑破列（scripts/md_table_guard.py 判红）。 */
function mdCell(v) {
  return String(v ?? '').replace(/\|/g, '\\|').replace(/\s*\n\s*/g, ' ').replace(/[ \t]{2,}/g, ' ').trim()
}

/** b188：目录读失败的集合——"读不出来"不得折叠成"这棵子树没有缺陷"。 */
const WALK_ERRORS = []

/**
 * b188：采集面完整性闸（fail-closed）。目录读失败 ⇒ 本轮没扫全，**任何模式**下都不得
 * 落盘：既不能拿残缺结果与基线比对判绿，更不能让残缺结果覆盖掉好基线（否则下一轮把
 * 残缺基线当权威 ⇒ 结构性假绿）。旧实现只把检查放在 gateAgainstBaseline 里，而
 * writeReports 在其之前已写盘 ⇒ 残缺结果照样覆盖基线。必须先于所有写入调用。
 * 返回摘要字符串（空 = 完整），把"是否有问题"与"如何退出"分开，便于 selftest 双向。
 */
function walkErrorSummary() {
  if (WALK_ERRORS.length === 0) return null
  return `${WALK_ERRORS.length} 个目录读失败（本轮采集面不完整，不是"没有缺陷"）：\n` +
    WALK_ERRORS.slice(0, 20).map((e) => `  - ${e}`).join('\n')
}

function assertScanComplete(where) {
  const summary = walkErrorSummary()
  if (summary) {
    console.error(`[${where}] FAIL：${summary}`)
    process.exit(1)
  }
}

function walk(dir, exts, out = []) {
  let entries
  try {
    entries = fs.readdirSync(dir, { withFileTypes: true })
  } catch (e) {
    // fail-closed：目录读失败（权限/坏链接/扫描期被删）时整棵子树的文件静默从采集面消失，
    // 若照常出报告就是"没扫到被读成没有缺陷"（b185 只修了文件级游标，没修目录级）。
    WALK_ERRORS.push(`${dir}: ${e?.code || e?.message || 'readdir failed'}`)
    return out
  }
  for (const e of entries) {
    const p = path.join(dir, e.name)
    if (e.isDirectory()) {
      if (e.name === 'node_modules' || e.name === 'target' || e.name === 'dist') continue
      walk(p, exts, out)
    } else if (exts.some((x) => e.name.endsWith(x))) {
      out.push(p)
    }
  }
  return out
}

function add(rule, severity, file, line, symbol, evidence, extra = {}) {
  findings.push({
    rule, severity,
    file: typeof file === 'string' && file.startsWith(ROOT) ? rel(file) : file,
    line, symbol, evidence, ...extra,
  })
}

/** 检测函数（含签名跨行）的起止行与函数体；用于"函数级"规则。 */
function extractFunctions(code) {
  const lines = code.split('\n')
  const fns = []
  const sigRe = /^\s*(?:pub(?:\s*\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)/
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(sigRe)
    if (!m) continue
    // 签名可能跨行：向下找 `{`
    let j = i, braceLine = -1
    for (; j < Math.min(lines.length, i + 30); j++) {
      if (lines[j].includes('{')) { braceLine = j; break }
      if (lines[j].includes(';')) break // trait 声明/无体
    }
    if (braceLine < 0) continue
    // 花括号配平（去掉字符串字面量干扰的粗略处理）
    let depth = 0, endLine = -1, started = false
    for (let k = braceLine; k < lines.length; k++) {
      const s = lines[k].replace(/"(?:[^"\\]|\\.)*"/g, '""')
      for (const ch of s) {
        if (ch === '{') { depth++; started = true }
        else if (ch === '}') { depth-- }
      }
      if (started && depth <= 0) { endLine = k; break }
    }
    if (endLine < 0) endLine = lines.length - 1
    fns.push({
      name: m[1], startLine: i + 1, endLine: endLine + 1,
      body: lines.slice(i, endLine + 1).join('\n'),
    })
    i = endLine
  }
  return fns
}

/** 去掉 `#[cfg(test)]` 之后的内容，避免测试代码产生噪音候选。
 *
 * 刀口**只能落在代码上**（本仓 Rust 侧同一课见 `src/common/prod_scan.rs::cut_at_test_attr`，
 * 台账 b82 §13）：原先这里是一句 `code.indexOf('#[cfg(test)]')`——在整份原文上找第一个字面量，
 * 于是一行模块文档 `//! …\`#[cfg(test)]\` 用例…` 就把该文件那行之后的**生产码**从全部规则的
 * 采集面里删干净，而 R5 唯一域、R1 查询可达性都吃这个函数。实测这类注释在本仓不是假设：
 * `src/common/outbound_client.rs`、`src/common/mod.rs`、`src/common/i18n.rs`、
 * `src/handler/api_contract_guard.rs` 的注释里都写着这个字面量。
 *
 * 取"逐字符等于 `#[cfg(test)]`"的**属性行**作为截断点，方向刻意是"宁可多算生产码"：
 * `#[cfg(all(test, feature = "x"))]`、`#[cfg(not(test))]` 与无属性的 `mod tests;` 都不截
 * ——把真生产文件静默剔出采集面是假绿方向，多要求一次人工复核不是。 */
function stripTests(code) {
  const lines = code.split('\n')
  // b217 S1：旧实现 `lines.slice(0, 第一个属性行)` 对**块形** `#[cfg(test)] mod X { … }`
  // 正确（整块是测试码），但把**声明形** `#[cfg(test)] mod X;` 之后的生产码整段砍掉——
  // 与 prod_face.prod_spans 修过的是同一族缺陷（b89）。声明形只排"属性行 + 声明行"两行。
  //
  // 为什么块形仍砍到文件末尾、不做花括号配平：本仓测试模块内的字符串/字符字面量
  // 含 `{`/`}`（实测 api_contract_guard.rs 的花括号配平在 139 行就提前归零，而模块
  // 到文件末才闭合），提前闭合会把**测试模块内的函数**漏进采集面 ⇒ 误报。块形砍到
  // EOF 是"宁可多排测试码"的安全方向（测试样本本就不该进采集面），不动这个语义。
  // b218 P1：属性后必须是 `mod NAME` 才算测试域（与 prod_face._TEST_MOD_DECL 同源）。
  // 函数/方法形属性（#[cfg(test)] fn / pub(crate) fn / impl 内 fn）的块几行后闭合，
  // 其后是生产码——旧实现把它当测试模块块砍到 EOF，实测 permission.rs 丢 1643 行、
  // crypto.rs 丢 576 行、breaker.rs 丢 319 行生产码（R1/R2/R5/R8 采集面假绿）。
  const MOD_DECL = /^(?:pub(?:\([^)]*\))?\s+)?mod\s+[A-Za-z_][\w]*\s*[{;]/
  const out = lines.slice()
  const cut = new Array(lines.length).fill(false)
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() !== '#[cfg(test)]') continue
    // 从属性行往后找第一个非注释/非空行
    let j = i + 1
    for (; j < lines.length; j++) {
      const t = lines[j].trim()
      if (!t || t.startsWith('//') || t.startsWith('#')) continue // 跳过空/注释/其它属性
      break
    }
    if (j >= lines.length) { cut[i] = true; continue }
    const t = lines[j].trim()
    if (!MOD_DECL.test(t)) {
      // 函数/方法形（或其它非 mod）：只砍属性行本身，其余全部保留（含函数体，方向=多算）。
      cut[i] = true
      continue
    }
    if (t.endsWith(';')) {
      // 声明形 mod NAME;：砍属性行 + 声明行两行
      cut[i] = true
      cut[j] = true
      continue
    }
    // 块形 mod NAME {：砍到该模块花括号配平闭合处。
    // 配平必须用**剥注释+字符串**的代码视图：文档注释里的 `{`/`}`（本仓大量存在）和
    // 字符串字面量里的花括号若计入深度，会让模块在中间某行"假闭合"，把模块内的测试
    // 函数漏进采集面（实测 api_contract_guard.rs 用原文配平在 140 行假闭合，真到 EOF）。
    // 到 EOF 仍未闭合（depth>0）⇒ 砍到 EOF（安全方向：测试模块本就不该进采集面）。
    cut[i] = true
    let depth = 0
    for (let k = j; k < lines.length; k++) {
      // 先抹字符串/字符字面量，再抹 // 行注释（顺序不能反：// 可能在字符串里）
      let view = lines[k].replace(/"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'/g, '""')
      const slash = view.indexOf('//')
      if (slash >= 0) view = view.slice(0, slash)
      for (const ch of view) {
        if (ch === '{') depth++
        else if (ch === '}') depth--
      }
      cut[k] = true
      if (depth <= 0 && k > j) break
    }
  }
  return out.filter((_, idx) => !cut[idx]).join('\n')
}

// ---------------------------------------------------------------- 载入白名单

let allow = {
  queries: [], writes: [], redisKeys: [], uniques: [], roleKeyAdmin: [],
  callSites: [], notes: [],
}
if (fs.existsSync(ALLOW)) {
  // b421：白名单是**判据源**，解析失败不得降级成"按空处理"。
  //
  // 立案（b420 实测）：给 `_doc` 说明里写了 ASCII 双引号 ⇒ 整表 JSON 解析失败 ⇒
  // 旧实现打印一行 `[warn]` 后按空表继续 ⇒ 每条已登记豁免都重新变成"候选"，
  // 一次报出 142 条（其中 133 条是"新增"）。那天只是**碰巧**因为数字离谱才被看出来：
  // 失败方向虽然是"变红不是变绿"，但**归因是错的**——它把"判据源坏了"报成
  // "代码里冒出 133 条新缺陷"，运维会去逐个排查根本不存在的缺陷。
  //
  // 与 `baselineVerdict` 的 UNRUN 同一条口径：判据源缺失/损坏 ⇒ 本轮**不作数**（EXIT 2），
  // 与"扫出问题"（EXIT 1）必须用退出码分开，否则 CI 侧无法区分"要修代码"还是"要修白名单"。
  try {
    allow = { ...allow, ...JSON.parse(fs.readFileSync(ALLOW, 'utf8')) }
  } catch (e) {
    console.error('[gate] UNRUN：白名单解析失败 ⇒ 判据源损坏，本轮不作数（EXIT 2）。')
    console.error(`  文件：${ALLOW}`)
    console.error(`  原因：${e.message}`)
    console.error('  处置：修好 JSON（常见坑：说明文字里用了 ASCII 双引号，请改用中文引号')
    console.error('        或 \\u0022 转义），再重跑 `node scripts/tenant-audit.mjs --full --gate`。')
    process.exit(2)
  }
}
const allowSet = (kind) => new Set(allow[kind] || [])

/**
 * R10（b341）：白名单的**活性**——键指向的代码符号若已不存在，这条登记就是永久假绿后门：
 * 将来有人重新引入同名函数（如把 `find_active_by_ids_conn` 又改回单数版）会被静默豁免，
 * R1 永不报。对照 `config_parity_scan.py` 的 `unused` 判据。
 *
 * 四组同族键一并判（b341 横向检索：只判 queries/writes 时 callSites 已实测腐化 1 条）：
 *   queries / writes        `file::fn`
 *   callSites               `<calleeFile>::<calleeFn> => <callerFile>::<callerFn>`（两侧都判）
 *   uniques                 `表名.字段名` / `表名.(sql)`
 * redisKeys 是字符串前缀（无符号可判）、roleKeyAdmin 是文件路径（判存在性），形态不同故不入本闸。
 *
 * 纯函数（sourceOf / tableFields 可注入）：真树传"读文件/实体表字段"，selftest 传合成数据，
 * 同一判据不写两遍。格式例外：`_doc` 说明行、`dual:表名`（dual-source 键）不落到 `file::fn`。
 */
function staleFnRef(ref, sourceOf, allowPseudo = false) {
  const sep = ref.indexOf('::')
  if (sep < 0) return null
  const file = ref.slice(0, sep)
  const fn = ref.slice(sep + 2)
  if (!fn) return null
  const src = sourceOf(file)
  if (src === null) return '文件不存在'
  // `file::hardcoded0` 是 R2b 生成的**文件级伪键**（脚本里 add('R2',...) 的 symbol），
  // 不是真函数名——writes 分组必须允许它，但仍要检查文件存在（文件也没了就是真腐化）。
  if (allowPseudo && fn === 'hardcoded0') return null
  // 判据必须看**代码**而非注释：注释里 `// fn ghost_conn(` 会喂饱全文正则让腐化键
  // 假绿（b138/b280「注释也在采集面里」同族）。轻量状态机剥 // 与 /* */，行尾注释
  // 只砍该行后半段（函数声明本身仍在代码里，不影响真键）。
  const code = src.replace(/\/\*[\s\S]*?\*\//g, '').split('\n').map((ln) => {
    const i = ln.indexOf('//')
    return i < 0 ? ln : ln.slice(0, i)
  }).join('\n')
  if (!new RegExp(`\\bfn\\s+${fn.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\s*(?:<|\\()`).test(code)) {
    return '函数不存在'
  }
  return null
}

function allowLivenessViolations(queries, sourceOf, allowPseudo = false) {
  const stale = []
  for (const key of queries || []) {
    if (key.startsWith('_doc') || key.startsWith('dual:')) continue
    const why = staleFnRef(key, sourceOf, allowPseudo)
    if (why) stale.push({ key, why })
  }
  return stale
}

/** callSites：`callee => caller` 两侧都必须指向真实函数。 */
function callSiteLivenessViolations(keys, sourceOf) {
  const stale = []
  for (const key of keys || []) {
    if (key.startsWith('_doc')) continue
    const parts = key.split(' => ')
    if (parts.length !== 2) { stale.push({ key, why: '格式不是 "callee => caller"' }); continue }
    let why = null
    for (const side of parts) {
      why = staleFnRef(side.trim(), sourceOf)
      if (why) break
    }
    if (why) stale.push({ key, why })
  }
  return stale
}

/** uniques：`表名.字段名` 或 `表名.(sql)`；表名必须存在于实体集合，字段名（非 (sql)）必须存在于该表实体。
 *
 * fail-closed：实体目录缺失（CI 未 checkout stepby-axum）时 `tableFields` 为空 ⇒ 全部键报
 * "表无实体"。这是**有意**的方向——把"采集面没挂上"从静默假绿翻成红，与 `cfgstruct` 判
 * "判据源缺失即 FATAL" 同口径（不得把"没扫到"读成"没问题"）。 */
function uniqueLivenessViolations(keys, tableFields) {
  const stale = []
  for (const key of keys || []) {
    if (key.startsWith('_doc')) continue
    const i = key.indexOf('.')
    if (i < 0) { stale.push({ key, why: '格式不是 "表名.字段名"' }); continue }
    const table = key.slice(0, i)
    const field = key.slice(i + 1)
    if (!tableFields.has(table)) { stale.push({ key, why: `表 ${table} 无实体` }); continue }
    if (field !== '(sql)' && !tableFields.get(table).has(field)) {
      stale.push({ key, why: `表 ${table} 无字段 ${field}` })
    }
  }
  return stale
}

// ---------------------------------------------------------------- 实体/表元数据

/** module 名 → { table, hasTenant, file } ；同时收集实体唯一约束 */
function loadEntities() {
  const modules = new Map()
  const uniqueFields = []
  if (!fs.existsSync(ENTITY_DIR)) return { modules, uniqueFields }
  for (const f of walk(ENTITY_DIR, ['.rs'])) {
    const code = readText(f)
    if (!code) continue
    const modName = path.basename(f, '.rs')
    const tm = code.match(/#\[sea_orm\(table_name\s*=\s*"([^"]+)"\)\]/)
    const table = tm ? tm[1] : modName
    const hasTenant = /pub\s+tenant_id\s*:\s*i64/.test(code)
    // 字段名集合供 R10 判 `uniques` 白名单活性（表名.字段名 里字段是否还在）。
    const fields = new Set([...code.matchAll(/^\s*pub\s+(\w+)\s*:/gm)].map((x) => x[1]))
    modules.set(modName, { table, hasTenant, file: f, fields })
    if (!hasTenant) continue
    // 带 #[sea_orm(unique)] 的非 tenant_id 字段 → R5 候选
    const lines = code.split('\n')
    for (let i = 0; i < lines.length; i++) {
      if (!/#\[sea_orm\([^)]*unique[^)]*\)\]/.test(lines[i])) continue
      for (let k = i + 1; k < Math.min(lines.length, i + 4); k++) {
        const fm = lines[k].match(/pub\s+(\w+)\s*:/)
        if (fm) {
          if (fm[1] !== 'tenant_id') {
            uniqueFields.push({ file: f, line: k + 1, module: modName, table, field: fm[1] })
          }
          break
        }
      }
    }
  }
  return { modules, uniqueFields }
}

/** 解析某文件里 `use crate::entity::<mod>::{...}` 的别名映射：alias → module */
function loadAliases(code) {
  const aliases = new Map()
  const re = /use\s+crate::entity::(\w+)\s*::\s*\{([\s\S]*?)\}\s*;/g
  let m
  while ((m = re.exec(code))) {
    const mod = m[1]
    for (const part of m[2].split(',')) {
      const am = part.match(/\b(\w+)\s+as\s+(\w+)/)
      if (am) aliases.set(am[2], mod)
    }
    aliases.set(mod, mod)
  }
  const re2 = /use\s+crate::entity::(\w+)\s*;/g
  while ((m = re2.exec(code))) aliases.set(m[1], m[1])
  return aliases
}

const { modules: ENTITY_MODULES, uniqueFields: ENTITY_UNIQUE_FIELDS } = loadEntities()
const TENANT_TABLES = new Set(
  [...ENTITY_MODULES.values()].filter((v) => v.hasTenant).map((v) => v.table)
)
/** 表名 → 字段名集（R10 uniques 活性判据的采集面；同表多 module 时并集，不后写覆盖前写）。 */
const TABLE_FIELDS = new Map()
for (const v of ENTITY_MODULES.values()) {
  const s = TABLE_FIELDS.get(v.table) || new Set()
  for (const f of v.fields) s.add(f)
  TABLE_FIELDS.set(v.table, s)
}

function tableOf(ident, aliases, code) {
  // 1) 别名表命中
  if (aliases.has(ident)) return ENTITY_MODULES.get(aliases.get(ident))?.table || null
  // 2) 直接用 module 名（use crate::entity::sys_role; → sys_role::Entity::find()）
  if (ENTITY_MODULES.has(ident)) return ENTITY_MODULES.get(ident).table
  // 3) 全限定路径 crate::entity::sys_role::Entity::find()
  const m = code.match(new RegExp(`crate::entity::(\\w+)::(?:Entity\\s*::\\s*)?${ident}\\b`))
  if (m && ENTITY_MODULES.has(m[1])) return ENTITY_MODULES.get(m[1]).table
  return null
}

// ---------------------------------------------------------------- 调用链索引

/** 文件内引用的 crate 子模块，**带命名空间限定**（`repository:sys_role` / `entity:sys_oauth_user`）。
 *  供 R9 消解"同名函数跨模块误配"：此前只记裸 module 名，于是
 *  `use crate::entity::sys_oauth_user::{Column, Entity}`（仅用于 delete_many 的实体导入）
 *  会让**整文件**每个函数都成为 `repository/sys_oauth_user.rs::find_by_user_id` 的"调用方"
 *  ——b74 实测 9 条 R9 候选里 8 条由此产生。命名空间不区分 = 判据形同虚设。
 *  同时支持 `use crate::repository::{a, b};` 的花括号分组形态（旧正则漏记 ⇒ 真调用方反而看不见）。 */
function referencedModules(code) {
  const mods = new Set()
  for (const m of code.matchAll(/\bcrate::(repository|service|entity|common|utils)::(\w+)/g)) {
    mods.add(`${m[1]}:${m[2]}`)
  }
  for (const m of code.matchAll(/\bcrate::(repository|service|entity|common|utils)::\{([^}]*)\}/g)) {
    for (const seg of m[2].split(',')) {
      const name = seg.trim().split('::')[0].trim()
      if (/^\w+$/.test(name)) mods.add(`${m[1]}:${name}`)
    }
  }
  return [...mods]
}

/** 被调文件所属命名空间（`src/repository/x.rs` → `repository:x`） */
function calleeNamespace(fileKey) {
  const dir = String(fileKey).split('/').slice(-2, -1)[0] || ''
  const stem = String(fileKey).split('/').pop().replace(/\.rs$/, '')
  return `${dir}:${stem}`
}

/** 建立函数索引（仅元数据：文件/函数名/是否有 tenant 维度/调用了哪些标识符/引用了哪些模块） */
function indexFunctions(code, file) {
  const body = stripTests(code)
  const layer = /\/(repository)\//.test(rel(file)) ? 'repository'
    : /\/(service)\//.test(rel(file)) ? 'service'
      : /\/(handler)\//.test(rel(file)) ? 'handler' : 'other'
  const modules = referencedModules(body)
  for (const fn of extractFunctions(body)) {
    const calls = new Set()
    const callSites = []
    for (const m of fn.body.matchAll(/\b([A-Za-z_]\w*)\s*\(/g)) {
      calls.add(m[1])
      // 记录直接点调用的接收者（`menu_repo.find_x(` → `menu_repo`），供 R9 区分
      // “真正调用该仓储”与“同文件引用了另一个仓储模块导致的同名方法误配”。
      const before = fn.body.slice(0, m.index)
      const recv = before.match(/([A-Za-z_]\w*)\s*\.\s*$/)
      callSites.push({ name: m[1], receiver: recv ? recv[1] : '' })
    }
    fnIndex.push({
      file: rel(file), name: fn.name, startLine: fn.startLine, layer,
      hasTenant: TENANT_FILTER_TOKENS.test(fn.body), calls: [...calls], callSites, modules,
    })
  }
}

/** R9 精度：接收者 `xxx_repo` 明确指向另一个已知仓储模块时，不把同名方法算到当前白名单函数头上。
 *  仅在 `xxx` 本身是仓库内真实存在的仓储模块基名（或其分段）时拒绝，未知/泛化接收者
 *  （`self.repo` / `recorder` / 链式调用）保守放行，避免把真实调用点漏掉。 */
function receiverIsDifferentRepo(receiver, calleeFile, knownRepoBases) {
  if (!receiver || !receiver.endsWith('_repo') || !knownRepoBases.has(receiver.slice(0, -5))) {
    return false
  }
  const baseTokens = receiver.slice(0, -5).split('_').filter(Boolean)
  const stem = String(calleeFile).split('/').pop().replace(/\.rs$/, '').replace(/^sys_/, '')
  const calleeTokens = stem.split('_').filter(Boolean)
  return !baseTokens.some((t) => calleeTokens.includes(t))
}

function repoBaseNames() {
  const out = new Set()
  for (const f of fnIndex) {
    if (!String(f.file).includes('/repository/')) continue
    const stem = String(f.file).split('/').pop().replace(/\.rs$/, '').replace(/^sys_/, '')
    out.add(stem)
    for (const part of stem.split('_')) if (part) out.add(part)
  }
  return out
}

/** R1 后处理：按"调用链上游是否有 tenant 过滤"重定严重度 */
function annotateCallers() {
  const byName = new Map()
  for (const f of fnIndex) {
    if (!byName.has(f.name)) byName.set(f.name, [])
    byName.get(f.name).push(f)
  }
  for (const f of findings) {
    if (f.rule !== 'R1') continue
    const name = String(f.symbol).split('::')[1]
    const callers = fnIndex.filter(
      (c) => c.name !== name && c.calls.includes(name) && c.layer !== 'other')
    const withTenant = callers.filter((c) => c.hasTenant)
    f.callerCount = callers.length
    f.callersWithTenant = withTenant.length
    if (!callers.length) {
      f.severity = 'high'
      f.evidence += '；未找到同层/上层调用方（可能是内部/工具函数，需人工确认可达性）'
    } else if (!withTenant.length) {
      f.severity = 'high'
      f.evidence += `；调用链 2 跳内 ${callers.length} 个调用方均无 tenant 维度 → 过滤不可达`
    } else {
      f.severity = 'medium'
      f.evidence += `；${withTenant.length}/${callers.length} 个调用方含 tenant 维度 → 需逐条调用路径确认是否都过滤`
    }
  }
}

// ---------------------------------------------------------------- R1 / R2

function ruleQueryFilter(code, file, aliases) {
  const allowQ = allowSet('queries')
  const body = stripTests(code)
  for (const fn of extractFunctions(body)) {
    const key = `${rel(file)}::${fn.name}`
    if (allowQ.has(key)) continue
    // 函数体内对租户表的 find() 调用
    const hits = []
    const findRe = /\b([A-Za-z_]\w*)\s*::\s*find\s*\(\)/g
    let m
    while ((m = findRe.exec(fn.body))) {
      const table = tableOf(m[1], aliases, fn.body)
      if (table && TENANT_TABLES.has(table)) hits.push({ table, ident: m[1] })
    }
    if (!hits.length) continue
    if (TENANT_FILTER_TOKENS.test(fn.body)) continue
    const tables = [...new Set(hits.map((h) => h.table))]
    add('R1', 'high', file, fn.startLine, key,
      `${fn.name}() 查询租户表 [${tables.join(', ')}] 但函数体内无 tenant 过滤/归属证据`,
      { tables })
  }
}

/**
 * R9：白名单查询函数的**调用点复核锁**（第十一批新增）。
 *
 * 动机：`queries` 白名单按 `file::fn` **函数级**豁免 R1 ⇒ 被登记的 60 个仓储方法
 * **永久不再产生 R1 候选**。即使将来有人给它们新增一个忘记 `tenant_allowed` 的调用方，
 * R1 也不会报——"R1=0"因此存在变成**假绿**的风险。
 *
 * 本规则把这些函数在 `fnIndex`（stepby-axum/src 全量函数索引，含 `calls` 与
 * `hasTenant`）里的**调用点**重新纳入可门禁范围：调用方函数体内无 tenant 证据
 * ⇒ 产出 `low` 候选；候选键（`rule|file|symbol`）含调用方 `file::fn`，
 * 故"新增一个调用点"必然产生**新键**，被 `--gate` 的基线差集拦下。
 *
 * 处置口径（与原白名单一致）：确认安全 → 在 allowlist 的 `callSites` 登记
 * `"<calleeFile>::<calleeFn> => <callerFile>::<callerFn>"` 并写明理由；
 * 若发现真实缺口 → 修代码（补 `tenant_allowed` / 加 `tenant_scope`）。
 */
function ruleAllowlistedCallSites() {
  const allowQ = allowSet('queries')
  const allowC = allowSet('callSites')
  const knownRepos = repoBaseNames()
  for (const key of allowQ) {
    if (key.startsWith('_doc')) continue
    const sep = key.indexOf('::')
    if (sep < 0) continue
    const calleeName = key.slice(sep + 2)
    if (!calleeName) continue
    // 精度过滤：调用方文件必须**引用被调方法所在的命名空间模块**
    // （`crate::repository::<stem>`），否则是同名函数跨模块误配（如 `base.rs` 的同名泛型方法、
    // 其它实体的 `find_by_id`、仅 `use crate::entity::<stem>` 的实体导入）。
    const calleeFile = key.slice(0, sep)
    const ns = calleeNamespace(calleeFile)
    const callers = fnIndex.filter(
      (c) => c.name !== calleeName && c.calls.includes(calleeName) && c.layer !== 'other'
        && (c.file === calleeFile || c.modules.includes(ns)))
      // 第二层精度：接收者明确是另一个仓储（如 sys_menu_service 里 `menu_repo.find_active_by_id_conn`
      // 被算到 sys_role 的同名方法）时排除；链式/泛化接收者保持既有保守判定。
      .filter((c) => {
        const hits = (c.callSites || []).filter((s) => s.name === calleeName)
        if (!hits.length) return true
        return !hits.every((h) => receiverIsDifferentRepo(h.receiver, calleeFile, knownRepos))
      })
    for (const c of callers) {
      if (c.hasTenant) continue
      const pair = `${key} => ${c.file}::${c.name}`
      if (allowC.has(pair)) continue
      add('R9', 'low', c.file, c.startLine, pair,
        `白名单函数 ${key} 的调用点 ${c.file}::${c.name} 函数体内无 tenant 证据` +
        '（R1 已因白名单豁免该函数 ⇒ 本规则为调用点复核锁；确认安全后登记 callSites，' +
        '发现真缺口则修代码）')
    }
  }
}

function ruleWritePath(code, file, aliases) {
  const allowW = allowSet('writes')
  const body = stripTests(code)
  for (const fn of extractFunctions(body)) {
    const key = `${rel(file)}::${fn.name}`
    if (allowW.has(key)) continue
    const hits = []
    // ActiveModel 字面量：<Alias> { ... } / <mod>::ActiveModel { ... }
    const re = /\b([A-Za-z_]\w*)\s*(?:::)?\s*ActiveModel\s*\{/g
    let m
    while ((m = re.exec(fn.body))) {
      const table = tableOf(m[1], aliases, fn.body)
      if (table && TENANT_TABLES.has(table)) hits.push({ table, ident: m[1] })
    }
    // 别名写法：SysRoleActiveModel { ... }
    const re2 = /\b([A-Za-z_]\w*ActiveModel)\s*\{/g
    while ((m = re2.exec(fn.body))) {
      const table = tableOf(m[1], aliases, fn.body)
      if (table && TENANT_TABLES.has(table)) hits.push({ table, ident: m[1], alias: true })
    }
    if (!hits.length) continue
    if (TENANT_FILTER_TOKENS.test(fn.body)) continue
    const tables = [...new Set(hits.map((h) => h.table))]
    add('R2', 'high', file, fn.startLine, key,
      `${fn.name}() 落库租户表 [${tables.join(', ')}] 但函数体内未见 tenant_id 赋值`,
      { tables })
  }
}

// ---------------------------------------------------------------- R2b 硬编码平台租户

/** 生产代码中把 tenant_id 写死为 0（平台租户）——需确认是否确为平台级数据 */
function ruleHardcodedTenant(code, file) {
  const allowW = allowSet('writes')
  const body = stripTests(code) // 排除 #[cfg(test)]，避免测试构造误报
  body.split('\n').forEach((line, i) => {
    if (!/tenant_id\s*:\s*(Set\()?0\b/.test(line)) return
    const key = `${rel(file)}::hardcoded0`
    if (allowW.has(key)) return
    add('R2', 'medium', file, i + 1, `${rel(file)}::hardcoded0`,
      `生产代码硬编码 tenant_id = 0（平台租户）；若该数据本应随操作者租户归属，则形成跨租户污染`)
  })
}

// ---------------------------------------------------------------- R3

/** 非 Redis 键的上下文：权限键种子 / 权限路由表 / 过滤器矩阵 / 菜单种子字段。
 *  实证（b74）：`perms: "report:dataset:list"`、路由表 `("GET", "/report/dataset/list", …)` 与
 *  `TENANT_FILTER_MATRIX` 里的 `"report:",` 被当成 Redis 前缀 `report:`，聚合出"无 tid=18"的 medium 候选。
 *  全仓 `grep 'format!("report:'` 命中 0 ⇒ 该前缀根本没有键构造点，纯权限键噪声；
 *  把它登记进 `allow.redisKeys` 会把"权限前缀"永久洗成噪声，将来真的 `report:` 键也不再报 ⇒ 必须修判据。
 *
 *  b90 又抓到同类两种非键上下文（`resource_gate` 扩员时新增的门禁标签）：
 *  ① `HeavyEntry::ReportSnapshot => "report:snapshot",` —— 标签进的是 `/metrics` 与 429 文案，不是键；
 *  ② `assert!(body.contains("report:snapshot"))` —— 断言里的**比对串**，方向与"构造键"相反。
 *  两者都不是键构造点，登记进 `allow.redisKeys` 同属"把权限前缀永久洗成噪声"；故收进行级排除，
 *  并由 `--selftest` 钉住"真实 `format!("report:{}", id)` 仍必报"。 */
const NON_KEY_LINE_RE =
  /\bperms\s*[:=]|\bremark\s*[:=]|\bcomponent\s*[:=]|MenuSeedRow|\("(GET|POST|PUT|DELETE|PATCH)"|HeavyEntry::|\.contains\(/
/** 矩阵/路由表/种子类常量区：其内的字符串字面量是权限键或表名，不是 Redis 前缀 */
const NON_KEY_REGION_RE = /MATRIX|ROUTE_TABLE|PROTECTED_ROUTES|SEED|TABLES|PERMS?\b|ROUTES\b|PREFIXES\b/

/** 逐行给出 R3 关心的三件事：是否在键构造上下文、该行是否带 tid 证据、行内出现的前缀字面量。
 *  纯函数，供 `--selftest` 直接喂合成样本验证"该报的恰好报、不该报的一处不报"。 */
function r3ClassifyLines(lines) {
  const litRe = /"([a-z][a-z0-9_]{1,20}):/g
  let region = ''
  return lines.map((line, idx) => {
    const decl = line.match(/\b(?:const|static|pub\s+const)\s+([A-Z0-9_]+)/)
    if (decl) region = decl[1]
    const inNonKeyRegion = NON_KEY_REGION_RE.test(region)
    const prefixes = [...line.matchAll(litRe)].map((m) => m[1])
    return {
      idx,
      prefixes,
      hasTid: /\{tid\}|\{tenant|tenant_id|\{t\}/.test(line),
      keyContext: prefixes.length > 0 && !inNonKeyRegion && !NON_KEY_LINE_RE.test(line),
    }
  })
}

/** R3 的采集面 = 生产码视图 ⇒ 键上下文里的前缀字面量。纯函数，供 `--selftest` 直接喂合成源码：
 *  自检必须走**规则真正调用的那一份实现**，否则"自检绿、规则红"各说各话。 */
function r3KeyHits(rawCode) {
  // 测试样本里的权限键字面量（如 features.rs 用例表中的 `"report:dataset:list"`）结构上会凑出
  // `report:` 前缀而无 tid，于是报出一条与产品无关的 medium 候选（b89 实测）。
  // 其余规则（R1/R2/R5/R8）早已走 stripTests，R3 这一支不是新口径，而是补上缺的采集面。
  const lines = stripTests(rawCode).split('\n')
  const hits = []
  for (const c of r3ClassifyLines(lines)) {
    if (!c.keyContext) continue
    for (const prefix of c.prefixes) {
      hits.push({ prefix, line: c.idx + 1, hasTid: c.hasTid, sample: lines[c.idx].trim() })
    }
  }
  return hits
}

function ruleRedisKeys(rawCode, file) {
  const allowK = allowSet('redisKeys')
  const rk = (prefix) => {
    if (!redisKeyAgg.has(prefix)) {
      redisKeyAgg.set(prefix, { prefix, hasTid: 0, noTid: 0, files: new Set(), sample: '' })
    }
    return redisKeyAgg.get(prefix)
  }
  for (const h of r3KeyHits(rawCode)) {
    if (!TENANT_RELEVANT_KEY_PREFIXES.includes(h.prefix)) continue
    if (allowK.has(h.prefix)) continue
    const e = rk(h.prefix)
    e.files.add(`${rel(file)}:${h.line}`)
    if (h.hasTid) e.hasTid++
    else { e.noTid++; if (!e.sample) e.sample = h.sample.slice(0, 120) }
  }
}

function emitRedisKeys() {
  for (const e of [...redisKeyAgg.values()].sort((a, b) => b.noTid - a.noTid)) {
    const files = [...e.files].slice(0, 6).join('、')
    add('R3', e.noTid ? 'medium' : 'info', files,
      e.noTid ? e.files.size : 0, `${e.prefix}:`,
      `${e.prefix}: 前缀出现 带tid=${e.hasTid} / 无tid=${e.noTid}` +
      `，位置：${files}${e.files.size > 6 ? ` 等 ${e.files.size} 处` : ''}` +
      (e.sample ? `；样例：${e.sample}` : ''),
      { prefix: e.prefix, hasTidOccurrences: e.hasTid, noTidOccurrences: e.noTid })
  }
}

// ---------------------------------------------------------------- R4

/** `ensure_multitenant_module` 所在文件（initialize 已按域拆分成多文件，
 *  硬编码 `src/initialize/mod.rs` 会静默失配——与上面迁移路径同一类腐化）。 */
function resolveInitializerSource() {
  const dir = path.join(BACKEND, 'src', 'initialize')
  for (const f of walk(dir, ['.rs'])) {
    const code = readText(f)
    if (code && /async fn ensure_multitenant_module\b/.test(code)) return { file: f, code }
  }
  return null
}

function ruleDualSource() {
  const allowQ = allowSet('queries')
  const migPath = resolveMigration(MIGRATION_PHASE2_NAME)
  const mig = migPath ? readText(migPath) : null
  const initSrc = resolveInitializerSource()
  if (!mig || !initSrc) {
    console.error(`[R4] FAIL：双源一致性的输入缺失，校验**没有跑**（既不是"通过"也不是"候选"）。`)
    console.error(`  migration/${MIGRATION_PHASE2_NAME} = ${migPath || '未找到'}`)
    console.error('  `async fn ensure_multitenant_module` = '
      + (initSrc ? rel(initSrc.file) : '在 src/initialize/*.rs 中未找到'))
    console.error('  处置：修正 scripts/tenant-audit.mjs 的路径/锚点（输入腐化属工具缺陷，不得登记白名单消化）。')
    process.exit(2)
  }
  const arr = (code, anchor) => {
    const i = code.indexOf(anchor)
    if (i < 0) return null
    const m = code.slice(i).match(/const\s+TABLES\s*:\s*&\[&str\]\s*=\s*&\[([\s\S]*?)\];/)
    if (!m) return null
    return new Set([...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]))
  }
  const migTables = arr(mig, 'const TABLES')
  const initTables = arr(initSrc.code, 'async fn ensure_multitenant_module')
  if (!migTables || !initTables) {
    console.error(`[R4] FAIL：TABLES 数组锚点失配，校验**没有跑**（migration=${!!migTables} initializer=${!!initTables}）。`)
    console.error('  处置：Rust 侧改了 `const TABLES` 的写法/函数名，须同步本脚本锚点。')
    process.exit(2)
  }
  for (const t of migTables) {
    if (initTables.has(t)) continue
    if (allowQ.has(`dual:${t}`)) continue
    add('R4', 'high', initSrc.file, 0, `dual:${t}`,
      `表 ${t} 在迁移中加 tenant_id，但 AppInitializer::ensure_multitenant_module 未兜底（存量库漏列 → 全站 500）`)
  }
  for (const t of initTables) {
    if (migTables.has(t)) continue
    if (allowQ.has(`dual:${t}`)) continue
    add('R4', 'medium', migPath, 0, `dual:${t}`,
      `表 ${t} 在 AppInitializer 兜底，但迁移 TABLES 未登记（全新库缺列）`)
  }
  // 实体列一致性
  const tableToModule = new Map([...ENTITY_MODULES.entries()].map(([k, v]) => [v.table, k]))
  for (const t of migTables) {
    const mod = tableToModule.get(t)
    if (!mod) {
      add('R4', 'medium', ENTITY_DIR, 0, `entity:${t}`,
        `表 ${t} 已加 tenant_id，但未找到对应实体文件（无法确认 Model 是否有该字段）`)
      continue
    }
    if (!ENTITY_MODULES.get(mod).hasTenant) {
      add('R4', 'high', ENTITY_MODULES.get(mod).file, 0, `entity:${t}`,
        `实体 ${mod} 缺少 tenant_id 字段，与迁移不一致`)
    }
  }
}

// ---------------------------------------------------------------- R5

/**
 * R5 的"迁移裸唯一索引"抽取器（纯函数，selftest 直接喂样本）。
 * 入参应已 `stripTests`：`#[cfg(test)]` 之后的字符串是**测试样本**而不是生产 DDL。
 */
function r5UniqueIndexHits(code, tenantTables = TENANT_TABLES) {
  const hits = []
  code.split('\n').forEach((line, i) => {
    const m = line.match(/CREATE\s+UNIQUE\s+INDEX[^"]*ON\s+(\w+)\s*\(([^)]*)\)/i)
    if (!m) return
    const [, table, cols] = m
    if (!tenantTables.has(table)) return
    if (/tenant_id/i.test(cols)) return
    hits.push({ line: i + 1, table, cols: cols.trim() })
  })
  return hits
}

function ruleUniqueDomain() {
  const allowU = allowSet('uniques')
  for (const u of ENTITY_UNIQUE_FIELDS) {
    const key = `${u.table}.${u.field}`
    if (allowU.has(key)) continue
    add('R5', 'high', u.file, u.line, key,
      `${u.table} 为租户表，但 ${u.field} 仍为全局唯一（租户内应唯一 → 需改为 (tenant_id, ${u.field}) 复合唯一）`)
  }
  // 迁移里的裸 CREATE UNIQUE INDEX
  const files = walk(path.join(BACKEND, 'migration', 'src'), ['.rs'])
  for (const f of files) {
    // 与其余规则同口径：`#[cfg(test)]` 之后的内容不参与候选（b77 的解析器单测里
    // 全是 `CREATE UNIQUE INDEX … ON sys_config (config_key)` 这类**样本**，
    // 不过滤会把测试数据报成生产缺陷；样本仍由 ddl_dialect_discipline 判据 D 消费）
    const code = stripTests(readText(f))
    if (!code) continue
    for (const h of r5UniqueIndexHits(code)) {
      const key = `${h.table}.(sql)`
      if (allowU.has(key)) continue
      add('R5', 'high', f, h.line, key,
        `${h.table} 上唯一索引 (${h.cols}) 未含 tenant_id`)
    }
  }
}

// ---------------------------------------------------------------- R6

function ruleFrontendCensus() {
  const apiDir = path.join(FRONTEND, 'src', 'api')
  const viewDir = path.join(FRONTEND, 'src', 'views')
  const apiFiles = walk(apiDir, ['.ts'])
  const viewFiles = walk(viewDir, ['.vue'])
  const apiCode = apiFiles.map((f) => readText(f) || '').join('\n')
  const viewCode = viewFiles.map((f) => readText(f) || '').join('\n')
  const apiHasTenant = /tenantId|tenantName|tenantCode/.test(apiCode)
  const viewHasTenant = /tenantId|tenantName|tenantCode/.test(viewCode)
  add('R6', 'info', path.join(FRONTEND, 'src'), 0, 'frontend-census',
    `前端租户感知普查：api 目录 ${apiFiles.length} 文件 tenant 字段=${apiHasTenant ? '有' : '无'}；` +
    `views 目录 ${viewFiles.length} 文件 tenant 字段=${viewHasTenant ? '有' : '无'}（windows=需人工判定各域列表页是否展示租户列/筛选）`)
}

// ---------------------------------------------------------------- R7

function ruleSessionStructs(code, file) {
  const allowQ = allowSet('queries')
  const lines = code.split('\n')
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i].match(/pub\s+struct\s+(\w+)/)
    if (!m) continue
    const name = m[1]
    if (!/Session|Claims|Token|Ticket|Principal/.test(name)) continue
    // 取结构体主体（到下一个顶层 } 为止）
    let end = i
    let depth = 0, started = false
    for (; end < Math.min(lines.length, i + 120); end++) {
      for (const ch of lines[end]) {
        if (ch === '{') { depth++; started = true }
        else if (ch === '}') depth--
      }
      if (started && depth <= 0) break
    }
    const body = lines.slice(i, end + 1).join('\n')
    if (!/\bpub\s+(user_id|exp|username)\b/.test(body)) continue
    if (/pub\s+(tenant_id|tid)\s*:/.test(body)) continue
    const key = `${rel(file)}::${name}`
    if (allowQ.has(key)) continue
    add('R7', 'high', file, i + 1, key,
      `${name} 含用户身份/过期字段但无 tenant_id/tid —— 基于该结构体的会话域无法按租户隔离`)
  }
}

// ---------------------------------------------------------------- R8

/**
 * R8 Phase 3 就绪度断言（新方案五项决策 ↔ 代码现状）
 * ------------------------------------------------------------------
 * 与 R1~R7 不同：R8 不问"是否漏接"，而是断言"§27 已定案的关键机制是否存在"。
 * 实现落地后断言自动转 PASS（输出 info），可用作 Phase 3 的完成度门禁。
 *
 * 断言项：
 *   R8.1 独立租户表族（sys_tenant / sys_tenant_package / sys_tenant_domain /
 *        sys_tenant_menu）——实体 + 迁移 + AppInitializer 兜底三者齐备
 *   R8.2 租户级 config 两层缓存（平台默认 config:def:{key} + 租户覆盖 config:{tid}:{key}）
 *   R8.3 host → 租户 注入点（中间件解析域名/内部 header）
 *   R8.4 套餐白名单校验点（菜单权限 ⊆ 套餐）
 *   R8.5 get_routers 是否具备租户/套餐入参（求交前提）
 *   R8.6 超管判定不得依赖可变 role_key（台账 P0-2）
 *   R8.7 tier2「表 → 过滤接入」矩阵 + 授予前门禁存在性（台账 P2-4）
 */
function rulePhase3Readiness() {
  /** 断言通过：输出 info，便于命令行 `--rule=R8` 一眼看出完成度 */
  const pass = (sym, detail) =>
    add('R8', 'info', path.join(BACKEND, 'src'), 0, `R8 PASS ${sym}`, `${sym} 已就绪：${detail}`)

  // ---- R8.1 独立租户表族 ----
  const TABLES_NEW = ['sys_tenant', 'sys_tenant_package', 'sys_tenant_domain', 'sys_tenant_menu']
  const noEntity = TABLES_NEW.filter((t) => !fs.existsSync(path.join(ENTITY_DIR, `${t}.rs`)))
  // 兜底函数自批次起已按域拆分到 src/initialize/*.rs，只读 mod.rs 会把"有兜底"看成"无兜底"
  const initAllCode = walk(path.join(BACKEND, 'src', 'initialize'), ['.rs'])
    .map((f) => readText(f) || '').join('\n')
  const noInit = TABLES_NEW.filter((t) => !new RegExp(`\\b${t}\\b`).test(initAllCode))
  if (noEntity.length) {
    add('R8', 'high', ENTITY_DIR, 0, 'R8.1 独立租户表族',
      `缺实体文件 ${noEntity.join('、')}（${TABLES_NEW.length - noEntity.length}/${TABLES_NEW.length} 已建）；` +
      `AppInitializer 兜底亦缺 ${noInit.join('、') || '无'} → 仍为"dept 树根 = 租户"旧模型`)
  } else if (noInit.length) {
    add('R8', 'high', path.join(BACKEND, 'src', 'initialize'), 0, 'R8.1 AppInitializer 兜底',
      `实体齐备但启动兜底未覆盖 ${noInit.join('、')}（存量库缺表 → 该模块整块不可用）`)
  } else {
    pass('R8.1', `4 张表实体齐备（${TABLES_NEW.join('、')}）且 AppInitializer 有兜底`)
  }

  // ---- R8.2 config 两层缓存 ----
  const cfgCode = readText(path.join(BACKEND, 'src', 'service', 'sys_config_service.rs')) || ''
  const twoLayer = /config:def:/.test(cfgCode) || /CONFIG_DEFAULT_CACHE_PREFIX/.test(cfgCode)
  const tidInKey = cfgCode.split('\n').some(
    (l) => l.includes('CONFIG_CACHE_PREFIX') && /\{tid\}|tenant_id|\{t\}/.test(l))
  if (!twoLayer || !tidInKey) {
    add('R8', 'high', path.join(BACKEND, 'src', 'service', 'sys_config_service.rs'), 0,
      'R8.2 config 两层缓存',
      `config 缓存未按租户分层（平台默认层=${twoLayer ? '有' : '无'}，key 含 tid=${tidInKey ? '是' : '否'}）：` +
      `租户覆盖值会污染全局、平台改默认值无租户维度失效手段`)
  } else {
    pass('R8.2', 'config 缓存已两层（平台默认 + 租户覆盖，key 含 tid）')
  }

  // ---- R8.3 host → 租户 注入点 ----
  const mwDir = path.join(BACKEND, 'src', 'middleware')
  const mwHits = walk(mwDir, ['.rs']).filter((f) => {
    const c = readText(f) || ''
    return /X-Tenant|tenant_code|\bhost\b/i.test(c) && /host|Host/.test(c)
  })
  const routesCode = readText(path.join(BACKEND, 'src', 'router', 'mod.rs')) || ''
  const hasInject = mwHits.length > 0 || /X-Tenant/i.test(routesCode)
  if (!hasInject) {
    add('R8', 'high', mwDir, 0, 'R8.3 host→租户注入',
      '中间件层无域名/宿主 → 租户 的解析或内部 header 注入点 → 域名绑租户链路不存在，' +
      '所有请求只能靠 JWT tid 定位租户（登录页/公开页/SSO 回调无租户上下文）')
  } else {
    pass('R8.3', `已找到 host→租户 解析/注入点（${mwHits.map((f) => rel(f)).join('、') || 'router/mod.rs'}）`)
  }

  // ---- R8.4 套餐白名单校验点（三处生效点，缺任一处即不算落地）----
  // 设计要点（§30.1 D2）：套餐是"上限"而非"授予"，必须在三个不同时点冗余防御——
  //   ① 授权时：sys_role_service 写角色菜单前 ∩ 套餐白名单（防新增越权）
  //   ② 加载时：auth_service.get_routers 父骨架保留式剪枝（防存量越权下发）
  //   ③ 变更时：sys_tenant_service.converge_tenant_role_menus 收敛（防套餐降级后残留）
  // 旧实现为"全仓首命中 package_id 即 PASS"，会被通用 DTO 助手误命中（证据不可信），故改为定点断言。
  const roleSvc = readText(path.join(BACKEND, 'src', 'service', 'sys_role_service.rs')) || ''
  const authSvcForPkg = readText(path.join(BACKEND, 'src', 'service', 'auth_service.rs')) || ''
  const tenantSvcForPkg = readText(path.join(BACKEND, 'src', 'service', 'sys_tenant_service.rs')) || ''
  const pkgPoints = [
    {
      sym: '授权∩白名单',
      ok: /ensure_menus_in_package/.test(roleSvc) && /ensure_menus_in_package/.test(tenantSvcForPkg),
      file: path.join(BACKEND, 'src', 'service', 'sys_role_service.rs'),
      hint: '角色写菜单前未调用 ensure_menus_in_package → 可越套餐授权',
    },
    {
      sym: '路由剪枝',
      ok: /package_menu_whitelist/.test(authSvcForPkg) && /prune_menu_tree_by_whitelist/.test(authSvcForPkg),
      file: path.join(BACKEND, 'src', 'service', 'auth_service.rs'),
      hint: 'get_routers 未按套餐白名单剪枝 → 存量越权菜单仍下发',
    },
    {
      sym: '降级收敛',
      ok: /converge_tenant_role_menus/.test(tenantSvcForPkg),
      file: path.join(BACKEND, 'src', 'service', 'sys_tenant_service.rs'),
      hint: '套餐变更未收敛角色菜单 → 套餐降级后残留菜单仍生效',
    },
  ]
  const pkgMissing = pkgPoints.filter((p) => !p.ok)
  if (pkgMissing.length) {
    add('R8', 'high', path.join(BACKEND, 'src', 'service'), 0, 'R8.4 套餐白名单校验',
      `套餐白名单生效点缺失 ${pkgMissing.map((p) => p.sym).join('、')}（三处应有：授权∩/路由剪枝/降级收敛）：` +
      pkgMissing.map((p) => p.hint).join('；'))
  } else {
    pass('R8.4', '套餐白名单三处生效点齐备（授权∩ ensure_menus_in_package / 路由剪枝 prune_menu_tree_by_whitelist / 降级收敛 converge_tenant_role_menus）')
  }

  // ---- R8.5 get_routers 入参 ----
  const authCode = readText(path.join(BACKEND, 'src', 'service', 'auth_service.rs')) || ''
  const gi = authCode.indexOf('pub async fn get_routers(')
  if (gi >= 0) {
    const sig = authCode.slice(gi, authCode.indexOf('{', gi) + 1)
    const params = sig.slice('pub async fn get_routers('.length)
    const scoped = /tenant|tid|package/.test(params)
    if (!scoped) {
      add('R8', 'medium', path.join(BACKEND, 'src', 'service', 'auth_service.rs'), 0,
        'R8.5 get_routers 入参',
        `get_routers 签名仅 ${params.trim() || '无参数'}，无租户/套餐维度 → 无法做"套餐 ∩ 角色授权 ∩ L3"求交`)
    } else {
      pass('R8.5', `get_routers 已带租户/套餐维度（${params.trim()}）`)
    }
  } else {
    add('R8', 'medium', path.join(BACKEND, 'src', 'service', 'auth_service.rs'), 0,
      'R8.5 get_routers 入参', '未找到 get_routers 定义（重构过？需人工确认菜单加载入口）')
  }

  // ---- R8.6 超管判定不得依赖可变 role_key ----
  // 台账 P0-2：`role_key` 是业务可写字段。若超管短路判定基于 `role_key == "admin"`，
  // 租户管理员改自己角色的 role_key（或平台 admin 角色被软删后重建同名）即可提权到
  // 全量菜单 + ["*:*:*"]。正解为 `sys_role.is_system && tenant_id == 0`
  // （`Model::is_platform_super_admin()`），租户侧自建 admin 角色因 tenant_id != 0 无效。
  const srcFiles = walk(path.join(BACKEND, 'src'), ['.rs']).filter((f) => !isTestOnlySource(rel(f)))
  const roleKeyAdminHits = []
  const allowR8Admin = allowSet('roleKeyAdmin')
  for (const f of srcFiles) {
    if (!/\/(handler|service|repository|middleware)\//.test(rel(f))) continue
    if (allowR8Admin.has(rel(f))) continue
    const code = readText(f)
    if (code == null) continue
    stripTests(code).split('\n').forEach((l, i) => {
      // 只认"比较式"用法（==/!=/matches!）——排除 `ApproverPolicy::Role { role_key: "admin" }`
      // 这类流程审批策略的数据级角色引用（非提权短路判定）。
      const cmp = /==|!=|matches!/.test(l)
      if (cmp && /\brole_key\b/.test(l) && /["']admin["']/.test(l))
        roleKeyAdminHits.push({ file: f, line: i + 1, text: l.trim() })
    })
  }
  for (const h of roleKeyAdminHits) {
    add('R8', 'high', h.file, h.line, 'R8.6 超管判定不依赖 role_key',
      `超管判定出现 role_key 与 "admin" 同现（${h.text}）→ role_key 可被业务写入，构成提权面；` +
      '应改用 sys_role.is_system && tenant_id == 0')
  }
  const roleEntityCode = readText(path.join(ENTITY_DIR, 'sys_role.rs')) || ''
  const hasSuperAdminFlag = /fn\s+is_platform_super_admin\s*\(/.test(roleEntityCode)
    && /pub\s+is_system\s*:\s*bool/.test(roleEntityCode)
  if (!hasSuperAdminFlag) {
    add('R8', 'high', path.join(ENTITY_DIR, 'sys_role.rs'), 0, 'R8.6 超管判定不依赖 role_key',
      '缺 `sys_role.is_system` 列或 `Model::is_platform_super_admin()` 判定 ⇒ 超管身份只能靠 role_key，' +
      '租户自建同名角色即可绕过平台/租户边界')
  }
  if (!roleKeyAdminHits.length && hasSuperAdminFlag) {
    pass('R8.6', '超管判定基于 sys_role.is_system + tenant_id==0（is_platform_super_admin），无 role_key 依赖')
  }

  // ---- R8.7 tier2「表 → 过滤接入」矩阵 + 授予前门禁 ----
  // §27.13.1/§27.13.4：带 tenant_id 但未接过滤的表（tier 2）必须在"菜单授予"前被门禁拦截，
  // 否则"先授菜单后补过滤"的窗口即跨租户泄漏。断言三件套齐备：
  //   ① 矩阵文档（docs/optimization/tier2-filter-matrix-*.md）
  //   ② 矩阵常量/查表实现（src 内 TENANT_FILTER_MATRIX）
  //   ③ 授权链路实际调用门禁（sys_role_service 内 ensure_menu_filter_coverage()
  //      或其**能力位感知变体** `ensure_menu_filter_coverage_with_features()`——
  //      后者是前者的超集：能力位全 off 时逐条等价于前者，开启时才额外解锁白名单内项）
  let matrixDoc = null
  try {
    matrixDoc = fs.readdirSync(DOCS).find((n) => /tier2.*matrix|matrix.*tier2/i.test(n)) || null
  } catch { /* docs 目录缺失 */ }
  const matrixImpl = srcFiles.filter((f) => /TENANT_FILTER_MATRIX/.test(readText(f) || ''))
  const roleSvcForGate = readText(path.join(BACKEND, 'src', 'service', 'sys_role_service.rs')) || ''
  const gateWired = /ensure_menu_filter_coverage(_with_features)?\s*\(/.test(roleSvcForGate)
  if (!matrixDoc || !matrixImpl.length || !gateWired) {
    add('R8', 'medium', path.join(BACKEND, 'src', 'service'), 0,
      'R8.7 tier2 表过滤矩阵 + 授予门禁',
      `缺失项：矩阵文档=${matrixDoc || '无'}；矩阵实现=${matrixImpl.length ? matrixImpl.map(rel).join('、') : '无'}；` +
      `授权链路调用=${gateWired ? '有' : '无'} → tier 2 表（有 tenant_id 未接过滤）随套餐授予暴露，` +
      '"先授菜单后补过滤"窗口无代码防线')
  } else {
    pass('R8.7', `tier 2 过滤矩阵与授予前门禁齐备（${matrixDoc} + ${matrixImpl.map(rel).join('、')}）`)
  }
}

// ---------------------------------------------------------------- 扫描驱动

/**
 * 由 `lib.rs` 的 `#[cfg(test)] mod NAME;` 声明派生**测试专属模块名**（b94）。
 *
 * 立的案：`src/integration_tests/**` 只在 `cargo test` 下编译（lib.rs:77-78），
 * 但扫描器把它当生产码逐条跑规则 ⇒ 集成用例里的权限键字面量
 * `"report:dashboard:view"` 被 R3 读成"无 tid 的 Redis 前缀"（b94 实测 1 条 medium 假候选）。
 * 与 build-freshness 的后端采集面同一口径：测试专属目录必须由**声明侧**派生排除，
 * 方向取"只有逐字符等于 `#[cfg(test)]` 的属性行才认"——注释里的同名字面量不参与
 * （AGENTS 前言 ⑬：刀口只能落在代码上）。
 */
function testOnlyModuleNames(libCode) {
  const lines = String(libCode || '').split('\n')
  const names = new Set()
  for (let i = 0; i < lines.length; i++) {
    if (lines[i].trim() !== '#[cfg(test)]') continue
    for (let j = i + 1; j < lines.length; j++) {
      const t = lines[j].trim()
      if (!t || t.startsWith('//')) continue
      const m = t.match(/^(?:pub\s+)?mod\s+([A-Za-z0-9_]+)\s*;/)
      if (m) names.add(m[1])
      break
    }
  }
  return [...names]
}

let testOnlyNamesCache = null
function testOnlyNames() {
  if (testOnlyNamesCache === null) {
    testOnlyNamesCache = testOnlyModuleNames(readText(path.join(BACKEND, 'src', 'lib.rs')) || '')
  }
  return testOnlyNamesCache
}

/** 相对仓根路径是否属于测试专属模块（支持 `src/<name>.rs` 与 `src/<name>/**` 两种形态）。 */
function isTestOnlySource(relPath) {
  const m = String(relPath).replace(/\\/g, '/').match(/^stepby-axum\/src\/([^/]+?)(?:\.rs|\/)/)
  return !!m && testOnlyNames().includes(m[1])
}

/** R3 的作用面：只扫服务端生产码；migration crate 只产 DDL/种子数据，不构造运行期 Redis 键。 */
function r3ScansFile(relPath) {
  return !String(relPath).replace(/\\/g, '/').startsWith('stepby-axum/migration/')
}

function gatherTargets() {
  const targets = []
  targets.push(...walk(path.join(BACKEND, 'src'), ['.rs']).filter((f) => !isTestOnlySource(rel(f))))
  targets.push(...walk(path.join(BACKEND, 'migration', 'src'), ['.rs']))
  if (CHANGED) {
    let diff = ''
    try {
      diff = execFileSync('git', ['-C', ROOT, 'diff', '--name-only', 'HEAD'], { encoding: 'utf8' })
    } catch { /* git 不可用则退化为全扫 */ diff = '' }
    const set = new Set(diff.split('\n').map((s) => s.trim()).filter(Boolean))
    return targets.filter((t) => set.has(rel(t)))
  }
  return targets
}

// ------------------------------------------- 表 × 过滤接入矩阵（`--matrix`）
// 目的：把"蓝本 §二/§三 逐表 / 逐界面人肉重读"改为**脚本产出**——以源码为唯一真值：
//   ① `src/entity/*.rs` 的 `#[sea_orm(table_name = "...")]` + 是否含 `pub tenant_id`；
//   ② `common/tenant.rs::TENANT_FILTER_MATRIX`（perms 前缀 → 承载表 → 档位）。
// 产出 `docs/optimization/tenant-filter-matrix.generated.md`。
//
// ⚠️ **报告模式，不参与 `--gate`**：新增判定会扰动既有门禁基线键集
// （基线差集对"新增候选"是 fail 语义），故本模式只产出人读文档 + 控制台摘要。
const MATRIX_MD = path.join(DOCS, 'tenant-filter-matrix.generated.md')

/** 解析 `TENANT_FILTER_MATRIX`（支持单行与跨行元组写法） */
function parseFilterMatrix() {
  const src = readText(path.join(BACKEND, 'src', 'common', 'tenant.rs')) || ''
  const start = src.indexOf('pub const TENANT_FILTER_MATRIX')
  if (start < 0) return []
  const seg = src.slice(start)
  const end = seg.indexOf('];')
  const body = end >= 0 ? seg.slice(0, end) : seg
  const re = /\(\s*"([^"]+)"\s*,\s*"([^"]+)"\s*,\s*TenantFilterTier::(Covered|Tier2)\s*,?\s*\)/g
  const out = []
  let m
  while ((m = re.exec(body))) out.push({ perms: m[1], tables: m[2], tier: m[3] })
  return out
}

/** 扫描实体：表名 → { file, hasTenantId } */
function collectEntityTenantColumns() {
  const out = new Map()
  for (const f of walk(ENTITY_DIR, ['.rs'])) {
    const code = readText(f)
    if (code == null) continue
    const t = code.match(/#\[sea_orm\(table_name\s*=\s*"([^"]+)"\)\]/)
    if (!t) continue
    out.set(t[1], { file: rel(f), hasTenantId: /pub\s+tenant_id\s*:/.test(code) })
  }
  return out
}

function writeFilterMatrix() {
  const entries = parseFilterMatrix()
  const entities = collectEntityTenantColumns()
  const listed = new Set()
  for (const e of entries) for (const t of e.tables.split('/')) listed.add(t.trim())

  const rows = []
  for (const e of entries) {
    for (const raw of e.tables.split('/')) {
      const name = raw.trim()
      const ent = entities.get(name)
      rows.push({
        perms: e.perms,
        table: name,
        tier: e.tier,
        hasColumn: ent ? (ent.hasTenantId ? '是' : '否') : '（无实体）',
        entity: ent ? ent.file : '—',
      })
    }
  }

  const uncovered = []
  for (const [name, info] of entities) {
    if (info.hasTenantId && !listed.has(name)) uncovered.push({ table: name, entity: info.file })
  }
  uncovered.sort((a, b) => a.table.localeCompare(b.table))

  const tenantColCount = [...entities.values()].filter((v) => v.hasTenantId).length
  const lines = []
  lines.push('# 表 × 过滤接入矩阵（脚本生成）')
  lines.push('')
  lines.push('> **本文件由 `node scripts/tenant-audit.mjs --matrix` 生成，请勿手改**（改代码后重跑即可对齐）。')
  lines.push('> 真值来源：`common/tenant.rs::TENANT_FILTER_MATRIX`（档位）+ `src/entity/*.rs`（是否带 `tenant_id` 列）。')
  lines.push('> 用途：替代"蓝本 §二（41 表）/ §三（46 界面）逐条人肉重读"——该复核此前被登记为**未核查**项。')
  lines.push('')
  lines.push(`- 生成时间：${new Date().toISOString()}`)
  lines.push(`- 矩阵条目：${entries.length}（展开承载表 ${rows.length}）`)
  lines.push(`- 含 tenant_id 列的实体：${tenantColCount}`)
  lines.push('')
  lines.push('## 1. 矩阵登记（perms → 承载表 → 档位）')
  lines.push('')
  lines.push('| perms 前缀 | 承载表 | 档位 | 实体含 tenant_id 列 | 实体文件 |')
  lines.push('| --- | --- | --- | --- | --- |')
  for (const r of rows) {
    lines.push(`| \`${mdCell(r.perms)}\` | ${mdCell(r.table)} | ${mdCell(r.tier)} | ${mdCell(r.hasColumn)} | ${mdCell(r.entity)} |`)
  }
  lines.push('')
  lines.push('## 2. 有 tenant_id 列但未登记在矩阵内')
  lines.push('')
  lines.push('> 语义：**未登记 ≠ 未接过滤**。这些表按设计无菜单面（仅按主体键精确收窄，')
  lines.push('> 例如 `sys_oauth_consent` / `sys_user_pref`），或由服务层 `tenant_scope` 统一收窄。')
  lines.push('> 校验口径：**若某表新增了菜单面**（可由角色授权触达）却未补 `TENANT_FILTER_MATRIX` 条目，')
  lines.push('> 授权链路的 `ensure_menu_filter_coverage` 会在授予前拦下（堵住"先授菜单后补过滤"的窗口）。')
  lines.push('')
  if (!uncovered.length) {
    lines.push('无。')
  } else {
    lines.push('| 表 | 实体文件 |')
    lines.push('| --- | --- |')
    for (const u of uncovered) lines.push(`| ${mdCell(u.table)} | ${mdCell(u.entity)} |`)
  }
  lines.push('')
  fs.writeFileSync(MATRIX_MD, lines.join('\n'))
  console.log(`表×过滤矩阵：${entries.length} 条目 / ${uncovered.length} 张未登记表 → ${rel(MATRIX_MD)}`)
}

function run() {
  fs.mkdirSync(DOCS, { recursive: true })
  if (MATRIX) { writeFilterMatrix(); return }
  const cursor = (!FULL && fs.existsSync(CURSOR))
    ? JSON.parse(fs.readFileSync(CURSOR, 'utf8'))
    : {}
  const nextCursor = {}
  const targets = gatherTargets()

  const want = (r) => !ONLY_RULES.length || ONLY_RULES.includes(r)

  for (const file of targets) {
    let st
    try { st = fs.statSync(file) } catch { continue }
    const key = rel(file)
    const sig = `${st.mtimeMs}:${st.size}`
    // b185：先读再决定跳过/推进——读失败的文件永不推进游标、也永不当"未变化"跳过，
    // 下次运行自然重试（曲线见 cursorDecision 纯函数注释与 selftest 双向用例）。
    const code = readText(file)
    const decision = cursorDecision(cursor[key], sig, code, FULL, CHANGED)
    // 先按 advance 登记游标（含未变化被跳过的文件），再判 skip——否则 skip 分支提前 continue
    // 会让只读成功的文件丢失游标条目，游标逐轮塌缩（b185 修正）。
    if (decision.advance) nextCursor[key] = sig
    if (decision.skip) { skippedFiles++; continue }
    if (code == null) continue
    scannedFiles++
    const aliases = loadAliases(code)
    const isRust = file.endsWith('.rs')
    const isServiceLike = /\/(service|repository|handler)\//.test(key)

    if (want('R1') && isRust && isServiceLike) ruleQueryFilter(code, file, aliases)
    if (want('R2') && isRust && isServiceLike) ruleWritePath(code, file, aliases)
    if (want('R2') && isRust && isServiceLike) ruleHardcodedTenant(code, file)
    if (want('R3') && isRust && r3ScansFile(key)) ruleRedisKeys(code, file)
    if (isRust && key.startsWith('stepby-axum/src/')) indexFunctions(code, file)
  }
  if (want('R7') && !CHANGED) {
    for (const f of walk(path.join(BACKEND, 'src'), ['.rs'])) {
      if (isTestOnlySource(rel(f))) continue
      if (/\/(service|repository|handler)\//.test(rel(f))) continue
      const code = readText(f)
      if (code) ruleSessionStructs(code, f)
    }
  }
  if (want('R3')) emitRedisKeys()
  if (want('R4') && !CHANGED) ruleDualSource()
  if (want('R5') && !CHANGED) ruleUniqueDomain()
  if (want('R6') && !CHANGED && fs.existsSync(FRONTEND)) ruleFrontendCensus()
  if (want('R8') && !CHANGED) rulePhase3Readiness()
  if (want('R1') && !CHANGED && (FULL || skippedFiles === 0)) annotateCallers()
  if (want('R9') && !CHANGED && (FULL || skippedFiles === 0)) ruleAllowlistedCallSites()
  // R10：白名单活性。只在 full 全量扫描跑——增量扫描只看变化文件，无法证明某个键
  // "在整个仓库里都没用"（把"没扫到"读成"没有"正是本仓反复自曝的假绿形状）。
  if (FULL) {
    const sourceOf = (file) => {
      const p = path.isAbsolute(file) ? file : path.join(ROOT, file)
      if (!fs.existsSync(p)) return null
      return fs.readFileSync(p, 'utf8')
    }
    // queries 是真函数名键（严格）；writes 还含 R2b 的 `file::hardcoded0` 文件级伪键。
    for (const [group, allowPseudo] of [['queries', false], ['writes', true]]) {
      for (const { key, why } of allowLivenessViolations(allow[group], sourceOf, allowPseudo)) {
        add('R10', 'medium', key.split('::')[0], 0, key,
          `${group} 白名单键已腐化：${why}（函数/文件不存在却仍登记 ⇒ 假绿后门）`)
      }
    }
    // callSites 与 queries/writes 同族（都是"符号级豁免"），只是键是 `callee => caller` 双引用。
    for (const { key, why } of callSiteLivenessViolations(allow.callSites, sourceOf)) {
      add('R10', 'medium', key.split(' => ')[0].split('::')[0], 0, key,
        `callSites 白名单键已腐化：${why}（调用点不存在却仍登记 ⇒ 该豁免可被同名重建复用）`)
    }
    // uniques 的键是 `表名.字段名`：表/字段被改名后这条唯一域豁免同样会悬空。
    for (const { key, why } of uniqueLivenessViolations(allow.uniques, TABLE_FIELDS)) {
      add('R10', 'medium', 'stepby-axum/src/entity', 0, key,
        `uniques 白名单键已腐化：${why}（唯一域豁免悬空）`)
    }
  }

  // 去重（同规则+文件+行+符号）
  const seen = new Set()
  const deduped = findings.filter((f) => {
    const k = `${f.rule}|${f.file}|${f.line}|${f.symbol}`
    if (seen.has(k)) return false
    seen.add(k)
    return true
  })
  deduped.sort((a, b) =>
    a.rule.localeCompare(b.rule) || a.file.localeCompare(b.file) || a.line - b.line)

  // b188：采集面完整性闸必须在**任何写盘之前**——包括基线快照读取之后、writeReports 与
  // 游标落盘之前。目录读失败时直接退出，绝不把残缺的扫描结果写成新基线（否则下一轮
  // 拿残缺基线比对 ⇒ 假绿）。原来只在 gateAgainstBaseline 里查，但它在 writeReports 之后。
  assertScanComplete(FULL ? 'full' : 'scan')
  // 基线必须在落盘**之前**取（见 readBaseline 注释）
  const baselineSnapshot = GATE ? readBaseline() : null
  writeReports(deduped, { fullRun: FULL })
  if (GATE) gateAgainstBaseline(deduped, baselineSnapshot)
  fs.writeFileSync(CURSOR, JSON.stringify(nextCursor, null, 0))
}

// ---------------------------------------------------------------- CI 门禁

/**
 * 基线差集门禁（`--full --gate`）
 * ---------------------------------------------------------------
 * 设计取舍：原计划用 `--changed`（仅扫工作区变更文件）做 CI 门禁，但根仓对
 * `stepby-axum` / `stepby-vue` 只记录 gitlink，`git diff --name-only` 只报子模块
 * **目录名**而非内部文件 ⇒ 增量扫描在 PR 场景下会全量漏扫。故改为**全量确定性扫描
 * + 与 HEAD 已提交报告做差集**：新增（或同键计数上升）的非 info 候选即失败。
 *
 * 键口径见 `key()`（不带行号，R3 按前缀聚合）：避免"合法改动导致行号漂移"被误判为新增。
 * 候选减少（修复成功）不失败；`info` 级（R8 PASS 就绪度）不参与。
 */
/**
 * 基线对账的**三态判定**（纯函数，gate 与 selftest 共用同一份，b204 F4）。
 * - `UNRUN`：基线缺失 ⇒ 对账基准不存在，本轮一律不作数（EXIT 2），绝不返回 PASS。
 * - `BAD_BASELINE`：基线存在但不是全量产物 ⇒ 拿残缺基线对账 = 假绿（EXIT 1）。
 * - `COMPARE`：基线合法，进入差集比对。
 * 过去 `!baseline` 直接 return（放行），与体系内 e2e_assertion / tz_column /
 * config_parity 的"判据源缺失 ⇒ UNRUN"口径相反；这里收敛为单一判据。
 */
function baselineVerdict(baseline) {
  if (!baseline) return 'UNRUN'
  if (baseline.full !== true) return 'BAD_BASELINE'
  return 'COMPARE'
}

/** 基线快照：**必须在本轮产物落盘之前**读取。
 *  若在 writeReports 之后读工作区 JSON，等于拿"本轮结果"当基线 ⇒ 自己对自己，永远 PASS。 */
function readBaseline() {
  try {
    const raw = execFileSync(
      'git', ['-C', ROOT, 'show', 'HEAD:docs/optimization/tenant-audit.json'],
      { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 })
    return JSON.parse(raw)
  } catch { /* HEAD 无已提交基线 */ }
  try { return JSON.parse(fs.readFileSync(REPORT_JSON, 'utf8')) } catch { return null }
}

function gateAgainstBaseline(rows, baseline) {
  // b188：双保险——主闸 assertScanComplete 已在 run() 的任何写盘之前调用；这里再查一次，
  // 防止将来有人把 gateAgainstBaseline 单独拎出来用时漏掉完整性前提。
  assertScanComplete('gate')
  if (!FULL) {
    console.error('[gate] FAIL：`--gate` 必须与 `--full` 同用。')
    console.error('  原因：增量模式只扫 mtime/size 变动的文件，R1/R2/R9 基本不产候选，')
    console.error('        与基线做差集必然"零新增"⇒ **假绿**。b74 实证：审计器基线停在 2026-09-28，')
    console.error('        其后各批按增量口径记的"PASS（基线键 0 → 0）"掩盖了 30 条积压候选。')
    console.error('  处置：`node scripts/tenant-audit.mjs --full --gate`')
    process.exit(1)
  }
  // 键口径：R3 是"前缀聚合行"（`file` 为多位置拼接串，位置漂移会误判新增），
  // 故按前缀（symbol）建键；其余规则按 `rule|file|symbol`（不带行号）。
  const key = (f) => (f.rule === 'R3'
    ? `${f.rule}|${f.symbol}`
    : `${f.rule}|${f.file}|${f.symbol}`)
  const count = (list) => {
    const m = new Map()
    for (const f of list || []) {
      if (f.severity === 'info') continue
      m.set(key(f), (m.get(key(f)) || 0) + 1)
    }
    return m
  }
  const cur = count(rows)
  const verdict = baselineVerdict(baseline)
  if (verdict === 'UNRUN') {
    // b204 F4：基线缺失过去直接 return（=放行），与全体系"判据源缺失 ⇒ UNRUN 不作数"口径相反——
    // 新克隆/基线被误删/在未含基线的分支上跑 CI 时，cur 有几条都无所谓，永久假绿。
    // 现在改为 EXIT 2（本轮不作数），首次建档走显式 `--full`（无 --gate）通道，两者不混。
    console.error('[gate] UNRUN：HEAD 与工作区都没有已提交的基线报告 ⇒ 对账基准缺失，本轮不作数（EXIT 2）。')
    console.error('  原因：拿不到基线时"零新增"是恒真的——cur 有几条都放行（b204 F4 假绿）。')
    console.error('  处置：先 `node scripts/tenant-audit.mjs --full` 生成并提交基线，再启用 `--full --gate`。')
    process.exit(2)
  }
  if (verdict === 'BAD_BASELINE') {
    console.error('[gate] FAIL：HEAD 基线不是全量扫描产物（`full` 字段缺失或非 true）⇒ 与它做差集等于假绿。')
    console.error(`  基线：generatedAt=${baseline.generatedAt} scannedFiles=${baseline.scannedFiles} skippedFiles=${baseline.skippedFiles}`)
    console.error('  处置：`node scripts/tenant-audit.mjs --full` 重新生成并提交基线，再启用门禁。')
    process.exit(1)
  }
  const base = count(baseline.findings)
  const regressions = []
  for (const [k, n] of cur) {
    const b = base.get(k) || 0
    if (n > b) regressions.push(`${k}（基线 ${b} → 当前 ${n}）`)
  }
  if (regressions.length) {
    console.error(`[gate] FAIL：租户隔离候选新增 ${regressions.length} 项（非 info 级）`)
    for (const r of regressions) console.error(`  - ${r}`)
    console.error('  处置：修复后重跑 `node scripts/tenant-audit.mjs --full` 并提交新报告；')
    console.error('        确属平台级共享/有意为之，登记 `scripts/tenant-audit-allow.json` 并写明理由。')
    process.exitCode = 1
  } else {
    console.log(`[gate] PASS：无新增候选（基线键 ${base.size} → 当前 ${cur.size}，`
      + `本轮全量扫 ${scannedFiles} 文件 / 候选 ${rows.length} 条）`)
  }
}

// ---------------------------------------------------------------- 报告

/**
 * 「跑过一次」与「结论变了」必须是两件事（b84 收口 N-32）。
 *
 * 旧行为：`--full` 每次都把 `docs/optimization/tenant-audit.{json,md}` 重写一遍，
 * 连 `generatedAt` 一起刷新 ⇒ 跑完门禁**工作树必然变脏**，而 `scannedFiles` 等实质字段
 * 完全相同（b83 实测 `git status` 2 项、`--stat` 各 1 行）。收口时只能二选一：
 * 提交一个零信息量的时间戳，或 `git checkout --` 还原——两者都把"留痕"写成了噪声，
 * 而噪声判据的结局是被绕过。
 *
 * 修法是让**留痕字段只在事实变化时更新**：剥掉时间戳后内容逐字节相同 ⇒ 不落盘。
 * 于是 diff 非空就等价于"结论真的变了"，`generatedAt` 也从"上次谁跑过"变成
 * "上次结论变化发生在何时"（信息量更高）。`--gate` 的基线读的是 HEAD，本函数不影响对账口径。
 *
 * @returns {boolean} true = 已写入（结论有变或首次生成）；false = 内容等价，保持原样
 */
function writeIfFindingsChanged(path, content, stripVolatile) {
  let prev = null
  try {
    prev = fs.readFileSync(path, 'utf8')
  } catch {
    /* 文件不存在 / 读不到 ⇒ 按"有变"处理，首次生成必须落盘 */
  }
  if (prev !== null) {
    let same = false
    try {
      same = stripVolatile(prev) === stripVolatile(content)
    } catch {
      same = false // 旧文件内容解析不了（历史 schema）⇒ 覆盖它，不得静默保留坏产物
    }
    if (same) return false
  }
  fs.writeFileSync(path, content)
  return true
}

const stripJsonStamp = (s) => {
  const { generatedAt, ...rest } = JSON.parse(s)
  return JSON.stringify(rest, null, 2)
}
const stripMdStamp = (s) => s.replace(/^- 生成时间：.*$/m, '- 生成时间：<stripped>')

/**
 * 基线 JSON 的**唯一构造点**（自检 ⑬/⑭ 直接驱动它，不在自检里抄第二份字段表——
 * 两处实现必漂，同 `dataset-window.mjs` 那条纪律）。
 *
 * 易变字段只允许 `generatedAt` 一个：其余字段要么是真事实（findings/scannedFiles），
 * 要么是合法性标记（full）。写进本机绝对路径（旧版里的 `root: ROOT`）会让
 * "换一台机器跑同一次扫描"也变成"结论变了"，所以这里刻意不放。
 */
function buildBaselineJson(rows, byRule, { fullRun, now }) {
  return {
    generatedAt: now,
    // `full` 是**基线合法性标记**：增量跑只扫 mtime/size 变动的文件，R1/R2/R9 大概率一条不产，
    // 若允许这种局部产物覆盖 CI 基线，下一轮 `--gate` 就是拿"局部"对"局部"，永久假绿（b74 实证）。
    full: fullRun,
    scannedFiles, skippedFiles,
    totals: Object.fromEntries(Object.entries(byRule).map(([k, v]) => [k, v.length])),
    findings: rows,
  }
}

function writeReports(rows, { fullRun }) {
  const byRule = {}
  for (const r of rows) (byRule[r.rule] ||= []).push(r)

  const json = buildBaselineJson(rows, byRule, { fullRun, now: new Date().toISOString() })
  const jsonPath = fullRun ? REPORT_JSON : INCREMENTAL_JSON
  const jsonWritten = writeIfFindingsChanged(jsonPath, JSON.stringify(json, null, 2), stripJsonStamp)

  const RULE_TITLE = {
    R1: 'R1 查询过滤可达性（读路径无租户过滤）',
    R2: 'R2 写路径归属（落库未写 tenant_id）',
    R3: 'R3 Redis key 命名空间租户维度',
    R4: 'R4 迁移 ↔ AppInitializer 双源一致性',
    R5: 'R5 唯一域未含 tenant_id',
    R6: 'R6 前端租户感知普查（信息级）',
    R7: 'R7 会话/令牌结构体缺租户标识',
    R8: 'R8 Phase 3 就绪度断言（§27 五项决策 + 提权/门禁断言 ↔ 代码现状）',
    R9: 'R9 白名单函数的调用点复核锁（R1 函数级豁免的补偿规则）',
    R10: 'R10 白名单活性（登记指向的符号/表字段是否还存在）（b341）',
  }
  // 渲染面必须由 RULE_TITLE 单一事实源驱动：此前渲染循环硬编码 R1..R9，b341 新增 R10 后
  // 候选进了 JSON 却不进 MD 正文（"候选 9 条"而正文只有 8 条可读）——规则数与标题表两处
  // 各写一遍，必然在新增规则时漂移。反过来，产出了候选却没有标题同样是静默丢面，当场自曝。
  const untitled = Object.keys(byRule).filter((r) => !RULE_TITLE[r])
  if (untitled.length) {
    throw new Error(`规则 ${untitled.join(',')} 产出了候选但 RULE_TITLE 无标题 ⇒ MD 报告会静默丢面`)
  }
  const lines = []
  lines.push('# 多租户隔离审计报告（自动扫描候选）')
  lines.push('')
  lines.push(`- 生成时间：${new Date().toISOString()}`)
  lines.push(`- 扫描文件：${scannedFiles}（跳过未变更 ${skippedFiles}）`)
  lines.push(`- 候选总计：${rows.length}`)
  lines.push(`- 规则命中：${Object.entries(byRule).map(([k, v]) => `${k}=${v.length}`).join('，') || '无'}`)
  // 白名单规模（b341）：报告只写"候选"时，读者无法判断"0 候选"是判据严还是白名单太宽。
  // 规模是静态事实（不随本轮结论变），键的活性由 R10 判 ⇒ 两者配合才读得出"豁免面有多大"。
  const allowSize = ['queries', 'writes', 'callSites', 'uniques', 'redisKeys', 'roleKeyAdmin']
    .map((k) => `${k} ${(allow[k] || []).filter((e) => !e.startsWith('_doc')).length}`)
    .join(' / ')
  lines.push(`- 白名单规模：${allowSize}（键活性见 R10）`)
  lines.push('')
  lines.push('> 本报告为**候选集**：每条均需回代码人工复核后才可写入定案文档。')
  lines.push('> 白名单见 `scripts/tenant-audit-allow.json`。')
  lines.push('')
  for (const rule of Object.keys(RULE_TITLE)) {
    const list = byRule[rule] || []
    lines.push(`## ${RULE_TITLE[rule]}（${list.length}）`)
    lines.push('')
    if (!list.length) { lines.push('无候选。'); lines.push(''); continue }
    lines.push('| 严重度 | 位置 | 符号 | 说明 |')
    lines.push('| --- | --- | --- | --- |')
    for (const f of list) {
      const loc = f.line ? `${f.file}:${f.line}` : f.file
      lines.push(`| ${f.severity} | ${mdCell(loc)} | ${mdCell(f.symbol)} | ${mdCell(f.evidence)} |`)
    }
    lines.push('')
  }
  const mdPath = fullRun ? REPORT_MD : INCREMENTAL_MD
  const mdWritten = writeIfFindingsChanged(mdPath, lines.join('\n'), stripMdStamp)
  console.log(`候选 ${rows.length} 条 → ${rel(mdPath)}${mdWritten ? '' : '（结论未变，报告保持原样）'}`)
  if (jsonWritten !== mdWritten) {
    // 两份产物的"变/没变"必须同向：只有一份变说明剥离口径漏了某个易变字段
    // （那会让工作树半脏，正是本函数要消灭的形态），当场自曝。
    console.log('[warn] JSON 与 MD 的变更判定不一致 ⇒ 检查 stripVolatile 是否漏剥易变字段')
  }
  if (!fullRun) {
    console.log('[warn] 增量跑**不覆盖**权威基线（tenant-audit-report.md / tenant-audit.json）；'
      + '门禁必须 `--full --gate`，局部产物只落 tenant-audit.incremental.*')
  }
  console.log(`规则命中：${Object.entries(byRule).map(([k, v]) => `${k}=${v.length}`).join('，') || '无'}`)
}

// ---------------------------------------------------------------- 自检（证明判据不是虚锁）

/** `--selftest`：把 R3 / R9 的**分类判据**喂合成样本，双向断言
 *  "该报的恰好报、不该报的一处不报"。与 `view_reachability_selftest.py`、
 *  `e2e_assertion_scan.py --selftest`、`md_table_guard.py --selftest` 同一纪律：
 *  b74 实证 R3 的 `report:` 与 R9 的 8/9 条都是**判据本身错**，
 *  若不双向锁死，下一批同类字面量还会再淹一次。 */
function selftest() {
  const fail = (msg) => { console.error(`SELFTEST FAIL：${msg}`); process.exit(1) }
  const checks = []
  const expect = (name, got, want) => {
    checks.push({ name, got, want })
    if (got !== want) fail(`${name}：期望 ${want}，实际 ${got}`)
  }

  // --- b185 增量游标：读失败不得推进游标（fail-open 回归）+ 未变化跳过者仍须登记 ---
  expect('游标: 未变化且读成功 ⇒ 跳过扫描但保留游标（advance=true 防塌缩）',
    JSON.stringify(cursorDecision('S1', 'S1', 'code', false, false)),
    JSON.stringify({ skip: true, advance: true }))
  expect('游标: 读成功且 sig 变了 ⇒ 扫描并推进',
    JSON.stringify(cursorDecision('S0', 'S1', 'code', false, false)),
    JSON.stringify({ skip: false, advance: true }))
  // 核心回归①：旧实现无条件 advance ⇒ 读失败被标"已审"永久漏审；现在 advance=false 下次重试
  expect('游标: 读失败 ⇒ 不跳过、不推进（下次必须重试）',
    JSON.stringify(cursorDecision('S1', 'S1', null, false, false)),
    JSON.stringify({ skip: false, advance: false }))
  // 核心回归②：sig 变了但读失败 ⇒ 同样不推进（不能把没审成功的新版本标成已审）
  expect('游标: sig 变 + 读失败 ⇒ 不跳过、不推进',
    JSON.stringify(cursorDecision('S0', 'S1', null, false, false)),
    JSON.stringify({ skip: false, advance: false }))
  expect('游标: full 模式忽略游标、读成功必推进',
    JSON.stringify(cursorDecision('S1', 'S1', 'code', true, false)),
    JSON.stringify({ skip: false, advance: true }))
  expect('游标: full 模式读失败仍不推进',
    JSON.stringify(cursorDecision('S1', 'S1', null, true, false)),
    JSON.stringify({ skip: false, advance: false }))

  // --- b188：目录级 walk 读失败必须登记（fail-closed，不折叠成"无文件"）---
  {
    const before = WALK_ERRORS.length
    const missing = path.join(os.tmpdir(), `stepby-tenant-audit-no-such-dir-${process.pid}-${Date.now()}`)
    const collected = []
    expect('完整性闸：无读失败时摘要为 null（不误报）', walkErrorSummary(), null)
    walk(missing, ['.rs'], collected)
    expect('walk: 读失败的目录必须登记到 WALK_ERRORS（不是静默返回空）', WALK_ERRORS.length > before, true)
    expect('walk: 读失败目录不得产出任何文件', collected.length, 0)
    expect('完整性闸：有读失败时摘要非空且点名目录（fail-closed）',
      typeof walkErrorSummary() === 'string' && walkErrorSummary().includes(missing), true)
    WALK_ERRORS.length = before // 复位，避免污染后续自检
    expect('完整性闸：复位后摘要回到 null', walkErrorSummary(), null)
  }
  // --- b188：完整性闸必须在任何写盘之前（形状锁，防"检查写了但顺序反了"的假绿）---
  {
    const selfSrc = fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'tenant-audit.mjs'), 'utf8')
    const guardAt = selfSrc.indexOf('assertScanComplete(FULL')
    const writeAt = selfSrc.indexOf('writeReports(deduped')
    const cursorAt = selfSrc.indexOf("fs.writeFileSync(CURSOR, JSON.stringify(nextCursor")
    expect('完整性闸形状：run() 里 guard 必须出现（找不到=没接线）', guardAt >= 0, true)
    expect('完整性闸形状：guard 必须早于 writeReports', guardAt >= 0 && guardAt < writeAt, true)
    expect('完整性闸形状：guard 必须早于游标落盘', guardAt >= 0 && guardAt < cursorAt, true)
  }

  // --- R3 不该报的三种权限键上下文 ---
  const matrixRegion = [
    'pub const TENANT_FILTER_MATRIX: &[(&str, &str, TenantFilterTier)] = &[',
    '    ("system:user:", "sys_user", TenantFilterTier::Covered),',
    '    (',
    '        "report:",',
    '        "report_dataset/report_dashboard",',
    '        TenantFilterTier::Covered,',
    '    ),',
  ]
  expect('矩阵区前缀不算 Redis 键', r3ClassifyLines(matrixRegion).some((c) => c.keyContext), false)
  expect('菜单种子 perms 行不算 Redis 键',
    r3ClassifyLines(['            perms: "report:dataset:list",']).some((c) => c.keyContext), false)
  expect('权限路由表行不算 Redis 键',
    r3ClassifyLines(['    ("GET", "/report/dataset/list", "report:dataset:list"),'])
      .some((c) => c.keyContext), false)
  expect('重资源闸门标签不算 Redis 键',
    r3ClassifyLines(['            HeavyEntry::ReportSnapshot => "report:snapshot",'])
      .some((c) => c.keyContext), false)
  expect('断言里的比对串不算 Redis 键',
    r3ClassifyLines(['        format!("x").contains("report:snapshot"),'])
      .some((c) => c.keyContext), false)

  // --- R3 必须报的真实键构造 ---
  const badKey = ['    let k = format!("report:{}", id);']
  const bad = r3ClassifyLines(badKey)[0]
  expect('format! 构造进键上下文', bad.keyContext, true)
  expect('无 tid 的构造记为 noTid', bad.hasTid, false)
  const goodKey = r3ClassifyLines(['    let k = format!("report:{}:{}", tenant_id, id);'])[0]
  expect('带 tenant_id 的构造记为 hasTid', goodKey.hasTid, true)

  // --- R3 采集面 = 生产码视图（b89 立案）---
  // 立的案：门禁把 features.rs **用例表**里的 `"report:dataset:list"` 读成"report: 前缀无 tid"的
  // medium 候选（R3 是七条规则里唯一没走 stripTests 的那一条）。修法只补采集面，判据一条没放宽：
  // 生产码上同样的形状必须照常报，否则这条修复就是把 R3 关掉。
  const withTests = [
    'fn build_key(id: i64) -> String {',
    '    format!("report:{}", id)',
    '}',
    '#[cfg(test)]',
    'mod tests {',
    '    fn cases() -> [(&str, &str); 2] { [("flow.designer", "report:dataset:list")] }',
    '}',
  ].join('\n')
  const hits = r3KeyHits(withTests)
  expect('R3 只从生产码取键构造点（测试样本不得凑候选）', hits.length, 1)
  expect('留下的那一条行号仍是原文件的行号', hits[0] && hits[0].line, 2)
  expect('摘掉属性行 ⇒ 测试样本立刻进面（证明这一支真由刀口管住，不是恒 1）',
    r3KeyHits(withTests.replace('#[cfg(test)]\n', '')).length, 2)

  // 刀口只能落在代码上（AGENTS 前言 ⑬ 在 JS 侧的同一课）：
  // 原实现是 code.indexOf('#[cfg(test)]')，于是注释里为过 rustdoc 而写的同名字面量
  // 会把那一行之后的**生产码**从采集面删干净。实测本仓有 9 个 .rs 命中这一形状
  // （outbound_client.rs 注释在 29 行、真属性在 114 行 ⇒ 85 行生产码从未进过任何规则视野）。
  const commentDecides = [
    '//! 采集口径：本文件 `#[cfg(test)]` 用例住在本文件末尾。',
    'fn build_key(id: i64) -> String {',
    '    format!("report:{}", id)',
    '}',
  ].join('\n')
  expect('注释里的 #[cfg(test)] 不得成为截断点（否则生产码静默消失）',
    r3KeyHits(commentDecides).length, 1)
  expect('没有任何 cfg(test) 属性的文件整份可见',
    r3KeyHits('fn a() { format!("report:{}", 1) }\nfn b() { format!("report:{}", 2) }\n').length, 2)
  // 方向取"宁可多算生产码"：非逐字符等于 `#[cfg(test)]` 的属性一律不截。
  expect('#[cfg(all(test, feature = "x"))] 不参与截断（多算比漏算安全）',
    r3KeyHits('fn a() { format!("report:{}", 1) }\n#[cfg(all(test, feature = "mock"))]\nconst CASES: &str = "report:x";\n').length, 2)

  // b217 S1：声明形 `#[cfg(test)] mod X;` 之后的生产码必须留在采集面。
  // 旧实现 slice(0, 属性行) 把它整段砍掉——与 prod_face.prod_spans 的 b89 立案同族。
  const declThenProd = [
    'fn prod_a() {}',
    '#[cfg(test)]',
    'mod fixtures;',
    'fn build_key(id: i64) -> String { format!("report:{}", id) }',
  ].join('\n')
  const declStripped = stripTests(declThenProd)
  expect('声明形只砍属性+声明两行，其后生产函数仍在视野（b217 S1 反控）',
    declStripped.includes('fn build_key'), true)
  expect('声明形下面的测试模块名确实被剔除',
    declStripped.includes('mod fixtures'), false)
  expect('声明形截断后 R3 仍能抓到被藏住的无 tid 键（证明已修假绿）',
    r3KeyHits(declStripped).length, 1)
  // b218 P1：函数/方法形属性（#[cfg(test)] fn）不是测试模块——其后生产码必须留在采集面。
  // 旧实现把函数形当模块块砍到 EOF，实测 permission.rs 丢 1643 行生产码。
  const fnShape = [
    'fn prod_a() {}',
    '#[cfg(test)]',
    'pub(crate) fn all_required_perm_keys() -> Vec<&str> { vec![] }',
    'fn is_login_only_path(path: &str) -> bool { path.starts_with("/login") }',
    'fn build_key(id: i64) -> String { format!("report:{}", id) }',
  ].join('\n')
  const fnStripped = stripTests(fnShape)
  expect('b218：函数形 cfg(test) 之后的生产函数仍在视野',
    fnStripped.includes('fn is_login_only_path') && fnStripped.includes('fn build_key'), true)
  expect('b218：函数形之后 R3 仍抓得到无 tid 键（采集面没被砍空）',
    r3KeyHits(fnStripped).length, 1)
  expect('真实 permission.rs 的函数形属性后生产码不被砍（回归）',
    stripTests(fs.readFileSync('stepby-axum/src/middleware/permission.rs', 'utf8'))
      .includes('fn is_login_only_path'), true)
  // 块形仍必须整块砍（方向不变：测试样本不得凑候选）
  const blockForm = [
    'fn prod_a() {}',
    '#[cfg(test)]',
    'mod tests {',
    '  fn cases() { let _ = "report:x"; }',
    '}',
    'fn prod_b() {}',
  ].join('\n')
  const blockStripped = stripTests(blockForm)
  expect('b218：块形砍整个测试块到闭合行（剥注释+字符串配平）',
    blockStripped.includes('cases()'), false)
  expect('b218：块形闭合后的生产码必须恢复进面（修复前一刀砍到 EOF 是假绿）',
    blockStripped.includes('fn prod_b'), true)
  // 反控：文档注释里的花括号不得让测试模块"假闭合"——真实文件里 mod 到 EOF 才闭合，
  // 用原文配平会在 140 行假闭合、把模块内的 fn_item_ranges 漏进采集面（b218 实测）。
  const commentBrace = [
    'fn prod_a() {}',
    '#[cfg(test)]',
    'mod tests {',
    '  /// 注释里有个花括号 { 不算代码块',
    '  fn cases() { let _ = "report:x"; }',
    '}',
    'fn prod_b() {}',
  ].join('\n')
  expect('b218：注释里的花括号不参与配平，测试函数不漏进面',
    stripTests(commentBrace).includes('fn cases()'), false)
  expect('真实 api_contract_guard.rs 的测试模块函数不因本修复漏进采集面（防误报回归）',
    stripTests(fs.readFileSync('stepby-axum/src/handler/api_contract_guard.rs', 'utf8'))
      .includes('fn fn_item_ranges'), false)

  // --- 采集面：测试专属模块与 migration crate 不参与 R3（b94 立案）---
  // 立的案：`src/integration_tests/**` 只在 `cargo test` 下编译，却被当生产码扫描 ⇒
  // 集成用例里的权限键 `"report:dashboard:view"` 被读成"无 tid 的 Redis 前缀"；
  // migration crate 只产 DDL/种子（权限键是 SQL 值），同样不构造运行期 Redis 键。
  // 修的是**采集面**，规则一条没放宽：真实 `format!("report:{}", id)` 仍必须报。
  const libSynth = [
    '#[cfg(test)]',
    'mod integration_tests;',
    '#[cfg(test)]',
    'pub mod other_tests;',
    'mod production;',
    '//! 注释里的 #[cfg(test)] mod fake; 不得算声明',
  ].join('\n')
  const synthNames = testOnlyModuleNames(libSynth)
  expect('由 #[cfg(test)] mod 声明派生测试模块（含 pub）',
    synthNames.includes('integration_tests') && synthNames.includes('other_tests'), true)
  expect('非测试 mod 不得被排除', synthNames.includes('production'), false)
  expect('注释行里的 #[cfg(test)] mod 不参与派生', synthNames.includes('fake'), false)
  expect('真实树：integration_tests 属于测试专属（b94 的新集成用例必须被排除）',
    isTestOnlySource('stepby-axum/src/integration_tests/report_dataset.rs'), true)
  expect('真实树：service 生产文件必须留在采集面',
    isTestOnlySource('stepby-axum/src/service/sys_notice_service.rs'), false)
  expect('真实 lib.rs 的集成测试模块已被识别', testOnlyNames().includes('integration_tests'), true)
  expect('真实迁移文件里的权限键不进入 R3 采集面',
    r3ScansFile('stepby-axum/migration/src/migrations/m20261026_000002_report_dashboard_write_perm.rs'), false)
  expect('服务端生产码仍参与 R3', r3ScansFile('stepby-axum/src/common/perm_cache.rs'), true)

  // --- R9 命名空间限定 ---
  const entityOnly = referencedModules(
    'use crate::entity::sys_oauth_user::{Column, Entity};')
  const repoNs = calleeNamespace('stepby-axum/src/repository/sys_oauth_user.rs')
  expect('仅 entity 导入不构成 repository 调用方', entityOnly.includes(repoNs), false)
  expect('同名的 entity 引用被记为 entity 命名空间',
    entityOnly.includes('entity:sys_oauth_user'), true)
  const repoRef = referencedModules('use crate::repository::sys_role::Entity as E;')
  expect('真实 repository 引用可被识别（否则 R9 漏报）',
    repoRef.includes(calleeNamespace('stepby-axum/src/repository/sys_role.rs')), true)
  const groupRef = referencedModules('use crate::repository::{sys_role, sys_user};')
  expect('花括号分组引用逐个识别', groupRef.includes('repository:sys_user'), true)
  const knownRepos = new Set(['menu', 'role', 'dict_data', 'dict', 'data'])
  expect('R9 接收者明确指向另一仓储时排除误配（menu_repo vs sys_role）',
    receiverIsDifferentRepo('menu_repo', 'stepby-axum/src/repository/sys_role.rs', knownRepos), true)
  expect('R9 接收者属于被调仓储时不能误排除（role_repo vs sys_role）',
    receiverIsDifferentRepo('role_repo', 'stepby-axum/src/repository/sys_role.rs', knownRepos), false)
  expect('R9 接收者为复合仓储名时按分段匹配（dict_data_repo vs sys_dict_data）',
    receiverIsDifferentRepo('dict_data_repo', 'stepby-axum/src/repository/sys_dict_data.rs', knownRepos), false)
  expect('R9 泛化/未知接收者保守放行（repo / recorder / self）',
    ['repo', 'recorder', 'self', ''].every((r) =>
      !receiverIsDifferentRepo(r, 'stepby-axum/src/repository/sys_role.rs', knownRepos)), true)

  // --- R5 唯一域：生产 DDL 必报、测试样本必不报（b77 加 stripTests 口径时补的对照组）---
  const tt = new Set(['sys_config'])
  expect('R5 抓到租户表上的裸唯一索引',
    r5UniqueIndexHits('    "CREATE UNIQUE INDEX uk_a ON sys_config (config_key)"', tt).length, 1)
  expect('R5 放过含 tenant_id 的复合唯一',
    r5UniqueIndexHits('CREATE UNIQUE INDEX uk_b ON sys_config (tenant_id, config_key)', tt).length, 0)
  expect('R5 不碰非租户表',
    r5UniqueIndexHits('CREATE UNIQUE INDEX uk_c ON not_a_tenant_table (c)', new Set(['sys_config'])).length, 0)
  expect('R5 不把 #[cfg(test)] 之后的样本当缺陷',
    r5UniqueIndexHits(stripTests(
      'fn up() {}\n#[cfg(test)]\nmod tests {\n    const S: &str = "CREATE UNIQUE INDEX uk_d ON sys_config (config_key)";\n}\n',
    ), tt).length, 0)

  // --- 报告落盘形态（b84 收口 N-32）："跑过一次"与"结论变了"必须是两件事 ---
  {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'tenant-audit-write-'))
    const f = path.join(dir, 'x.json')
    const rows = [{ rule: 'R3', file: 'a.rs', symbol: 'k', severity: 'low' }]
    const byRule = { R3: rows }
    const at = (stamp) => JSON.stringify(buildBaselineJson(rows, byRule, { fullRun: true, now: stamp }), null, 2)
    expect('落盘：首次生成必须写',
      writeIfFindingsChanged(f, at('2026-01-01T00:00:00.000Z'), stripJsonStamp), true)
    expect('落盘：只换时间戳不得写（否则每跑一次门禁就把工作树弄脏一次）',
      writeIfFindingsChanged(f, at('2026-09-09T00:00:00.000Z'), stripJsonStamp), false)
    expect('落盘：磁盘上的内容确实还是第一次那份（时间戳没被刷新）',
      fs.readFileSync(f, 'utf8').includes('2026-01-01T00:00:00.000Z'), true)
    const changed = JSON.stringify(
      buildBaselineJson([...rows, { rule: 'R1', file: 'b.rs', symbol: 'f', severity: 'high' }],
        { R3: rows, R1: [{ rule: 'R1' }] }, { fullRun: true, now: '2026-09-09T00:00:00.000Z' }), null, 2)
    expect('落盘：结论真的变了必须写',
      writeIfFindingsChanged(f, changed, stripJsonStamp), true)
    expect('落盘：旧产物是坏 JSON 时必须覆盖而不是保留',
      writeIfFindingsChanged(f, '{ 坏产物', stripJsonStamp), true)
    fs.rmSync(dir, { recursive: true, force: true })
  }
  // 易变字段只许一个，且产物里不得出现本机绝对路径（换机器就"变了"的那种脏）
  {
    const a = JSON.stringify(buildBaselineJson([], {}, { fullRun: true, now: '2026-01-01T00:00:00.000Z' }), null, 2)
    const b = JSON.stringify(buildBaselineJson([], {}, { fullRun: true, now: '2026-09-09T00:00:00.000Z' }), null, 2)
    expect('基线：除 generatedAt 外不得有任何字段随时间变化', stripJsonStamp(a) === stripJsonStamp(b), true)
    expect('基线：不得写入本机绝对路径（旧版 root: ROOT 让换机器即"结论变了"）',
      a.includes(ROOT) || /^[A-Za-z]:\\\\/m.test(a), false)
  }

  // b204 F4：基线三态判定——缺失/残缺/合法各归其位，缺失绝不能落到 PASS。
  expect('F4 基线缺失判 UNRUN（不是 PASS，不是 FAIL）', baselineVerdict(null), 'UNRUN')
  expect('F4 基线 full 非 true 判 BAD_BASELINE', baselineVerdict({ full: false }), 'BAD_BASELINE')
  expect('F4 基线没有 full 字段判 BAD_BASELINE', baselineVerdict({}), 'BAD_BASELINE')
  expect('F4 合法全量基线进入比对', baselineVerdict({ full: true, findings: [] }), 'COMPARE')

  // b341 R10：queries 白名单活性。真树正控 + 合成 victim（函数被改名/文件消失）
  // 双向——没有这条，"删掉旧键"只是一次性清洁，下次改名仍会留下假绿后门。
  {
    const sources = {
      'repo/a.rs': 'pub async fn find_active_by_ids_conn<C>(&self) {}',
      'repo/b.rs': 'pub async fn keep_me(&self) {}',
    }
    const sourceOf = (f) => (f in sources ? sources[f] : null)
    const good = ['repo/a.rs::find_active_by_ids_conn', 'repo/b.rs::keep_me', '_doc: something', 'dual:t']
    expect('R10 真键 + 格式例外不报', allowLivenessViolations(good, sourceOf).length, 0)
    const victimFn = ['repo/a.rs::find_active_by_id_conn'] // 曾把复数版改成单数版（真树实测形状）
    const v1 = allowLivenessViolations(victimFn, sourceOf)
    expect('R10 victim 函数已改名必须报', v1.length, 1)
    expect('R10 victim 原因=函数不存在', v1[0]?.why, '函数不存在')
    const victimFile = ['repo/gone.rs::find_by_id']
    const v2 = allowLivenessViolations(victimFile, sourceOf)
    expect('R10 victim 文件消失必须报', v2.length, 1)
    expect('R10 victim 原因=文件不存在', v2[0]?.why, '文件不存在')
    // 注释里的假函数不得喂饱判据（b138/b280「注释也在采集面里」同族）——真树曾实测
    // 全文正则会被 `// fn ghost_conn(` 骗过造成假绿。
    expect('R10 注释里的假函数名必须报（代码视图，不是全文正则）',
      allowLivenessViolations(['repo/a.rs::ghost_conn'], (f) =>
        (f === 'repo/a.rs' ? '// fn ghost_conn(\n/* fn ghost2() */\npub async fn real_conn() {}' : null)).length, 1)
    // writes 分组的 `file::hardcoded0` 是 R2b 的文件级伪键：allowPseudo=true 时合法，
    // false（queries 严格形态）时必须报——双向防止"伪键豁免"被误用到真函数名上。
    const pseudo = ['repo/a.rs::hardcoded0']
    expect('R10 writes 伪键 hardcoded0 合法（文件存在）', allowLivenessViolations(pseudo, sourceOf, true).length, 0)
    expect('R10 queries 严格形态下伪键必须报', allowLivenessViolations(pseudo, sourceOf, false).length, 1)
    expect('R10 writes 伪键文件消失仍须报', allowLivenessViolations(['repo/gone.rs::hardcoded0'], sourceOf, true).length, 1)
    // 采集面自证：真树 121 键，判据必须真的遍历它们（空分母不叫绿）
    expect('R10 真树 allow.queries 非空（采集面失效）', allow.queries.length > 0, true)
    // 同族：callSites 是 `callee => caller` 双引用键（b341 实测真树腐化 1 条：
    // `sys_user_pref_service::filter_receivable` 在收口零调用者时被删，键留着）；
    // uniques 是 `表名.字段名`（表/字段改名后同样悬空）。两组都不是 queries 的副本，
    // 但"白名单键必须指向现存符号"是同一判据，必须一起判。
    const cs = (k) => callSiteLivenessViolations(k, sourceOf)
    expect('R10 callSites 双侧存在不报', cs(['repo/a.rs::find_active_by_ids_conn => repo/b.rs::keep_me']).length, 0)
    const csCallee = cs(['repo/a.rs::ghost_conn => repo/b.rs::keep_me'])
    expect('R10 callSites callee 腐化必须报', csCallee.length, 1)
    expect('R10 callSites callee 腐化原因', csCallee[0]?.why, '函数不存在')
    const csCaller = cs(['repo/a.rs::find_active_by_ids_conn => repo/b.rs::gone_caller'])
    expect('R10 callSites caller 腐化必须报', csCaller.length, 1)
    expect('R10 callSites 格式错必须报', cs(['repo/a.rs::x']).length, 1)
    const tf = new Map([['sys_user', new Set(['id', 'user_name'])]])
    expect('R10 uniques 表字段存在不报', uniqueLivenessViolations(['sys_user.user_name', 'sys_user.(sql)'], tf).length, 0)
    const uT = uniqueLivenessViolations(['sys_gone.user_name'], tf)
    expect('R10 uniques 表消失必须报', uT.length, 1)
    expect('R10 uniques 表消失原因', uT[0]?.why, '表 sys_gone 无实体')
    const uF = uniqueLivenessViolations(['sys_user.nick_name'], tf)
    expect('R10 uniques 字段改名必须报', uF.length, 1)
    expect('R10 uniques 字段改名原因', uF[0]?.why, '表 sys_user 无字段 nick_name')
    // 渲染面形状锁：MD 正文的规则清单必须由 RULE_TITLE 单一事实源驱动。b341 实测反例——
    // 循环硬编码 `['R1'..'R9']` 而 RULE_TITLE 之外新增了 R10 ⇒ 候选计入"候选 9 条"却不进正文，
    // 门禁读 JSON 是红的、人看报告看不到那一条。加规则只加标题、不再两处各写一遍。
    {
      const selfSrc = fs.readFileSync(path.join(path.dirname(fileURLToPath(import.meta.url)), 'tenant-audit.mjs'), 'utf8')
      expect('R10 形状：报告渲染循环必须由 RULE_TITLE 驱动',
        selfSrc.includes('for (const rule of Object.keys(RULE_TITLE))'), true)
      expect('R10 形状：不得回退成硬编码规则数组（新增规则会静默丢面）',
        /for \(const rule of \['R1'/.test(selfSrc), false)
    }
  }

  console.log(`自检 ${checks.length} 条双向判据全部符合`
    + '（R3 非键噪声 5 类不报 / 真实键构造 2 类必报 / R3 采集面=生产码视图 3 类（含"注释不得决定刀口"） /'
    + ' R9 命名空间 8 条 / R5 唯一域 4 条 / 报告落盘形态 5 条 + 易变字段 2 条 /'
    + ' b185 增量游标 6 条（读失败不跳过不推进 / 未变化跳过者仍登记防塌缩 / full 双向） /'
    + ' b341 R10 白名单活性（真键正控 / 函数改名 / 文件消失 / 注释假函数不喂饱判据 / 伪键双形态 / 采集面自证 / callSites 双侧 / uniques 表字段 / 渲染面单源；条数以首行总数为准，此处不再写死））')
  console.log('SYNTH_OK')
}

if (flag('selftest')) selftest()
else run()
