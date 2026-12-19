#!/usr/bin/env node
/**
 * 全链路对账审计器：数据库表 ↔ 后端 ↔ 前端界面（双向）
 * ---------------------------------------------------------------
 * 契约出处：docs/optimization/link-audit-2026-10-03-1-tables.md:4
 *   「复跑 `node scripts/verify/link-audit.mjs` → tables=… / routes=… / apis=… / pages=…」
 * 本脚本即那条命令的实现，除四计数外另做**双向对账**（只数不链等于没审计）。
 *
 * 计数口径（改代码前请先读这里，否则数字漂移会被误判成缺陷）：
 *   tables  `stepby-axum/src/entity` 子树里 `#[sea_orm(table_name = "x")]` 去重个数
 *           （实体声明口径，不是运行库口径——运行库对账另用 `--db`）
 *   routes  `stepby-axum/src` 全部生产 .rs 里 `.route("<path>", <verb>(…))` 展开的
 *           **方法级端点**去重个数：`.route("/a", get(h1).post(h2))` 记 2 条；
 *           `#[cfg(test)]` 模块体与 tests/、*_tests.rs、integration_tests/ 文件不计
 *           （中间件测试里也写 .route(，实测会让端点数虚高）；
 *           `.nest()` 别名前缀不计（项目路由声明的即绝对路径，`/prod-api` 等挂载不重复计数）
 *   apis    `stepby-vue/src/api` 子树里**真实发起请求的导出函数**个数（函数体内出现
 *           request/download/upload/axios./WebSocket 等调用；纯类型、re-export 与 .test/.spec 文件不计）
 *   pages   `stepby-vue/src/views` 子树的 .vue 文件个数（含子目录）
 *
 * 对账项：
 *   链路面（前端侧）不只收 `src/api` 的 `url:` 键，也收 **views/components/composables/store/utils/plugins
 *   里绕过 api 层的直调**（`axios.post(`${BASE}/…`)`、`fetch(...)`、`new WebSocket(wsUrl)`，
 *   wsUrl 这类同文件一次性 const 会回溯初值还原成 `/ws`）。只收 `url:` 的旧口径实测把
 *   5 条 chunk 上传端点、`/ws`、ImageUpload 的 `/common/upload` 和 dataRule 页的直调
 *   全判成"无人使用"（L4 假阳性 28 条）。
 *   L0 off-surface     生产端点注册在文件名不含 router 的 .rs 里 ⇒ 审计面破洞（命名约定漂移
 *                      会让扫描面静默缩小；实证：src/audit/router.rs 挂了 3 条端点）
 *   L1 dangling-api    前端请求路径（含方法）在后端路由表里不存在 ⇒ 硬缺陷，点了必 404
 *   L2 orphan-table    实体层之外（repository/service/handler/router/middleware/common/
 *                      shared_store/scheduler…）找不到任何使用证据 ⇒ 硬缺陷；使用证据三选一：
 *                      `entity::<table>`、Pascal 实体类型名、表名字符串（裸 SQL 走这条）
 *   L3 page-no-api     页面既不 import api 层、也无请求直调 ⇒ 信息级（静态页合法）
 *   L4 unbound-route   后端端点无前端调用方 ⇒ 信息级（OpenAPI/SSO/SCIM/回调本就无 UI）
 *   L5 db-entity-drift 运行库表 ↔ 实体表差集 ⇒ 信息级（需 `--db` 指向可读 SQLite）
 *
 * 用法：
 *   node scripts/verify/link-audit.mjs                 四计数 + L0–L4
 *   node scripts/verify/link-audit.mjs --db <sqlite>   追加 L5
 *   node scripts/verify/link-audit.mjs --json          机读产物
 *   node scripts/verify/link-audit.mjs --baseline      当前计数写进 scripts/link-audit-baseline.json
 *   node scripts/verify/link-audit.mjs --gate          计数漂移、L0–L2 或审计面破洞非空 ⇒ 退出码 1
 *   node scripts/verify/link-audit.mjs --selftest      判据双向自检（合成样本必须全符合）
 *
 * 门禁纪律：L0/L1/L2 是「链路能否跑通」的直接证据，**不许基线化消化**——非空即失败。
 * 确属外部契约（例如给 SCIM/SSO 用、前端故意不调）的路径登记在 scripts/link-audit-allow.json
 * 的 `danglingApi`，必须带 reason；登记不等于免检，新增一条就要有一条的理由。
 */
import fs from 'node:fs'
import path from 'node:path'
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const ROOT = path.resolve(HERE, '..', '..')
const BACKEND = path.join(ROOT, 'stepby-axum')
const FRONTEND = path.join(ROOT, 'stepby-vue')
const BASELINE = path.join(ROOT, 'scripts', 'link-audit-baseline.json')
const ALLOW = path.join(ROOT, 'scripts', 'link-audit-allow.json')

const HTTP_VERBS = ['get', 'post', 'put', 'delete', 'patch', 'head', 'options']
const VERB_ALT = HTTP_VERBS.join('|')
/** 前端"发请求"的证据：request 族、download/upload 族、裸 axios（含 `axios.post(...)`），
 *  以及 WebSocket 握手（`utils/websocket.ts` 的 `/ws` 就走这条，不是 HTTP 调用但同样是链路）。 */
const REQ_CALL_RE = new RegExp(
  String.raw`\b(?:request|requestRaw|download|downloadFileBlob|downloadArchiveFile|downloadBackup|upload[A-Za-z]*|axios(?:\.[a-z]+)?|new\s+WebSocket)\s*\(`,
  'u'
)
/** 非配置对象形态的出网调用：`axios.get(…)` / `fetch(…)` / `new WebSocket(…)`。
 *  `api/upload.ts` 的分片上传就是 `axios.post(\`${BASE}/common/upload/chunk/init\`, …)`——
 *  只认 `url:` 键会把这些端点全判成"无人调用"（实测 5 条 chunk 端点 + `/ws` 都因此假报）。
 *  注意**不收** `axios({...})`：那是配置对象形态，路径由上面的 `url:` 分支负责；把它放进
 *  这条正则会把第一个实参当 URL 读，`axios({ method: 'get', url })` 直接变成假路径 `*get`
 *  （实测制造过一条假 L1 断链）。 */
const CALL_STYLE_RE = new RegExp(
  String.raw`\baxios\s*\.\s*(${VERB_ALT})\s*\(|\bfetch\s*\(|\bnew\s+WebSocket\s*\(`,
  'gu'
)

function rel(p) {
  return path.relative(ROOT, p).replaceAll('\\', '/')
}
function read(file) {
  return fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '')
}

/** 递归列文件（跳过依赖与产物目录）。 */
function* walk(dir, keep) {
  const stack = [dir]
  while (stack.length) {
    const d = stack.pop()
    let entries
    try {
      entries = fs.readdirSync(d, { withFileTypes: true })
    } catch {
      continue
    }
    for (const e of entries) {
      const p = path.join(d, e.name)
      if (e.isDirectory()) {
        if (['node_modules', 'target', 'dist', '.git', 'src-tauri'].includes(e.name)) continue
        stack.push(p)
      } else if (e.isFile() && keep(e.name, p)) {
        yield p
      }
    }
  }
}

// ───────────────────────────── 后端路由表 ─────────────────────────────

/**
 * 解析 `.route("…", get(h) | post(h) …)`。
 * 入参必须是 **已清注释** 的源码（blankComments）；返回项带 `.route(` 的字符偏移，
 * 便于上层按 `#[cfg(test)]` 区间剔除测试面。
 * 只认字面量路径（项目路由全部如此）；变量拼出的路径无法静态判定 ⇒ 记入 skipped 并显式打印，
 * 绝不静默（静默失配会让「链路审计」退化成恒真，这是 tenant-audit R4 踩过的坑）。
 */
