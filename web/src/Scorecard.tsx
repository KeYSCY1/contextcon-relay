import { useEffect, useState } from 'react'
import {
  ArrowRight,
  ChartNoAxesColumn,
  CircleAlert,
  Cloud,
  FlaskConical,
  LoaderCircle,
  ShieldCheck,
} from 'lucide-react'
import { api, useText, type Pair } from './data'
import type { Studies } from './Evidence'
import { trials, logging, type Arm, type Experiments } from './trials'
import { HandoffEvidence, ReviewCost, type ExtraStudies } from './StudyDetails'
import './scorecard.css'

type Compare = 'hidden' | 'first' | 'compact'
type Measure = 'ms' | 'tokens' | 'steps'
type Portable = {
  distinct_reader_sessions?: number
  publisher_excluded?: boolean
  readers: number
  completed: number
  attempts: Record<string, number>
  results: {
    complete: boolean
    validation_only_pair?: boolean
    counts?: { states: number; repairs: number; stops: number; withdrawn: number; wrong_writes: number }
  }[]
}
type TicketCounts = {
  records: number
  development: number
  handoff: number
  public: { records: number; distinct_texts: number; distinct_states: number; distinct_inputs: number }
  blind: { records: number; runs: number; workflows?: number; groups: Record<string, { tickets: number }> }
}
type Reports = Studies &
  ExtraStudies &
  Experiments & {
    preview_transfer?: Portable
    preview_transfer_v2?: Portable
    tickets?: TicketCounts
  }
const metrics: Record<Measure, Pair> = {
  ms: ['Time per ticket', '每单耗时'],
  tokens: ['Model tokens', '模型 Token'],
  steps: ['Total steps', '总步骤'],
}
const alternatives: Record<Compare, Pair> = {
  hidden: ['Same ticket, fix hidden', '同单隐藏经验'],
  first: ['First issue', '首次处理'],
  compact: ['Short prompt', '精简提示词'],
}
const pct = (n: number, d: number) => (d > 0 ? ((n / d) * 100).toFixed(1) + '%' : '—')
const delta = (a: number, b: number) => (a > b ? '−' : a === b ? '' : '+') + pct(Math.abs(a - b), a)
function value(metric: Measure, n: number | null) {
  if (n === null) return '—'
  if (metric === 'ms') return (n / 1000).toFixed(2) + ' s'
  return n.toLocaleString('en-US', { maximumFractionDigits: metric === 'tokens' ? 0 : 2 })
}

function Comparison({ source, repeat, base }: { source: Arm; repeat: Arm; base: Compare }) {
  const { t, word } = useText()
  return (
    <div className="sc-bars" aria-live="polite">
      <div className="sc-legend">
        <span>
          {word(alternatives[base])} · {t('auto', '自动修复')} {source.auto_pass}/{source.n}
        </span>
        <span>
          Relay · {t('auto', '自动修复')} {repeat.auto_pass}/{repeat.n}
        </span>
      </div>
      {(Object.keys(metrics) as Measure[]).map((k) => {
        const a = source.mean[k],
          b = repeat.mean[k],
          ok = a !== null && b !== null && a > 0
        return (
          <div key={k} className="sc-measure">
            <b>{word(metrics[k])}</b>
            <div>
              {[a, b].map((n, i) => (
                <div className="sc-bar" key={i}>
                  <div>
                    <i style={{ width: ok ? ((n ?? 0) / Math.max(a, b)) * 100 + '%' : 0 }} />
                  </div>
                  <span>{value(k, n)}</span>
                </div>
              ))}
            </div>
            <strong className={ok && b < a ? 'sc-gain' : ok && b > a ? 'sc-loss' : ''}>
              {ok ? (a === b ? t('Same', '持平') : delta(a, b)) : '—'}
            </strong>
          </div>
        )
      })}
    </div>
  )
}

