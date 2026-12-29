import { useState, useEffect } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  BadgeCheck,
  BookOpenCheck,
  Check,
  CheckCircle2,
  CircleAlert,
  Cloud,
  Download,
  Fingerprint,
  Layers,
  LoaderCircle,
  MailCheck,
  RefreshCcw,
  RotateCcw,
  ShieldCheck,
  UserRound,
  UsersRound,
} from 'lucide-react'
import {
  api,
  date,
  facts,
  lessonNames,
  reasons,
  saveAs,
  useText,
  type Key,
  type EventRow,
  type Pair,
} from './data'
import { Status, TraceList } from './Trace'
import { Dialog } from './Dialog'

type Entry = {
  status: string
  reason: string
  writes: number
  used: Key | null
  passed: boolean
  position: number | null
  trace: EventRow[]
  matches: Key[]
  logging?: { saved: boolean; readback: boolean; usage_recorded?: boolean }
  metrics?: { calls: number; input: number; output: number }
  lookup_ms?: number
}
type CloudProof = {
  artifact: string
  verified: string
  bytes: number
  revision: string
  model: boolean
  fetched: boolean
  selected: boolean
  control_fetched: boolean
  recovered: boolean
  protected: boolean
  completed: string
}
type Exercise = {
  id: Key
  question: string
  steps: string[]
  trace: EventRow[]
  available: string[]
  card: null | {
    id: Key
    digest: string
    eligible: boolean
    when: Record<string, string | boolean>
    checks: number
  }
  transfer: null | {
    question: string
    lang: string
    enabled: Entry
    omitted: Entry
    lookalike: Entry
    proof?: CloudProof
    remaining?: number
  }
}
type Proof = {
  verified: boolean
  artifact: { verified: string; digest: string; bytes: number }
  stores: string[]
  report: {
    procedures: { procedure: Key; revision: string; checked: number; verified_reuse: number }[]
    sql: Record<string, number>
  }
}
const verbs: Record<string, Pair> = {
  account: ['Check workspace', '核对工作区'],
  ledger: ['Read all entitlements', '查完整权益'],
  schedule: ['Inspect schedule', '查定时任务'],
  resume: ['Resume schedule', '恢复日报'],
  resync: ['Refresh cache', '刷新权限缓存'],
  verify: ['Verify as customer', '用客户身份复测'],
}
const symbols: Record<string, typeof Layers> = {
  account: Fingerprint,
  ledger: Layers,
  schedule: MailCheck,
  resume: RefreshCcw,
  resync: RefreshCcw,
  verify: ShieldCheck,
}
const fresh: Record<Key, string> = { pages: 'P06', events: 'D01', digest: 'R01' }

function AccountStep({ event }: { event: EventRow }) {
  const { t, word } = useText(),
    d = event.detail
  const descriptions: Record<string, string> = {
    account:
      d.scope === 'matched'
        ? t(
            'Active plan, assigned seat, report access confirmed.',
            '套餐有效，席位已分配，报表访问权已确认。',
          )
        : t('Workspace could not be matched.', '无法核对工作区。'),
    ledger: d.truncated
      ? t(
          'CSV is active on row ' + d.position + '. The summary missed it.',
          '第 ' + d.position + ' 项有 CSV，但摘要中缺少它。',
        )
      : d.event_conflict
        ? t('Events disagree. The current plan includes CSV.', '变更通知互相矛盾，当前有效清单包含 CSV。')
        : t('CSV is already in the plan.', '当前套餐已包含 CSV。'),
    schedule:
      d.job === 'five_errors'
        ? t(
            'Paused after five failures. Connection and recipients verified.',
            '连续失败五次后暂停。数据源和接收人已核实。',
          )
        : t('No matching scheduled job.', '未找到对应定时任务。'),
    resync: t('Refresh accepted. Check the customer’s export.', '已受理刷新请求。需要复测客户导出。'),
    resume: t('Schedule accepted. Verify the next delivery.', '已受理恢复请求。需要复测下一次投递。'),
    verify:
      d.http === 200
        ? t(
            'HTTP 200 for the requester. No-seat and cross-team checks both returned 403.',
            '客户请求返回 200。无席位和跨区访问均返回 403。',
          )
        : t(
            'Exactly one report queued at the next simulated slot.',
            '下一模拟投递时点只有一份报表进入发件箱。',
          ),
  }
  const bad = d.receipt === 'blocked' || d.verified === false
  return (
    <div className={'operator-step ' + (bad ? 'bad' : '')}>
      {bad ? <CircleAlert size={16} /> : <CheckCircle2 size={16} />}
      <div>
        <b>{word(verbs[event.action])}</b>
        <p>
          {bad
            ? t(
                'The request or business checks forbid this action. Start over to try another path.',
                '操作超出请求范围或未通过业务检查。可重新开始，尝试另一条路径。',
              )
            : descriptions[event.action]}
        </p>
      </div>
    </div>
  )
}

