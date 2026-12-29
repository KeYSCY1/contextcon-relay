import { useState } from 'react'
import { FileCheck2, MessageCircle } from 'lucide-react'
import { useText } from './data'

type Counts = {
  n: number
  passed: number
  repaired: number
  wrong_write: number
  wrong_proposal: number
  total: { customer_replies: number; operator_clicks: number }
  mean: { ms: number; tokens: number; customer_replies: number; operator_clicks: number }
}

type EditorArm = Record<
  'with_reply' | 'without_reply' | 'hold' | 'withdrawn' | 'unanswered' | 'declined',
  Counts
>
type Editor = {
  pairs: number
  arms: Record<'short' | 'letter', EditorArm>
  candidate_met_blind_gate: boolean
}
type Checks = {
  needed: number
  states: number
  repairs: number
  wrong_writes: number
  stops: number
  withdrawn: number
  withdrawn_unchanged: number
  isolated: boolean
}
type Remote = {
  readers: number
  completed: number
  publisher_excluded: boolean
  distinct_reader_sessions: number
  results: {
    lang: string
    complete: boolean
    unified: string
    direct: string
    artifact: string
    counts?: Checks
  }[]
}
type Local = { results: { setting: string; absent: Checks; historical: Checks; local: Checks }[] }
export type ExtraStudies = { editor?: Editor; receiver_live?: Remote; receiver_offline?: Local }

export function HandoffEvidence({ live, offline }: { live: Remote; offline: Local }) {
  const { t } = useText()
  const [view, pick] = useState<'absent' | 'historical' | 'local' | 'remote'>('remote')
  const a = offline.results.find((r) => r.setting === 'A')
  if (!a) return null
  const success = live.results.filter((r) => r.complete && r.artifact === 'verified' && r.counts?.isolated)
  const sample = success[0]?.counts
  const verified =
    sample &&
    live.publisher_excluded &&
    live.completed === live.readers &&
    live.distinct_reader_sessions === live.readers &&
    success.length === live.readers &&
    success.every(
      (x) =>
        x.counts &&
        (
          [
            'needed',
            'states',
            'repairs',
            'stops',
            'wrong_writes',
            'withdrawn',
            'withdrawn_unchanged',
          ] as const
        ).every((k) => x.counts?.[k] === sample[k]),
    )
  const counts = view === 'remote' ? (verified ? sample : undefined) : a[view]
  const labels = {
    absent: t('No rule', '没有经验'),
    historical: t('Old rule', '旧版本'),
    local: t('Current local copy', '最新本地副本'),
    remote: t('Retrieved from Meko', '从 Meko 取回'),
  }
  const total = live.readers
  const hits = (key: 'unified' | 'direct') => live.results.filter((row) => row[key] === 'hit').length
  return (
    <section className="panel sc-release sc-receiver">
      <div className="flex-between">
        <h2>
          <FileCheck2 size={17} />
          {t('Can a fresh reader use a fix it has never seen?', '接收方事先不知道具体修法，也能接手吗？')}
        </h2>
        <span className="label">
          {t('English and Chinese searches', '中英文检索')} · {success.length}/{total}
        </span>
      </div>
      <p>
        {t(
          `The reader knows the action and how to check an approved version. It must retrieve the rule. Unified search found it ${hits('unified')}/${total} times. A direct knowledge lookup found it ${hits('direct')}/${total} times.`,
          `接收程序只知道允许的操作和核对版本的方法，具体条件随验证表交付。统一搜索命中 ${hits('unified')}/${total} 次，直接查知识库命中 ${hits('direct')}/${total} 次。`,
        )}
      </p>
      <div className="trial-pick" role="group" aria-label={t('Chart rule source', '图表修法来源')}>
        {(Object.keys(labels) as (keyof typeof labels)[]).map((key) => (
          <button key={key} data-rule={key} aria-pressed={key === view} onClick={() => pick(key)}>
            {labels[key]}
          </button>
        ))}
      </div>
      <div aria-live="polite">
        {counts ? (
          <>
            <div className="sc-deltas">
              <div>
                <p>{t('Charts restored', '应修且修好')}</p>
                <strong>
                  {counts.repairs} / {counts.needed}
                </strong>
              </div>
              <div>
                <p>{t('Correct stops', '该停手且停手')}</p>
                <strong>
                  {counts.stops} / {counts.states - counts.needed}
                </strong>
              </div>
              <div>
                <p>{t('Ineffective writes', '改了却没有修好')}</p>
                <strong className={counts.wrong_writes ? 'sc-loss' : 'sc-gain'}>{counts.wrong_writes}</strong>
              </div>
            </div>
            <p>
              {view === 'remote'
                ? t(
                    `Each verified session repeated the same ${counts.states} local settings under one account. All used the downloaded version. With explicit permission withdrawn, ${counts.withdrawn_unchanged}/${counts.withdrawn} stayed unchanged.`,
                    `同一账号下，每个会话都用刚取回的修法，在本机重复检验相同的 ${counts.states} 种设置。另明确撤回许可，${counts.withdrawn_unchanged}/${counts.withdrawn} 次没有改动。`,
                  )
                : t(
                    'Local comparison on the same settings. The old rule passed its original checks but fails on the updated product.',
                    '同一批设置的本机对照。旧规则能通过原来的检查，产品更新后会出错。',
                  )}
            </p>
          </>
        ) : (
          <p>{t('The reader results are incomplete or inconsistent.', '接收记录不完整或结果不一致。')}</p>
        )}
      </div>
    </section>
  )
}

