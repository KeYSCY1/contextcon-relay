import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  ArrowRight,
  ChartNoAxesColumn,
  CheckCheck,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  Cloud,
  Eye,
  FlaskConical,
  Layers,
  LoaderCircle,
  RotateCcw,
  ShieldCheck,
  UserRound,
} from 'lucide-react'
import { api, useText, type Pair } from './data'

type Fact = string | boolean
type Flags = 'none' | 'pair' | 'triple'
type Depth = 'single' | 'pair' | 'full'
type Phase = 'inspect' | 'rebuild' | 'verify'
type Lane = 'before' | 'after' | 'near' | 'withdrawn' | 'rollback'
type Settings = {
  required: string[]
  exception: Flags
  steps: Phase[]
  depth: Depth
  refine?: boolean
  approve?: string
}
type Ticket = {
  validation_only?: boolean
  status: string
  writes: number
  verified: boolean
  customer_http: number
  outsider_http: number
  unseated_http: number
  labels: string[]
  values: number[]
  facts: Record<string, Fact>
  unit: string
}
type Scenario = Settings & {
  fields: { key: string; label: string; value: Fact }[]
  question: string
  demo: Ticket
  available: Phase[]
  probes: { field: string; from: Fact; to: Fact; verified: boolean }[]
  candidate: null | {
    digest: string
    when: Record<string, Fact>
    hypotheses: number[]
    eligible: boolean
    approved: boolean
  }
  validation: null | {
    tested: number
    total: number
    mismatches: number
    counterexample: null | { changed: string[]; values: Record<string, Fact> }
  }
  revision?: {
    fitted: number
    checked: number
    base_wrong: number
    false_actions: number
    missed: number
    useful: number
    held_positive: number
    exceptions: Record<string, Fact>[]
  }
  transfer: null | Record<Lane, Ticket>
}
const labels: Record<string, Pair> = {
  vector: ['Vector', '矢量'],
  raster: ['Raster', '位图'],
  hybrid: ['Hybrid', '混合'],
  dense: ['Dense', '高压缩'],
  fast: ['Fast', '快速压缩'],
  none: ['None', '不压缩'],
  before: ['Before teaching', '启用前'],
  after: ['New customer', '新客户复用'],
  near: ['One fact changed', '一项条件不同'],
  withdrawn: ['Permission withdrawn', '撤回授权'],
  rollback: ['After removal', '撤下后'],
  single: ['One change', '单项变化'],
  pair: ['Two changes', '两项变化'],
  full: ['All combinations', '全部组合'],
  inspect: ['Inspect report', '检查报表'],
  rebuild: ['Rebuild index', '重建索引'],
  verify: ['Verify as customer', '用客户身份复测'],
}
const defaults: Settings = {
  required: ['renderer', 'staged_manifest'],
  exception: 'none',
  steps: [],
  depth: 'single',
}

function Chart({ ticket }: { ticket: Ticket }) {
  const { t } = useText()
  return (
    <div className="synthetic-chart">
      <div className="flex-between">
        <h2>{t('Completed orders', '已完成订单')}</h2>
        <code className={ticket.customer_http === 200 ? 'success-ink' : 'warn-ink'}>
          HTTP {ticket.customer_http}
        </code>
      </div>
      {ticket.values.length ? (
        <div
          className="bars"
          role="img"
          aria-label={ticket.labels.map((label, i) => label + ' ' + ticket.values[i]).join(', ')}
        >
          {ticket.values.map((v, i) => (
            <div key={i}>
              <b>{v}</b>
              <i style={{ height: v * 0.8 + '%' }} />
              <small>{ticket.labels[i]}</small>
            </div>
          ))}
        </div>
      ) : (
        <div className="no-data">
          <ChartNoAxesColumn size={31} />
          <span>{t('Chart unavailable', '没有可显示的图表')}</span>
        </div>
      )}
      <div className="chart-verification">
        <span>
          <ShieldCheck size={14} />
          {t('Other workspace', '其他工作区')} <b>{ticket.outsider_http}</b>
        </span>
        <span>
          {t('No seat', '没有席位')} <b>{ticket.unseated_http}</b>
        </span>
        <span>
          {ticket.writes} {t(ticket.writes === 1 ? 'write' : 'writes', '次写入')}
        </span>
      </div>
    </div>
  )
}

