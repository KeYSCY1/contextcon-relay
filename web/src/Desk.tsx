import { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpenCheck,
  Check,
  CheckCheck,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  CircleDashed,
  FileSearch,
  FlaskConical,
  Inbox,
  ListFilter,
  ListTree,
  LoaderCircle,
  MessageSquare,
  Pencil,
  Play,
  RefreshCw,
  Search,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  X,
} from 'lucide-react'
import {
  api,
  changes,
  duration,
  lessonNames,
  modeNames,
  tokens,
  useText,
  type Config,
  type Key,
  type Menu,
  type Mode,
  type Result,
  type Story,
} from './data'
import { Status, TraceDialog, Trail } from './Trace'
import { Proof } from './Proof'
import { Dialog } from './Dialog'

type Props = {
  menu: Menu
  config: Config
  busy: boolean
  onBusy: (busy: boolean) => void
  hidden: Key[]
  setHidden: (v: Key[]) => void
  jump: { id: string } | null
  onSettings: () => void
  onBudget: (n: number) => void
  lab: (k: Key) => void
}

const initials = (name: string) =>
  name
    .split(' ')
    .map((s) => s[0])
    .join('')
const faces = ['pear', 'lilac', 'sand', 'sky', 'rose', 'stone', 'peach', 'lavender', 'mint', 'blue']
function Queue({
  menu,
  current,
  choose,
  states,
  busy,
}: {
  menu: Menu
  current: Story
  choose: (s: Story) => void
  states: Record<string, string>
  busy: boolean
}) {
  const { word, t } = useText()
  const [filter, setFilter] = useState('')
  const [show, setShow] = useState('all')
  const stories = menu.stories.filter(
    (s) =>
      [s.id, s.name, s.org, ...s.title, ...s.message]
        .join(' ')
        .toLowerCase()
        .includes(filter.toLowerCase().trim()) &&
      (show === 'all' || (show === 'tested' ? !!states[s.id] : !states[s.id])),
  )
  return (
    <aside className="queue" aria-label={t('Ticket list', '工单列表')}>
      <div className="que-title">
        <h2>{t('Tickets', '工单')}</h2>
        <span className="count">{stories.length}</span>
        <label className="filter">
          <ListFilter size={15} />
          {show === 'all' ? t('All', '全部') : show === 'tested' ? t('Tested', '已测试') : t('New', '未测试')}
          <ChevronDown size={12} />
          <select
            aria-label={t('Filter tickets', '筛选工单')}
            value={show}
            onChange={(e) => setShow(e.target.value)}
          >
            <option value="all">{t('All', '全部')}</option>
            <option value="new">{t('New', '未测试')}</option>
            <option value="tested">{t('Tested', '已测试')}</option>
          </select>
        </label>
      </div>
      <label className="search">
        <Search size={16} />
        <input
          placeholder={t('Search tickets', '搜索工单')}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        {filter && (
          <button aria-label="Clear" onClick={() => setFilter('')}>
            <X size={14} />
          </button>
        )}
      </label>
      <div className="que-items">
        {stories.map((s) => (
          <button
            key={s.id}
            className={'ticket ' + (s.id === current.id ? 'chosen' : '')}
            aria-pressed={s.id === current.id}
            disabled={busy}
            onClick={() => choose(s)}
          >
            <div className={'avatar ' + faces[menu.stories.indexOf(s)]}>{initials(s.name)}</div>
            <div className="ticket-body">
              <div className="flex-between">
                <b>{s.name}</b>
                <small>
                  {states[s.id] && <CheckCheck size={13} />} {s.id}
                </small>
              </div>
              <div>{word(s.title)}</div>
              <p>{s.org}</p>
            </div>
          </button>
        ))}
        {!stories.length && (
          <div className="empty-queue">
            <FileSearch />
            {t('No matching tickets', '未找到匹配工单')}
            <button
              className="link"
              onClick={() => {
                setFilter('')
                setShow('all')
              }}
            >
              {t('Clear filters', '清空筛选')}
            </button>
          </div>
        )}
      </div>
      <div className="queue-tail">
        <FlaskConical size={14} />
        {t('Synthetic tickets only', '本工作台仅使用合成工单')}
      </div>
    </aside>
  )
}

