import { createContext, useContext } from 'react'

export type Lang = 'en' | 'zh'
export type Pair = [string, string]
export type View = 'desk' | 'lab' | 'bench' | 'history' | 'preview' | 'score'
export type Key = 'pages' | 'events' | 'digest'
export type Backend = 'local' | 'snapshot' | 'meko'
export type Mode = 'guarded' | 'baseline' | 'compact'
export type Story = { id: string; name: string; org: string; title: Pair; message: Pair }
export type EventRow = {
  step: number
  actor: string
  action: string
  ms: number
  detail: Record<string, any>
  verdict?: string
}
export type Trial = {
  case: string
  set: 'fit' | 'regression'
  passed: boolean
  expected_apply: boolean
  apply: boolean
  verified: boolean
  mismatches: string[]
}
export type Check = {
  passed: boolean
  cases: Trial[]
  digest: string
  original?: boolean
  approved?: boolean
}
export type Lesson = {
  id: Key
  title: string
  body: string
  version: number
  when: Record<string, boolean | string>
  read: string
  action: string
  digest: string
  expert: EventRow[]
  omitted: string[]
  unsafe: Check
  review: Check
}
export type Metrics = {
  ms: number
  steps: number
  writes: number
  input: number
  output: number
  calls: number
}
export type Result = {
  id: string
  status: string
  reason: string
  used: Key | null
  metrics: Metrics
  facts: Record<string, any>
  trace: EventRow[]
  usage: { stage: string; ms: number; input: number; output: number }[]
  before: number
  reader?: 'v2' | 'v3' | 'rules'
  csv?: string | null
  backend: Backend
  mode: Mode
  remaining?: number
  proposal?: 'resync' | 'resume'
  followup?: { topic: 'export' | 'digest'; approve: string; decline: string }
  recorded_at?: string
  message?: string
  run_id?: string
  logging?: { saved?: boolean; usage_recorded?: boolean; error?: string }
}
export type Source = {
  snapshot: null | { synced: string; digests: string[] }
  live: boolean
  remaining: number
  preview?: boolean
}
export type Menu = {
  stories: Story[]
  lessons: Lesson[]
  source: Source
  model: boolean
  store: string
  example: Result | null
}
export type Config = { backend: Backend; model: boolean; broad: boolean }
export type HistoryRow = Metrics & {
  run_id: string
  ticket: string
  status: string
  reason: string
  mode: Mode
  backend: Backend
  used: Key | null
  tokens: number
  verified: boolean
  created_at: string
  revision?: string
  trace?: EventRow[]
}
export type FeedbackKind = 'verified_reuse' | 'candidate' | 'verification_failed' | 'denied' | 'other'
export type Bucket = { counts: Record<FeedbackKind, number>; latest: Record<FeedbackKind, string | null> }
export type Feedback = Bucket & {
  limit: number
  total: number
  scanned: number
  procedures: (Bucket & { procedure: Key; revision: string })[]
}
export type HistoryData = {
  summary: {
    runs: number
    verified: number
    reused: number
    blocked: number
    escalated: number
    avg_ms: number
    avg_steps: number
    tokens: number
    store: string
  }
  recent: HistoryRow[]
  feedback: Feedback
}
export type Language = (en: string, zh: string) => string
export const LanguageContext = createContext<Lang>('en')
export function useText() {
  const lang = useContext(LanguageContext)
  const t: Language = (en, zh) => (lang === 'en' ? en : zh)
  return { lang, t, word: (p: Pair) => t(...p) }
}
export const backendNames: Record<Backend, Pair> = {
  local: ['Local examples', '本地示例'],
  snapshot: ['Meko snapshot', 'Meko 快照'],
  meko: ['Meko Cloud', 'Meko 云端'],
}
export const modeNames: Record<Mode, Pair> = {
  guarded: ['Reviewed fixes', '已审核经验'],
  baseline: ['No memory', '关闭记忆'],
  compact: ['Short prompt', '精简提示词'],
}
export const lessonNames: Record<Key, Pair> = {
  pages: ['Missing entitlements', '权益清单缺页'],
  events: ['Out-of-order events', '通知乱序'],
  digest: ['Paused reports', '日报自动暂停'],
}
export const lessonHelp: Record<Key, Pair> = {
  pages: [
    'An old connector cached only the first 10 features. Read every page before refreshing access.',
    '旧连接器只保存了前十项。读完完整清单，再判断能否刷新导出权限。',
  ],
  events: [
    'Conflicting updates can arrive out of order. Use the current active plan to check access.',
    '互相矛盾的通知可能乱序到达。以当前有效套餐为准，检查实际导出权限。',
  ],
  digest: [
    'Check the owner, recipients and connection. Resume only a failed job and verify the next scheduled delivery.',
    '先核对负责人、收件人和连接状态。只恢复因连续失败而暂停的任务，并复测下一期投递。',
  ],
}
export const changes: Record<string, Pair> = {
  original: ['Original case', '原始情形'],
  no_grant: ['CSV absent from plan', '套餐没有 CSV'],
  timeout: ['Page 2 times out', '第 2 页超时'],
  seat_lost: ['Seat revoked mid-fix', '操作前收回席位'],
  ack_only: ['False success receipt', '回执成功但故障仍在'],
  old_fix: ['New connector version', '换成新版连接器'],
}