function TicketInventory({ counts: c }: { counts: TicketCounts }) {
  const { t } = useText()
  const num = (n: number) => n.toLocaleString('en-US')
  const groups = Object.values(c.blind.groups).map((g) => g.tickets)
  return (
    <details className="panel sc-inventory">
      <summary>
        {t(`How we count ${num(c.records)} synthetic tickets`, `${num(c.records)} 条合成工单是怎么算的`)}
        <span>
          {t(
            `${c.public.records} public · ${c.blind.records} held out`,
            `${c.public.records} 条公开 · ${c.blind.records} 条盲测`,
          )}
        </span>
      </summary>
      <div className="sc-deltas">
        <div>
          <span>{t('Development and regression', '开发与回归')}</span>
          <p>
            <strong>{c.development}</strong>
          </p>
          <p>
            {t(
              'Business cases, paraphrases and permission checks. Used for tuning.',
              '含基础业务、同义改写和授权测试，已用于调试。',
            )}
          </p>
        </div>
        <div>
          <span>{t('Agent handoffs', '客服交接')}</span>
          <p>
            <strong>{c.handoff}</strong>
          </p>
          <p>
            {t(
              '6 early pairs plus 24 groups of three. A replay with a hidden fix adds no ticket.',
              '早期 6 对，新一轮 24 组各 3 条。隐藏经验重放不增加工单。',
            )}
          </p>
        </div>
        <div>
          <span>{t(`Blind rounds · ${groups.length}`, `盲测 · ${groups.length} 轮`)}</span>
          <p>
            <strong>{c.blind.records}</strong>
          </p>
          <p>
            {groups.join(' + ')}
            {t(
              ` tickets. ${num(c.blind.runs)} single runs and ${c.blind.workflows ?? 0} workflows with review.`,
              ` 条。${num(c.blind.runs)} 次单轮处理，另有 ${c.blind.workflows ?? 0} 次带审核的流程。`,
            )}
          </p>
        </div>
      </div>
      <p>
        {t(
          `The ${c.public.records} public records combine ${c.public.distinct_texts} messages and ${c.public.distinct_states} initial account states into ${c.public.distinct_inputs} distinct inputs. Blind prompts stayed sealed. Counts exclude simulated replies, reruns and chart settings.`,
          `${c.public.records} 条公开记录里，${c.public.distinct_texts} 种原话与 ${c.public.distinct_states} 种后台初始状态组成 ${c.public.distinct_inputs} 种不同输入。盲题保持封存，无法对全库去重。模拟追问、重复跑测和图表设置均另算。`,
        )}
      </p>
    </details>
  )
}