function Compare({ a, b, close }: { a: Result; b: Result; close: () => void }) {
  const { t, word } = useText()
  const diff = a.trace.findIndex(
    (r, i) =>
      r.action !== b.trace[i]?.action || JSON.stringify(r.detail) !== JSON.stringify(b.trace[i]?.detail),
  )
  return (
    <Dialog title={t('Same ticket, different context', '同一张工单，不同经验')} close={close} wide>
      <p className="subtle">
        {t(
          'Each run starts with a fresh copy of the workspace. The control masks all procedures and reads the standard evidence first.',
          '每次都从相同初始状态开始。对照组隐藏全部经验，按标准流程读取证据。',
        )}
      </p>
      <div className="compare-grid">
        {[a, b].map((r, i) => (
          <div key={i}>
            <div className="label">{word(modeNames[r.mode])}</div>
            <Status status={r.status} />
            <b>
              {duration(r.metrics.ms)} · {tokens(r.metrics)} Tokens
            </b>
            <p>
              {r.metrics.steps} {t('tool steps', '个工具步骤')} · {r.metrics.calls}{' '}
              {t('model calls', '次模型调用')}
            </p>
            {r.trace.map((e, n) => (
              <div key={n} className={'compare-step ' + (n === diff ? 'different' : '')}>
                <span>{String(n + 1).padStart(2, '0')}</span>
                {e.action}
                {e.action === 'search' && ' (' + e.detail.matches.length + ')'}
              </div>
            ))}
          </div>
        ))}
      </div>
      <p className="notice">
        {t(
          'The highlighted row is the first observed difference. This is an interactive comparison of two runs, not the paired benchmark.',
          '高亮处是两次运行首次出现差异的步骤。此处是手动对照，不计入正式配对统计。',
        )}
      </p>
    </Dialog>
  )
}

