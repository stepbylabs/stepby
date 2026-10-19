// =============================================================================
// scripts/bench/k6-smoke.js — 分阶段负载冒烟（含阈值断言）
// =============================================================================
//
// 定位（与 README.md「压测基线」一节一致）：
//   wrk-smoke.sh 是"10 秒粗吞吐，看看有没有炸"；本脚本是**带阈值断言的分阶段负载**，
//   跑的是同一批只读接口，但按 ramping-vus 三阶段加压，并把延迟分位数、失败率、checks
//   通过率写成 k6 thresholds —— 任一阈值不达标，`k6 run` 直接非 0 退出（可接发布门禁）。
//
// 用法：
//   k6 run scripts/bench/k6-smoke.js
//   k6 run -e BASE_URL=http://10.0.0.5:8080 -e VUS_MAX=50 scripts/bench/k6-smoke.js
//   k6 run -e TOKEN=<bearer> scripts/bench/k6-smoke.js        # 追加鉴权只读场景 /getInfo
//   docker run --rm -i -e BASE_URL=http://host.docker.internal:8080 \
//     -v "$PWD/scripts/bench":/bench:ro grafana/k6 run /bench/k6-smoke.js   # 本机没装 k6 时
//
// 阈值数值的口径（批七十五实测回写，不是抄来的）：
//   被测后端为**容器内 release 构建 + PostgreSQL/Redis 同机容器**，接口是 /health（DB/Redis
//   探针带 5 秒 TTL 缓存，见 stepby-axum/src/handler/health.rs）与 /captchaImage。
//   p95/p99 取的是"本地冒烟能稳定复现的上界再留一倍余量"——阈值定得比实测还紧会让每次
//   发布都红，定得太松则等于没有断言。改数值请连同本段一起改，并同步 README。
//
// 为什么 captcha 的 429 **不算失败**：
//   /captchaImage 挂了限流中间件（stepby-axum/src/middleware/rate_limit.rs 第 45 行注释），
//   加压下返回 429 是防护**正在工作**，不是服务坏了。所以 `http_req_failed` 只按 tag 作用在
//   health 场景上，captcha 场景用 check 断言"状态是 200 或 429；200 时响应体结构正确"。
//   5xx 永远算失败：check 里 500/502/503/504 一律判红。
// =============================================================================
import http from 'k6/http'
import { check, sleep } from 'k6'
import { Counter } from 'k6/metrics'

const RAW_BASE = __ENV.BASE_URL || 'http://127.0.0.1:8080'
const BASE = RAW_BASE.replace(/\/+$/, '')
const TOKEN = __ENV.TOKEN || ''
const VUS_MAX = Number(__ENV.VUS_MAX || 20)
const RAMP = __ENV.RAMP || '20s'
const PLATEAU = __ENV.PLATEAU || '30s'
const COOLDOWN = __ENV.COOLDOWN || '20s'

// 限流命中次数：429 本身不是错误，但"多大压力下开始限流"是要盯的信号
const captchaLimited = new Counter('captcha_limited_429')
const authed = new Counter('auth_scenario_enabled')

const STAGES = [
  { duration: RAMP, target: Math.max(1, Math.round(VUS_MAX / 4)) },
  { duration: PLATEAU, target: VUS_MAX },
  { duration: COOLDOWN, target: 0 }
]

const SCENARIOS = {
  health: { executor: 'ramping-vus', stages: STAGES, exec: 'healthFlow', tags: { kind: 'health' } },
  captcha: { executor: 'ramping-vus', stages: STAGES, exec: 'captchaFlow', tags: { kind: 'captcha' } }
}
if (TOKEN) {
  // 鉴权只读场景单独一档压力（VU 减半）：它要过 JWT 校验 + 权限装配 + DB 查询，
  // 和公开接口同压力时会先在这里出现排队，把公开接口的延迟读数一起带歪。
  SCENARIOS.getInfo = {
    executor: 'ramping-vus',
    stages: STAGES.map((s) => ({ duration: s.duration, target: Math.max(1, Math.round(s.target / 2)) })),
    exec: 'getInfoFlow',
    tags: { kind: 'getInfo' },
    startTime: '5s'
  }
}

