import {
  ArrowUpRight,
  BookOpenCheck,
  Check,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Clock3,
  Download,
  FileCheck2,
  Fingerprint,
  Layers,
  Search,
  ShieldCheck,
  ShieldX,
  UserCheck,
  Workflow,
  Wrench,
} from 'lucide-react'
import {
  backendNames,
  date,
  duration,
  facts,
  lessonNames,
  lessonHelp,
  modeNames,
  saveAs,
  statusNames,
  step,
  tone,
  useText,
  type EventRow,
  type Key,
  type Lesson,
  type Pair,
  type Result,
} from './data'
import { Dialog } from './Dialog'

export const actions: Record<string, Pair> = {
  triage: ['Identify the request', '识别请求'],
  search: ['Search team memory', '查找团队经验'],
  account: ['Check account access', '核对账号访问权'],
  ledger: ['Read the full plan', '读取完整权益'],
  schedule: ['Inspect scheduled job', '检查定时任务'],
  evaluate: ['Check applicability', '核对适用条件'],
  choose: ['Choose next action', '选择下一步'],
  consent: ['Confirm user intent', '检查操作许可'],
  resync: ['Refresh access cache', '刷新权限缓存'],
  resume: ['Restart schedule', '恢复定时任务'],
  verify: ['Replay original request', '复测原始请求'],
  disposition: ['Return outcome', '返回结果'],
  probe: ['Check access only', '只读检查访问权'],
}
const actors: Record<string, Pair> = {
  intake: ['Intake agent', '接待客服'],
  diagnostic: ['Resolution agent', '排障客服'],
  customer: ['Customer test', '客户复测'],
  expert: ['Specialist', '专家'],
}
const hints: Record<string, Pair> = {
  export: ['Manual export', '手动导出'],
  digest: ['Scheduled report', '定时报表'],
  move: ['Workspace transfer', '跨区转移'],
  clarify: ['Unclear or read-only request', '需确认或仅限查看'],
  handoff: ['Ask a specialist', '转交专家'],
  model: ['Local model', '本机模型'],
  lexical: ['Local rules', '本地规则'],
  scope: ['Request limits', '请求限制'],
}
export function Status({ status }: { status: string }) {
  const { word } = useText(),
    color = tone(status),
    Icon = color === 'green' ? CircleCheck : color === 'blue' ? Clock3 : ShieldX
  return (
    <span className={'status ' + color}>
      <Icon size={14} />
      {statusNames[status] ? word(statusNames[status]) : status}
    </span>
  )
}

export function TraceList({ rows, openFirst = false }: { rows: EventRow[]; openFirst?: boolean }) {
  const { word } = useText()
  return (
    <div className="trace-list">
      {rows.map((row, i) => (
        <details key={i} open={openFirst && i === 0 ? true : undefined}>
          <summary>
            <span className="num">{String(i + 1).padStart(2, '0')}</span>
            <b>{actions[row.action] ? word(actions[row.action]) : row.action}</b>
            <span className="trace-who">{actors[row.actor] ? word(actors[row.actor]) : row.actor}</span>
            {row.ms > 0 && <small>{duration(row.ms)}</small>}
            <ChevronDown size={14} />
          </summary>
          <pre>{JSON.stringify(row.detail, null, 2)}</pre>
        </details>
      ))}
    </div>
  )
}