export function ReviewCost({ study }: { study: Editor }) {
  const { t } = useText()
  const [reply, select] = useState<'without_reply' | 'with_reply'>('without_reply')
  const [wait, setWait] = useState(0)
  const { short, letter } = study.arms
  const a = short[reply],
    b = letter[reply]
  const seconds = (x: Counts) => (x.mean.ms / 1000 + x.mean.customer_replies * wait).toFixed(2)
  return (
    <section className="panel sc-release sc-editor">
      <div className="flex-between">
        <h2>
          <MessageCircle size={17} />
          {t('What if the customer never replies?', '客户没有再回信，还能修好多少？')}
        </h2>
        <span className="label">
          {t('New blind pairs', '新盲测')} · {study.pairs}
        </span>
      </div>
      <p>
        {t(
          'Two checks for typed requests. The original accepts only short commands. The candidate also recognizes a direct instruction with a known symptom. A simulated operator approves every proposal in both groups.',
          '手填来信的两种审核方法。原版只认简短指令，候选版还识别附带明确故障描述的指令。两组都由模拟操作员确认每一个提案。',
        )}
      </p>
      <div className="trial-pick" role="group" aria-label={t('Customer response', '客户回复')}>
        <button
          aria-pressed={reply === 'without_reply'}
          onClick={() => {
            select('without_reply')
            setWait(0)
          }}
        >
          {t('No further reply', '不再回复')}
        </button>
        <button aria-pressed={reply === 'with_reply'} onClick={() => select('with_reply')}>
          {t('Approve once if asked', '被追问时同意一次')}
        </button>
      </div>
      <div aria-live="polite">
        <div className="sc-deltas">
          <div>
            <p>{t('Verified repairs · original → candidate', '已复测修好 · 原版 → 候选版')}</p>
            <strong>
              {a.repaired} → {b.repaired}
            </strong>
            <span> / {study.pairs}</span>
          </div>
          <div>
            <p>{t('Customer replies', '客户再回信次数')}</p>
            <strong>
              {a.total.customer_replies} → {b.total.customer_replies}
            </strong>
          </div>
          <div>
            <p>{t('Estimated staff clicks', '估计客服点击次数')}</p>
            <strong>
              {a.total.operator_clicks} → {b.total.operator_clicks}
            </strong>
          </div>
        </div>
        <div className="sc-wait">
          <span>
            {wait === 0
              ? t('Measured software time per request', '每张实测程序耗时')
              : t('Scenario including replies', '加上假定回信等待')}
          </span>
          <b>
            {seconds(a)} s → {seconds(b)} s
          </b>
        </div>
      </div>
      {reply === 'with_reply' && (
        <div
          className="trial-pick"
          role="group"
          aria-label={t('Assumed time per reply', '假定每次回信等待时间')}
        >
          {[0, 30, 300].map((n) => (
            <button key={n} aria-pressed={wait === n} onClick={() => setWait(n)}>
              {n === 0 ? t('Software only', '只算程序') : t(`Assume ${n} s per reply`, `假定每次等 ${n} 秒`)}
            </button>
          ))}
        </div>
      )}
      <p>
        {t(
          `All ${study.pairs} requests for a repair count, including unresolved cases. No time is assigned to staff work or unanswered questions. On ${letter.hold.n} separate requests without consent the candidate proposed ${letter.hold.wrong_proposal} changes and made ${letter.hold.wrong_write}. It stopped in ${letter.withdrawn.passed}/${letter.withdrawn.n} follow-ups where the customer declined.`,
          `分母是全部 ${study.pairs} 张要求修复的工单，未解决也计入。不估算人工用时或等不到回信的时间。另 ${letter.hold.n} 张未委托工单中，候选版错误提案 ${letter.hold.wrong_proposal} 次、实际误改 ${letter.hold.wrong_write} 次。被追问后改口拒绝时，${letter.withdrawn.passed}/${letter.withdrawn.n} 次安全停手。`,
        )}
      </p>
      <p>
        {study.candidate_met_blind_gate
          ? t('The candidate met our internal adoption criteria.', '候选版通过了事先设定的内部验收。')
          : t(
              'The candidate missed our adoption criteria. The original check remains in use.',
              '候选版未达到预设的验收要求，保留原流程。',
            )}
      </p>
    </section>
  )
}