function parseRoutes(code, file) {
  const routes = []
  const skipped = []
  const literal = literalOffsets(code)
  for (let i = code.indexOf('.route(', 0); i >= 0; i = code.indexOf('.route(', i + 1)) {
    // 落在字符串里的 `.route(` 是**别人写的代码文本**（判据的 needle 就长这样：
    // `rest.find(".route(")`），不是路由注册。把它计进"审计面破洞"会让扫描器抓到自己的源码，
    // 于是每加一个路由解析器就多一条 permanent 红。b85 用 `concat!` 拆模式串只保得住一个文件，
    // 掩码保的是整张采集面。
    if (literal[i]) continue
    const open = i + '.route('.length - 1
    const close = matchParen(code, open)
    if (close === -1) continue
    const body = code.slice(open + 1, close)
    // **空实参**的 `route()` 是名为 route 的方法调用（`kind.route()` / `self.route()`），
    // axum 的注册必须带路径实参 ⇒ 它不是注册，也不是破洞。
    if (body.trim() === '') continue
    const pathLit = body.match(/^\s*"((?:[^"\\]|\\.)*)"/u)
    if (!pathLit) {
      skipped.push({ pos: i, file, snippet: firstLine(body) })
      continue
    }
    // 实参里的动词既可是 `get(h)`，也可是链式的 `.post(h)`（MethodRouter 组合）；
    // 前缀字符只排除标识符字符，故 `xget(` 不会被误当成 `get(`。
    // 第二个实参才是方法路由器：先剥掉路径字面量与逗号，否则 `"/login", login_method`
    // 整体匹配不到标识符，嵌入模式的 GET/POST 会被误判成「审计面破洞」。
    const args = body.slice(pathLit.index + pathLit[0].length).replace(/^\s*,\s*/u, '')
    const verbs = verbsOf(args)
    if (verbs.length === 0) {
      // 也可能是同文件里的 `let xxx_method = get(…).post(…)` 绑定（auth_router 就这么写）
      const ident = args.match(/^([a-z][a-z0-9_]*)$/u)?.[1]
      const bound = ident ? verbsOf(letInitializer(code, ident) ?? '') : []
      if (bound.length === 0) {
        skipped.push({ pos: i, file, snippet: firstLine(body) })
        continue
      }
      for (const verb of bound) routes.push({ path: pathLit[1], verb, pos: i, file })
      continue
    }
    for (const verb of verbs) routes.push({ path: pathLit[1], verb, pos: i, file })
  }
  return { routes, skipped }
}

/** 实参里的动词：既可是 `get(h)`，也可是链式的 `.post(h)`（MethodRouter 组合）；
 *  前缀字符只排除标识符字符，故 `xget(` 不会被误当成 `get(`。 */
function verbsOf(text) {
  return [...text.matchAll(new RegExp(String.raw`(?:^|[^A-Za-z0-9_])(${VERB_ALT})\s*\(`, 'gmu'))].map((m) => m[1])
}

/** 取 `let ident = <初值>;` 的初值文本（花括号/圆括号/字符串都配平，跨行 if/else 一起收）。 */
function letInitializer(code, ident) {
  const m = code.match(new RegExp(String.raw`\blet\s+(?:mut\s+)?${ident}\s*=[^=>]`, 'u'))
  if (!m) return null
  const from = m.index + m[0].length
  let depth = 0
  let i = from
  while (i < code.length) {
    const c = code[i]
    if (c === '"') {
      i = skipString(code, i) + 1
      continue
    }
    if (c === "'") {
      i = skipCharLiteral(code, i) + 1
      continue
    }
    if (c === '{' || c === '(' || c === '[') depth++
    else if (c === '}' || c === ')' || c === ']') {
      if (depth === 0) break
      depth--
    } else if (c === ';' && depth === 0) break
    i++
  }
  return code.slice(from, i)
}

function firstLine(s) {
  return s.split('\n', 1)[0].trim().slice(0, 80)
}

/**
 * 把注释字符替换成空格（**保持偏移不变**，这样后面的括号配平与行号仍然有效）。
 * 字符串/字符字面量原样保留——`"//"` 不是注释。文档注释 `//!` `///` 一并清掉。
 * 必要性实证：路由文件头部有 `//! - /system/post/list GET …` 之类说明块，
 * 若不清注释，任何写在注释里的 `.route(` 都会变成假端点（审计面虚高）。
 */
function blankComments(src) {
  const out = src.split('')
  let i = 0
  const n = src.length
  while (i < n) {
    const c = src[i]
    const d = src[i + 1]
    if (c === '"') {
      i = skipString(src, i) + 1
      continue
    }
    if (c === "'") {
      i = skipCharLiteral(src, i) + 1
      continue
    }
    if (c === '`') {
      // JS 模板串：整体当字符串跳过（把 `//` 写进插值的形态现实中不存在）；
      // 不跳会把模板里的 `//` 当注释吃掉后半段 url。
      let j = i + 1
      while (j < n) {
        if (src[j] === '\\') {
          j += 2
          continue
        }
        if (src[j] === '`') break
        j++
      }
      i = j + 1
      continue
    }
    if (c === '/' && d === '/') {
      while (i < n && src[i] !== '\n') {
        out[i] = ' '
        i++
      }
      continue
    }
    if (c === '/' && d === '*') {
      let j = i
      while (j < n && !(src[j] === '*' && src[j + 1] === '/')) {
        if (src[j] !== '\n') out[j] = ' '
        j++
      }
      for (let k = j; k < Math.min(n, j + 2); k++) out[k] = ' '
      i = j + 2
      continue
    }
    i++
  }
  return out.join('')
}

/** 括号配平（跳过字符串/字符字面量/行注释）。 */
function matchParen(src, openIdx) {
  let depth = 0
  let i = openIdx
  while (i < src.length) {
    const c = src[i]
    if (c === '"') {
      i = skipString(src, i) + 1
      continue
    }
    if (c === "'") {
      i = skipCharLiteral(src, i) + 1
      continue
    }
    if (c === '/' && src[i + 1] === '/') {
      while (i < src.length && src[i] !== '\n') i++
      continue
    }
    if (c === '(') depth++
    else if (c === ')') {
      depth--
      if (depth === 0) return i
    }
    i++
  }
  return -1
}

function skipString(src, i) {
  // 原始串的真实形态是 `r"…"`、`r#"…"#`、`r##"…"##`：`r` 与引号之间**只允许一串 `#`**。
  // 旧实现写的是 `src[i - 1] === 'r'` 再向**更前**数 `#`，于是只认 `r"…"`（hashes 恒 0），
  // `r#"…"#` 会被当成普通串——串里的 `.route("…", get(h))` 因此被解析成一条**不存在的路由**。
  // 这不是假想形状：判据源码里就有 `r#"(?P<boundary>…)"#` 这类正则（common/redact.rs）。
  let hashes = 0
  let k = i - 1
  while (k >= 0 && src[k] === '#') {
    hashes++
    k--
  }
  if (k >= 0 && src[k] === 'r') {
    const closer = '"' + '#'.repeat(hashes)
    const end = src.indexOf(closer, i + 1)
    return end === -1 ? src.length : end + closer.length - 1
  }
  let j = i + 1
  while (j < src.length) {
    if (src[j] === '\\') j += 2
    else if (src[j] === '"') return j
    else j++
  }
  return src.length
}

/** Rust 字符字面量 `'a'`/`'\n'` 跳过；`'x`（生命周期）原样返回，不吞掉后面的代码。 */
function skipCharLiteral(src, i) {
  let j = i + 1
  if (src[j] === '\\') j += 2
  else j += 1
  return src[j] === "'" ? j : i
}

/**
 * 标记「处于字符串 / 字符字面量内部」的偏移，供 parseRoutes 判"这个 `.route(` 是不是代码"。
 * 走法与 matchParen **共用** skipString / skipCharLiteral（两份实现必漂）：
 * 原始串 `r#"…"#` 与字符字面量里的 `'"'` 都按同一把尺处理，不会把内部引号当成新串的起点。
 */
function literalOffsets(code) {
  const inside = new Uint8Array(code.length)
  let i = 0
  while (i < code.length) {
    const c = code[i]
    if (c === '"') {
      const j = skipString(code, i)
      for (let k = i; k < Math.min(j + 1, code.length); k++) inside[k] = 1
      i = j + 1
      continue
    }
    if (c === "'") {
      const j = skipCharLiteral(code, i)
      if (j > i) {
        for (let k = i; k <= j; k++) inside[k] = 1
        i = j + 1
        continue
      }
      i += 1
      continue
    }
    // 行注释在入参前已由 blankComments 清掉，这一支只是兜底（不把注释里的 `"` 当串起点）
    if (c === '/' && code[i + 1] === '/') {
      while (i < code.length && code[i] !== '\n') i++
      continue
    }
    i += 1
  }
  return inside
}

// ───────────────────────────── 前端 api 层 ─────────────────────────────

/**
 * 取 `const/let NAME = <初值>` 的初值文本（只在**同文件唯一赋值**时可信）。
 * 终止条件：深度 0 上的 `;` 或换行——避免把下一行代码一起吞进来。
 */
function constInitializer(src, name) {
  const decls = [...src.matchAll(new RegExp(String.raw`\b(?:const|let)\s+${name}\s*=(?![=>])`, 'gu'))]
  if (decls.length !== 1) return null
  const from = decls[0].index + decls[0][0].length
  let depth = 0
  let i = from
  while (i < src.length) {
    const c = src[i]
    if (c === '"' || c === "'" || c === '`') {
      const j = skipDelimited(src, i)
      if (j <= i) break
      i = j + 1
      continue
    }
    if (c === '(' || c === '[' || c === '{') depth++
    else if (c === ')' || c === ']' || c === '}') {
      if (depth === 0) break
      depth--
    } else if (depth === 0 && (c === ';' || c === '\n')) break
    i++
  }
  return src.slice(from, i).trim()
}