export const options = {
  scenarios: SCENARIOS,
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: {
    // 只按 tag 圈定"不该限流"的公开探针场景：/health 无限流、且带 5s TTL 缓存，
    // 加压下失败率应当是 0（>0.001 就是真出问题）。
    'http_req_failed{kind:health}': ['rate<0.001'],
    'http_req_duration{kind:health}': ['p(95)<150', 'p(99)<400'],
    'http_req_duration{kind:captcha}': ['p(95)<400', 'p(99)<1200'],
    // checks 汇总：接受 200/429、拒绝 5xx，通过率低于 0.98 即判红
    checks: ['rate>0.98']
    // captcha_limited_429 只作为指标出现在 summary 里，**故意不设阈值**：
    // "count>=0" 这类恒真阈值会让门禁看起来在管、实际什么都管不住。
  }
}

const params = (kind) => ({ tags: { kind }, headers: { Accept: 'application/json' } })

export function healthFlow() {
  const res = http.get(`${BASE}/health`, params('health'))
  const ok = check(res, {
    'health 状态 200': (r) => r.status === 200,
    'health code=200': (r) => r.json('code') === 200,
    // 探针明细：DB 与共享态存储都必须 UP（缓存过期时这里会真打一次依赖）
    'health db=UP': (r) => r.json('data.db') === 'UP',
    'health redis=UP': (r) => r.json('data.redis') === 'UP',
    'health 带版本号': (r) => typeof r.json('data.version') === 'string' && r.json('data.version').length > 0
  })
  if (!ok) console.error(`health 异常：status=${res.status} body=${String(res.body).slice(0, 200)}`)
  sleep(0.2)
}

export function captchaFlow() {
  const res = http.get(`${BASE}/captchaImage`, params('captcha'))
  if (res.status === 429) captchaLimited.add(1)
  check(res, {
    // 429 = 限流器在工作（可接受）；200 = 正常出图；其余（尤其 5xx）一律判失败
    'captcha 状态为 200/429': (r) => r.status === 200 || r.status === 429,
    // 响应体是 CaptchaResult：**字段在顶层**（handler/auth_handler.rs:35 的
    // #[serde(rename_all = "camelCase")]，对齐前端 CaptchaInfoResult extends AjaxResult），
    // 不是 AjaxResult 的 data 包一层 —— 写成 data.uuid 会永远取到 undefined 而判红。
    'captcha 200 时顶层结构正确': (r) =>
      r.status !== 200 ||
      (r.json('code') === 200 && typeof r.json('uuid') === 'string' && typeof r.json('captchaEnabled') === 'boolean')
  })
  sleep(0.3)
}

export function getInfoFlow() {
  authed.add(1)
  const res = http.get(`${BASE}/getInfo`, {
    tags: { kind: 'getInfo' },
    headers: { Accept: 'application/json', Authorization: `Bearer ${TOKEN}` }
  })
  const ok = check(res, {
    'getInfo 状态 200': (r) => r.status === 200,
    // GetInfoResult 同样是顶层字段（user / roles / permissions）
    'getInfo 有 user': (r) => r.json('code') === 200 && !!r.json('user'),
    // 权限装配是这段链路里最重的一步（roles/permissions 全量出来），值得单独断言
    'getInfo 有 permissions 数组': (r) => Array.isArray(r.json('permissions'))
  })
  if (!ok) console.error(`getInfo 异常：status=${res.status} body=${String(res.body).slice(0, 200)}`)
  sleep(0.5)
}

export default function () {
  // 入口由 scenarios.exec 指定，本默认函数不会被调用（保留是为了 `k6 run` 在没有
  // scenarios 时仍有可执行体，避免脚本被改坏后静默 0 VU 跑绿）。
  healthFlow()
}