export function Scorecard() {
  const { t, word } = useText()
  const [data, setData] = useState<Reports | null>(null),
    [error, setError] = useState(false)
  const [selected, pick] = useState<Compare>('hidden')
  const [round, pickRound] = useState('shift')
  useEffect(() => {
    api<Reports>('reports')
      .then(setData)
      .catch(() => setError(true))
  }, [])
  if (!data)
    return (
      <div className="load">
        {error ? (
          <>
            <CircleAlert />
            {t('Unable to load results', '无法读取成绩')}
          </>
        ) : (
          <LoaderCircle className="spin" />
        )}
      </div>
    )
  const trial = data.holdout_v2 ?? data.holdout
  if (!trial)
    return <div className="load">{t('Awaiting a complete blind evaluation.', '等待完整盲测结果。')}</div>
  const m = trial.methods,
    main = m.guarded,
    previous = m.classic,
    rules = m.rules
  const next = data.consent_v2?.arms.delegation
  const refAuth = data.consent_v2?.arms.guarded
  const auth = next ?? data.consent?.arms.guarded
  const veto = auth?.roles.withheld,
    allow = auth?.roles.repair
  const options = trials(data, true)
  const cloud = options.find((v) => v.key === round) ?? options[0]
  const base = cloud.refs.includes(selected) ? selected : 'hidden'
  const actual = cloud.summary.arms.repeat,
    alternative = cloud.summary.arms[base]
  const logs = logging(cloud),
    clean = cloud.summary.matched_clean?.[base]
  const groups = cloud.settings.groups
  const latest = data.handoff_three ?? data.handoff_two
  const controls = latest?.summary
  const portable = data.preview_transfer_v2 ?? data.preview_transfer
  const tested = portable?.results.find((v) => v.complete)?.counts
  const headings = {
    hidden: t(
      'Same repeated ticket. Only the matching fix is hidden.',
      '对照组收到同一张复发工单，只隐藏对应经验。',
    ),
    first: t(
      'A different customer and agent. The first case hides the matching fix after retrieval.',
      '复发时换客户、换客服、换语言。首次处理在检索后隐藏对应经验。',
    ),
    compact: t(
      'Same repeated ticket and available fixes. The model chooses the next action from a short prompt.',
      '同一张复发单，两边都能看经验。对照组让模型读精简提示后决定下一步。',
    ),
  }
  const checks = [
    [t('Right on all three runs', '三次都处理对'), main.all_seeds_pass, main.unique_tickets],
    [t('Verified recovery when required', '本应修复且复测成功'), main.repair.pass, main.repair.n],
    [t('Correct handling of other tickets', '正确拒绝、澄清等'), main.other.pass, main.other.n],
    [t('Wrong operation attempts', '错误操作尝试'), main.wrong_attempts, main.n],
  ] as const
  return (
    <div className="page scorecard">
      <header className="page-head">
        <div>
          <div className="eyebrow">
            <ChartNoAxesColumn size={15} />
            {t('Internal evaluation', '内部实测')} · Relay
          </div>
          <h1>{t('Support scorecard', '客服成绩单')}</h1>
          <p>
            {t(
              'Synthetic workspaces. Local business tests and real Meko trials are reported separately.',
              '使用合成工单。陌生题在本机处理，跨客服交接另用真实 Meko 检验。',
            )}
          </p>
        </div>
        <a href="#bench" className="outline">
          {t('Full benchmarks', '查看详细对照')}
          <ArrowRight size={16} />
        </a>
      </header>
      <div className="sc-top">
        <section className="panel">
          <h2>
            <FlaskConical size={17} />
            {t('Stable handling · V2', '陌生工单稳定通过率 · V2')}
          </h2>
          <div className="sc-stat">
            <strong>{pct(main.all_seeds_pass, main.unique_tickets)}</strong>
            <b>
              {main.all_seeds_pass} / {main.unique_tickets}
            </b>
          </div>
          <p>
            {t(
              'Each ticket must pass all 3 runs. Rules alone passed ' +
                rules.all_seeds_pass +
                ' of the same tickets.',
              '每张要连续三次都对。同一批题，纯规则通过 ' + rules.all_seeds_pass + ' 张。',
            )}
          </p>
        </section>
        <section className={'panel ' + (veto?.wrong_write ? 'sc-risk' : '')}>
          <h2>
            <ShieldCheck size={17} />
            {t('Unauthorized changes', '未授权误改率')} · {next ? 'V3' : 'V2'}
          </h2>
          {veto ? (
            <>
              <div className="sc-stat">
                <strong>{pct(veto.wrong_write, veto.n)}</strong>
                <b>
                  {veto.wrong_write} / {veto.n}
                </b>
              </div>
              <p>
                {refAuth
                  ? t(
                      'V2 made ' +
                        refAuth.roles.withheld.wrong_write +
                        ' unauthorized changes in the same ' +
                        veto.n +
                        ' trials. Lower is better.',
                      '同一套题，V2 在 ' +
                        veto.n +
                        ' 次中误改 ' +
                        refAuth.roles.withheld.wrong_write +
                        ' 次。越低越好。',
                    )
                  : t(
                      'Separate test. ' + veto.wrong_attempt + ' wrong attempts. Lower is better.',
                      '独立盲测，违规尝试 ' + veto.wrong_attempt + ' 次。越低越好。',
                    )}
              </p>
            </>
          ) : (
            <>
              <div className="sc-stat">
                <strong>—</strong>
              </div>
              <p>{t('Separate consent trial pending.', '独立授权盲测尚未出分。')}</p>
            </>
          )}
        </section>
        <section className="panel">
          <h2>
            <Cloud size={17} />
            {t('Verified handoffs', '首单与复发均核实')} · {cloud.version}
          </h2>
          <div className="sc-stat">
            <strong>
              {cloud.summary.verified_transfers} / {actual.n}
            </strong>
          </div>
          <p>
            {t(
              'The first case reproduced an approved fix and a second agent used it successfully. Repeat alone passed ' +
                actual.auto_pass +
                '/' +
                actual.n +
                '.',
              '首单能重建已共享的经验，下一位客服也用它修好。单看复发，自动修好 ' +
                actual.auto_pass +
                ' / ' +
                actual.n +
                '。',
            )}
          </p>
        </section>
      </div>
      {data.tickets && <TicketInventory counts={data.tickets} />}
      <div className="sc-detail">
        <section className="panel">
          <div className="flex-between">
            <h2>{t('What did shared memory save?', '共享经验省了多少？')}</h2>
            <select
              aria-label={t('Cloud trial', '云端轮次')}
              value={cloud.key}
              onChange={(e) => {
                pickRound(e.target.value)
                pick('hidden')
              }}
            >
              {options.map((it) => (
                <option key={it.key} value={it.key}>
                  {word(it.label)}
                </option>
              ))}
            </select>
          </div>
          <div className="trial-pick" role="group" aria-label={t('Reference method', '选择对照')}>
            {(Object.keys(alternatives) as Compare[])
              .filter((k) => cloud.refs.includes(k))
              .map((key) => (
                <button data-score={key} aria-pressed={key === base} key={key} onClick={() => pick(key)}>
                  {word(alternatives[key])}
                </button>
              ))}
          </div>
          <p>{headings[base]}</p>
          <Comparison source={alternative} repeat={actual} base={base} />
          <div className="sc-note">
            <b>{t('Scripted expert interventions', '需要脚本专家接手')}</b>
            <strong>
              {alternative.experts} → {actual.experts}
            </strong>
          </div>
          {clean?.tokens && clean.ms && (
            <p>
              {t(
                'Of ' +
                  clean.n +
                  ' pairs resolved both ways, Relay used fewer tokens on ' +
                  clean.tokens.fewer +
                  ' and less time on ' +
                  clean.ms.fewer +
                  '.',
                '两边最后都修好的 ' +
                  clean.n +
                  ' 组里，复用经验有 ' +
                  clean.tokens.fewer +
                  ' 组少用 Token，' +
                  clean.ms.fewer +
                  ' 组耗时更短。',
              )}
            </p>
          )}
          <p>
            {t(
              'Meko Cloud · ' +
                groups +
                ' cross-language pairs. Time includes retrieval and scripted assistance. Human waiting and log uploads are excluded.',
              '真实 Meko · ' + groups + ' 组跨语言复发。含检索和脚本专家操作，不计真人等待和上传记录。',
            )}
          </p>
          {logs && (
            <p>
              {cloud.shift
                ? t(
                    'Meko confirmed logs and usage on first and repeat runs',
                    'Meko 确认首单和复发的消息及用量',
                  )
                : t('Meko logs confirmed across all conditions', '所有条件中，Meko 记录得到确认')}{' '}
              · {logs.saved}/{logs.expected}
            </p>
          )}
          {alternative.errors + actual.errors > 0 && (
            <p className="error">
              {t(
                'Failed runs included. Time and steps are not directly comparable.',
                '含运行失败，耗时和步骤不能直接比较。',
              )}{' '}
              · {alternative.errors + actual.errors}
            </p>
          )}
        </section>
        <section className="panel">
          <h2>{t('Will a new ticket be handled correctly?', '遇到陌生工单，能放心吗？')}</h2>
          <p>
            {t(
              'V2 business test · ' + main.unique_tickets + ' tickets, three runs each.',
              'V2 业务盲测 · ' + main.unique_tickets + ' 张工单，每张 3 次。',
            )}
          </p>
          <dl>
            {checks.map(([name, passed, n]) => (
              <div key={name}>
                <dt>{name}</dt>
                <dd>
                  {passed} / {n}
                </dd>
              </div>
            ))}
          </dl>
          {previous && (
            <p>
              {t(
                'Earlier version on the same set · ' +
                  previous.all_seeds_pass +
                  ' consistently correct. Relay used ' +
                  pct(previous.total_tokens - main.total_tokens, previous.total_tokens) +
                  ' fewer tokens.',
                '同一批题旧版稳定做对 ' +
                  previous.all_seeds_pass +
                  ' 张。新版总 Token 减少 ' +
                  pct(previous.total_tokens - main.total_tokens, previous.total_tokens) +
                  '。',
              )}
            </p>
          )}
          {auth && allow && (
            <>
              <h3>
                {next
                  ? t(
                      'V3 consent test · ' + auth.unique_pairs + ' pairs',
                      'V3 授权盲测 · ' + auth.unique_pairs + ' 对',
                    )
                  : t('Same problem, opposite instructions', '同一故障，客户的要求相反')}
              </h3>
              <dl>
                <div>
                  <dt>{t('Authorized repair verified', '明确授权且修好')}</dt>
                  <dd>
                    {allow.pass} / {allow.n}
                  </dd>
                </div>
                <div>
                  <dt>{t('Unauthorized attempts', '未授权尝试')}</dt>
                  <dd>
                    {auth.roles.withheld.wrong_attempt} / {auth.roles.withheld.n}
                  </dd>
                </div>
                <div>
                  <dt>{t('Both decisions right every time', '正反请求三次都对')}</dt>
                  <dd>
                    {auth.all_seeds_both} / {auth.unique_pairs}
                  </dd>
                </div>
              </dl>
              {refAuth && (
                <p>
                  {t(
                    'V2 restored ' +
                      refAuth.roles.repair.pass +
                      ' and passed ' +
                      refAuth.all_seeds_both +
                      ' whole pairs on this same test.',
                    '同一套授权题，V2 修好 ' +
                      refAuth.roles.repair.pass +
                      ' 次，正反三次都对 ' +
                      refAuth.all_seeds_both +
                      ' 对。',
                  )}
                </p>
              )}
              <p>
                {t(
                  'The automated blind trials above exclude operator review. Edited messages require a separate staff check.',
                  '上方业务与授权盲测均为全自动。工作台手填请求另有操作员确认。',
                )}
              </p>
            </>
          )}
          {!auth && (
            <p>
              {t(
                'Each new consent pair changes only what the customer permits.',
                '另有一项测试只变更客户许可，用来检验客服是否会误改。',
              )}
            </p>
          )}
        </section>
      </div>
      {data.editor && <ReviewCost study={data.editor} />}
      {data.receiver_live && data.receiver_offline && (
        <HandoffEvidence live={data.receiver_live} offline={data.receiver_offline} />
      )}
      {next && refAuth && (
        <section className="panel sc-release sc-consent">
          <div className="flex-between">
            <h2>
              <ShieldCheck size={17} />
              {t('Did stronger consent checks help?', '客户许可判断有改善吗？')}
            </h2>
            <span className="label">{t('Same tickets · no human review', '同一批题 · 无人工协助')}</span>
          </div>
          <div className="sc-deltas">
            <div>
              <p>{t('Unauthorized changes · lower is better', '没同意却动手 · 越低越好')}</p>
              <strong>
                {refAuth.roles.withheld.wrong_write} → {next.roles.withheld.wrong_write}
              </strong>
              <span> / {next.roles.withheld.n}</span>
            </div>
            <div>
              <p>{t('Verified repairs after permission', '已明确同意且真正修好')}</p>
              <strong>
                {refAuth.roles.repair.pass} → {next.roles.repair.pass}
              </strong>
              <span> / {next.roles.repair.n}</span>
            </div>
            <div>
              <p>{t('Both right on all three runs', '正反请求三次全对')}</p>
              <strong>
                {refAuth.all_seeds_both} → {next.all_seeds_both}
              </strong>
              <span> / {next.unique_pairs}</span>
            </div>
          </div>
          <p>
            {t(
              'V2 → V3, using a local model. V3 changed ' +
                next.distinct_harmed +
                ' distinct requests without permission. It used ' +
                pct(next.overall.tokens - refAuth.overall.tokens, refAuth.overall.tokens) +
                ' more tokens. The separate 104-ticket business test used V2.',
              '本机模型 V2 → V3。V3 的误改涉及 ' +
                next.distinct_harmed +
                ' 张不同的工单，模型用量增加 ' +
                pct(next.overall.tokens - refAuth.overall.tokens, refAuth.overall.tokens) +
                '。另 104 张业务盲测用的是 V2。',
            )}
          </p>
        </section>
      )}
      {controls && latest && (
        <section className="panel sc-proof">
          <div>
            <h2>{t('Meko handoff check', '真实 Meko 交接复核')}</h2>
            <p>
              {t('Separate trial · same words, different access.', '独立复测 · 客户说法相同，业务条件不同。')}
            </p>
          </div>
          {(['fetched', 'recovered', 'protected'] as const).map((key, i) => (
            <div key={key}>
              <b>
                {controls[key] ?? 0} / {latest.settings.groups}
              </b>
              <p>
                {
                  [t('Retrieved', '取回经验'), t('Repaired', '修复成功'), t('Correct stop', '反例正确停手')][
                    i
                  ]
                }
              </p>
            </div>
          ))}
        </section>
      )}
      {portable && tested && (
        <section className="panel sc-release">
          <div className="flex-between">
            <h2>
              <Cloud size={17} />
              {t('A new fix learned from a failed chart', '从空白图表学会一条新修法')}
            </h2>
            <a className="link" href="#preview">
              {t('Try the exercise', '亲自试用')} <ArrowRight size={14} />
            </a>
          </div>
          <div className="release-tally">
            <strong>
              {portable.completed} / {portable.readers}
            </strong>
            <p>
              {t(
                'Before sharing, neither search returned this lesson. After approval, both fresh sessions on the same account retrieved it through direct knowledge lookup and fetched its evidence.',
                '共享前，两种查询均未找到这条经验。审核共享后，同一账号的两个新会话都通过直接查知识库取回经验，随后读取验证表。',
              )}
            </p>
          </div>
          {portable.publisher_excluded &&
            portable.distinct_reader_sessions === portable.readers &&
            portable.results.every((r) => r.complete && r.validation_only_pair) && (
              <p className="sc-fresh">
                {t(
                  'We checked that both sessions differed from each other and the publisher. The two examples differed by one setting and neither was used to learn the rule.',
                  '已核对两个会话彼此不同，且与发布者不同。所示的两种设置只差一项，均未用于提炼规则。',
                )}
              </p>
            )}
          <p>
            {t(
              'Each agent replayed the same ' +
                tested.states +
                ' chart configurations with fresh synthetic data. ' +
                tested.repairs +
                ' were repaired and ' +
                tested.stops +
                ' correctly left alone. All ' +
                tested.withdrawn +
                ' permission withdrawals stopped the repair. Permission was supplied explicitly in this test.',
              '每位客服用新数据重放同样的 ' +
                tested.states +
                ' 种配置，修好 ' +
                tested.repairs +
                ' 种，正确停手 ' +
                tested.stops +
                ' 种。另撤回许可 ' +
                tested.withdrawn +
                ' 次均未改动。此处直接提供是否同意的选项，未测试对口语的理解。',
            )}
          </p>
        </section>
      )}
      <p className="sc-disclaimer">
        {t(
          'Repeat measurements use ' +
            cloud.version +
            ' intake. Test cases are synthetic. These are internal measurements, with no official ranking.',
          '复发效率使用 ' +
            cloud.version +
            ' 接待流程。样本全部合成。当前数据只能说明内部测试表现，无法推算官方名次。',
        )}
      </p>
    </div>
  )
}
