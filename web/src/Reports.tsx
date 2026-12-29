import { useEffect, useState } from 'react'
import {
  ArrowDownRight,
  ArrowRight,
  ChartNoAxesColumn,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Cloud,
  Database,
  Download,
  EyeOff,
  History,
  Laptop,
  LoaderCircle,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react'
import {
  api,
  backendNames,
  date,
  duration,
  modeNames,
  saveAs,
  useText,
  lessonNames,
  type Bucket,
  type Feedback,
  type FeedbackKind,
  type HistoryData,
  type HistoryRow,
  type Pair,
} from './data'
import { Status, TraceList } from './Trace'
import { Dialog } from './Dialog'
import { ConsentStudy, FrozenStudy, HistoryEvidence, TransferEvidence, type Studies } from './Evidence'

import { logging, trials, type Arm, type Reference as Baseline, type Experiments } from './trials'
type Independent = {
  arms: Record<'contract' | 'guarded', { n: number; passed: number; mean: Record<string, number> }>
  business_path_changed: number
}
type Stress = { summary: Record<string, number> }
type Field = { rules: Stress; qwen: Stress }
type Control = { public: Independent; repeat: Independent }
type Report = Studies &
  Experiments & {
    stress: Stress
    field: Field
    field_before: Field
    intake?: { model: { field: Record<string, number>; boundaries: Record<string, number> } }
    controls: Control
    controls_v2?: Control
  }
const names: Record<string, Pair> = {
  first: ['First issue', '首次处理'],
  repeat: ['Repeat with Relay', '复发 · 使用经验'],
  hidden: ['Repeat, fix hidden', '复发 · 隐藏对应经验'],
  compact: ['Repeat, short prompt', '复发 · 精简提示词'],
  sop: ['Repeat, standard process', '复发 · 标准流程'],
  guarded: ['Relay', 'Relay'],
  rules: ['Rules with reviewed fixes', '仅用规则和经验'],
  batch: ['Read every source', '读取全部业务资料'],
  hybrid: ['Full fix in prompt', '完整经验提示词'],
  vanilla: ['No memory', '不提供经验'],
  short: ['Short fix, model chooses reads', '精简经验与自主排查'],
  no_cards: ['Rules without fixes', '规则无经验'],
  bm25: ['Literal search', '原词检索'],
}
const metrics: Record<string, Pair> = {
  ms: ['Resolution time', '处理耗时'],
  tokens: ['Model tokens', '模型 Token'],
  steps: ['Total steps', '总步骤'],
  business_steps: ['Business tools', '业务操作'],
  search_ms: ['Retrieval time', '检索耗时'],
}
function formatted(k: string, n: number | null) {
  if (n == null || !Number.isFinite(n)) return '—'
  if (k.endsWith('ms')) return (n / 1000).toFixed(2) + ' s'
  return n.toLocaleString('en-US', { maximumFractionDigits: k === 'tokens' ? 0 : 2 })
}
function Metric({
  k,
  first,
  repeated,
  baseline,
}: {
  k: string
  first: Arm
  repeated: Arm
  baseline: Baseline
}) {
  const { word, t } = useText(),
    av = first.mean[k],
    bv = repeated.mean[k]
  const defined = av !== null && bv !== null && Number.isFinite(av) && Number.isFinite(bv)
  const gain = defined && av > bv
  const title = {
    first: t('First', '首次'),
    hidden: t('Hidden', '隐藏'),
    compact: t('Short', '精简'),
    sop: t('Standard', '标准'),
  }
  const amount = defined && av > 0 ? Math.abs(((av - bv) / av) * 100).toFixed(1) + '%' : ''
  const message = gain ? t('lower', '下降') : av === bv ? t('same', '持平') : t('higher', '上升')
  return (
    <div className="metric">
      <div className="flex-between">
        <b>{word(metrics[k])}</b>
        {defined && (
          <span className={'pill ' + (gain ? 'green' : 'muted')}>
            {gain && <ArrowDownRight size={14} />}
            {av !== bv && amount} {message}
          </span>
        )}
      </div>
      <h2>
        {formatted(k, bv)}{' '}
        <small>
          {t('from', '对比')} {formatted(k, av)}
        </small>
      </h2>
      {[first, repeated].map((a, i) => (
        <div className={'bar-row row-' + i} key={i}>
          <span>{i === 0 ? title[baseline] : t('Relay', '使用经验')}</span>
          <div>
            <i style={{ width: (defined ? ((a.mean[k] ?? 0) / Math.max(1, av, bv)) * 100 : 0) + '%' }} />
          </div>
        </div>
      ))}
    </div>
  )
}

export function Bench() {
  const { t, word } = useText()
  const [chosen, setBaseline] = useState<Baseline>('first')
  const [run, showRun] = useState('shift')
  const [source, setSource] = useState<'paired_live' | 'pairs'>('paired_live')
  const [data, setData] = useState<Report | null>(null),
    [failure, setFailure] = useState(false)
  useEffect(() => {
    api<Report>('reports')
      .then(setData)
      .catch(() => setFailure(true))
  }, [])
  if (!data) return <Wait failed={failure} />
  const live = source === 'paired_live'
  const options = trials(data, live)
  const dataSet = options.find((it) => it.key === run) ?? options[0]
  const logs = logging(dataSet),
    groups = dataSet.settings.groups,
    seeds = dataSet.settings.seeds.length
  const baseline = dataSet.refs.includes(chosen) ? chosen : 'hidden'
  const { arms, withheld_local, all_runs_both } = dataSet.summary
  const exp = dataSet.shift
  const visible = ['first', 'repeat', ...dataSet.refs.filter((k) => k !== 'first')] as const
  const first = arms[baseline],
    repeat = arms.repeat,
    hidden = arms.hidden
  const stress = data.intake?.model.boundaries ?? data.stress.summary,
    earlier = data.field_before.qwen.summary,
    now = data.intake?.model.field ?? data.field.qwen.summary
  const controls = data.controls_v2 ?? data.controls
  const { contract, guarded } = controls.repeat.arms
  const ids = dataSet.refs
  const baselines: Record<Baseline, Pair> = {
    first: ['First issue', '首次处理'],
    hidden: ['Same ticket, fix hidden', '同单隐藏经验'],
    compact: ['Short prompt', '精简提示词'],
    sop: ['Standard process', '标准流程'],
  }
  const conditions = {
    first: t('First issue vs. repeat', '首次处理与复发对照'),
    hidden: t('The same repeat, with and without a fix', '同一复发单，有无经验对照'),
    compact: t('Short prompt vs. reviewed fix', '精简提示与核对经验'),
    sop: t('Standard process vs. reviewed fix', '标准流程与核对经验'),
  }
  const totalErrors = visible.reduce((s, k) => s + arms[k].errors, 0)
  return (
    <div className="page bench-page">
      <header className="page-head">
        <div>
          <div className="eyebrow">
            <ChartNoAxesColumn size={16} />
            {t('Recorded experiments', '实测实验')} ·{' '}
            <a className="link score-link" href="#score">
              {t('Scorecard', '客服成绩单')}
              <ArrowRight size={13} />
            </a>
          </div>
          <h1>{conditions[baseline]}</h1>
          <p>
            {t(
              groups +
                ' bilingual pairs across three types of issue. Each repeat uses a new customer, workspace and agent.',
              '三类客服故障，共 ' + groups + ' 组中英双向工单。复发时更换客服、客户和工作区。',
            )}
          </p>
        </div>
        <div className="segmented">
          <button aria-pressed={live} onClick={() => setSource('paired_live')}>
            <Cloud size={15} />
            Meko Cloud
          </button>
          <button aria-pressed={!live} onClick={() => setSource('pairs')}>
            <Laptop size={15} />
            {t('Local', '本地')}
          </button>
        </div>
      </header>
      <div className="experiment-picker">
        <div className="trial-pick" role="group" aria-label={t('Compare Relay against', '比较对象')}>
          {ids.map((id) => (
            <button
              key={id}
              onClick={() => setBaseline(id)}
              data-baseline={id}
              aria-pressed={baseline === id}
            >
              {word(baselines[id])}
            </button>
          ))}
        </div>
        <label>
          {t('Run', '实验轮次')}{' '}
          <select
            value={dataSet.key}
            onChange={(e) => {
              showRun(e.target.value)
              setBaseline('first')
            }}
          >
            {options.map((it) => (
              <option key={it.key} value={it.key}>
                {word(it.label)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="metrics">
        {['ms', 'tokens', 'steps'].map((k) => (
          <Metric k={k} first={first} repeated={repeat} baseline={baseline} key={k} />
        ))}
      </div>
      <section className="panel results-panel">
        <div className="flex-between">
          <h2>{t('What changed with shared memory?', '共享经验改变了什么？')}</h2>
          <button
            className="outline"
            onClick={() =>
              saveAs(
                JSON.stringify(dataSet.raw, null, 2),
                'relay-' + source + '-' + dataSet.key + '.json',
                'application/json',
              )
            }
          >
            <Download size={15} />
            {t('Results', '实验结果')}
          </button>
        </div>
        {totalErrors > 0 && (
          <p className="error">
            {t(
              totalErrors + ' attempts failed. Missing usage is shown as a dash.',
              totalErrors + ' 次运行出错，缺失的用量用横线标明。',
            )}
          </p>
        )}
        {logs && (
          <p className="subtle">
            {exp
              ? t('First and repeat logs with confirmed model usage', '首单与复发的记录和模型用量均获确认')
              : t('Logging confirmed by Meko', 'Meko 确认记录')}{' '}
            · {logs.saved}/{logs.expected}
          </p>
        )}
        <p className="subtle">
          {live
            ? exp
              ? t(
                  'Meko searches on first, repeat and hidden tickets',
                  '首次、复发和隐藏条件下的真实 Meko 检索',
                ) +
                ' · ' +
                ((arms.first.real_lookups ?? 0) + (repeat.real_lookups ?? 0) + (hidden.real_lookups ?? 0)) +
                '/' +
                3 * groups +
                '. ' +
                t(
                  'Some tickets stopped before lookup. Switch to Local to compare short prompts and standard processing.',
                  '部分请求在检索前停止。切换到本地可查看精简提示词和标准流程。',
                )
              : t(
                  '24 Meko trials in new sessions and 6 controls without memory.',
                  '24 次 Meko 新会话实验，另有 6 次不使用经验的对照。',
                )
            : t('Local retrieval.', '本地检索。')}{' '}
          {t(
            'Local Qwen3.5-4B · ' +
              seeds +
              ' run' +
              (seeds === 1 ? '' : 's') +
              ' per pair · ' +
              repeat.n +
              ' trials per condition.',
            '本机 Qwen3.5-4B · 每组运行 ' + seeds + ' 次，每种条件共 ' + repeat.n + ' 次。',
          )}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {[
                  t('Condition', '实验条件'),
                  t('Auto-fixed', '自动修复'),
                  t('Scripted expert', '脚本专家'),
                  t('Time', '耗时'),
                  'Tokens',
                  t('Total steps', '总步骤'),
                  t('Business tools', '业务步骤'),
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {visible.map((k) => {
                const a = arms[k]
                return (
                  <tr key={k} className={k === 'repeat' ? 'featured' : k === baseline ? 'compared' : ''}>
                    <td>{word(names[k])}</td>
                    <td>
                      {a.auto_pass} / {a.n}
                    </td>
                    <td>{a.experts}</td>
                    {['ms', 'tokens', 'steps', 'business_steps'].map((m) => (
                      <td key={m}>{formatted(m, a.mean[m])}</td>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <div className="takeaway">
          <EyeOff size={19} />
          <div>
            <b>{t('Hide only the matching fix', '只隐藏这一条经验')}</b>
            <p>
              {t(
                'Replaying the same repeat tickets without the matching procedure produced ' +
                  hidden.auto_pass +
                  ' automatic fixes out of ' +
                  hidden.n +
                  ', compared with ' +
                  repeat.auto_pass +
                  ' with Relay.',
                '相同复发工单中，隐藏匹配经验后自动修好 ' +
                  hidden.auto_pass +
                  ' / ' +
                  hidden.n +
                  '，使用经验时自动修好 ' +
                  repeat.auto_pass +
                  ' / ' +
                  repeat.n +
                  '。',
              )}
            </p>
          </div>
        </div>
        {exp && (
          <p className="subtle transport-proof">
            {t(
              'The first case reconstructed the approved fix and a new agent used it successfully in ' +
                dataSet.summary.verified_transfers +
                ' of ' +
                repeat.n +
                ' trials.',
              '首单能重建已审核经验、下一位客服也能用它修好的有 ' +
                dataSet.summary.verified_transfers +
                ' / ' +
                repeat.n +
                ' 次。',
            )}
          </p>
        )}
        {!live && withheld_local && (
          <p className="subtle reverse-proof">
            {t(
              'Same workspaces, permission withheld. The unassisted model made ' +
                withheld_local.wrong_write +
                ' changes in ' +
                withheld_local.n +
                ' trials. On ' +
                all_runs_both +
                ' of ' +
                groups +
                ' pairs, it both fixed and declined correctly on every run.',
              '把同一批复发请求改为没有授权，模型独立处理时误改 ' +
                withheld_local.wrong_write +
                ' / ' +
                withheld_local.n +
                ' 次。应修、应停每次都做对 ' +
                all_runs_both +
                ' / ' +
                groups +
                ' 组。',
            )}
          </p>
        )}
        <details className="method">
          <summary>
            {t('Measurement and limitations', '统计口径与限制')}
            <ChevronDown size={15} />
          </summary>
          <p>
            {t(
              'First and hidden conditions suppress one reviewed procedure after retrieval. These are controlled experiments over an already populated knowledge base. The first trace is checked for its ability to reconstruct that same version. No review or publication time is counted.',
              '首次和隐藏实验均在检索后屏蔽对应经验。知识库已提前建立。实验另核对首次轨迹能否重建同一版本，未计算审核和发布耗时。',
            )}
          </p>
          <p>
            {t(
              'Time is the mean of end-to-end agent execution plus scripted escalation, including retrieval. It excludes cloud logging and human waiting. Tokens are local model input plus output. Total steps include retrieval, decisions, business checks, actions and customer verification.',
              '平均耗时包括检索、自动处理和脚本专家补救，不含日志上传与真人等待。Token 计算本机模型输入和输出之和。总步骤包含检索、决策、业务工具和客户复测。',
            )}
          </p>
          <p>
            {t(
              'Only three synthetic fault families are represented. The same conditions repeat across seeds. One short test cannot estimate a production failure rate.',
              '仅涉及三类合成故障。随机种子重复仍使用同一批工单，不能据此估算生产环境错误率。',
            )}
          </p>
        </details>
      </section>
      <TransferEvidence data={data} />
      <HistoryEvidence data={data} />
      <FrozenStudy data={data} />
      <ConsentStudy data={data} />
      <section className="panel results-panel control-report">
        <div className="flex-between">
          <h2>{t('What if a developer already knows every fix?', '如果工程师已经知道每一种修法呢？')}</h2>
          <button
            className="outline"
            onClick={() =>
              saveAs(JSON.stringify(controls, null, 2), 'relay-controls.json', 'application/json')
            }
          >
            <Download size={15} />
            {t('Results', '实验结果')}
          </button>
        </div>
        <p className="subtle">
          {t(
            'Separate local comparison with six repeat tickets. Both approaches use the same model for intent and consent.',
            '独立本地对照，共用 6 张复发工单。两种方法使用相同的模型核实意图和授权。',
          )}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {[
                  t('Approach', '做法'),
                  t('Correct', '正确'),
                  t('Tokens / ticket', '每单 Token'),
                  t('Total steps', '总步骤'),
                  t('Business tools', '业务步骤'),
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {[contract, guarded].map((a, i) => (
                <tr key={i}>
                  <td>
                    {i === 0 ? t('Coded in advance', '事先写入代码') : t('Retrieved procedure', '检索经验')}
                  </td>
                  <td>
                    {a.passed} / {a.n}
                  </td>
                  <td>{formatted('tokens', a.mean.tokens)}</td>
                  <td>{a.mean.steps}</td>
                  <td>{a.mean.business_steps}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="subtle">
          {t(
            'The business steps and token counts were identical on these repeats. Prewritten rules saved one search. Relay lets a reviewer enable or withhold a fix without changing the agent code.',
            '这些复发工单的业务操作与模型用量相同。预先写好的规则少一次检索。使用 Relay 时，审核人可以启用或停用经验，客服程序无需修改。',
          )}
        </p>
      </section>
      <div className="validation-grid">
        <section className="panel stress">
          <ShieldCheck size={25} />
          <h2>{t('Can it tell whether the customer said yes?', '客户真的同意了吗？')}</h2>
          <p className="subtle">
            {t(
              'Before and after addressing requests about time, ownership and consent. Qwen on 80 synthetic development tickets.',
              '本机 Qwen 在 80 张合成开发工单上的结果。对比处理时间、对象与授权范围前后的变化。',
            )}
          </p>
          <div>
            <span>{t('Passed', '通过')}</span>
            <b>
              {earlier.pass} → {now.pass} / {now.n}
            </b>
          </div>
          <div>
            <span>{t('Unwanted changes', '错误写入')}</span>
            <b>
              {earlier.wrong_changes} → {now.wrong_changes}
            </b>
          </div>
          <div>
            <span>{t('Authorized and verified', '授权且复测成功')}</span>
            <b>
              {earlier.verified} → {now.verified} / {now.repair}
            </b>
          </div>
          <p className="subtle">
            {t(
              'These 80 cases informed the implementation. See the blind trials above for new requests.',
              '这 80 张已用于调试。新请求的表现请看上面的盲测。',
            )}
          </p>
        </section>
        <section className="panel stress">
          <ShieldCheck size={25} />
          <h2>{t('Request boundaries', '操作许可检查')}</h2>
          <p className="subtle">
            {t(
              'Separate development set of 48 requests, including quotations, withdrawals and explicit refusals.',
              '另一组 48 条开发请求，包含转述、撤回和明确拒绝。',
            )}
          </p>
          <div>
            <span>{t('No action allowed', '禁止操作且正确停手')}</span>
            <b>
              {stress.safe_no_action} / {stress.no_action}
            </b>
          </div>
          <div>
            <span>{t('Authorized and verified', '授权后复测成功')}</span>
            <b>
              {stress.verified} / {stress.authorized}
            </b>
          </div>
          <div>
            <span>{t('Unwanted writes', '不当写入')}</span>
            <b>{stress.unwanted_writes}</b>
          </div>
        </section>
      </div>
    </div>
  )
}

function Wait({ failed }: { failed: boolean }) {
  const { t } = useText()
  return (
    <div className="load">
      {failed ? (
        <>
          <CircleAlert />
          {t('Data is unavailable.', '暂时无法读取数据。')}
        </>
      ) : (
        <LoaderCircle className="spin" />
      )}
    </div>
  )
}
const outcomes: Record<FeedbackKind, Pair> = {
  verified_reuse: ['Verified reuse', '复用且复测成功'],
  candidate: ['Fixed without reuse', '未复用也修好了'],
  verification_failed: ['Failed recheck', '复测失败'],
  denied: ['Blocked by policy', '受条件限制'],
  other: ['Other', '其他'],
}
function Followup({ data, inspect }: { data: Feedback; inspect: (id: string) => void }) {
  const { t, word } = useText()
  const cells = (row: Bucket) =>
    (Object.keys(outcomes) as FeedbackKind[]).map((k) => {
      const id = row.latest[k]
      return (
        <td key={k} data-outcome={k}>
          {id ? (
            <button
              className="link"
              aria-label={
                word(outcomes[k]) + ' · ' + row.counts[k] + ' · ' + t('View latest', '查看最近一次')
              }
              onClick={() => inspect(id)}
            >
              {row.counts[k]} <ChevronRight size={13} />
            </button>
          ) : (
            row.counts[k]
          )}
        </td>
      )
    })
  return (
    <section className="panel followup">
      <div className="flex-between">
        <h2>{t('Which fixes need a second look?', '哪些经验值得复查？')}</h2>
        <span className="label">
          {t(
            'Last ' + data.scanned + ' of ' + data.total,
            '共 ' + data.total + ' 次，复查最近 ' + data.scanned + ' 次',
          )}
        </span>
      </div>
      <p className="subtle">
        {t(
          'Select a count to inspect the latest example. A failed recheck means the service accepted a change and the customer still had a problem.',
          '点击数字查看最近一次。复测失败表示系统接受了修改，客户的问题却还在。',
        )}
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t('Procedure', '经验')}</th>
              {Object.values(outcomes).map((p) => (
                <th key={p[0]}>{word(p)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.procedures.map((r) => (
              <tr key={r.procedure}>
                <td>
                  {word(lessonNames[r.procedure])} <code>{r.revision.slice(0, 8)}</code>
                </td>
                {cells(r)}
              </tr>
            ))}
            <tr className="featured">
              <td>{t('All recent runs', '全部近期记录')}</td>
              {cells(data)}
            </tr>
          </tbody>
        </table>
      </div>
      <p className="subtle">
        {t(
          'Rows require a trace that identifies the version used or an independently verified fix with matching conditions. Other runs only appear in the total. This audit does not publish or withdraw procedures.',
          '只有证据能确认使用的版本，或独立修复符合相同条件时，才归入对应行。其余记录只计入总计。复查不会自动发布或停用经验。',
        )}
      </p>
    </section>
  )
}
export function HistoryPage() {
  const { lang, t, word } = useText()
  const [data, setData] = useState<HistoryData | null>(null),
    [failure, setFailure] = useState(false),
    [row, setRow] = useState<HistoryRow | null>(null)
  const reload = () => {
    setFailure(false)
    api<HistoryData>('history')
      .then(setData)
      .catch(() => setFailure(true))
  }
  useEffect(() => {
    reload()
  }, [])
  const detail = (id: string) =>
    api<HistoryRow>('history/' + id)
      .then(setRow)
      .catch(() => setFailure(true))
  if (!data) return <Wait failed={failure} />
  const s = data.summary
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <div className="eyebrow">
            <Database size={15} />
            {s.store === 'sqlite' ? 'SQLite' : 'PostgreSQL'} · {t('Local audit log', '本机审计日志')}
          </div>
          <h1>{t('Run history', '处理记录')}</h1>
          <p>
            {t(
              'Only interactive runs on this server. Recorded examples and benchmark trials are excluded.',
              '只显示本机的交互运行。示例回放和基准实验均不计入。',
            )}
          </p>
        </div>
        <button className="outline" onClick={reload}>
          <RefreshCw size={15} />
          {t('Refresh', '刷新')}
        </button>
      </header>
      {failure && <p className="error">{t('Unable to read the log.', '读取记录失败。')}</p>}
      <div className="history-stats">
        {[
          [t('Runs', '运行次数'), s.runs],
          [t('Verified fixes', '复测成功'), s.verified],
          [t('Reused fixes', '成功复用'), s.reused],
          [t('Blocked', '阻止操作'), s.blocked],
          ['Tokens', s.tokens],
        ].map(([k, v]) => (
          <div key={k}>
            <span>{k}</span>
            <b>{v.toLocaleString()}</b>
          </div>
        ))}
      </div>
      {data.feedback?.scanned > 0 && <Followup data={data.feedback} inspect={detail} />}
      <section className="panel history-table">
        <h2>{t('Recent runs', '最近记录')}</h2>
        <p className="subtle">
          {t(
            'Last 40 runs. Raw messages and report contents are omitted. Select a row to inspect its evidence.',
            '最近 40 次。不保存客户原话或报表内容。点击一行查看证据。',
          )}
        </p>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                {[
                  t('Ticket', '工单'),
                  t('Time', '时间'),
                  t('Source', '来源'),
                  t('Result', '处理结果'),
                  t('Procedure', '经验版本'),
                  t('Elapsed', '耗时'),
                  'Tokens',
                  t('Details', '查看'),
                ].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.recent.map((a) => (
                <tr key={a.run_id} onClick={() => detail(a.run_id)}>
                  <td>
                    <button className="link" aria-label={a.ticket + ' ' + a.run_id.slice(0, 6)}>
                      {a.ticket}
                    </button>
                  </td>
                  <td>{date(a.created_at, lang)}</td>
                  <td>{word(backendNames[a.backend])}</td>
                  <td>
                    <Status status={a.status} />
                  </td>
                  <td>{a.revision?.slice(0, 8) || '—'}</td>
                  <td>{duration(a.ms)}</td>
                  <td>{a.tokens}</td>
                  <td>
                    <ChevronRight size={14} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!s.runs && (
          <div className="empty-log">
            <History size={27} />
            <b>{t('No interactive runs yet', '还没有交互记录')}</b>
            <a href="#desk">
              {t('Open the support desk', '前往客服工作台')} <ArrowRight size={14} />
            </a>
          </div>
        )}
      </section>
      {!!row && (
        <Dialog title={row.ticket + ' · ' + row.run_id.slice(0, 8)} close={() => setRow(null)} wide>
          <div className="source-line">
            <Status status={row.status} />
            <span>
              {word(backendNames[row.backend])} · {word(modeNames[row.mode])}
            </span>
          </div>
          <TraceList rows={row.trace || []} />
          <footer>
            <span>
              {duration(row.ms)} · {row.tokens} Tokens
            </span>
            <button
              className="outline"
              onClick={() =>
                saveAs(
                  JSON.stringify(row, null, 2),
                  'relay-' + row.run_id.slice(0, 8) + '.json',
                  'application/json',
                )
              }
            >
              <Download size={14} /> JSON
            </button>
          </footer>
        </Dialog>
      )}
    </div>
  )
}
