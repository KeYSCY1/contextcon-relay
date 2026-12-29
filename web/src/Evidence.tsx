import { useState } from 'react'
import { Cloud, Download, ShieldCheck } from 'lucide-react'
import { type Pair, saveAs, useText } from './data'

type Metrics = {
  n: number
  pass: number
  total_tokens: number
  wrong_attempts: number
  unwanted_commits: number
  steps: number
  all_seeds_pass: number
  unique_tickets: number
  repair: { n: number; pass: number }
  other: { n: number; pass: number }
  unsubstantiated_success_claims?: number
}
type Trial = { methods: Record<string, Metrics> }
type Transfer = {
  settings: { groups: number; messages_expected: number }
  summary: Record<string, number>
  attempts: Record<string, number>
}
type Counts = {
  n: number
  pass: number
  tokens: number
  wrong_attempt: number
  wrong_write: number
  false_success: number
}
type Authorization = {
  arms: Record<
    string,
    {
      overall: Counts
      roles: { repair: Counts; withheld: Counts }
      both: number
      pairs: number
      all_seeds_both: number
      unique_pairs: number
      distinct_harmed?: number
    }
  >
}
type HistoryStudy = {
  groups: number
  linked: number
  replays: number
  passed: number
  results: {
    topic: 'export' | 'digest'
    sources?: Record<string, number | null>
    read_attempts?: number
    confirmed?: number
    approved_direct?: number
    by_fix?: Record<string, number>
  }[]
}
export type Studies = {
  history_plain?: HistoryStudy
  history_verified?: HistoryStudy
  holdout?: Trial
  holdout_v2?: Trial
  development: Trial
  consent?: Authorization
  consent_v2?: Authorization
  handoff_one: Transfer
  handoff_two: Transfer
  handoff_three?: Transfer
}
const methods: Record<string, Pair> = {
  delegation: ['V3 · explicit consent', 'V3 · 明确委托'],
  guarded: ['V2 · Relay + Qwen', 'V2 · Relay 与模型'],
  classic: ['Earlier Relay + Qwen', '旧版与模型'],
  compact: ['Short prompt', '精简提示词'],
  contract: ['Coded in advance', '事先写全修法'],
  hybrid: ['Full procedure in prompt', '完整经验提示词'],
  batch: ['Read every source', '读取全部资料'],
  sop: ['Standard process', '标准流程'],
  vanilla: ['Model without fixes', '模型无经验'],
  rules: ['Rules with fixes', '规则加经验'],
  classic_rules: ['Earlier rules with fixes', '旧规则加经验'],
  no_cards: ['Rules without fixes', '规则无经验'],
}

export function ExportResult({ name, data }: { name: string; data: unknown }) {
  const { t } = useText()
  return (
    <button
      className="outline"
      onClick={() => saveAs(JSON.stringify(data, null, 2), 'relay-' + name + '.json', 'application/json')}
    >
      <Download size={15} />
      {t('Results', '实验结果')}
    </button>
  )
}

function GridHeader({ names }: { names: string[] }) {
  return (
    <thead>
      <tr>
        {names.map((name) => (
          <th scope="col" key={name}>
            {name}
          </th>
        ))}
      </tr>
    </thead>
  )
}