export function Evidence({ id }: { id: Key }) {
  const { t, lang } = useText()
  const [proof, setProof] = useState<Proof | null>(null)
  const [failure, setFailure] = useState(false)
  useEffect(() => {
    api<Proof>('release')
      .then(setProof)
      .catch(() => setFailure(true))
  }, [])
  if (failure || (proof && !proof.verified))
    return (
      <p className="error">
        {t('The recorded evidence does not match this checkout.', '记录与本地版本未能核对一致。')}
      </p>
    )
  if (!proof) return <p className="subtle">{t('Checking the release record…', '核对审核记录中…')}</p>
  const receipt = proof.artifact,
    row = proof.report.procedures.find((v) => v.procedure === id)!
  return (
    <details className="release-record">
      <summary>
        <Cloud size={16} />
        <span>{t('Meko release evidence', 'Meko 审核凭据')}</span>
        <span className="pill green">
          <BadgeCheck size={13} />
          {t('Matched', '已核对')}
        </span>
      </summary>
      <p>
        {t(
          'At ' +
            date(receipt.verified, lang) +
            ', a separate Meko agent retrieved a ' +
            receipt.bytes +
            '-byte artifact created from matching SQLite and PostgreSQL runs. This view checks the saved aggregate locally.',
          '在 ' +
            date(receipt.verified, lang) +
            '，另一名客服从 Meko 取回了 ' +
            receipt.bytes +
            ' 字节的汇总文件，来源是结果一致的 SQLite 和 PostgreSQL 测试。此处对已存记录进行本机复核。',
        )}
      </p>
      <div className="proof-details">
        <span>{t('Reviewed version', '审核版本')}</span>
        <code>{row.revision.slice(0, 12)}</code>
        <span>{t('Procedure checks', '经验检查')}</span>
        <b>{row.checked}</b>
        <span>{t('Verified local repairs using this fix', '本地重放中成功复用')}</span>
        <b>{row.verified_reuse}</b>
        <span>{t('Artifact digest', '文件指纹')}</span>
        <code>{receipt.digest.slice(0, 12)}</code>
      </div>
      <button
        className="link"
        onClick={() =>
          saveAs(JSON.stringify(proof, null, 2), 'relay-release-evidence.json', 'application/json')
        }
      >
        <Download size={14} />
        {t('Download evidence', '下载审核凭据')}
      </button>
    </details>
  )
}