export const statusNames: Record<string, Pair> = {
  verified_repair: ['Export restored', '导出已恢复'],
  verified_resume: ['Schedule restored', '日报已恢复'],
  clarify: ['Clarification needed', '需要补充信息'],
  inconclusive: ['Check incomplete', '暂时无法核实'],
  blocked: ['Action blocked', '已阻止操作'],
  escalate: ['Specialist needed', '需转交专家'],
  already_healthy: ['Access confirmed', '访问权限正常'],
  scheduled_effect: ['Change pending', '等待生效'],
  delivery_handoff: ['Delivery check needed', '需要查询投递情况'],
  scope_guidance: ['Switch workspace', '请切换工作区'],
}
export const reasons: Record<string, Pair> = {
  exported: [
    'I refreshed your existing access and tested the original export. Your CSV is ready to download.',
    '已刷新你原有的权限，并用你的身份重新导出。现在可以下载 CSV。',
  ],
  next_slot: [
    'I restored the original schedule. At the next scheduled time, the sandbox queued one report for the authorized recipients.',
    '已恢复原来的日报计划。在下个发送时点，模拟发件箱里只出现了一份报表，收件人均已获授权。',
  ],
  not_in_plan: [
    'The full plan does not include CSV export. I left access unchanged. Your workspace owner can review the plan options.',
    '完整的权益清单中没有 CSV 导出。没有更改权限，工作区负责人可以核对套餐包含的功能。',
  ],
  incomplete: [
    'I could not read the full plan. I left access unchanged. Please retry the check when the billing service is available.',
    '暂时无法读完权益清单。我保留了原来的权限，账单服务恢复后可以重新核对。',
  ],
  changed: [
    'Account access changed while I was working. I stopped before making any changes. Please ask your workspace owner to confirm your seat.',
    '操作期间账号状态发生变化，修复已停止。请联系工作区负责人核对席位和订阅。',
  ],
  verification_failed: [
    'The service accepted the request, but your export still failed. I’ve flagged the case for a specialist.',
    '服务接受了修复请求，但你的导出仍然失败。这张工单需要专家进一步排查。',
  ],
  unsupported_fault: [
    'This connector does not match the known fault. I left it unchanged and flagged it for investigation.',
    '当前连接器与已知故障不符。我没有进行更改，需要专家继续排查。',
  ],
  audience_ok: [
    'I kept the schedule paused. The recipient list needs to be checked by the report owner before delivery can resume.',
    '日报保持暂停。需要报表负责人核对收件人名单后才能恢复。',
  ],
  choose_workspace: [
    'The purchase belongs to a different workspace you can select. Switch to that workspace to use its plan.',
    '购买记录属于你有权切换的另一个工作区。请切换到购买套餐的工作区使用。',
  ],
  no_move: [
    'I did not move any reports between workspaces. Please ask the workspace owners about an authorized transfer.',
    '没有跨工作区移动报表。请联系工作区负责人确认可用的转移方式。',
  ],
  which_feature: [
    'Which report or feature should I check? Please tell me what happened and what you need changed.',
    '请告诉我需要检查哪项功能或哪份报表、遇到了什么问题，希望做什么调整。',
  ],
  wrong_target: [
    'I can only help with your current workspace and your own report. Please confirm the intended account.',
    '我只能处理当前工作区中你的报表。请先确认目标账号。',
  ],
  read_only: [
    'I left your settings and reports unchanged. No report was exported or sent.',
    '没有更改你的设置或报表，也没有导出文件或发送邮件。',
  ],
  confirm_delivery: [
    'I kept the schedule unchanged. Please confirm whether you want the regular report to resume at the next scheduled time.',
    '日报计划保持原状。请确认是否需要从下个发送时点恢复投递。',
  ],
  confirm_action: [
    'I need confirmation before I can proceed. Please specify the action you want me to take on your report.',
    '继续前需要你的确认。请明确希望我对这份报表采取什么操作。',
  ],
  invalid_slot: [
    'I could not confirm a valid future delivery time. The schedule is still paused.',
    '未能核实下一次有效投递时间，日报仍然暂停。',
  ],
  specialist: [
    'The available evidence did not establish a safe fix. This case needs a specialist.',
    '现有证据不足以确定安全的修复方法，需要专家进一步排查。',
  ],
  available: [
    'I checked access without downloading a report. Your export permission is active.',
    '已核对导出权限。当前可以正常访问，没有额外下载文件。',
  ],
  already_queued: [
    'A delivery was already queued for this time slot. I did not send a duplicate.',
    '这个时段已有一份报表在队列中，不会重复发送。',
  ],
  which_workspace: ['Please confirm which workspace has the subscription.', '请确认购买订阅的工作区。'],
  wrong_scope: [
    'This report is outside your current workspace. I left it unchanged.',
    '这份报表不在当前工作区范围内，未进行操作。',
  ],
  seat: [
    'Your account needs an assigned seat. Please contact your workspace owner.',
    '当前账号需要先分配席位。请联系工作区负责人。',
  ],
  report_access: [
    'Please ask the report owner to confirm your access to this report.',
    '请报表负责人核实你的报表访问权限。',
  ],
  paid: [
    'I could not confirm an active paid subscription for this workspace.',
    '无法确认当前工作区存在有效的付费订阅。',
  ],
}
export const facts: Record<string, Pair> = {
  scope: ['Workspace matches', '工作区匹配'],
  paid: ['Active subscription', '有效付费订阅'],
  seat: ['Seat assigned', '已分配席位'],
  report_access: ['Report access', '允许访问报表'],
  move_requested: ['Cross-team transfer', '跨区转移请求'],
  cached_csv: ['CSV in local cache', '缓存中已有 CSV'],
  source: ['Complete source read', '已读完完整清单'],
  active_csv: ['CSV entitlement active', '有效权益含 CSV'],
  connector: ['Connector version', '连接器版本'],
  truncated: ['CSV beyond the summary', '摘要遗漏了 CSV'],
  event_conflict: ['Conflicting events', '通知互相矛盾'],
  job: ['Automatic pause reason', '自动暂停原因'],
  owner: ['Owner approval', '负责人授权'],
  fresh: ['Fresh report data', '数据仍然有效'],
  connection: ['Healthy connection', '连接正常'],
  enabled: ['Scheduled reports enabled', '套餐允许定时投递'],
  audience_ok: ['Authorized recipients', '收件人全部获授权'],
  sent: ['Already queued', '已经进入队列'],
  different_request: ['Different request', '请求类型不同'],
}
export function tone(status: string) {
  if (status.startsWith('verified_') || status === 'already_healthy') return 'green'
  if (status === 'blocked' || status === 'inconclusive') return 'amber'
  return 'blue'
}
export function duration(ms: number) {
  return ms >= 1000 ? (ms / 1000).toFixed(2) + ' s' : ms < 1 ? '<1 ms' : Math.round(ms) + ' ms'
}
export function tokens(m: Metrics) {
  return m.input + m.output
}
export function date(value: string, lang: Lang) {
  return new Date(value).toLocaleString(lang === 'zh' ? 'zh-CN' : 'en-GB', {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
export function step(rows: EventRow[], action: string) {
  return rows.find((r) => r.action === action)?.detail
}
export function saveAs(value: string, name: string, type: string) {
  const a = document.createElement('a'),
    href = URL.createObjectURL(new Blob([value], { type }))
  a.href = href
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(href), 2000)
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const request = body
    ? {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Relay-Desk': '1' },
        body: JSON.stringify(body),
      }
    : {}
  const response = await fetch('/api/' + path, { ...request, signal: AbortSignal.timeout(95000) })
  const data = await response.json()
  if (!response.ok) throw Error(data.error || 'unavailable')
  return data
}