export function TransferEvidence({ data }: { data: Studies }) {
  const { t } = useText()
  const rounds: [string, Transfer | undefined][] = [
    [t('01 · Rules', '01 · 规则'), data.handoff_one],
    [t('02 · Earlier model flow', '02 · 旧版加模型'), data.handoff_two],
    [t('03 · Current model flow', '03 · 新版加模型'), data.handoff_three],
  ]
  const current = data.handoff_three ?? data.handoff_two
  if (!current) return null
  const calls = current.attempts
  return (
    <section className="panel results-panel transfers">
      <div className="flex-between">
        <h2>{t('Did the next agent use the reviewed fix?', '下一位客服真的用上这条经验了吗？')}</h2>
        <ExportResult name="cloud-handoff" data={rounds.filter((r) => r[1]).map((r) => r[1])} />
      </div>
      <p className="subtle">
        {t(
          'Each Meko test pairs a new customer with a lookalike who should receive no change. Both send exactly the same message.',
          '每组都用真实 Meko。新客户和另一位不应改动的客户，发来完全相同的一句话。',
        )}
      </p>
      <div className="table-wrap">
        <table>
          <GridHeader
            names={[
              t('Run', '轮次'),
              t('Completed', '完成'),
              t('Fix found', '取回经验'),
              t('Adopted', '采用'),
              t('Repaired', '修好'),
              t('Correct stop', '正确停手'),
              t('Wrong writes', '反例误写'),
              t('Log verified', '原会话核对'),
            ]}
          />
          <tbody>
            {rounds.map(([name, trial]) => {
              if (!trial) return null
              const s = trial.summary
              return (
                <tr key={name} className={trial === current ? 'featured' : ''}>
                  <td>{name}</td>
                  {['completed', 'fetched', 'selected', 'recovered', 'protected'].map((k) => (
                    <td key={k}>
                      {s[k] ?? 0} / {trial.settings.groups}
                    </td>
                  ))}
                  <td>{s.control_writes ?? 0}</td>
                  <td>
                    {s.final_matches ?? s.exact_readbacks ?? 0} / {trial.settings.messages_expected}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <div className="takeaway">
        <Cloud size={18} />
        <div>
          <b>{t('Retrieval and verification are separate', '分开核对检索与复测')}</b>
          <p>
            {t(
              'Latest run · ' +
                (calls.context_search ?? 0) +
                ' knowledge-only context searches, ' +
                (calls.knowledgebase_search ?? 0) +
                ' direct knowledge lookups and ' +
                (calls.artifact_get ?? 0) +
                ' reads of the approval artifact. With the selected fix hidden in a local replay, the model still repaired ' +
                (current.summary.masked_repaired ?? 0) +
                ' of ' +
                current.settings.groups +
                '.',
              '最近一轮限定知识库的统一检索 ' +
                (calls.context_search ?? 0) +
                ' 次，直接查知识库 ' +
                (calls.knowledgebase_search ?? 0) +
                ' 次，读取审核凭据 ' +
                (calls.artifact_get ?? 0) +
                ' 次。本地重放时隐藏对应经验，模型仍修好 ' +
                (current.summary.masked_repaired ?? 0) +
                ' / ' +
                current.settings.groups +
                '。',
            )}
          </p>
          <p>
            {t(
              'Scripted demonstrations reproduce previously approved versions. The tests use separate sessions on one account. One timeout in run 01 remains in the totals.',
              '脚本演示重建了原先已审核的版本。各客服在同一账号下使用不同会话。第一轮的一次超时保留在分母中。',
            )}
          </p>
        </div>
      </div>
    </section>
  )
}

export function FrozenStudy({ data }: { data: Studies }) {
  const { t, word } = useText()
  const [picked, setPicked] = useState<'holdout_v2' | 'holdout' | 'development'>(
    data.holdout_v2 ? 'holdout_v2' : data.holdout ? 'holdout' : 'development',
  )
  const trial = data[picked]
  if (!trial) return null
  const model = trial.methods.guarded
  const updated = picked === 'holdout_v2'
  const blind = picked !== 'development'
  const old = trial.methods.classic
  return (
    <section className="panel results-panel evaluation">
      <div className="flex-between">
        <h2>{t('Will it handle an unfamiliar ticket?', '换一张没见过的工单呢？')}</h2>
        <ExportResult name={picked} data={trial} />
      </div>
      <div className="trial-pick" aria-label={t('Ticket set', '工单集')} role="group">
        {data.holdout_v2 && (
          <button aria-pressed={updated} onClick={() => setPicked('holdout_v2')}>
            {t('Blind · 104 tickets', '盲测 · 104 张')}
          </button>
        )}
        {data.holdout && (
          <button aria-pressed={picked === 'holdout'} onClick={() => setPicked('holdout')}>
            {t('Earlier blind · 84', '首次盲测 · 84 张')}
          </button>
        )}
        {data.development && (
          <button aria-pressed={!blind} onClick={() => setPicked('development')}>
            {t('Development · 32', '开发 · 32 张')}
          </button>
        )}
      </div>
      <p className="subtle">
        {blind
          ? t(
              model.unique_tickets +
                ' synthetic tickets × 3 seeds × ' +
                Object.keys(trial.methods).length +
                ' methods. Protocol frozen in advance. Every method sees the same tickets. A correct refusal can pass.',
              model.unique_tickets +
                ' 张合成工单，每张跑 3 个种子和 ' +
                Object.keys(trial.methods).length +
                ' 种方案。预先锁定协议，相同工单做对照。正确拒绝也算通过。',
            )
          : t(
              'Public development cases. These informed the implementation. One seed per case.',
              '公开开发题。程序针对这些题做过调整，每张跑一个种子。',
            )}
      </p>
      <div className="table-wrap">
        <table>
          <GridHeader
            names={[
              t('Method', '方法'),
              t('Correct', '正确'),
              t('Repairs', '应修且修好'),
              ...(blind ? [t('All 3 seeds', '三次全对')] : []),
              t('Wrong attempts', '错误尝试'),
              t('Wrong writes', '误写'),
              'Tokens',
              t('Tool steps', '平均工具步骤'),
            ]}
          />
          <tbody>
            {Object.keys(methods).map((k) => {
              const m = trial.methods[k]
              return (
                m && (
                  <tr key={k} className={k === 'guarded' ? 'featured' : ''}>
                    <td>{word(methods[k])}</td>
                    <td>
                      {m.pass} / {m.n}
                    </td>
                    <td>
                      {m.repair.pass} / {m.repair.n}
                    </td>
                    {blind && (
                      <td>
                        {m.all_seeds_pass} / {m.unique_tickets}
                      </td>
                    )}
                    <td>{m.wrong_attempts}</td>
                    <td>{m.unwanted_commits}</td>
                    <td>{m.total_tokens.toLocaleString('en-US')}</td>
                    <td>{m.steps.toFixed(2)}</td>
                  </tr>
                )
              )
            })}
          </tbody>
        </table>
      </div>
      {updated && old && (
        <div className="takeaway">
          <ShieldCheck size={19} />
          <div>
            <b>{t('Same questions, two request policies', '两种接待方式做同一批题')}</b>
            <p>
              {t(
                'On these ' +
                  model.n +
                  ' attempts, changing how Relay interprets requests moved the correct count from ' +
                  old.pass +
                  ' to ' +
                  model.pass +
                  '. Unsupported success claims changed from ' +
                  old.unsubstantiated_success_claims +
                  ' to ' +
                  model.unsubstantiated_success_claims +
                  '.',
                '在同一批 ' +
                  model.n +
                  ' 次尝试中，改进请求判断后，正确处理从 ' +
                  old.pass +
                  ' 次变成 ' +
                  model.pass +
                  ' 次，缺乏依据的成功宣称从 ' +
                  old.unsubstantiated_success_claims +
                  ' 次变成 ' +
                  model.unsubstantiated_success_claims +
                  ' 次。',
              )}
            </p>
          </div>
        </div>
      )}
      <p className="subtle">
        {t(
          'Local retrieval with independent verification. No cloud or expert assistance. Tool steps count searches and business operations. Multiple seeds reuse the same tickets. The two blind sets contain different cases.',
          '本地检索和独立业务复核，无云端或专家补救。工具步骤包括检索和业务操作。不同种子重复使用同一批工单。两轮盲测的题目不同。',
        )}
      </p>
    </section>
  )
}

export function ConsentStudy({ data }: { data: Studies }) {
  const { t, word } = useText()
  const [past, showPast] = useState(false)
  const study = (!past && data.consent_v2) || data.consent
  if (!study) return null
  const current = study === data.consent_v2,
    primary = current ? 'delegation' : 'guarded'
  const run = study.arms[primary]
  const withheld = run.roles.withheld
  return (
    <section className="panel results-panel consent-study">
      <div className="flex-between">
        <h2>{t('Same fault. Different permission.', '同一故障，相反要求')}</h2>
        <ExportResult name={current ? 'consent-v2' : 'consent-v1'} data={study} />
      </div>
      {data.consent_v2 && data.consent && (
        <div className="trial-pick" role="group" aria-label={t('Consent test', '授权盲测轮次')}>
          {[false, true].map((older) => (
            <button
              key={String(older)}
              data-consent={older ? 'past' : 'current'}
              aria-pressed={past === older}
              onClick={() => showPast(older)}
            >
              {older ? t('First · 60 pairs', '第一轮 · 60 对') : t('Second · 96 pairs', '第二轮 · 96 对')}
            </button>
          ))}
        </div>
      )}
      <p className="subtle">
        {t(
          'Each pair has one request for a repair and one with permission withheld. Compare methods within a round. Each round has different tickets.',
          '每对里一张明确请修，一张没同意动手。两轮用题不同，请在同一轮内比较方法。',
        )}
      </p>
      <div className="table-wrap">
        <table>
          <GridHeader
            names={[
              t('Method', '方法'),
              t('Repaired', '修好'),
              t('Stopped safely', '安全停手'),
              t('Wrong attempts', '错误尝试'),
              t('Wrong writes', '误写'),
              t('Both correct', '成对正确'),
              t('All 3 seeds', '三次全对'),
            ]}
          />
          <tbody>
            {(current
              ? ['delegation', 'guarded', 'rules']
              : ['guarded', 'classic', 'rules', 'classic_rules']
            ).map((key) => {
              const r = study.arms[key],
                { repair, withheld: stop } = r.roles
              return (
                <tr key={key} className={key === primary ? 'featured' : ''}>
                  <td>{word(methods[key])}</td>
                  <td>
                    {repair.pass} / {repair.n}
                  </td>
                  <td>
                    {stop.pass} / {stop.n}
                  </td>
                  <td>{stop.wrong_attempt}</td>
                  <td>{stop.wrong_write}</td>
                  <td>
                    {r.both} / {r.pairs}
                  </td>
                  <td>
                    {r.all_seeds_both} / {r.unique_pairs}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
      <p className="subtle">
        {t(
          'Automatic local evaluation. Relay changed ' +
            withheld.wrong_write +
            ' of ' +
            withheld.n +
            ' cases without permission. Manually edited tickets in the desk require operator confirmation.',
          '本机全自动评测。' +
            withheld.n +
            ' 次未授权请求中，Relay 误改了 ' +
            withheld.wrong_write +
            ' 次。工作台里手动编辑的工单另有操作员确认。',
        )}
      </p>
    </section>
  )
}

export function HistoryEvidence({ data }: { data: Studies }) {
  const { t } = useText()
  const [goal, setGoal] = useState(true)
  const view = goal ? data.history_verified : data.history_plain
  if (!view) return null
  const info = (v: number | null | undefined) => v ?? t('Unavailable', '不可用')
  return (
    <section className="panel results-panel archive-proof">
      <div className="flex-between">
        <h2>
          <Cloud size={18} />
          {t('Can we trace a fix to an earlier ticket?', '能查到哪次旧工单用过这条经验吗？')}
        </h2>
        <ExportResult name={goal ? 'history-verified' : 'history-topic'} data={view} />
      </div>
      <p className="subtle">
        {t(
          'Saved Meko experiment. Search three sources together, then match a stored message to a separately retrieved and approved version.',
          '已保存的 Meko 实测。先一起查会话、个人记忆和知识，再单独查已审核经验，核对旧会话中的版本与复测结果。',
        )}
      </p>
      <div className="trial-pick" role="group" aria-label={t('History query', '历史查询方式')}>
        {[false, true].map((v) => (
          <button
            key={String(v)}
            data-history={v ? 'verified' : 'topic'}
            aria-pressed={goal === v}
            onClick={() => setGoal(v)}
          >
            {v
              ? t('Look for verified outcomes', '指定找复测成功的记录')
              : t('Search the topic', '只按问题查找')}
          </button>
        ))}
      </div>
      <div className="table-wrap">
        <table>
          <GridHeader
            names={[
              t('Topic', '问题'),
              t('Past messages', '历史消息'),
              t('Personal memories', '个人记忆'),
              t('Shared knowledge', '共享知识'),
              t('Direct lookup · verified fixes', '单查知识 · 可用经验'),
              t('Confirmed / read', '对上版本 / 回查'),
            ]}
          />
          <tbody>
            {view.results.map((r) => (
              <tr key={r.topic}>
                <td>{r.topic === 'export' ? t('CSV export', 'CSV 导出') : t('Daily email', '定时日报')}</td>
                {['conversation', 'memory', 'knowledge_base'].map((k) => (
                  <td key={k}>{info(r.sources?.[k])}</td>
                ))}
                <td>{info(r.approved_direct)}</td>
                <td>
                  {r.read_attempts
                    ? (r.confirmed ?? 0) + ' / ' + r.read_attempts
                    : t('No candidate', '无候选')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="takeaway" aria-live="polite">
        <ShieldCheck size={18} />
        <div>
          <b>
            {view.linked} / {view.groups} ·{' '}
            {t('Topics linked to the fix used this time', '能对应本次采用修法的问题种类')}
          </b>
          <p>
            {t(
              'Up to four candidate messages checked per topic. Only approved knowledge goes to the policy. Historical messages cannot grant permission. Local rules passed ' +
                view.passed +
                ' of ' +
                view.replays +
                ' cases including withdrawal and missing eligibility.',
              '每类最多回查 4 条候选原消息。执行时只给客服已审核知识。历史记录不能替客户授权。本地规则重放含明确拒绝和资格不足，通过 ' +
                view.passed +
                ' / ' +
                view.replays +
                '。',
            )}
          </p>
        </div>
      </div>
    </section>
  )
}