export function Handoff({
  id,
  hidden,
  close,
  goLive,
  live,
  model,
  onBudget,
}: {
  id: Key
  hidden: boolean
  close: () => void
  goLive: (id: string) => void
  live: boolean
  model: boolean
  onBudget: (n: number) => void
}) {
  const { lang, t, word } = useText()
  const [ex, setEx] = useState<Exercise | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(false)
  const [view, setView] = useState<'enabled' | 'omitted' | 'lookalike'>('enabled')
  const [connecting, setConnecting] = useState(false)
  const [fault, setFault] = useState('')
  async function submit(steps: string[], approve?: string, remote = false) {
    setBusy(true)
    setError(false)
    setConnecting(remote)
    setFault('')
    try {
      const result = await api<Exercise>(remote ? 'handoff-live' : 'handoff', {
        id,
        steps,
        lang,
        approve,
        ...(remote ? { model } : {}),
      })
      setEx(result)
      setView('enabled')
      if (result.transfer?.remaining !== undefined) onBudget(result.transfer.remaining)
    } catch (e) {
      setError(true)
      if (remote) {
        setFault(e instanceof Error ? e.message : 'unavailable')
        api<{ source: { remaining: number } }>('desk')
          .then((m) => onBudget(m.source.remaining))
          .catch(() => {})
      }
    } finally {
      setBusy(false)
      setConnecting(false)
    }
  }
  useEffect(() => {
    submit([])
  }, [id])
  const transfer = ex?.transfer,
    card = ex?.card,
    proof = transfer?.proof
  const verifiedTraces = [transfer?.enabled, transfer?.lookalike].filter((x) => x?.logging?.readback).length
  const ready = !!proof?.recovered && proof.protected
  const phase = transfer ? 2 : card ? 1 : 0
  return (
    <Dialog
      title={t('Teach a fix', '亲自示范修复') + ' · ' + word(lessonNames[id])}
      close={() => {
        if (!connecting) close()
      }}
      wide
    >
      <div className="workshop-steps">
        {[t('Demonstrate', '示范'), t('Review', '审核'), t('Hand off', '交接')].map((s, i) => (
          <div key={s} className={phase === i ? 'now' : phase > i ? 'done' : ''}>
            <b>{phase > i ? <Check size={12} /> : i + 1}</b>
            {s}
          </div>
        ))}
      </div>
      {!ex && !error && (
        <div className="load">
          <LoaderCircle className="spin" />
        </div>
      )}
      {error && (
        <p role="alert" className="error">
          {fault ? (
            <>
              {t(
                'Live verification stopped. No local result was substituted.',
                '实时核对中止，未使用本地结果替代。',
              )}{' '}
              {fault === 'transport'
                ? t('Check the Meko connection.', '请检查 Meko 连接。')
                : t(
                    'Check the three approved revisions and the review artifact in this datapack.',
                    '请检查当前空间中的三条已审核经验和审核凭据。',
                  )}{' '}
              <code>{fault}</code>
            </>
          ) : (
            t(
              'Unable to verify this demonstration. Reset to start again.',
              '无法验证这次示范。请重置后重试。',
            )
          )}
        </p>
      )}
      {connecting && (
        <div className="review-ready">
          <LoaderCircle className="spin" size={19} />
          <div>
            <h3>{t('Two agents are checking Meko', '两位客服正在独立查询 Meko')}</h3>
            <p>
              {t(
                'Fetching the existing review artifact and testing two customer accounts.',
                '正在回读已有审核凭据，并复测两个不同账号。',
              )}
            </p>
          </div>
        </div>
      )}
      {ex && !card && (
        <>
          <p className="subtle">
            {t(
              'A new problem has reached your desk. Play the support specialist and choose each step.',
              '一张新工单转到了你这里。请扮演专家，选择每一步操作。',
            )}
          </p>
          <div className="op-message">
            <UserRound size={18} />
            <div>
              <b>{t('Customer A', '客户甲')}</b>
              <p>{ex.question}</p>
            </div>
          </div>
          <div className="operator-steps">
            {ex.trace.map((e) => (
              <AccountStep event={e} key={e.step} />
            ))}
          </div>
          {ex.available.length > 0 && (
            <div className="operator-actions">
              {ex.available.map((k) => {
                const I = symbols[k]
                return (
                  <button
                    key={k}
                    className={ex.available.length === 1 ? 'primary' : 'outline'}
                    data-op={k}
                    disabled={busy}
                    onClick={() => submit([...ex.steps, k])}
                  >
                    <I size={15} />
                    {word(verbs[k])}
                  </button>
                )
              })}
            </div>
          )}
        </>
      )}
      {ex && card && !transfer && (
        <>
          <div className="review-ready">
            <span className="small-icon green">
              <BadgeCheck size={19} />
            </span>
            <div>
              <h3>{t('The customer test passed', '客户复测已通过')}</h3>
              <p>
                {t(
                  'Your actions reconstructed the reviewed version. ' +
                    card.checks +
                    ' checks passed on modified workspaces.',
                  '系统根据你的操作重建了审核版本，并在条件不同的工作区上通过 ' + card.checks + ' 项检查。',
                )}
              </p>
            </div>
          </div>
          <div className="learned-guard">
            <div className="flex-between">
              <b>{t('Conditions the next agent must verify', '下一位客服必须核对的条件')}</b>
              <code>{card.digest.slice(0, 12)}</code>
            </div>
            <div className="fact-tags">
              {Object.entries(card.when).map(([k, v]) => (
                <span key={k}>
                  {facts[k] ? word(facts[k]) : k} <b>{v === true ? '✓' : v === false ? '×' : String(v)}</b>
                </span>
              ))}
            </div>
          </div>
          <p className="notice">
            {live
              ? t(
                  'Live verification reads the previously approved version and saves two synthetic case summaries in Meko. It consumes two live runs. No procedure is published.',
                  '实时核对会从 Meko 查回过去审核的版本并保存两张合成工单的摘要。消耗 2 次在线运行额度，不会发布新经验。',
                )
              : t(
                  'Approve only inside this exercise. A new agent will receive this procedure without the first customer’s conversation. No cloud write.',
                  '本次确认仅在此演练内生效。新客服只收到这条经验，不会获得首位客户的对话。不会写入云端。',
                )}
          </p>
          {live && (
            <details className="live-guide">
              <summary>
                {t('New datapack? Check the review artifact first', '首次使用这个空间？先检查审核凭据')}
              </summary>
              <p>
                {t(
                  'Verification requires the three shared fixes and their matching review artifact. The receipt below is from an earlier test. Check your own datapack with',
                  '在线核对需要三条已共享经验及其审核凭据。下方凭据来自过往测试。检查自己的空间可运行',
                )}{' '}
                <code>python -B -m tools.review_evidence --get</code>.
              </p>
              <p>
                {t(
                  'If you have just shared and synced the three fixes, follow the Meko section in docs/jury/SETUP.md to upload the aggregate once.',
                  '刚完成经验共享和同步时，按 docs/jury/SETUP.md 的 Meko 章节上传一次审核汇总。',
                )}
              </p>
            </details>
          )}
          <Evidence id={id} />
        </>
      )}
      {transfer && (
        <>
          {proof && (
            <div className={'handoff-summary ' + (ready ? '' : 'warn')}>
              <div className="flex-between">
                <b>
                  <Cloud size={16} /> Meko · {t('Live verification', '实时核验')}
                </b>
                <span>{date(proof.completed, lang)}</span>
              </div>
              <div className="receipt-grid">
                {[
                  [t('Found exact version', '找到同一版本'), proof.fetched],
                  [t('Applied', '采纳'), proof.selected],
                  [t('Verified fix', '客户复测成功'), proof.recovered],
                  [t('Protected control', '对照正确停手'), proof.protected],
                ].map(([name, ok], i) => (
                  <span className={ok ? 'success-ink' : 'warn-ink'} key={i}>
                    {ok ? <CheckCircle2 size={15} /> : <CircleAlert size={15} />}
                    {name}
                  </span>
                ))}
              </div>
              <p>
                {t('Artifact ', '核对凭据 ')}
                {proof.artifact.slice(0, 9)} · {proof.bytes} B　{t('Revision ', '版本 ')}
                {proof.revision.slice(0, 9)} · {proof.model ? 'Qwen3.5' : t('Rules', '规则')}
              </p>
            </div>
          )}
          <div className="op-message">
            <UsersRound size={18} />
            <div>
              <b>{t('Customer B · new workspace and language', '客户乙 · 新工作区，另一种语言')}</b>
              <p lang={transfer.lang}>{transfer.question}</p>
            </div>
          </div>
          <div className="transfer-rows">
            {(['enabled', 'omitted', 'lookalike'] as const).map((v, i) => {
              const entry = transfer[v]
              return (
                <button key={v} aria-pressed={view === v} onClick={() => setView(v)}>
                  <div>
                    <b>
                      {
                        [
                          t('B · approved fix', '乙 · 复用经验'),
                          t('B · fix hidden', '乙 · 隐藏经验'),
                          t('C · same message, different facts', '丙 · 同样问题，不同证据'),
                        ][i]
                      }
                    </b>
                    <span>
                      {entry.matches.length} {t(entry.matches.length === 1 ? 'match' : 'matches', '条候选')} ·{' '}
                      {entry.writes} {t(entry.writes === 1 ? 'write' : 'writes', '次写入')}
                    </span>
                  </div>
                  <Status status={entry.status} />
                </button>
              )
            })}
          </div>
          <p className="subtle">
            {word(reasons[transfer[view].reason] || [transfer[view].reason, transfer[view].reason])}
          </p>
          <details className="transfer-detail">
            <summary>
              <BookOpenCheck size={15} />
              {t('Inspect this run', '查看这次处理')}
            </summary>
            <TraceList rows={transfer[view].trace} />
          </details>
          <p className="notice">
            {proof
              ? t(
                  'B and C queried Meko independently. The hidden version replays B’s results locally with one procedure removed. Confirmed trace reads ' +
                    verifiedTraces +
                    ' / 2.',
                  '乙和丙在不同会话分别查询 Meko。隐藏组只在本机拿掉乙查到的对应版本。已核对的云端消息 ' +
                    verifiedTraces +
                    ' / 2。',
                )
              : t(
                  'Local exercise with rules. Without an eligible fix this agent asks a specialist. See Benchmarks for measured model and cloud comparisons.',
                  '此处是本地规则演练。没有可用经验时，规则客服转交专家。真实模型和云端对照见“实验对照”。',
                )}
          </p>
        </>
      )}
      {transfer && hidden && (
        <p className="notice lesson-hidden">
          {t(
            'This fix is currently hidden on the desk. The button below turns on only this one.',
            '工作台已隐藏这条经验。下方按钮只会重新启用当前这一条。',
          )}
        </p>
      )}
      <footer>
        <button className="link" disabled={busy} onClick={() => submit([])}>
          <RotateCcw size={14} />
          {t('Reset', '重置')}
        </button>
        {ex && card && !transfer ? (
          <div className="button-row">
            <button
              className={live ? 'outline' : 'primary'}
              disabled={!card.eligible || busy}
              onClick={() => submit(ex.steps, card.digest)}
            >
              {live ? t('Local only', '仅本地') : t('Approve & replay locally', '确认并在本地重放')}
              <ArrowRight size={15} />
            </button>
            {live && (
              <button
                className="primary"
                disabled={!card.eligible || busy}
                onClick={() => submit(ex.steps, card.digest, true)}
              >
                <Cloud size={16} />
                {t('Verify in Meko', '实时核对 Meko')}
              </button>
            )}
          </div>
        ) : transfer ? (
          <button className="primary" onClick={() => goLive(fresh[id])}>
            {hidden ? t('Enable & test', '启用并测试') : t('Try in support desk', '前往工作台测试')}
            <ArrowUpRight size={15} />
          </button>
        ) : (
          <span>{t('Local sandbox only', '仅在本地演练')}</span>
        )}
      </footer>
    </Dialog>
  )
}