/** 跳过以 src[i] 那个引号开始的字面量，返回**结束引号**的下标；没闭合返回 i（调用方据此停）。 */
function skipDelimited(src, i) {
  const q = src[i]
  let j = i + 1
  while (j < src.length) {
    if (src[j] === '\\') {
      j += 2
      continue
    }
    if (src[j] === q) return j
    if (q !== '`' && src[j] === '\n') return i
    j++
  }
  return i
}
/** 抓请求路径：配置对象里的 `url:` 键，以及 `axios.<verb>(…)` / `fetch(…)` / `new WebSocket(…)` 直调。 */
function extractRequests(src, rootSrc = src) {
  // 文件级唯一 const 字符串可作为 url 前缀/整体静态还原（如 exportPreset.ts 的
  // TEMPLATES_URL）。只在"同文件唯一声明且初值是纯字面量路径"时采信；多赋值或动态初值
  // 一律返回 null，继续走"未判定"通道，绝不猜。
  const constCache = new Map()
  const resolveConst = (name) => {
    const ident = String(name).trim()
    if (!/^[A-Za-z_$][\w$]*$/u.test(ident)) return null
    if (constCache.has(ident)) return constCache.get(ident)
    const init = constInitializer(rootSrc, ident)
    let value = null
    if (init) {
      const raw = exprToPath(init)
      if (raw.startsWith('/') && !raw.includes('${x}')) value = raw
    }
    constCache.set(ident, value)
    return value
  }
  const out = []
  for (const m of src.matchAll(/\burl\s*:/gu)) {
    const expr = readValueExpr(src, m.index + m[0].length)
    const raw = exprToPath(expr, resolveConst)
    if (!raw) continue
    if (!raw.startsWith('/')) {
      // 变量开头的 url（`BASE + '/x'`）静态判不了——必须显式记账，不能悄悄丢
      out.push({ raw, unparsed: true })
      continue
    }
    out.push({ raw })
  }
  for (const m of src.matchAll(CALL_STYLE_RE)) {
    const open = m.index + m[0].length - 1
    let expr = readValueExpr(src, open + 1)
    let raw = exprToPath(expr)
    if (!raw) {
      // 实参常是先赋值好的变量：`const wsUrl = `${protocol}//${host}/ws`` 之后
      // `new WebSocket(wsUrl, …)`。不解析同文件的一次性 const 就会把这条链路看成不存在
      //（实测 /ws 就是这么被误报成"无人调用"的）。
      const ident = expr.match(/^[A-Za-z_$][\w$]*$/u)?.[0]
      const init = ident ? constInitializer(src, ident) : null
      if (!init) continue
      raw = exprToPath(init)
      if (!raw) continue
    }
    // 前缀变量剥掉：`${BASE}/common/upload/chunk/init`、`${protocol}//${host}/ws` 的语义都是
    // "前缀 + 绝对路径/端点"，后端声明的正是最后那段；留着开头的 `*` 段永远匹配不上。
    let segs = normalize(raw)
    while (segs.length && segs[0] === '*') segs = segs.slice(1)
    if (!segs.length) continue
    raw = '/' + segs.join('/')
    const verb = m[1] ? m[1].toLowerCase() : /new\s+WebSocket/iu.test(m[0]) ? 'get' : null
    out.push({ raw, method: verb })
  }
  const methods = [...src.matchAll(/\bmethod\s*:\s*['"]([a-zA-Z]+)['"]/gu)].map((m) => m[1].toLowerCase())
  return { urls: out, methods }
}

/**
 * 把 `url:` 的值表达式还原成一条路径：
 *   `'/system/pat/' + patId + '/rotate-ak'` ⇒ `/system/pat/${x}/rotate-ak`
 *   `` `/system/pat/${patId}/rotate-ak` ``  ⇒ 同上
 * 只取第一个字面量会把前者截成 `/system/pat/*`，进而把**存在的**后端路由误判成断链
 * （实测 8 条假阳性全是这个成因）。
 */
function exprToPath(expr, resolveConst = null) {
  let built = ''
  let other = ''
  let i = 0
  let sawLiteral = false
  const flush = () => {
    if (resolveConst) {
      const ident = other.trim().replace(/\s*\+\s*$/u, '').trim()
      if (/^[A-Za-z_$][\w$]*$/u.test(ident)) {
        const resolved = resolveConst(ident)
        if (resolved) {
          built += resolved
          sawLiteral = true
          other = ''
          return
        }
      }
    }
    if (/[A-Za-z0-9_$.]/u.test(other)) built += '${x}'
    other = ''
  }
  while (i < expr.length) {
    const c = expr[i]
    if (c === '"' || c === "'" || c === '`') {
      flush()
      sawLiteral = true
      const content = []
      let j = i + 1
      while (j < expr.length) {
        const d = expr[j]
        if (d === '\\') {
          content.push(expr[j + 1] ?? '')
          j += 2
          continue
        }
        if (c === '`' && d === '$' && expr[j + 1] === '{') {
          let k = j + 2
          let bd = 1
          while (k < expr.length && bd > 0) {
            if (expr[k] === '{') bd++
            else if (expr[k] === '}') bd--
            k++
          }
          const resolved = resolveConst ? resolveConst(expr.slice(j + 2, k - 1)) : null
          content.push(resolved ?? '${x}')
          j = k
          continue
        }
        if (d === c) break
        content.push(d)
        j++
      }
      built += content.join('')
      i = j + 1
      continue
    }
    other += c
    i++
  }
  flush()
  // 一个字符串字面量都没有且未被解析成静态路径 ⇒ 这不是 url（如 `interface X { url: string }`
  // 的字段声明），归成"未判定"会凭空造噪声，直接丢弃；真带字面量却不以 / 开头的才算审计面破洞。
  return sawLiteral ? built : ''
}

/**
 * 从 `url:` 之后读出完整值表达式。
 * 不能简单地切到第一个 `,` 或 `}`：模板串 `` `/a/${id}` `` 内部就有 `}`，
 * 用字符类截断会把它读成 `` `/a/${id ``（实测漏判一类调用）。
 */
function readValueExpr(src, from) {
  let i = from
  while (i < src.length && /\s/u.test(src[i])) i++
  let out = ''
  let depth = 0
  while (i < src.length) {
    const c = src[i]
    if (c === '"' || c === "'" || c === '`') {
      out += c
      i++
      while (i < src.length) {
        const d = src[i]
        if (d === '\\') {
          out += src.slice(i, i + 2)
          i += 2
          continue
        }
        if (c === '`' && d === '$' && src[i + 1] === '{') {
          let k = i + 2
          let bd = 1
          while (k < src.length && bd > 0) {
            if (src[k] === '{') bd++
            else if (src[k] === '}') bd--
            k++
          }
          out += src.slice(i, k)
          i = k
          continue
        }
        out += d
        i++
        if (d === c) break
      }
      continue
    }
    if (c === '(' || c === '[' || c === '{') {
      depth++
      out += c
      i++
      continue
    }
    if (c === ')' || c === ']' || c === '}') {
      if (depth === 0) break
      depth--
      out += c
      i++
      continue
    }
    if ((c === ',' || c === '\n') && depth === 0) break
    out += c
    i++
  }
  return out.trim()
}

/**
 * 归一化成可比对的段序列：
 *   - axum 的 `{param}` 与 JS 的 `${param}` ⇒ `*`
 *   - 剥 query/hash、剥 `/prod-api|/dev-api|/stage-api` 别名前缀、去尾斜杠
 *   - 段名小写（Rust 侧路由为 snake_case，前端偶有大小写混写）
 */
function normalize(p) {
  let s = p.split('?')[0].split('#')[0]
  s = s.replace(/^\/(?:prod-api|dev-api|stage-api)(?=\/|$)/u, '')
  // 参数段：JS 模板插值 `${x}` 与 axum 的 `{x}` 都归一成 `*`。必须先吃带 `$` 的形态，
  // 否则 `{x}` 分支会先匹配掉花括号、把 `$` 留成假段名（实测踩过：`/post/${id}` → `post/$*`）。
  s = s.replace(/(?:\$\{[^}]*\}|\{[^}]*\})/gu, '*')
  s = s.replace(/\/+$/u, '')
  return s.split('/').filter(Boolean).map((x) => (x === '*' ? '*' : x.toLowerCase()))
}

/**
 * 双向通配匹配：两侧的 `*` 都表示"这一段是变量"，谁在参数位不该影响判定。
 * **段数必须相等**——axum 的 `{param}` 只吃一段，段数不等就是两条不同路径。
 * 前端若把含斜杠的变量拼进 url（`'/a/' + x + '/c'` 而 x 自身带 `/`）会被判成断链，
 * 这类只能登记 allow 并写明理由，不放宽匹配规则（放宽就等于把真断链也洗掉）。
 */
function matchesPair(a, b) {
  if (a.length !== b.length) return false
  return a.every((x, i) => x === '*' || b[i] === '*' || x === b[i])
}

/** 前端 url ⇒ 归一化段串（`${x}` 由 exprToPath 统一插入，这里只需归一）。 */
function urlPattern({ raw }) {
  return normalize(raw).join('/')
}

function entityTables(src) {
  return [...src.matchAll(/#\[sea_orm\(\s*table_name\s*=\s*"([^"]+)"/gu)].map((m) => m[1])
}

/**
 * 「后端有没有真的用这张表」的证据判据，四选一：
 *   1 `entity::<table>`（直链模块路径）
 *   2 Pascal 实体类型名（`SysRoleDataRule` / `…Entity` / `…Column`）
 *   3 表名字符串（裸 SQL、`Table::new` 的运行时名）
 *   4 模块限定用法 `<table>::Entity`——实体走 `use crate::entity::{a, b}` 花括号导入时
 *     形态 1 根本不出现，实测把在用的 `sys_role_data_rule` 误判成孤儿表
 * 反向控制：`sys_role` 的判据不得被 `sys_role_data_rule::Entity` 命中（依赖 `\b` 在 `_` 处不成立）。
 */
function useEvidenceRe(table) {
  const pascal = snakeToPascal(table)
  return new RegExp(
    String.raw`entity::${table}\b|\b${pascal}(?:Entity|Model|ActiveRecord|Column)?\b|["']${table}["']|\b${table}::[A-Za-z]`,
    'u'
  )
}

function snakeToPascal(s) {
  return s
    .split('_')
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join('')
}

// ───────────────────────────── 采集 ─────────────────────────────

/** 测试面文件（整文件即测试，不参与生产链路计数）。 */
function isTestFile(relPath) {
  return /(?:^|\/)(?:integration_tests|tests)\//u.test(relPath) || /(?:^|\/)[\w.]*_tests\.rs$/u.test(relPath) || /(?:^|\/)tests\.rs$/u.test(relPath)
}

/**
 * `#[cfg(test)]` 模块体的字符区间（大括号配平）。
 * 必要性：`src/middleware/request_id.rs`、`security_headers.rs` 的测试里也用
 * `.route("/", get(handler))` 造路由，不剔除就会把测试端点算进生产链路面（实测虚高 8 条）。
 *
 * 配平**不得**读字面量里的括号（与 parseRoutes 共用 `literalOffsets`，两份实现必漂）：
 * b144 实测 `src/middleware/extractor_contract.rs` 的测试里有一句 `"{bad"`（故意喂给 Json
 * 提取器的畸形体），那一枚不成对的 `{` 让深度永不归零 ⇒ 整段 `#[cfg(test)]` 一个区间都产不出，
 * 六个测试端点被当成"生产端点注册在非 router 文件"判红——红在判据自己的输入上，产品码一字未错。
 * 同一把尺还管属性本身：写在字符串里的 `#[cfg(test)]`（判据源码里就有这种字面量）不得成为截断点。
 */
function cfgTestRanges(code) {
  const ranges = []
  const inside = literalOffsets(code)
  for (const m of code.matchAll(/#\[cfg\(test\)\]/gu)) {
    if (inside[m.index]) continue
    let brace = m.index
    while (brace < code.length && !(code[brace] === '{' && !inside[brace])) brace++
    if (brace >= code.length) continue
    let depth = 0
    for (let i = brace; i < code.length; i++) {
      if (inside[i]) continue
      const c = code[i]
      if (c === '{') depth++
      else if (c === '}') {
        depth--
        if (depth === 0) {
          ranges.push([m.index, i])
          break
        }
      }
    }
  }
  return ranges
}

function inRanges(pos, ranges) {
  return ranges.some(([s, e]) => pos >= s && pos <= e)
}

/** 路由面文件=名字里带 router 的 .rs（覆盖 src/router/*.* 与 src/audit/router.rs）；
 *  别的文件里出现生产 `.route(` 必须响亮报出来，不能靠硬编码清单（清单会腐化）。 */
function isRouterFile(relPath) {
  return /(?:^|\/)router[^/]*\.rs$/u.test(relPath) || relPath.includes('/src/router/')
}

/**
 * 命名约定之外、经人工确认的**路由承载文件**例外清单。
 * 双向校验（见 audit() 的 declared/stale 拆分）：清单里的文件必须确实注册了端点，
 * 新出现的非 router 承载文件必须登记——两个方向任一失配都拦下来，
 * 这样例外清单不会腐化成一盏永远绿灯。
 * 现状：`src/middleware/ak_sign.rs` 的 `ak_protected_routes()` 注册 GET /open/v1/profile
 * （AK 签名中间件与端点同文件，属既有组织方式，不是缺陷；移动它只增加回归面）。
 */
const ROUTER_EXTRA = ['stepby-axum/src/middleware/ak_sign.rs']

function collect() {
  const routes = []
  const routeSkipped = []
  const offSurface = []
  const backendRs = [...walk(path.join(BACKEND, 'src'), (n) => n.endsWith('.rs'))]
  const srcs = new Map(backendRs.map((f) => [rel(f), read(f)]))
  for (const [name, raw] of srcs) {
    if (isTestFile(name)) continue
    const code = blankComments(raw)
    const testRanges = cfgTestRanges(code)
    const parsed = parseRoutes(code, name)
    for (const r of parsed.routes) {
      if (inRanges(r.pos, testRanges)) continue
      // 注册在非 router 文件里的生产端点：不静默丢弃，单独列出并计入破洞（router 命名约定
      // 一旦漂移，链路审计的输入面就缩小——这比少算几条更该被门禁拦下）
      if (!isRouterFile(name)) offSurface.push({ path: r.path, verb: r.verb, file: name })
      else routes.push(r)
    }
    for (const s of parsed.skipped) if (!inRanges(s.pos, testRanges)) routeSkipped.push(s)
  }

  const tables = []
  for (const f of walk(path.join(BACKEND, 'src', 'entity'), (n) => n.endsWith('.rs'))) {
    tables.push(...entityTables(read(f)).map((t) => ({ table: t, file: rel(f) })))
  }

  // 「后端有没有真的用这张表」的证据面：entity::<snake> 模块引用、Pascal 实体类型名，或表名字符串
  const useSites = new Map()
  for (const t of new Map(tables.map((x) => [x.table, x])).values()) {
    const re = useEvidenceRe(t.table)
    const hits = []
    for (const [name, src] of srcs) {
      if (name === t.file || isTestFile(name)) continue
      if (re.test(src)) hits.push(name)
    }
    useSites.set(t.table, hits)
  }

  const apis = []
  const apiRequests = []
  const isProdApiFile = (n) => /\.(ts|js)$/u.test(n) && !n.endsWith('.d.ts') && !/\.(test|spec)\.[jt]sx?$/u.test(n)
  for (const f of walk(path.join(FRONTEND, 'src', 'api'), isProdApiFile)) {
    const src = read(f)
    const file = rel(f)
    let counted = 0
    const covered = new Set()
    for (const m of src.matchAll(API_EXPORT_RE)) {
      const name = m[1] ?? m[2]
      const body = functionBody(src, m.index)
      if (!REQ_CALL_RE.test(body)) continue
      apis.push({ name, file })
      const local = extractRequests(body, src)
      for (const u of local.urls) {
        covered.add(urlPattern(u))
        apiRequests.push({ ...u, methods: local.methods, file })
      }
    }
    // 兜底再过一遍整文件：对象导出、工厂封装、以及"函数体解析没覆盖到"的 url 都要进链路面。
    // 方向是**只加不减**——宁可少报一条断链，也不让未被看见的调用冒充"链路完好"。
    const top = extractRequests(src)
    for (const u of top.urls) if (!covered.has(urlPattern(u))) apiRequests.push({ ...u, methods: top.methods, file })
  }

  const pages = []
  const pageSignals = []
  for (const f of walk(path.join(FRONTEND, 'src', 'views'), (n) => n.endsWith('.vue'))) {
    const src = read(f)
    const file = rel(f)
    pages.push(file)
    const apiImports = [...src.matchAll(/from\s+['"](\/?@[\/]api\/[^'"]+)['"]/gu)].map((m) => m[1])
    pageSignals.push({ file, apiImports, direct: REQ_CALL_RE.test(src) })
  }

  // 直调面：views / composables / store / utils 里绕过 api 层直接 request 的调用。
  // 不并进链路面就会两头出错：L1 漏判真断链、L4 把"有人在页面直调"的端点报成无人使用
  //（实测 dashboard widgets 与 ai/panel 就是这么被误报的）。
  const directFiles = [
    ...walk(path.join(FRONTEND, 'src', 'views'), (n) => n.endsWith('.vue')),
    // 组件层也直调（ImageUpload / FileUpload 走 `/common/upload`，editor 走 `/common/upload`
    // 的富文本分支）——不收 components 就会把真在用的端点报成"无人调用"。
    ...walk(path.join(FRONTEND, 'src', 'components'), (n) => /\.(vue|ts|js)$/u.test(n)),
    ...walk(path.join(FRONTEND, 'src', 'composables'), (n) => /\.(ts|js)$/u.test(n) && !n.endsWith('.d.ts')),
    ...walk(path.join(FRONTEND, 'src', 'store'), (n) => /\.(ts|js)$/u.test(n) && !n.endsWith('.d.ts')),
    ...walk(path.join(FRONTEND, 'src', 'utils'), (n) => /\.(ts|js)$/u.test(n) && !n.endsWith('.d.ts')),
    ...walk(path.join(FRONTEND, 'src', 'plugins'), (n) => /\.(ts|js)$/u.test(n) && !n.endsWith('.d.ts'))
  ]
  for (const f of directFiles) {
    const file = rel(f)
    if (/\.(test|spec)\.[jt]sx?$/u.test(file)) continue
    const src = read(f)
    if (!REQ_CALL_RE.test(src)) continue
    const found = extractRequests(blankComments(src))
    for (const u of found.urls) apiRequests.push({ ...u, methods: found.methods, file, direct: true })
  }

  return { routes, routeSkipped, offSurface, tables, useSites, apis, apiRequests, pages, pageSignals }
}

/** 导出的请求函数两种形态都要认：具名 `export function f()` 与箭头 `export const f = () => {}`。
 *  实测漏掉后者会少算 3 个接口（getRouters / treeselect / deptTreeSelect 都是箭头导出）。 */
const API_EXPORT_RE = /export\s+(?:async\s+)?function\s+([A-Za-z0-9_]+)|export\s+const\s+([A-Za-z0-9_]+)\s*=[^=]*=>/gu

/**
 * 取函数体。起点是导出声明的位置，但**声明与体之间可能有返回类型注解**：
 * `export function clearSlowSql(): Promise<AjaxResult<{ cleared: number }>> { … }`
 * 直接取"第一个 {" 会命中泛型里的 `{ cleared: number }`，函数体被截成一截类型注解 ⇒
 * url 全部看不见（实测因此少算 2 个接口、并让两条真实存在的端点被判成"无人调用"）。
 * 所以先跳过参数圆括号，再在 `<…>` 之外找真正的体起始花括号。
 */
function functionBody(src, idx) {
  let i = idx
  let paren = 0
  let angle = 0
  let sawParams = false
  while (i < src.length) {
    const c = src[i]
    if (c === '"' || c === "'" || c === '`') {
      const q = c
      let j = i + 1
      while (j < src.length) {
        if (src[j] === '\\') j += 2
        else if (src[j] === q) break
        else j++
      }
      // b474：必须落在**闭合引号之后**。旧写法 `i = j; continue` 把闭合引号当成下一个
      // 字符串的开头（while 的 continue 不自增），从签名里第一个引号起整体错位一位，
      // `paren` 回不到 0、函数体 `{` 永远找不到 ⇒ 该函数从审计面静默消失。
      // 实证：`Omit<SysRateLimit, 'id' | 'description'>` 这类带字符串字面量的返回类型
      // 注解让 rateLimit 的 add/update 两条 API 从 apis 计数里蒸发（370→368）。
      // 下面的 for 循环（第二段配平）`k = j; continue` 会先 k++ 所以一直是对的——
      // 两处不一致正是这个 bug 的坐标。
      i = j + 1
      continue
    }
    if (c === '/' && src[i + 1] === '/') {
      while (i < src.length && src[i] !== '\n') i++
      continue
    }
    if (c === '(') {
      paren++
      sawParams = true
      i++
      continue
    }
    if (c === ')') {
      paren--
      i++
      continue
    }
    if (c === '<' && paren === 0) angle++
    else if (c === '>' && angle > 0) angle--
    else if (c === '{' && paren === 0 && angle === 0 && sawParams) break
    else if (c === ';' && paren === 0 && angle === 0) return '' // 声明式（无体）export
    i++
  }
  if (i >= src.length) return ''
  let depth = 0
  for (let k = i; k < src.length; k++) {
    const c = src[k]
    if (c === '"' || c === "'" || c === '`') {
      const q = c
      let j = k + 1
      while (j < src.length) {
        if (src[j] === '\\') j += 2
        else if (src[j] === q) break
        else j++
      }
      k = j
      continue
    }
    if (c === '/' && src[k + 1] === '/') {
      while (k < src.length && src[k] !== '\n') k++
      continue
    }
    if (c === '{') depth++
    else if (c === '}') {
      depth--
      if (depth === 0) return src.slice(idx, k + 1)
    }
  }
  return src.slice(idx)
}

function loadAllow() {
  if (!fs.existsSync(ALLOW)) return new Set()
  const j = JSON.parse(read(ALLOW))
  const missing = (j.danglingApi ?? []).filter((e) => !e.reason)
  if (missing.length) throw new Error(`link-audit-allow.json 有 ${missing.length} 条 danglingApi 缺 reason（豁免必须带理由）`)
  return new Set((j.danglingApi ?? []).map((e) => `${String(e.method).toLowerCase()} ${e.path}`))
}

// ───────────────────────────── 审计 ─────────────────────────────

function audit(opts = {}) {
  const data = collect()
  const endpoints = new Map()
  for (const r of data.routes) {
    const p = normalize(r.path).join('/')
    if (!p) continue
    endpoints.set(`${r.verb} ${p}`, { ...r, norm: p })
  }

  // L1 dangling-api：按 (方法, 路径) 判；download/upload 族未声明方法时退化为任一方法匹配
  const allow = loadAllow()
  const dangling = []
  const danglingSeen = new Set()
  const unparsed = []
  const patterns = [...endpoints.values()]
  for (const req of data.apiRequests) {
    if (req.unparsed) {
      unparsed.push({ expr: req.raw, file: req.file })
      continue
    }
    const p = urlPattern(req)
    if (!p) continue
    const methods = req.method ? [req.method] : req.methods?.length ? req.methods : HTTP_VERBS.filter((v) => v !== 'head' && v !== 'options')
    const actual = normalize('/' + p)
    const hit = patterns.some((e) => methods.includes(e.verb) && matchesPair(normalize(e.norm), actual))
    if (hit) continue
    for (const m of methods) {
      const key = `${m} /${p}`
      if (danglingSeen.has(key) || allow.has(key)) continue
      danglingSeen.add(key)
      dangling.push({ method: m, path: '/' + p, file: req.file })
    }
  }

  // L2 orphan-table：实体层之外（repository/service/handler/router/initialize/middleware/
  // common/shared_store/audit/scheduler…）全仓找不到任何使用点。测试面已在 collect() 剔除，
  // 所以"只有测试在用"的表同样会被判成孤儿——这正是想要的口径。
  const orphans = []
  for (const t of new Map(data.tables.map((x) => [x.table, x])).values()) {
    const hits = (data.useSites.get(t.table) ?? []).filter((f) => !/\/entity\//u.test(f))
    if (hits.length === 0) orphans.push({ table: t.table, file: t.file, refs: [] })
  }

  // L3 / L4
  const apiNorm = new Set()
  for (const req of data.apiRequests) if (!req.unparsed) apiNorm.add(urlPattern(req))
  const apiNormList = [...apiNorm]
  const quietPages = data.pageSignals.filter((p) => p.apiImports.length === 0 && !p.direct).map((p) => p.file)
  const unbound = patterns
    .filter((e) => !apiNormList.some((a) => matchesPair(normalize(e.norm), normalize(a))))
    .map((e) => ({ method: e.verb, path: '/' + e.norm, file: e.file }))
    .sort((x, y) => (x.path + x.method).localeCompare(y.path + y.method))

  // L0：非 router 命名文件里的生产端点。登记在 ROUTER_EXTRA 里的算"已声明例外"，
  // 未登记的破洞；已声明却不再注册端点的文件算**腐化**（清单必须与现状双向吻合）。
  const declaredHits = new Set(data.offSurface.map((o) => o.file))
  const undeclaredOffSurface = data.offSurface.filter((o) => !ROUTER_EXTRA.includes(o.file))
  const staleDeclared = ROUTER_EXTRA.filter((f) => !declaredHits.has(f))

  const counts = {
    tables: new Set(data.tables.map((t) => t.table)).size,
    routes: endpoints.size,
    apis: new Set(data.apis.map((a) => `${a.file}::${a.name}`)).size,
    pages: data.pages.length
  }

  let drift = null
  if (opts.db) {
    const actual = dbTables(opts.db)
    const declared = new Set(data.tables.map((t) => t.table))
    const internal = new Set(['seaql_migrations', 'sqlite_sequence'])
    drift = {
      dbFile: rel(path.resolve(ROOT, opts.db)),
      dbTables: actual.length,
      onlyInDb: actual.filter((t) => !declared.has(t) && !internal.has(t)),
      onlyInEntity: [...declared].filter((t) => !actual.includes(t)).sort()
    }
  }

  return { counts, rawRouteDecls: data.routes.length, routeSkipped: data.routeSkipped, offSurface: undeclaredOffSurface, declaredOffSurface: data.offSurface.length - undeclaredOffSurface.length, staleDeclared, apiUnparsed: unparsed, dangling, orphans, quietPages, unbound, drift }
}

function dbTables(dbFile) {
  const require = createRequire(import.meta.url)
  const { DatabaseSync } = require('node:sqlite')
  const db = new DatabaseSync(dbFile, { readOnly: true })
  try {
    return db
      .prepare("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
      .all()
      .map((r) => r.name)
  } finally {
    db.close()
  }
}

// ───────────────────────────── 输出 ─────────────────────────────

function print(res) {
  const c = res.counts
  console.log(`tables=${c.tables} / routes=${c.routes} / apis=${c.apis} / pages=${c.pages}`)
  console.log(`（路由声明展开 ${res.rawRouteDecls} 条 → 去重端点 ${c.routes} 条；路径无法静态判定的 .route() ${res.routeSkipped.length} 处）`)
  for (const s of res.routeSkipped.slice(0, 8)) console.log(`  ! 跳过 ${s.file}: ${s.snippet}`)
  if (res.routeSkipped.length > 8) console.log(`  …（其余 ${res.routeSkipped.length - 8} 条见 --json）`)
  console.log(`（前端 url 表达式无法静态判定的 ${res.apiUnparsed.length} 处）`)
  for (const s of res.apiUnparsed.slice(0, 8)) console.log(`  ! 未判定 ${s.file}: ${s.raw}`)
  console.log(`（已声明的路由承载例外 ${res.declaredOffSurface} 条；清单腐化 ${res.staleDeclared.length} 个文件）`)
  section('L0 off-surface（生产端点注册在非 router 文件且未声明 ⇒ 审计面破洞）', res.offSurface, (d) => `${d.verb.toUpperCase()} ${d.path}  ← ${d.file}`)
  section(`L1 dangling-api（前端调用但后端无此 (方法,路径) ⇒ 硬缺陷）`, res.dangling, (d) => `${d.method.toUpperCase()} ${d.path}  ← ${d.file}`)
  section('L2 orphan-table（实体层之外全仓无使用点 ⇒ 硬缺陷）', res.orphans, (d) => `${d.table}  ← ${d.file}`)
  section('L3 page-no-api（页面不走 api 层，信息级）', res.quietPages, (d) => d, 12)
  section('L4 unbound-route（后端端点无前端调用方，信息级）', res.unbound, (d) => `${d.method.toUpperCase()} ${d.path}  ← ${d.file}`, 15)
  if (res.drift) {
    console.log(`\nL5 运行库对账 ${res.drift.dbFile}：库内 ${res.drift.dbTables} 张表`)
    console.log('  仅存在于库：' + (res.drift.onlyInDb.join(', ') || '（无）'))
    console.log('  仅存在于实体：' + (res.drift.onlyInEntity.join(', ') || '（无）'))
  }
}

function section(title, items, fmt, show = 30) {
  console.log(`\n${title}：${items.length} 条`)
  for (const it of items.slice(0, show)) console.log('  - ' + fmt(it))
  if (items.length > show) console.log(`  …（其余 ${items.length - show} 条见 --json）`)
}

// ───────────────────────────── 自检 ─────────────────────────────

function selftest() {
  const cases = []
  const ok = (name, cond) => cases.push([name, cond === true])

  // parseRoutes 的入参约定是"已清注释的源码"，自检里用同一个包装，避免口径与 collect() 分叉
  const pr = (src) => parseRoutes(blankComments(src), 'x.rs')
  ok('routes: 单动词', pr('Router::new()\n  .route("/a/b", get(h))').routes.length === 1)
  ok('routes: 多动词展开成多条', pr('.route("/a", get(h1).post(h2))').routes.length === 2)
  ok('routes: 变量路径被显式跳过', pr('.route(p, get(h))').skipped.length === 1)
  ok('routes: 无动词实参被跳过', pr('.route("/a", h_method)').skipped.length === 1)
  ok(
    'routes: 行注释里的 .route( 不误报',
    pr('// .route("/fake", get(h))\n  .route("/real", get(h))').routes.map((r) => r.path).join() === '/real'
  )
  ok('routes: 跨行声明照样解析', pr('.route(\n  "/a/b",\n  post(h),\n)').routes.length === 1)
  ok('routes: 同一路径不同方法都留', pr('.route("/a", get(g)).route("/a", post(p))').routes.length === 2)
  ok('routes: 字符串内括号不破坏配平', pr('.route("/a/{b}", get(h))\n.route("/c", post(h))').routes.length === 2)
  ok('routes: 偏移指向 .route( 起点', pr('.route("/a", get(h))').routes[0].pos === 0)
  // b140 全量轮实测的两类假破洞：9 处"路径无法静态判定"里 8 处是 `kind.route()` 这类**方法调用**、
  // 1 处是路由解析器自己的 needle `".route("`。它们都不是注册，计进破洞 = 扫描器抓到自己的源码，
  // 于是每写一个路由解析器就多一条永久红（而红的读法是"审计面有洞"，把人支使去查不存在的路由）。
  ok('routes: 空实参的 route() 方法调用既不是注册也不算破洞', pr('let m = kind.route();\nlet q = self.route();').routes.length === 0 && pr('let m = kind.route();').skipped.length === 0)
  ok('routes: 字符串字面量里的 .route( 不算破洞', pr('let n = rest.find(".route(");\nlet x = n + ".route(".length;').routes.length === 0 && pr('let n = rest.find(".route(");').skipped.length === 0)
  // 上一条只在"括号配平失败"那一支顺手成立（摘掉掩码也不红，b140 盘上变异实测），
  // 所以这里补一条**只有掩码生效才不产出幽灵路由**的形状：原始串里写着完整的注册文本。
  ok('routes: 原始串 r#"…"# 里的注册文本不得成形（掩码承重）', pr('let re = r#"(?P<x>a)"#;\nlet synth = r#".route("/phantom", get(h))"#;').routes.length === 0)
  // 上一条只证"藏得住"，这一条证"不能多藏"：原始串里含裸引号时，把 `r#"` 当普通串扫描会
  // 在串**内部**就找到闭合引号，于是掩码一路吞到下一条真实注册的引号 ⇒ 真注册被静默藏掉。
  // 方向必须是这个（假阴比假阳更坏：假阳会红，假阴让审计面悄悄缩小）。
  ok('routes: 原始串内含裸引号时，后面的真实注册不得被一起藏掉', pr('let re = r#"a"b"#;\nRouter::new().route("/real", get(h))').routes.map((r) => r.path).join() === '/real')
  // 对照组（掩码不得反过来把真注册藏掉）：needle 之后照样写着的路由必须照常计入
  ok('routes: 掩码之后同文件的真实注册照常进面', pr('let n = rest.find(".route(");\nRouter::new().route("/real", get(h))').routes.map((r) => r.path).join() === '/real')
  // 反向对照（掩码不得把真洞洗白）：变量路径仍然必须进 skipped
  ok('routes: 变量路径在掩码之后仍然计破洞', pr('.route(p, get(h))').skipped.length === 1)

  // cfg(test) 区间剔除：中间件测试里也用 .route( 造路由，算进生产面就是虚高
  const withTests = 'pub fn real(s: &str) { Router::new().route("/real", get(h)); }\n#[cfg(test)]\nmod tests {\n  fn t() { Router::new().route("/fake", get(h2)); }\n}\n'
  const ranges = cfgTestRanges(withTests)
  const all = parseRoutes(withTests, 'x.rs').routes
  ok('cfgTest: 生产端点保留', all.filter((r) => !inRanges(r.pos, ranges)).map((r) => r.path).join() === '/real')
  ok('cfgTest: 测试端点被剔除', all.filter((r) => inRanges(r.pos, ranges)).map((r) => r.path).join() === '/fake')
  ok('cfgTest: 测试文件判定', isTestFile('stepby-axum/src/initialize/tests.rs') && isTestFile('stepby-axum/src/integration_tests/data_rule.rs') && isTestFile('stepby-axum/src/service/x_tests.rs'))
  ok('cfgTest: 生产文件不被误判为测试面', !isTestFile('stepby-axum/src/router/sys_post_router.rs') && !isTestFile('stepby-axum/src/audit/router.rs'))
  // b144 立的两条：配平只数代码里的括号，属性只在代码里才算截断点。
  // 第一条的夹具**就是事故形状**（`"{bad"` 出自 extractor_contract.rs 的畸形体用例），
  // 少了它，`code.indexOf('{')` + 全量计数照样能过前三条。
  const unbalancedLiteral =
    'pub fn real(s: &str) { Router::new().route("/real", get(h)); }\n#[cfg(test)]\nmod tests {\n' +
    '  fn t() { let body = "{bad"; Router::new().route("/fake", get(h2)); }\n}\n'
  const uRanges = cfgTestRanges(unbalancedLiteral)
  const uAll = parseRoutes(unbalancedLiteral, 'x.rs').routes
  ok('cfgTest: 字面量里不成对的 { 不得让整段测试面漏剔除', uRanges.length === 1 && uAll.filter((r) => inRanges(r.pos, uRanges)).map((r) => r.path).join() === '/fake')
  ok('cfgTest: 同夹具的生产端点仍须保留', uAll.filter((r) => !inRanges(r.pos, uRanges)).map((r) => r.path).join() === '/real')
  const attrInLiteral = 'let needle = "#[cfg(test)]";\npub fn real(s: &str) { Router::new().route("/real", get(h)); }\n'
  ok('cfgTest: 写在字符串里的属性不得成为截断点', cfgTestRanges(attrInLiteral).length === 0 && parseRoutes(attrInLiteral, 'x.rs').routes.length === 1)
  // 真实文件正控（⑬「锁的输入非空且形状对」）：判据的结论对，不代表它读到的区间对。
  {
    const rel = 'src/middleware/extractor_contract.rs'
    const code = blankComments(read(path.join(BACKEND, rel)))
    const rr = cfgTestRanges(code)
    const rt = parseRoutes(code, rel).routes
    const outside = rt.filter((r) => !inRanges(r.pos, rr)).length
    // 数字写进用例名：`ok()` 只收两参，第三参会被静默丢掉 ⇒ 红的时候看不见是哪个量坏了
    ok(`cfgTest: 真实 extractor_contract.rs 恰一个测试区间且其端点全在区间内（区间 ${rr.length} / 端点 ${rt.length} / 区间外 ${outside}）`, rr.length === 1 && rt.length >= 6 && outside === 0)
  }

  ok('normalize: axum {param} ⇒ *', normalize('/system/post/{postId}').join('/') === 'system/post/*')
  ok('normalize: JS 模板插值 ⇒ *', normalize('/system/post/${id}').join('/') === 'system/post/*')
  ok('normalize: 别名前缀剥离', normalize('/prod-api/system/post/list').join('/') === 'system/post/list')
  ok('normalize: query 剥离', normalize('/a/b?x=1').join('/') === 'a/b')
  ok('matchesPair: 参数段命中', matchesPair(normalize('/system/post/{postId}'), normalize('/system/post/7')))
  ok('matchesPair: 前端变量段反向命中', matchesPair(normalize('/system/post/7'), normalize('/system/post/${id}')))
  ok('matchesPair: 段数不同不命中', matchesPair(normalize('/system/post'), normalize('/system/post/list')) === false)
  ok('matchesPair: 大小写不敏感', matchesPair(normalize('/System/User'), normalize('/system/user')))
  ok('matchesPair: 尾 * 不吃多段（严格性锁）', matchesPair(normalize('/a/*'), normalize('/a/b/c')) === false)

  ok('urlPattern: 参数段归一', urlPattern({ raw: '/system/pat/${x}/rotate-ak' }) === 'system/pat/*/rotate-ak')
  ok('urlPattern: 静态路径原样', urlPattern({ raw: '/system/post/list' }) === 'system/post/list')

  const apiSrc = [
    "export function a(){ return request({ url: '/x/y', method: 'get' }) }",
    "export function b(id){ return request({ url: '/x/z/' + id, method: 'delete' }) }",
    "export function c(id){ return request({ url: `/x/w/${id}`, method: 'put' }) }",
    "export type D = number",
    "export interface E { url: string }",
    "export const URL_BASE = '/x/base'"
  ].join('\n')
  const named = [...apiSrc.matchAll(API_EXPORT_RE)].map((m) => m[1] ?? m[2])
  ok('apis: 类型/常量导出不计函数', named.join() === 'a,b,c')
  ok(
    'apis: 三者都有真实请求证据',
    ['a', 'b', 'c'].every((n) => REQ_CALL_RE.test(functionBody(apiSrc, apiSrc.indexOf(`function ${n}(`))))
  )
  // 返回类型注解里带泛型花括号时，"第一个 {" 会落在注解里 ⇒ 函数体被截断、url 全盲
  //（实测丢掉 observability.ts 的两个 clear 接口，并把两条在用的端点判成"无人调用"）
  const anno =
    "export function clearSlowSql(): Promise<AjaxResult<{ cleared: number }>> {\n  return request({ url: '/monitor/slow-sql/clear', method: 'delete' })\n}"
  ok('apis: 泛型返回类型不截断函数体', REQ_CALL_RE.test(functionBody(anno, anno.indexOf('export function'))) && extractRequests(functionBody(anno, anno.indexOf('export function'))).urls[0].raw === '/monitor/slow-sql/clear')
  // b474：返回类型注解里带**字符串字面量**（`Omit<T, 'id'>`）时，第一段扫描的字符串跳过
  // 落点错位会把 `)` 与体 `{` 当成"字符串内容"吞掉 ⇒ 函数从 apis 静默蒸发
  //（实测 rateLimit 的 add/update 两条 API 370→368）。修后注解里的引号必须成对消费。
  const annoStr =
    "export function addRateLimit(data: Omit<SysRateLimit, 'id' | 'description'> & { id?: number }): Promise<AjaxResult> {\n  return request({ url: '/system/rateLimit', method: 'post', data })\n}"
  ok(
    'apis: 注解含字符串字面量不蒸发函数',
    REQ_CALL_RE.test(functionBody(annoStr, annoStr.indexOf('export function'))) &&
      extractRequests(functionBody(annoStr, annoStr.indexOf('export function'))).urls[0].raw === '/system/rateLimit'
  )
  const arrow =
    "export const getRouters = (): Promise<AjaxResult<RouterVo>> => {\n  return request({ url: '/getRouters', method: 'get' })\n}"
  const arrowMatch = [...arrow.matchAll(API_EXPORT_RE)][0]
  ok('apis: 箭头导出也算请求函数', arrowMatch[2] === 'getRouters' && REQ_CALL_RE.test(functionBody(arrow, arrowMatch.index)))
  ok('apis: 接口/类型声明不被当箭头导出', [...'export interface E { url: string }\nexport type D = number'.matchAll(API_EXPORT_RE)].length === 0)
  ok('urls: 字面量/拼接/模板三类都抓到', extractRequests(apiSrc).urls.length === 3)
  ok('method: 同对象方法被采集', extractRequests("request({ url: '/a', method: 'post' })").methods.join() === 'post')

  // 拼接还原：只取首字面量会把中段变量之后的路径整截丢掉（实测 8 条假阳性的成因）
  ok('exprToPath: 中间变量两侧字面量都保留', exprToPath("'/system/pat/' + patId + '/rotate-ak'") === '/system/pat/${x}/rotate-ak')
  ok('exprToPath: 尾变量补参数段', exprToPath("'/system/post/' + postId") === '/system/post/${x}')
  const tpl = String.fromCharCode(96)
  ok('exprToPath: 模板插值还原成参数段', exprToPath(tpl + '/x/w/${id}' + tpl) === '/x/w/${x}')
  ok('exprToPath: 插值里的花括号不破坏还原', exprToPath(tpl + '/x/${a ? b : c}/y' + tpl) === '/x/${x}/y')
  ok('exprToPath: 变量开头被标记未判定', extractRequests("request({ url: BASE + '/x/y' })").urls[0].unparsed === true)
  const constFile = [
    "const TEMPLATES_URL = '/system/profile/export-templates'",
    "export function a(){ return request({ url: TEMPLATES_URL, method: 'get' }) }",
    "export function b(id){ return request({ url: " + tpl + "${TEMPLATES_URL}/${encodeURIComponent(id)}/run" + tpl + ", method: 'post' }) }"
  ].join('\n')
  const constTop = extractRequests(constFile)
  ok('const URL: 直接常量引用不再静默消失', constTop.urls.some((u) => u.raw === '/system/profile/export-templates' && !u.unparsed))
  const constBody = functionBody(constFile, constFile.indexOf('export function b'))
  const constLocal = extractRequests(constBody, constFile)
  ok('const URL: 函数体扫描沿用文件级 const 上下文', constLocal.urls.some((u) => u.raw === '/system/profile/export-templates/${x}/run' && !u.unparsed))

  // 直调形态：`axios.post(`${BASE}/path`)` 没有 `url:` 键，方法来自 axios 动词
  const BT2 = String.fromCharCode(96)
  const chunkCall = 'await axios.post(' + BT2 + '${BASE}/common/upload/chunk/init' + BT2 + ', body)'
  const chunkFound = extractRequests(chunkCall).urls.find((u) => u.raw === '/common/upload/chunk/init')
  ok('callStyle: axios.<verb> 的前缀变量被剥掉', chunkFound !== undefined)
  ok('callStyle: axios 动词就是方法', chunkFound?.method === 'post')
  const wsCall = 'this.ws = new WebSocket(' + BT2 + '${protocol}//${host}/ws' + BT2 + ', [sub])'
  ok('callStyle: WebSocket 目标端点归到 /ws', extractRequests(wsCall).urls.some((u) => u.raw === '/ws' && u.method === 'get'))
  // 真实形态是"先赋值再传变量"（utils/websocket.ts 就是这样），不解析同文件一次性 const 就看不见
  const wsIndirect = 'const wsUrl = ' + BT2 + '${protocol}//${host}/ws' + BT2 + '\n    this.ws = new WebSocket(wsUrl, [sub])'
  ok('callStyle: 变量实参经同文件 const 初值还原', extractRequests(wsIndirect).urls.some((u) => u.raw === '/ws'))
  ok('constInitializer: 多次赋值不猜（宁可看不见）', constInitializer('let a = 1\nlet a = 2\n', 'a') === null)
  ok('constInitializer: 初值到换行为止', constInitializer("const p = '/x/y'\nconst q = 2\n", 'p') === "'/x/y'")
  ok('callStyle: fetch 的字面量目标被采集', extractRequests("fetch('/a/b')").urls.some((u) => u.raw === '/a/b'))
  ok('readValueExpr: 模板里的右花括号不截断', readValueExpr("url: " + tpl + '/a/${id}' + tpl + ", method: 'get'", 5) === tpl + '/a/${id}' + tpl)

  // let 绑定解析：嵌入模式 /login 的 GET+POST 就是这么写的，判不了就是审计面破洞
  const authLike = [
    'let login_method = if embedded {',
    '    get(embedded_assets::serve_index).post(auth_handler::login)',
    '} else {',
    '    post(auth_handler::login)',
    '};',
    'Router::new().route("/login", login_method)'
  ].join('\n')
  ok('routes: let 绑定里的方法被解析', pr(authLike).routes.map((r) => r.verb).sort().join() === 'get,post,post')
  ok('routes: 未知标识符仍显式跳过', pr('.route("/a", mystery)').skipped.length === 1)
  ok('blankComments: 块注释被清空但偏移不变', blankComments('a /* x */ b').length === 'a /* x */ b'.length)
  ok('blankComments: 字符串里的 // 不当注释', blankComments('let s = "http://a";').includes('http://a'))
  const tplComment = "const u = request({ url: '/a/b' }) // 说明 http://x\nconst v = '"
  ok('blankComments: 行注释后的代码不被吞', blankComments(tplComment).includes("url: '/a/b'"))
  ok('blankComments: 模板串整体当字符串跳过（内含 // 不截断）', blankComments('const p = `/a//b`').includes('/a//b'))

  ok('tables: 声明去重可用', entityTables('#[sea_orm(table_name = "a")]\n#[sea_orm(table_name = "b")]') .join() === 'a,b')
  ok('tables: 非 table_name 的 sea_orm 不误抓', entityTables('#[sea_orm(primary_key)]\n#[sea_orm(table_name = "c")]').join() === 'c')
  ok('pascal: sys_logininfor → SysLogininfor', snakeToPascal('sys_logininfor') === 'SysLogininfor')
  ok('pascal: gen_table_column → GenTableColumn', snakeToPascal('gen_table_column') === 'GenTableColumn')
  ok('use: 花括号导入 + 模块限定用法算证据', useEvidenceRe('sys_role_data_rule').test('use crate::entity::{sys_data_rule, sys_role_data_rule};\nsys_role_data_rule::Entity::find()') === true)
  ok('use: 短表名不被长表名误命中', useEvidenceRe('sys_role').test('sys_role_data_rule::Entity::find()') === false)
  ok('use: 裸 SQL 表名字符串算证据', useEvidenceRe('sys_shared_lock').test('SELECT 1 FROM "sys_shared_lock"') === true)
  ok('use: Pascal 实体名算证据', useEvidenceRe('sys_data_rule').test('Table::new(SysDataRule)') === true)

  const bad = cases.filter(([, pass]) => !pass)
  for (const [name, pass] of cases) console.log(`${pass ? 'ok  ' : 'FAIL'} ${name}`)
  if (bad.length) {
    console.error(`LINK_AUDIT SELFTEST FAIL：${bad.length}/${cases.length} 条不符`)
    process.exit(1)
  }
  console.log(`LINK_AUDIT SELFTEST OK：${cases.length} 类判据全部符合预期`)
}

// ───────────────────────────── CLI ─────────────────────────────

function argValue(argv, flag) {
  const i = argv.indexOf(flag)
  return i === -1 ? null : argv[i + 1]
}

function main() {
  const argv = process.argv.slice(2)
  for (const flag of ['--db']) if (argv.includes(flag) && !argValue(argv, flag)) throw new Error(`${flag} 需要一个文件参数`)
  if (argv.includes('--selftest')) return selftest()
  const res = audit({ db: argValue(argv, '--db') })
  if (argv.includes('--json')) process.stdout.write(JSON.stringify(res, null, 2) + '\n')
  else print(res)

  if (argv.includes('--baseline')) {
    fs.writeFileSync(BASELINE, JSON.stringify({ generatedBy: 'scripts/verify/link-audit.mjs', counts: res.counts }, null, 2) + '\n', 'utf8')
    console.log(`\n基线已写入 ${rel(BASELINE)}：${JSON.stringify(res.counts)}`)
  }
  if (argv.includes('--gate')) {
    const fails = []
    if (res.dangling.length) fails.push(`L1 dangling-api ${res.dangling.length} 条（链路断点，逐个修或带理由登记 allow）`)
    if (res.orphans.length) fails.push(`L2 orphan-table ${res.orphans.length} 条`)
    if (res.routeSkipped.length) fails.push(`路由路径无法静态判定的 .route() ${res.routeSkipped.length} 处（审计面破洞）`)
    if (res.offSurface.length) fails.push(`生产端点注册在非 router 文件且未声明 ${res.offSurface.length} 处（要么移入 router 文件，要么登记进 ROUTER_EXTRA 并说明理由）`)
    if (res.staleDeclared.length) fails.push(`ROUTER_EXTRA 已腐化：${res.staleDeclared.join(', ')} 不再注册端点，应从清单删除`)
    if (res.apiUnparsed.length) fails.push(`前端 url 表达式无法静态判定的 ${res.apiUnparsed.length} 处（审计面破洞）`)
    if (fs.existsSync(BASELINE)) {
      const base = JSON.parse(read(BASELINE)).counts
      for (const k of Object.keys(base)) {
        if (base[k] !== res.counts[k]) fails.push(`计数漂移 ${k}：基线 ${base[k]} → 当前 ${res.counts[k]}（确认合理后 --baseline 刷新，并在文档记录原因）`)
      }
    } else {
      fails.push('缺少 scripts/link-audit-baseline.json（先跑 --baseline）')
    }
    if (fails.length) {
      console.error('\nLINK-AUDIT GATE FAIL：')
      for (const f of fails) console.error('  × ' + f)
      process.exit(1)
    }
    console.log(`\nLINK-AUDIT GATE PASS：${JSON.stringify(res.counts)}，L1/L2 均为 0`)
  }
}

try {
  main()
} catch (e) {
  console.error('LINK-AUDIT 执行失败：' + (e?.stack ?? e))
  process.exit(2)
}