export function TraceDialog({ result, close }: { result: Result; close: () => void }) {
  const { lang, t, word } = useText()
  return (
    <Dialog title={t('Decision trace', '决策轨迹') + '  ·  ' + result.id} close={close} wide>
      <div className="source-line">
        <Status status={result.status} />
        <span>
          {word(backendNames[result.backend])} · {word(modeNames[result.mode])}
        </span>
      </div>
      {result.recorded_at && (
        <p className="subtle">
          {t('Recorded in English on ', '英文工单录制时间 ')}
          {date(result.recorded_at, lang)}
        </p>
      )}
      <TraceList rows={result.trace} />
      {result.usage.length > 0 && (
        <section className="calls">
          <div className="label">Qwen3.5 · 4B · {t('Measured usage', '实际模型用量')}</div>
          {result.usage.map((v, i) => (
            <div key={i}>
              <span>{v.stage}</span>
              <span>
                {v.input} {t('in', '输入')} + {v.output} {t('out', '输出')}
              </span>
              <span>{duration(v.ms)}</span>
            </div>
          ))}
        </section>
      )}
      <footer>
        <span>{t('No customer text in saved history', '本机处理历史不保存客户原话')}</span>
        <button
          className="outline"
          onClick={() =>
            saveAs(JSON.stringify(result, null, 2), 'relay-' + result.id + '.json', 'application/json')
          }
        >
          <Download size={15} />
          JSON
        </button>
      </footer>
    </Dialog>
  )
}

