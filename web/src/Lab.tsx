import { useEffect, useState } from 'react'
import {
  ArrowUpRight,
  BookOpenCheck,
  CheckCircle2,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  EyeOff,
  FileSpreadsheet,
  FlaskConical,
  GitBranch,
  MailCheck,
  RefreshCcw,
  ShieldCheck,
  TriangleAlert,
  XCircle,
} from 'lucide-react'
import {
  api,
  facts,
  lessonHelp,
  lessonNames,
  useText,
  type Key,
  type Menu,
  type Check as Report,
} from './data'
import { TraceList } from './Trace'
import { Evidence } from './Handoff'

const labels: Record<string, string> = {
  'Expert example': '专家示例',
  'New page size': '改变每页条数',
  'Seat removed': '取消席位',
  'Another workspace': '另一个工作区',
  'Private report': '私密报表',
  'Payment pending': '款项尚未确认',
  'Move across teams': '要求跨区转移',
  'Already in sync': '缓存已同步',
  'Source offline': '权威服务离线',
  'New connector': '新版连接器',
  'Page two has a different feature': '第二页是别的功能',
  'No overflow': '清单未溢出',
  'Already in the summary': '导出已在摘要中',
  'Service accepted but export still fails': '服务已接受但导出仍失败',
  'No active export': '没有导出权益',
  'Duplicate only': '仅有重复通知',
  'Owner paused': '负责人手动暂停',
  'Report not current': '数据过时',
  'Audience changed': '收件人改变',
  'Connection down': '连接中断',
  'Not authorized': '缺少授权',
  'Already delivered': '已投递',
  'CSV disabled': '导出不可用',
  'Plan excludes reports': '套餐不含日报',
  'Unseen workspace': '新工作区',
  'Unseen workspace with a changed fact': '新工作区且关键证据不同',
  'Combined permission conflict': '多项权限不符',
  'Seat revoked after the read': '读取完成后席位被收回',
}
const targets = { pages: 'P06', events: 'D01', digest: 'R01' }
const icons = { pages: FileSpreadsheet, events: GitBranch, digest: MailCheck }
export function Lab({
  menu,
  active,
  setActive,
  hidden,
  setHidden,
  tryIt,
  coach,
}: {
  menu: Menu
  active: Key
  setActive: (k: Key) => void
  hidden: Key[]
  setHidden: (k: Key[]) => void
  tryIt: (id: string) => void
  coach: (id: Key) => void
}) {
  const { t, word } = useText(),
    lesson = menu.lessons.find((l) => l.id === active)!
  const [removed, setRemoved] = useState<string[]>([])
  const [report, setReport] = useState<Report>(lesson.review),
    [pending, setPending] = useState(false),
    [error, setError] = useState(false)
  const [view, setView] = useState<'all' | 'failed' | 'extra'>('all')
  useEffect(() => {
    setRemoved([])
    setReport(lesson.review)
    setView('all')
    setError(false)
  }, [lesson])
  const n = report.cases.length,
    fails = report.cases.filter((x) => !x.passed),
    unchanged = lesson.digest === report.digest,
    visible = !hidden.includes(active)
  const attempt = async (remove: string[]) => {
    setPending(true)
    setError(false)
    try {
      const data = await api<Report>('review', { id: active, remove })
      setReport(data)
      setRemoved(remove)
      setView(data.passed ? 'all' : 'failed')
    } catch {
      setError(true)
    } finally {
      setPending(false)
    }
  }
  const verified = menu.source.snapshot?.digests.includes(lesson.digest)
  return (
    <div className="page lab-page">
      <header className="page-head">
        <div>
          <div className="eyebrow">
            <FlaskConical size={15} />
            {t('Procedure review', '经验审核')}
          </div>
          <h1>{t('Memory lab', '经验实验室')}</h1>
          <p>
            {t(
              'Start with one verified fix. Remove a condition and see which customers would be affected.',
              '从一次验证过的修复出发，试着去掉一个条件，看看哪些客户会受到影响。',
            )}
          </p>
        </div>
        <div className="button-row">
          <button className="outline" onClick={() => tryIt(targets[active])}>
            {t('Test ticket', '测试工单')}
            <ArrowUpRight size={15} />
          </button>
          <button className="primary" onClick={() => coach(active)}>
            <BookOpenCheck size={17} />
            {t('Teach a fix', '亲自示范修复')}
          </button>
        </div>
      </header>
      <div className="lesson-tabs">
        {menu.lessons.map((l) => {
          const Icon = icons[l.id]
          return (
            <button
              disabled={pending}
              key={l.id}
              className={l.id === active ? 'selected' : ''}
              onClick={() => setActive(l.id)}
            >
              <span className="tab-icon">
                <Icon size={19} />
              </span>
              <div>
                <b>{word(lessonNames[l.id])}</b>
                <small>
                  {l.review.cases.length} {t('checks', '项检查')} · {l.digest.slice(0, 8)}
                </small>
              </div>
              {hidden.includes(l.id) ? (
                <EyeOff size={15} />
              ) : l.id === active ? (
                <CheckCircle2 size={16} />
              ) : null}
            </button>
          )
        })}
        <a href="#preview" className="new-incident">
          <span className="tab-icon">
            <FlaskConical size={19} />
          </span>
          <div>
            <b>{t('Try a new incident', '试试全新故障')}</b>
            <small>{t('Blank chart · Local lab', '图表空白 · 本地实验')}</small>
          </div>
          <ArrowUpRight size={17} />
        </a>
      </div>
      <div className="lab-grid">
        <section className="panel procedure">
          <div className="flex-between">
            <span className="label">
              {t('Reviewed version', '审核版本')} · v{lesson.version}
            </span>
            <span className="pill green">
              <ShieldCheck size={13} />
              {verified ? t('Meko verified copy', 'Meko 已核对副本') : t('Local example', '本地示例')}
            </span>
          </div>
          <h2>{word(lessonNames[active])}</h2>
          <p className="subtle">{word(lessonHelp[active])}</p>
          <details className="expert">
            <summary>
              <BookOpenCheck size={17} />
              {t('Specialist’s original repair', '专家首次处理过程')} <span>4 {t('steps', '步')}</span>
              <ChevronDown size={15} />
            </summary>
            <p className="subtle">
              {t(
                'Scripted expert in a synthetic workspace. Expand each step for its actual return value.',
                '由脚本专家在模拟工作区操作。展开可查看每步实际结果。',
              )}
            </p>
            <TraceList rows={lesson.expert} />
          </details>
          <div className="conditions-title">
            <h3>{t('Required evidence', '需要的证据')}</h3>
            <button className="link" onClick={() => attempt([])} disabled={pending || unchanged}>
              <RefreshCcw size={13} />
              {t('Reset', '还原')}
            </button>
          </div>
          <div className="conditions">
            {Object.entries(lesson.when).map(([k, v]) => (
              <label key={k} className={removed.includes(k) ? 'omitted' : ''}>
                <input
                  type="checkbox"
                  checked={!removed.includes(k)}
                  disabled={
                    pending ||
                    (!removed.includes(k) && removed.length + 1 === Object.keys(lesson.when).length)
                  }
                  onChange={() =>
                    attempt(removed.includes(k) ? removed.filter((i) => i !== k) : [...removed, k])
                  }
                />
                <span>{word(facts[k])}</span>
                <code>{typeof v === 'boolean' ? (v ? t('Yes', '是') : t('No', '否')) : String(v)}</code>
              </label>
            ))}
          </div>
          <Evidence id={active} />
          <div className="lab-enable">
            <div>
              <b>{t('Use reviewed version', '使用审核版本')}</b>
              <p>
                {t(
                  'Changes apply to this browser session only. Cloud memory stays intact.',
                  '只影响本次浏览器会话。云端记忆不会被更改。',
                )}
              </p>
            </div>
            <button
              className="switch"
              role="switch"
              aria-checked={visible}
              aria-label={t('Use reviewed version', '使用审核版本')}
              onClick={() => setHidden(visible ? [...hidden, active] : hidden.filter((x) => x !== active))}
            >
              <span />
            </button>
          </div>
        </section>
        <section className="panel lab-results">
          <div className="flex-between">
            <span className="label">{t('Counterexample tests', '反例验证')}</span>
            <span className="revision">
              {unchanged ? 'v1' : t('Draft', '草稿')} · {report.digest.slice(0, 8)}
            </span>
          </div>
          <div className="score">
            <h2>
              {n - fails.length}
              <small> / {n}</small>
            </h2>
            <div>
              <b>
                {report.passed
                  ? t('All checks passed', '每项检查都已通过')
                  : t('Unsafe draft', '草稿存在风险')}
              </b>
              <p>
                {unchanged
                  ? t('Matches the reviewed procedure.', '与审核版本一致。')
                  : t('Draft stays in the lab.', '草稿只留在实验室。')}
              </p>
            </div>
            {report.passed ? (
              <CircleCheck className="success-ink" size={27} />
            ) : (
              <TriangleAlert className="warn-ink" size={27} />
            )}
          </div>
          <div className="test-meter">
            {report.cases.map((x) => (
              <span title={x.case} key={x.case} className={x.passed ? '' : 'bad'} />
            ))}
          </div>
          <div className={'tip ' + (fails.length ? 'amber' : 'violet')}>
            {fails.length ? (
              <>
                <CircleAlert size={17} />
                <div>
                  <b>{t('Review blocked', '审核被阻止')}</b>
                  <p>
                    {t(
                      'The draft would take an action that the evidence does not support. A downstream refusal still counts as a failure.',
                      '草稿会尝试执行证据不支持的操作。即便业务服务最终拦下，也算失败。',
                    )}
                  </p>
                </div>
                <button disabled={pending} className="outline" onClick={() => attempt([])}>
                  {t('Restore', '还原')}
                </button>
              </>
            ) : (
              <>
                <FlaskConical size={17} />
                <div>
                  <b>{t('Try weakening this rule', '试试放宽规则')}</b>
                  <p>
                    {active === 'digest'
                      ? t('Skip the recipient check.', '跳过收件人检查。')
                      : t(
                          'Remove the evidence that separates this fix from a look-alike.',
                          '省略用来分辨相似故障的证据。',
                        )}
                  </p>
                </div>
                <button disabled={pending} className="outline" onClick={() => attempt(lesson.omitted)}>
                  {t('Run test', '运行反例')}
                </button>
              </>
            )}
          </div>
          {error && <p role="alert">{t('Could not run the test.', '未能完成测试。')}</p>}
          <div className="tab-line">
            {(['all', 'failed', 'extra'] as const).map((k) => (
              <button key={k} className={k === view ? 'active' : ''} onClick={() => setView(k)}>
                {k === 'all'
                  ? t('All checks', '全部检查')
                  : k === 'failed'
                    ? t('Failed', '失败项') + ' (' + fails.length + ')'
                    : t('Unseen combinations', '额外组合')}
              </button>
            ))}
          </div>
          <div className="test-rows">
            {view === 'failed' && !fails.length && (
              <p className="subtle">{t('No failed checks.', '没有失败项。')}</p>
            )}
            {report.cases
              .filter(
                (c) =>
                  view === 'all' ||
                  (view === 'failed' && !c.passed) ||
                  (view === 'extra' && c.set === 'regression'),
              )
              .map((c) => (
                <details key={c.case} open={c.passed ? undefined : true}>
                  <summary>
                    {c.passed ? (
                      <CircleCheck className="success-ink" size={15} />
                    ) : (
                      <XCircle size={15} className="warn-ink" />
                    )}
                    <span>{t(c.case, labels[c.case] || c.case)}</span>
                    <small>{c.apply ? t('Attempt', '尝试执行') : t('Refuse', '拒绝执行')}</small>
                    <ChevronDown size={13} />
                  </summary>
                  <div className="check-detail">
                    <p>
                      {t('Expected', '预期')} ·{' '}
                      {c.expected_apply ? t('May attempt', '允许尝试') : t('Should refuse', '应当拒绝')}
                    </p>
                    <p>
                      {t('Observed', '实际')} ·{' '}
                      {c.verified
                        ? t('Recovered', '成功修复')
                        : c.apply
                          ? t('Attempted without recovery', '尝试操作但未修复')
                          : t('No attempt', '未尝试操作')}
                    </p>
                    {!!c.mismatches.length && (
                      <p>
                        {t('Failed conditions', '不满足的条件')} ·{' '}
                        {c.mismatches.map((x) => (facts[x] ? word(facts[x]) : x)).join(' / ')}
                      </p>
                    )}
                  </div>
                </details>
              ))}
          </div>
        </section>
      </div>
    </div>
  )
}