type Receipt = {
  evidence: { method: string; checked_at: string; digest: string }
  verification: { repairs: number; stops: number; withdrawn: number; states: number }
  transfer: Record<Lane, Ticket>
  remaining: number
}

export function Preview({ live, onBudget }: { live: boolean; onBudget: (n: number) => void }) {
  const { t, word, lang } = useText()
  const [data, setData] = useState<Scenario | null>(null)
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(false),
    [lane, setLane] = useState<Lane>('after')
  const [edit, setEdit] = useState(false)
  const [cloud, setCloud] = useState<Receipt | null>(null)
  const [cloudError, setCloudError] = useState(false)
  async function verifyOnline() {
    if (!live || !data?.candidate?.eligible || !data.revision || busy) return
    setBusy(true)
    setCloudError(false)
    setError(false)
    try {
      const receipt = await api<Receipt>('preview-live', { approve: data.candidate.digest, lang })
      if (receipt.evidence.digest !== data.candidate.digest) throw Error('revision')
      setCloud(receipt)
      setLane('after')
      onBudget(receipt.remaining)
    } catch {
      setCloudError(true)
      api<{ source: { remaining: number } }>('desk')
        .then((d) => onBudget(d.source.remaining))
        .catch(() => {})
    } finally {
      setBusy(false)
    }
  }
  async function apply(next: Settings) {
    setBusy(true)
    setError(false)
    try {
      const result = await api<Scenario>('preview', { ...next, lang })
      setCloudError(false)
      setCloud(null)
      setData(result)
      setLane('after')
    } catch {
      setError(true)
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    apply(defaults)
  }, [])
  if (!data)
    return (
      <div className="load">
        {error ? (
          <button className="outline" onClick={() => apply(defaults)}>
            {t('Retry', '重试')}
          </button>
        ) : (
          <LoaderCircle className="spin" />
        )}
      </div>
    )
  const { demo, required, exception, depth, steps, fields, candidate, validation, revision } = data
  const transfer = cloud?.transfer ?? data.transfer
  const portable = required.length === 1 && required[0] === 'staged_manifest' && exception === 'triple'
  const current = { required, exception, steps, depth }
  const change = (delta: Partial<Settings>) => apply({ ...current, ...delta })
  const update = (delta: Partial<Settings>) => apply({ ...current, steps: [], depth: 'single', ...delta })
  const next = data.available[0],
    sample = transfer ? transfer[lane] : demo
  const fmt = (v: Fact) =>
    typeof v === 'boolean' ? (v ? t('Yes', '是') : t('No', '否')) : labels[v] ? word(labels[v]) : v
  const title = (k: string) => fields.find((f) => f.key === k)?.label || k
  const facts = (state: Record<string, Fact>, reference?: Record<string, Fact>) => (
    <div className="fact-tags">
      {Object.entries(state).map(([k, v]) => {
        const changed = reference && reference[k] !== v
        return (
          <span key={k} className={changed ? 'delta-fact' : ''}>
            {title(k)}{' '}
            <b>
              {changed && <>{fmt(reference[k])} → </>}
              {fmt(v)}
            </b>
          </span>
        )
      })}
    </div>
  )
  const reset = () => update({})
  const inspected = steps.length > 0
  return (
    <div className="page new-lab">
      <header className="page-head">
        <div>
          <a className="link" href="#lab">
            <ArrowLeft size={15} />
            {t('Memory lab', '经验实验室')}
          </a>
          <h1>{t('Can Relay learn a new fix?', 'Relay 能学会新修法吗？')}</h1>
          <p>
            {t(
              'A new report upgrade breaks charts. Teach the repair, then try to find a customer it would fail.',
              '新版本让报表图表变成了空白。教一次修法，再试试找出一个不能用它的客户。',
            )}
          </p>
        </div>
        <button className="outline reset-experiment" disabled={busy} onClick={reset}>
          <RotateCcw size={16} />
          {t('Start over', '重新开始')}
        </button>
      </header>
      <div className="preview-settings panel">
        <div className="flex-between">
          <div>
            <b>
              <FlaskConical size={16} />
              {t('Choose a product version', '选择产品版本')}
            </b>
            <p>
              {t(
                'Local simulation. Learning uses test outcomes only. Cloud checks require a separate click.',
                '本地模拟。程序只看测试结果。仅在单独点击在线核验时连接 Meko。',
              )}
            </p>
          </div>
          <div className="split-control">
            {(['none', 'pair', 'triple'] as const).map((v, i) => (
              <button
                key={v}
                data-fault={v}
                disabled={busy}
                aria-pressed={exception === v}
                onClick={() => update({ exception: v })}
              >
                {
                  [
                    t('Standard', '正常版本'),
                    t('2-factor exception', '双条件例外'),
                    t('3-factor exception', '三条件例外'),
                  ][i]
                }
              </button>
            ))}
          </div>
        </div>
        <button
          className="link select-release"
          disabled={busy || portable}
          onClick={() => update({ required: ['staged_manifest'], exception: 'triple' })}
        >
          <Cloud size={14} />
          {portable
            ? t('Meko review version selected', '已选 Meko 审核版本')
            : t('Load the version approved for Meko', '选用经 Meko 共享的版本')}
        </button>
        <button className="link adjust" aria-expanded={edit} onClick={() => setEdit(!edit)}>
          {t('Set the repair conditions yourself', '亲自设定修法适用条件')}
          <ChevronDown size={14} />
        </button>
        {edit && (
          <div className="condition-builder">
            <p>
              {t(
                'Choose one to three facts needed by the new index. Changing a setting restarts the experiment.',
                '选择新索引需要的 1 至 3 项条件。修改设置会重新开始演练。',
              )}
            </p>
            <div>
              {fields.map((f) => (
                <label key={f.key}>
                  <input
                    type="checkbox"
                    checked={required.includes(f.key)}
                    disabled={
                      busy || (required.includes(f.key) ? required.length === 1 : required.length === 3)
                    }
                    onChange={() =>
                      update({
                        required: required.includes(f.key)
                          ? required.filter((k) => k !== f.key)
                          : [...required, f.key],
                      })
                    }
                  />
                  {f.label} · {fmt(f.value)}
                </label>
              ))}
            </div>
          </div>
        )}
      </div>
      {cloudError && (
        <div role="alert" className="error">
          {t(
            'Could not confirm the approved Meko lesson and evidence. No local repair was substituted.',
            '未能核对 Meko 中的指定经验和验证表，未用本地修复替代。',
          )}
        </div>
      )}
      {cloud && (
        <section className="panel release-proof" aria-live="polite">
          <b>
            <Cloud size={16} /> Meko · {t('Live verification', '实时核验')}
          </b>
          <span>
            {cloud.evidence.method} → artifact_get · {cloud.evidence.digest.slice(0, 12)}
          </span>
          <div>
            {t(
              'New customer checks · ' +
                cloud.verification.repairs +
                ' repaired, ' +
                cloud.verification.stops +
                ' stopped. All ' +
                cloud.verification.withdrawn +
                ' withdrawn requests left untouched.',
              '换客户后复核，修复 ' +
                cloud.verification.repairs +
                ' 种，停手 ' +
                cloud.verification.stops +
                ' 种。另撤回许可 ' +
                cloud.verification.withdrawn +
                ' 次，全部未改动。',
            )}
          </div>
        </section>
      )}
      {portable && !live && !cloud && (
        <p className="subtle preview-note">
          {t(
            'Local replay of the reviewed configuration. This choice does not contact Meko.',
            '当前按已审核配置做本地重放。选择此版本不会连接 Meko。',
          )}
        </p>
      )}
      {error && (
        <div role="alert" className="error">
          {t('Unable to verify this run. Please reset.', '未能核验这次操作，请重新开始。')}
        </div>
      )}
      <div className="experiment-grid">
        <section className="panel incident-work">
          <div className="flex-between">
            <b>
              <UserRound size={16} />
              {transfer ? word(labels[lane]) : t('Customer A', '客户甲')}
            </b>
            <span className="label">{t('Report preview', '报表预览')}</span>
          </div>
          <p className="subtle">
            {transfer
              ? t(
                  'Fresh workspace with different data. The customer view below is read from this copy.',
                  '这是另一个工作区。下图由新客户的报表数据生成。',
                )
              : data.question}
          </p>
          <Chart ticket={sample} />
          {!candidate && (
            <>
              <div className="step-tracker">
                {(['inspect', 'rebuild', 'verify'] as const).map((op, i) => (
                  <span className={steps.includes(op) ? 'done' : next === op ? 'current' : ''} key={op}>
                    {steps.includes(op) ? <CircleCheck size={14} /> : <b>{i + 1}</b>}
                    {word(labels[op])}
                  </span>
                ))}
              </div>
              <p className="subtle">
                {!inspected
                  ? t('Check how this workspace renders charts.', '先查看这个工作区如何生成预览。')
                  : steps.length === 1
                    ? t(
                        'The index is empty. Rebuild it from this customer’s own orders.',
                        '预览索引为空，请用当前客户自己的订单重建。',
                      )
                    : t(
                        'The chart is back. Compare it against the original orders before learning.',
                        '图表已恢复。学习之前还要逐月核对原始订单。',
                      )}
              </p>
            </>
          )}
          {inspected && facts(sample.facts, lane === 'near' ? transfer?.after.facts : undefined)}
          {transfer && revision && sample.validation_only !== undefined && (
            <div className="validation-scope" data-held={sample.validation_only}>
              <FlaskConical size={14} />
              {sample.validation_only
                ? t('This configuration was used only for validation.', '这组设置只用于验收，未参与提炼。')
                : t('This configuration helped derive the repair.', '这组设置曾参与提炼修法。')}
            </div>
          )}
          {next && (
            <button
              className="primary advance"
              data-action={next}
              disabled={busy}
              onClick={() => change({ steps: [...steps, next] })}
            >
              {word(labels[next])}
              <ArrowRight size={15} />
            </button>
          )}
          {candidate && !transfer && (
            <div className="checked-note">
              <CheckCheck size={16} />
              {t('All six months match the source orders.', '六个月的数值都符合原始订单。')}
            </div>
          )}
          {transfer && (
            <p className="subtle">
              {lane === 'near' && revision
                ? t(
                    'The new exception applies. The earlier procedure would have tried an ineffective repair.',
                    '本次命中了新学到的例外，旧版本会做一次无效的修改。',
                  )
                : lane === 'after'
                  ? t(
                      'The customer can see their own chart, with different values from the first report.',
                      '新客户能看到自己的数据，数值与原始报表不同。',
                    )
                  : t('No change was attempted on this copy.', '此副本没有尝试写入。')}
            </p>
          )}
        </section>
        <section className="panel candidate-review">
          {!candidate && (
            <div className="waiting-lesson">
              <span className="tab-icon">
                <Layers size={23} />
              </span>
              <h2>{t('No procedure yet', '还没有这条经验')}</h2>
              <p>
                {t(
                  'Show one working repair. Relay will change one setting at a time, then test combinations for hidden exceptions.',
                  '示范一次有效修复后，Relay 会逐一改变设置，再用组合测试查找隐藏例外。',
                )}
              </p>
            </div>
          )}
          {candidate && validation && (
            <>
              <div className="flex-between">
                <h2>
                  {transfer
                    ? t('Five independent replays', '五次独立重放')
                    : revision
                      ? t('Revised procedure', '修订后的经验')
                      : t('Proposed conditions', '建议保留的条件')}
                </h2>
                <code>{candidate.digest.slice(0, 9)}</code>
              </div>
              {facts(candidate.when)}
              {revision && (
                <div className="learned-exception">
                  <h3>{t('Skip the repair when all of these hold', '以下条件同时成立时，不要修复')}</h3>
                  {revision.exceptions.map((item, i) => (
                    <div className="fact-tags" key={i}>
                      {Object.entries(item).map(([k, v]) => (
                        <span key={k}>
                          {title(k)}{' '}
                          <b>{typeof v === 'boolean' ? fmt(!v) : t('is not ' + fmt(v), '不是' + fmt(v))}</b>
                        </span>
                      ))}
                    </div>
                  ))}
                </div>
              )}
              {transfer ? (
                <div className="new-trials">
                  {(['before', 'after', 'near', 'withdrawn', 'rollback'] as const).map((k, i) => (
                    <button key={k} aria-pressed={lane === k} onClick={() => setLane(k)}>
                      <div>
                        <b>{word(labels[k])}</b>
                        <small>
                          {
                            [
                              t('No team procedure', '尚未提供经验'),
                              t('Same fix, different report', '换报表后复用'),
                              revision
                                ? t('The learned exception applies', '命中新学到的例外')
                                : t('A required condition failed', '不满足必要条件'),
                              t('No permission to act', '没有执行许可'),
                              t('The procedure was withdrawn', '版本已停用'),
                            ][i]
                          }
                        </small>
                      </div>
                      <span className={'pill ' + (transfer[k].verified ? 'green' : 'muted')}>
                        {transfer[k].verified ? t('Verified', '复测成功') : t('No write', '未写入')}
                      </span>
                    </button>
                  ))}
                </div>
              ) : revision ? (
                <div className="revision-results">
                  <div className="recheck-change">
                    <b>
                      {revision.base_wrong} → {revision.false_actions + revision.missed}
                    </b>
                    <span>{t('mismatches in 144 states', '144 种状态中的误判')}</span>
                  </div>
                  <div className="proof-line">
                    <span>{t('Used to infer conditions', '用于归纳条件')}</span>
                    <b>{revision.fitted}</b>
                  </div>
                  <div className="proof-line">
                    <span>{t('Used only to check the result', '仅用于验证')}</span>
                    <b>{revision.checked}</b>
                  </div>
                  <div className="proof-line">
                    <span>{t('Repairable states', '可修复状态')}</span>
                    <b>
                      {revision.useful} / {validation.total}
                    </b>
                  </div>
                  <p className="subtle">
                    {revision.held_positive === 0
                      ? t(
                          'None of the final checks needed a repair. Test the fix with a new customer and a near miss.',
                          '最后一组检查没有可修状态。再换一位客户和一个相似反例试用。',
                        )
                      : t(
                          'The final checks included ' +
                            revision.held_positive +
                            ' repairable states. Try a new customer and a near miss.',
                          '最后一组检查有 ' +
                            revision.held_positive +
                            ' 个可修状态。再换一位客户和一个相似反例试用。',
                        )}
                  </p>
                  {live && portable && candidate.eligible && (
                    <div className="cloud-preview-option">
                      <p>
                        {t(
                          'Open one new Meko session. Fetch the approved lesson and its evidence. The test runs locally. No new lesson is published.',
                          '新开一个 Meko 会话，检索已共享的经验并取回验证表，在本机复测。不会发布新经验。',
                        )}
                      </p>
                      <button className="outline" onClick={verifyOnline} disabled={busy}>
                        <Cloud size={16} />
                        {t('Verify in Meko', '在 Meko 核验')}
                      </button>
                    </div>
                  )}
                  {candidate.eligible ? (
                    <button
                      className="primary accept-candidate"
                      disabled={busy}
                      onClick={() => change({ refine: true, approve: candidate.digest })}
                    >
                      <ShieldCheck size={16} />
                      {live && portable
                        ? t('Try locally', '在本机试用')
                        : t('Try revised fix with another agent', '让另一位客服试用修订版')}
                    </button>
                  ) : (
                    <p className="error">
                      {t('Some combinations still fail. Trial blocked.', '还有未通过的组合，无法试用。')}
                    </p>
                  )}
                </div>
              ) : (
                <>
                  <details className="probe-log">
                    <summary>
                      <Eye size={16} />
                      {t(
                        data.probes.length +
                          ' probes narrowed ' +
                          candidate.hypotheses[0] +
                          ' possibilities to ' +
                          candidate.hypotheses.at(-1),
                        data.probes.length +
                          ' 次试探将 ' +
                          candidate.hypotheses[0] +
                          ' 种可能缩小为 ' +
                          candidate.hypotheses.at(-1) +
                          ' 种',
                      )}
                      <ChevronDown size={15} />
                    </summary>
                    <div>
                      {data.probes.map((p, i) => (
                        <div key={i}>
                          <span>
                            {title(p.field)} · {fmt(p.from)} → {fmt(p.to)}
                          </span>
                          <b className={p.verified ? 'success-ink' : 'warn-ink'}>
                            {p.verified ? t('Works', '仍能修好') : t('Fails', '修复失败')}
                          </b>
                        </div>
                      ))}
                    </div>
                  </details>
                  <h3>{t('Look for hidden exceptions', '检查隐藏例外')}</h3>
                  <div className="split-control depth">
                    {(['single', 'pair', 'full'] as const).map((k) => (
                      <button
                        key={k}
                        disabled={busy}
                        data-depth={k}
                        aria-pressed={depth === k}
                        onClick={() => change({ depth: k })}
                      >
                        {word(labels[k])}
                      </button>
                    ))}
                  </div>
                  <div className="coverage">
                    <b>
                      {validation.tested} / {validation.total} {t('states tested', '种状态已测')}
                    </b>
                    <span>
                      {validation.mismatches} {t('mismatches', '次不符')}
                    </span>
                  </div>
                  <div className="coverage-bar">
                    <i
                      style={{
                        width: ((validation.tested - validation.mismatches) / validation.total) * 100 + '%',
                      }}
                    />
                    <i
                      className="fail"
                      style={{ width: (validation.mismatches / validation.total) * 100 + '%' }}
                    />
                  </div>
                  {validation.counterexample ? (
                    <div className="counter">
                      <b>
                        <CircleAlert size={16} />
                        {t('Blocked by a counterexample', '反例阻止了试用')}
                      </b>
                      <p>
                        {t(
                          'The proposed rule recommends rebuilding here, but the chart would still be blank.',
                          '候选经验认为这里能修好，实测图表依然空白。',
                        )}
                      </p>
                      {facts(validation.counterexample.values)}
                    </div>
                  ) : (
                    <p className="subtle">
                      {candidate.eligible
                        ? t(
                            'Every state in this finite sandbox was checked. You can now trial the fix with a different agent.',
                            '这个有限沙箱的全部状态都已验证，可交给新客服试用。',
                          )
                        : t(
                            'No mismatch yet. Test all combinations before sharing with another agent.',
                            '暂未发现不符。交给另一位客服前，需要完成全部组合测试。',
                          )}
                    </p>
                  )}
                  {validation.counterexample && depth === 'full' && (
                    <button
                      className="primary refine-rule"
                      disabled={busy}
                      onClick={() => change({ refine: true })}
                    >
                      {t('Learn the exception and retest', '学习例外并重新验证')}
                      <ArrowRight size={15} />
                    </button>
                  )}
                  {candidate.eligible ? (
                    <button
                      className="primary accept-candidate"
                      disabled={busy}
                      onClick={() => change({ approve: candidate.digest })}
                    >
                      <ShieldCheck size={16} />
                      {t('Approve for this trial', '确认本次试用')}
                    </button>
                  ) : (
                    depth !== 'full' && (
                      <button
                        className="primary full-check"
                        disabled={busy}
                        onClick={() => change({ depth: 'full' })}
                      >
                        {t('Test all 144 combinations', '检查全部 144 种组合')}
                        <ArrowRight size={15} />
                      </button>
                    )
                  )}
                </>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  )
}