export function Trail({
  result,
  lessons,
  lab,
  full,
}: {
  result: Result
  lessons: Lesson[]
  lab: (key: Key) => void
  full: () => void
}) {
  const { word, t } = useText()
  const rows = result.trace,
    find = step(rows, 'search')!,
    agent = step(rows, 'triage')!
  const evidence = step(rows, 'ledger') || step(rows, 'schedule')
  const evals = rows.filter((r) => r.action === 'evaluate').map((e) => e.detail)
  const available = evals.find((e) => e.eligible === true)?.card
  const key: Key | undefined = result.used || available || evals[0]?.card || find.matches[0]
  const account = step(rows, 'account'),
    consent = step(rows, 'consent'),
    receipt = step(rows, 'resync') || step(rows, 'resume')
  const proof = step(rows, 'verify') || step(rows, 'probe')
  const card = lessons.find((l) => l.id === key)
  const applied = !!result.used
  const rejected = evals.find((e) => e.card === key)?.rejected_by || []
  const reason = rejected
    .map((k: string) => (facts[k] ? word(facts[k]) : k))
    .slice(0, 3)
    .join(' · ')
  const findLabel =
    find.method === 'skipped'
      ? t('Lookup skipped', '未查询')
      : find.matches.length +
        t(find.matches.length === 1 ? ' candidate fix' : ' candidate fixes', ' 条候选经验')
  const isJob = !!evidence?.job
  const verified = proof?.verified
  const actTitle = receipt
    ? step(rows, 'resume')
      ? t('Resume job', '恢复任务')
      : t('Refresh cache', '刷新缓存')
    : t('Leave state unchanged', '保持原状')
  const steps: [typeof Search, string, string, string][] = [
    [
      Fingerprint,
      t('Identify request', '识别请求'),
      hints[agent.intent] ? word(hints[agent.intent]) : agent.intent,
      '',
    ],
    [
      Search,
      t('Search knowledge', '检索经验'),
      findLabel +
        (find.context_matches === 0 ? t(' · direct KB fallback', ' · 直接查询知识库') : '') +
        (find.hidden?.length ? t(' · masked', ' · 已隐藏') : ''),
      '',
    ],
    [
      UserCheck,
      t('Check access', '核对范围'),
      account?.scope === 'matched'
        ? t('Workspace matched', '工作区匹配')
        : t('Workspace needs review', '需要核对工作区'),
      account?.scope === 'matched' ? '' : 'warn',
    ],
  ]
  if (evidence)
    steps.push([
      Layers,
      isJob ? t('Inspect scheduled job', '检查定时任务') : t('Check full plan', '核对完整权益'),
      isJob
        ? evidence.audience_ok
          ? t('Recipients approved', '收件人已获授权')
          : t('Recipient check failed', '收件人未通过检查')
        : evidence.source === 'complete'
          ? evidence.pages.length + t(' pages checked', ' 页已核对')
          : t('Evidence incomplete', '证据不完整'),
      evidence.source === 'timeout' ? 'warn' : '',
    ])
  if (consent)
    steps.push([
      ShieldCheck,
      t('Confirm permission', '核对许可'),
      consent.granted
        ? t('Within request scope', '符合客户请求')
        : result.proposal
          ? t('Operator review pending', '等客服确认')
          : t('Customer permission missing', '未取得客户许可'),
      consent.granted ? '' : 'warn',
    ])
  if (receipt || !proof)
    steps.push([
      Wrench,
      actTitle,
      receipt
        ? receipt.receipt === 'accepted'
          ? t('Service acknowledged', '服务已接受请求')
          : t('Rejected at commit', '提交时被阻止')
        : t('No business writes', '未修改业务状态'),
      receipt && receipt.receipt !== 'accepted' ? 'warn' : '',
    ])
  if (proof)
    steps.push([
      FileCheck2,
      t('Verify outcome', '复测结果'),
      proof.http ? 'HTTP ' + proof.http : proof.queued + t(' report queued', ' 份报表进入队列'),
      verified ? 'good' : 'warn',
    ])
  return (
    <>
      <section className="memory-block">
        <div className="rail-head">
          <BookOpenCheck size={17} />
          <h2>{t('Team memory', '团队记忆')}</h2>
          <span className="count">{find.matches.length}</span>
        </div>
        {card && key ? (
          <button className="memory-card" data-lesson={key} onClick={() => lab(key)}>
            <div className="flex-between">
              <span className={'pill ' + (applied ? 'violet' : 'muted')}>
                {applied ? <Check size={12} /> : null}
                {applied
                  ? t('Used', '已采用')
                  : available
                    ? result.proposal
                      ? t('Awaiting review', '待客服确认')
                      : t('Eligible', '条件相符')
                    : evals.length
                      ? t('Declined', '已排除')
                      : t('Retrieved', '已检索')}
              </span>
              <span className="revision">
                v{card.version} · {card.digest.slice(0, 7)} <ArrowUpRight size={14} />
              </span>
            </div>
            <h3>{word(lessonNames[key])}</h3>
            <p>{word(lessonHelp[key])}</p>
            {reason && (
              <div className="rejected">
                <ShieldX size={13} />
                {reason}
              </div>
            )}
          </button>
        ) : (
          <div className="no-memory">
            {find.method === 'skipped'
              ? t('The request did not require a lookup.', '当前请求无需查询经验。')
              : t('No eligible memory in this run.', '这次没有可用的经验。')}
          </div>
        )}
        {find.matches.length > 1 && (
          <details className="others">
            <summary>
              <ChevronRight size={14} />
              {t('Other matches', '其他候选')} ({find.matches.length - 1})
            </summary>
            {find.matches
              .filter((id: Key) => id !== key)
              .map((id: Key) => (
                <button key={id} onClick={() => lab(id)}>
                  {word(lessonNames[id])}
                  <ArrowUpRight size={14} />
                </button>
              ))}
          </details>
        )}
      </section>
      <section className="path">
        <div className="rail-head">
          <Workflow size={17} />
          <h2>{t('Decision path', '决策过程')}</h2>
          <button onClick={full} className="link">
            {t('Full trace', '完整轨迹')}
            <ChevronRight size={14} />
          </button>
        </div>
        <ol>
          {steps.map(([Icon, title, note, cls], i) => (
            <li key={i} className={cls}>
              <span>
                <Icon size={14} />
              </span>
              <div>
                <b>{title}</b>
                <p>{note}</p>
              </div>
            </li>
          ))}
        </ol>
        {result.logging && (
          <div className={result.logging.saved ? 'log-note' : 'log-note warn'}>
            {result.logging.saved ? <Check size={14} /> : <CircleAlert size={14} />}
            {result.logging.saved
              ? t('Trace saved in Meko', '轨迹已存入 Meko')
              : t('Trace upload unconfirmed', '轨迹上传未确认')}
          </div>
        )}
      </section>
    </>
  )
}