export function Desk({
  menu,
  config,
  busy,
  onBusy,
  hidden,
  setHidden,
  jump,
  onSettings,
  onBudget,
  lab,
}: Props) {
  const { lang, t, word } = useText()
  const [ticket, setTicket] = useState(menu.stories[0])
  const [change, setChange] = useState('original'),
    [mode, setMode] = useState<Mode>('guarded')
  const [text, setText] = useState(''),
    [editing, setEditing] = useState(false),
    [draft, setDraft] = useState('')
  const [r, setResult] = useState<Result | null>(menu.example)
  const [error, setError] = useState(''),
    [trace, setTrace] = useState(false)
  const [comparison, setComparison] = useState<Result | null>(null),
    [testing, setTesting] = useState(false)
  const [states, setStates] = useState<Record<string, string>>({})
  const [showQueue, setShowQueue] = useState(false)
  const view = useRef<HTMLDivElement>(null)
  const message = text || word(ticket.message)
  const choose = (s: Story) => {
    setTicket(s)
    setChange('original')
    setText('')
    setResult(null)
    setError('')
    setEditing(false)
    setShowQueue(false)
    setComparison(null)
    if (view.current) view.current.scrollTop = 0
  }
  useEffect(() => {
    if (jump) {
      const s = menu.stories.find((x) => x.id === jump.id)
      if (s) {
        choose(s)
        setMode('guarded')
      }
    }
  }, [jump])
  const prevLang = useRef(lang)
  useEffect(() => {
    if (prevLang.current !== lang && r && !r.recorded_at && !text) {
      setResult(null)
      setComparison(null)
    }
    prevLang.current = lang
  }, [lang])
  const live = config.backend === 'meko' && mode !== 'baseline'
  const disabled = busy || (live && !!text)
  const expired = error === 'review_expired_or_changed'
  const run = async (compare = false, confirm?: string, reply?: string) => {
    if (disabled || expired) return
    if (reply !== undefined) {
      if (live || !reply || !r?.followup || !text || compare || confirm) return
      setText(reply)
      setEditing(false)
      setResult(null)
      setComparison(null)
    }
    onBusy(true)
    setError('')
    setTesting(compare)
    const using: Mode = compare ? 'baseline' : mode
    const target = using === 'baseline' ? 'local' : config.backend
    try {
      const data = await api<Result>('run', {
        id: ticket.id,
        lang,
        text: reply ?? text,
        change,
        mode: using,
        omit: hidden,
        backend: target,
        model: config.model,
        broad: config.broad,
        confirm,
      })
      if (compare) setComparison(data)
      else {
        setResult(data)
        setStates((prev) => ({ ...prev, [ticket.id]: data.status }))
      }
      if (target === 'meko' && data.remaining !== undefined) onBudget(data.remaining)
    } catch (e) {
      const failure = e instanceof Error ? e.message : 'unavailable'
      if (failure === 'review_expired_or_changed') {
        setResult(null)
        setComparison(null)
        setDraft('')
        setEditing(true)
      }
      setError(failure)
      if (target === 'meko')
        api<Menu>('desk')
          .then((m) => onBudget(m.source.remaining))
          .catch(() => {})
    } finally {
      onBusy(false)
      setTesting(false)
    }
  }
  const next = menu.stories[(menu.stories.indexOf(ticket) + 1) % menu.stories.length]

  const label = busy
    ? testing
      ? t('Comparing…', '正在对比…')
      : t('Running…', '处理中…')
    : r
      ? t('Run again', '重新运行')
      : t('Run ticket', '运行工单')
  const clear = () => {
    setResult(null)
    setError('')
    setComparison(null)
  }
  const cancelReview = async () => {
    if (busy || !r?.run_id) return
    onBusy(true)
    try {
      await api('cancel', { confirm: r.run_id })
      clear()
      return true
    } catch {
      setError(
        t(
          'Could not confirm cancellation. The review expires after five minutes.',
          '未能核对取消结果。原确认将于五分钟后失效。',
        ),
      )
    } finally {
      onBusy(false)
    }
  }
  const canCompare =
    !!r && !text && !r.recorded_at && r.mode !== 'baseline' && !!r.metrics.calls === config.model
  return (
    <div className={'desk-grid ' + (showQueue ? 'show-queue' : '')}>
      {showQueue && (
        <button className="queue-shade" aria-label="Close list" onClick={() => setShowQueue(false)} />
      )}
      <Queue current={ticket} menu={menu} choose={choose} states={states} busy={busy} />
      <div className="work-area" ref={view}>
        <div className="workspace">
          <div className="work-head">
            <button className="mobile-list link" onClick={() => setShowQueue(true)}>
              <Inbox size={17} />
              {t('Tickets', '工单')}
            </button>
            <span className="crumb">
              {t('Ticket', '工单')} {ticket.id}
            </span>
            <ChevronRight size={13} />
            <span>{ticket.org}</span>
            <div className="head-end">
              {r ? (
                <Status status={r.status} />
              ) : (
                <span className="status neutral">
                  <CircleDashed size={13} />
                  {t('Ready to run', '待运行')}
                </span>
              )}
            </div>
          </div>
          <h1>{word(ticket.title)}</h1>
          <div className="message">
            <div className={'avatar ' + faces[menu.stories.indexOf(ticket)]}>{initials(ticket.name)}</div>
            <div>
              <div className="message-name">
                <b>{ticket.name}</b>
                <small>{t('Customer', '客户')}</small>
                <button
                  disabled={busy}
                  className="icon"
                  title={t('Edit message', '编辑工单内容')}
                  aria-label={t('Edit message', '编辑工单内容')}
                  onClick={async () => {
                    if (r?.proposal && !(await cancelReview())) return
                    setDraft(expired ? '' : message)
                    setEditing(!editing)
                  }}
                >
                  {editing ? <X size={15} /> : <Pencil size={14} />}
                </button>
              </div>
              {editing ? (
                <div className="editor">
                  <textarea
                    aria-label={t('Customer message', '客户消息')}
                    autoFocus
                    value={draft}
                    maxLength={600}
                    onChange={(e) => setDraft(e.target.value)}
                  />
                  <p>
                    {t(
                      r?.followup
                        ? 'Check the reply before using it. Changes still need separate confirmation.'
                        : 'Use fictional details. Edited tickets stay local.',
                      r?.followup
                        ? '先核对回信。检查后仍需单独确认，才能执行变更。'
                        : '请使用虚构信息。自定义工单只在本机运行。',
                    )}
                  </p>
                  <div className="button-row">
                    <button
                      className="link"
                      onClick={() => {
                        clear()
                        setText('')
                        setEditing(false)
                      }}
                    >
                      {t('Use original', '恢复原文')}
                    </button>
                    <button
                      className="outline"
                      disabled={!draft.trim()}
                      onClick={() => {
                        clear()
                        setText(draft.trim())
                        setEditing(false)
                      }}
                    >
                      <Check size={14} />
                      {t('Use message', '使用这段话')}
                    </button>
                    {r?.followup && text && !live && (
                      <button
                        className="primary check-reply"
                        disabled={busy || !draft.trim()}
                        onClick={() => run(false, undefined, draft.trim())}
                      >
                        <FileSearch size={15} />
                        {t('Use & check reply', '使用并检查回信')}
                      </button>
                    )}
                  </div>
                </div>
              ) : (
                <p>{message}</p>
              )}
            </div>
          </div>
          <div className="execution">
            <div className="exec-left">
              <label className="select-field">
                <BookOpenCheck size={15} />
                <span>{word(modeNames[mode])}</span>
                <ChevronDown size={13} />
                <select
                  aria-label={t('Policy', '处理策略')}
                  value={mode}
                  disabled={busy}
                  onChange={(e) => {
                    setMode(e.target.value as Mode)
                    clear()
                  }}
                >
                  {(Object.keys(modeNames) as Mode[]).map((m) => (
                    <option value={m} key={m} disabled={m === 'compact' && !config.model}>
                      {word(modeNames[m])}
                    </option>
                  ))}
                </select>
              </label>
              <button className="inline-config" disabled={busy} onClick={onSettings}>
                <Settings2 size={14} />
                {config.model ? (text ? 'Qwen · V3' : 'Qwen · V2') : t('Rules', '规则')}
              </button>
            </div>
            <button className="primary run" onClick={() => run()} disabled={disabled || editing || expired}>
              {busy ? (
                <LoaderCircle className="spin" size={16} />
              ) : r ? (
                <RefreshCw size={15} />
              ) : (
                <Play size={15} fill="currentColor" />
              )}
              {label}
            </button>
          </div>
          {text && !live && (
            <div className="notice review-notice">
              {config.model
                ? t(
                    'V3 checks what the customer asked for. You review any proposed change separately.',
                    'V3 判断客户这次是否同意操作。动手前还要由你确认。',
                  )
                : t(
                    'Rules only. You review proposed changes before they run.',
                    '当前使用规则判断。执行前还要由你确认。',
                  )}
            </div>
          )}
          {live && (
            <div className="notice">
              {text
                ? t(
                    'Edited text stays local. Choose a snapshot or local examples.',
                    '编辑过的内容仅在本地运行。请切换到快照或本地示例。',
                  )
                : t(
                    'Live run uses Meko search and saves a sanitized trace.',
                    '在线运行将查询 Meko 并记录脱敏轨迹。',
                  )}
            </div>
          )}
          {!!hidden.length && mode !== 'baseline' && (
            <div className="notice flex-between">
              {t('Hidden in new runs', '下次运行将隐藏')} ·{' '}
              {hidden.map((k) => word(lessonNames[k])).join(', ')}
              <button className="link" onClick={() => setHidden([])}>
                {t('Restore', '恢复')}
              </button>
            </div>
          )}
          {expired ? (
            <div role="alert" className="error review-expired">
              <CircleAlert size={16} />
              <div>
                <b>{t('That review is no longer valid', '旧确认已失效')}</b>
                <p>
                  {t(
                    'The message or settings changed, or the review expired. No change was made here. Check the latest customer reply before starting a new review.',
                    '客户有新消息、设置已改变，或已超过五分钟。本次未执行。请先核对客户最新答复，再重新发起审核。',
                  )}
                </p>
              </div>
            </div>
          ) : (
            error && (
              <div role="alert" className="error">
                <CircleAlert size={16} />
                <div>
                  <b>{t('This run could not finish', '这次运行未完成')}</b>
                  <p>
                    {error} ·{' '}
                    {t(
                      'Check your run settings. No local substitution was made.',
                      '请检查运行设置。系统没有自动切换数据源。',
                    )}
                  </p>
                </div>
                <button className="link" onClick={onSettings}>
                  {t('Settings', '设置')}
                </button>
              </div>
            )
          )}
          {busy && !testing ? (
            <div className="processing">
              <LoaderCircle size={24} className="spin" />
              <b>
                {live
                  ? t('Waiting for Meko and local checks', '正在查询 Meko 并核对本地证据')
                  : t('Checking the request and available evidence', '正在核对请求和业务证据')}
              </b>
              <span>
                {t('Each run starts from the original account state.', '每次都会从工单的原始账号状态开始。')}
              </span>
            </div>
          ) : r ? (
            <Proof r={r} full={() => setTrace(true)} />
          ) : (
            <div className="ready">
              <div className="ready-icons">
                <span>
                  <MessageSquare />
                </span>
                <i />
                <span>
                  <BookOpenCheck />
                </span>
                <i />
                <span>
                  <ShieldCheck />
                </span>
              </div>
              <h2>{t('Can a previous fix help here?', '这次能复用以前的经验吗？')}</h2>
              <p>
                {t(
                  'Run the ticket to inspect the current account, check a suggested fix and verify what the customer can actually do.',
                  '运行工单，检查当前账号状态，判断旧经验能否使用，再复测客户的实际操作。',
                )}
              </p>
            </div>
          )}
          {r?.followup && text && !busy && !editing && !error && (
            <div className="operator-confirm customer-reply">
              <div>
                <b>
                  {r.followup.topic === 'digest'
                    ? t('May I resume the original schedule?', '可以恢复原定的日报吗？')
                    : t('May I refresh your export access?', '可以刷新您的导出权限吗？')}
                </b>
                <p>
                  {t(
                    'Simulate a new customer reply. Check the wording before using it. No action is taken until a separate review.',
                    '模拟下一条客户来信。先检查文字，使用后还要另行确认才能操作。',
                  )}
                </p>
              </div>
              <div className="button-row">
                {(['decline', 'approve'] as const).map((side) => (
                  <button
                    className="outline"
                    key={side}
                    onClick={() => {
                      setDraft(r.followup![side])
                      setEditing(true)
                    }}
                  >
                    {side === 'decline'
                      ? t('Customer declines', '客户暂不授权')
                      : t('Customer agrees', '客户同意')}
                  </button>
                ))}
              </div>
            </div>
          )}
          {r?.proposal && text && !busy && !editing && !error && (
            <div className="operator-confirm">
              <div>
                <b>
                  {r.proposal === 'resync'
                    ? t(
                        'Refresh export access for ' + ticket.org + '?',
                        '刷新 ' + ticket.org + ' 的导出权限？',
                      )
                    : t(
                        'Resume the existing schedule for ' + ticket.org + '?',
                        '恢复 ' + ticket.org + ' 的原定投递？',
                      )}
                </b>
                <p>
                  {r.proposal === 'resync'
                    ? t(
                        'This will refresh the access cache and test one CSV download. The subscription will stay unchanged.',
                        '仅刷新权限缓存，并用当前客户身份测试一次 CSV 下载。不会更改套餐。',
                      )
                    : t(
                        'This will resume the same recipient list at the original time. Delivery stays inside this simulation.',
                        '仅恢复原收件人和原定时间。邮件只进入模拟发件箱。',
                      )}
                </p>
                <small>
                  {t(
                    'Nothing has changed. A new message for this ticket replaces this review. It expires in 5 minutes.',
                    '尚未操作。此工单一旦收到新消息，旧确认就会失效。最长有效期为 5 分钟。',
                  )}
                </small>
              </div>
              <div className="button-row">
                <button className="link" onClick={cancelReview}>
                  {t('Cancel', '取消')}
                </button>
                <button
                  className="primary"
                  disabled={disabled || !r.run_id}
                  onClick={() => run(false, r.run_id)}
                >
                  <Check size={16} />
                  {t('Confirm & recheck', '确认并再次核实')}
                </button>
              </div>
            </div>
          )}
          <div className="try-next">
            <div className="try-top">
              <span>
                <SlidersHorizontal size={15} />
                {t('Test a variation', '改变一个条件')}
              </span>
              {ticket.id === 'P01' && (
                <label className="select-field small">
                  <span>{word(changes[change])}</span>
                  <ChevronDown size={14} />
                  <select
                    disabled={busy}
                    aria-label={t('Scenario', '测试条件')}
                    value={change}
                    onChange={(e) => {
                      setChange(e.target.value)
                      clear()
                    }}
                  >
                    {Object.entries(changes).map(([id, s]) => (
                      <option key={id} value={id}>
                        {word(s)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <div className="next-links">
              <button disabled={busy} className="link" onClick={() => choose(next)}>
                {ticket.id === 'P01'
                  ? t('Same message, different plan', '相同问题，换个套餐')
                  : t('Next ticket', '下一张工单')}{' '}
                · {next.id}
                <ArrowRight size={15} />
              </button>
              {canCompare && (
                <button className="link secondary" disabled={busy} onClick={() => run(true)}>
                  {t('Compare without memory', '对照无记忆方案')}
                </button>
              )}
              {r?.recorded_at && (
                <button className="link secondary" onClick={() => setTrace(true)}>
                  {t('Inspect recording', '查看回放证据')}
                  <ArrowUpRight size={13} />
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
      <aside className="rail" aria-label={t('Case evidence', '本单依据')}>
        {(r && !busy) || (r && testing) ? (
          <Trail result={r} lessons={menu.lessons} lab={lab} full={() => setTrace(true)} />
        ) : (
          <>
            <section className="memory-block">
              <div className="rail-head">
                <BookOpenCheck size={18} />
                <h2>{t('Team memory', '团队记忆')}</h2>
                <span className="count">{menu.lessons.length - hidden.length}</span>
              </div>
              <p className="subtle">
                {t('Available procedures · not yet matched', '可用经验 · 尚未执行检索')}
              </p>
              {menu.lessons.map((l) => (
                <button
                  className={'mini-lesson ' + (hidden.includes(l.id) ? 'dim' : '')}
                  key={l.id}
                  onClick={() => lab(l.id)}
                >
                  <span>
                    <BookOpenCheck size={15} />
                  </span>
                  {word(lessonNames[l.id])}
                  <ChevronRight size={15} />
                </button>
              ))}
            </section>
            <section className="path">
              <div className="rail-head">
                <ListTree size={17} />
                <h2>{t('Decision path', '决策过程')}</h2>
              </div>
              <p className="subtle">
                {t(
                  'Evidence and action receipts will appear here after the run.',
                  '运行后可在这里查看证据和操作回执。',
                )}
              </p>
            </section>
          </>
        )}
      </aside>
      {trace && r && <TraceDialog result={r} close={() => setTrace(false)} />}
      {comparison && r && <Compare a={r} b={comparison} close={() => setComparison(null)} />}
    </div>
  )
}
