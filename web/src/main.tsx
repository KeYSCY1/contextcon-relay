import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  BookOpenCheck,
  ChartNoAxesColumn,
  Check,
  ChevronDown,
  CircleAlert,
  Cloud,
  Database,
  History,
  Inbox,
  Languages,
  Laptop,
  LoaderCircle,
  Settings2,
} from 'lucide-react'
import {
  api,
  backendNames,
  date,
  LanguageContext,
  useText,
  type Backend,
  type Config,
  type Key,
  type Lang,
  type Menu,
  type View,
} from './data'
import { Desk } from './Desk'
import { Lab } from './Lab'
import { Handoff } from './Handoff'
import { Preview } from './Preview'
import { Scorecard } from './Scorecard'
import './experiment.css'
import { Bench, HistoryPage } from './Reports'
import './style.css'

import { Dialog } from './Dialog'

function Preferences({
  menu,
  config,
  onSet,
  close,
}: {
  menu: Menu
  config: Config
  onSet: (c: Config) => void
  close: () => void
}) {
  const { lang, t, word } = useText(),
    [draft, setDraft] = useState(config)
  const { source } = menu
  const cards: [Backend, typeof Database, string, boolean][] = [
    [
      'snapshot',
      Database,
      source.snapshot
        ? t('Offline copy of approved Meko procedures, synced ', '已审核经验的本地副本，同步于 ') +
          date(source.snapshot.synced, lang)
        : t('No verified snapshot.', '还没有经过验证的快照。'),
      !!source.snapshot,
    ],
    [
      'meko',
      Cloud,
      source.live
        ? t(
            'Live search and trace storage for preset cases. Runs left in this server session: ',
            '预设工单会实时查询并保存脱敏轨迹。本次服务还可运行 ',
          ) + source.remaining
        : t(
            'Requires a configured project and an enabled run budget.',
            '需先配置比赛空间并开启在线测试额度。',
          ),
      source.live,
    ],
    [
      'local',
      Laptop,
      t('Run the example procedures without cloud access.', '不访问云端，使用本地合成经验。'),
      true,
    ],
  ]
  return (
    <Dialog title={t('Run settings', '运行设置')} close={close}>
      <p className="label">{t('Knowledge source', '知识来源')}</p>
      <div className="pref-cards">
        {cards.map(([key, Icon, description, allowed]) => (
          <button
            key={key}
            className={draft.backend === key ? 'chosen' : ''}
            disabled={!allowed}
            onClick={() => setDraft({ ...draft, backend: key })}
          >
            <Icon size={20} />
            <div>
              <b>{word(backendNames[key])}</b>
              <p>{description}</p>
            </div>
            {draft.backend === key && <Check size={18} />}
          </button>
        ))}
      </div>
      {draft.backend === 'meko' && (
        <label className="row-check">
          <input
            type="checkbox"
            checked={draft.broad}
            onChange={(e) => setDraft({ ...draft, broad: e.target.checked })}
          />
          {t(
            'Try context_search scoped to knowledge before direct lookup',
            '先用限定知识库的统一搜索，再直接查库',
          )}
        </label>
      )}
      <div className="pref-option">
        <div>
          <b>Qwen3.5 · 4B</b>
          <p>
            {menu.model
              ? t(
                  'Local model for routing and action review. Turn off to use rules only.',
                  '本机模型判断工单主题和操作许可。关闭后仅使用规则。',
                )
              : t(
                  'Local model unavailable. Rules can run without a GPU.',
                  '本机模型不可用。规则模式无需显卡。',
                )}
          </p>
        </div>
        <button
          role="switch"
          aria-label="Qwen3.5"
          aria-checked={draft.model}
          disabled={!menu.model}
          className="switch"
          onClick={() => setDraft({ ...draft, model: !draft.model })}
        >
          <span />
        </button>
      </div>
      <footer>
        <span>{t('Synthetic workspaces only', '仅使用模拟工作区')}</span>
        <button
          className="primary"
          onClick={() => {
            onSet(draft)
            close()
          }}
        >
          <Check size={16} />
          {t('Apply settings', '应用设置')}
        </button>
      </footer>
    </Dialog>
  )
}

function App({ changeLanguage }: { changeLanguage: (l: Lang) => void }) {
  const { lang, t, word } = useText()
  const [menu, setMenu] = useState<Menu | null>(null),
    [error, setError] = useState(false),
    [prefs, setPrefs] = useState(false)
  const firstView = location.hash.slice(1)
  const [view, setView] = useState<View>(
    ['desk', 'lab', 'bench', 'history', 'preview', 'score'].includes(firstView)
      ? (firstView as View)
      : 'desk',
  )
  const [config, setConfig] = useState<Config>({ backend: 'local', model: false, broad: true })
  const [active, setActive] = useState<Key>('pages')
  const [hidden, setHidden] = useState<Key[]>([])
  const [jump, setJump] = useState<{ id: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const [coach, setCoach] = useState<Key | null>(null)
  useEffect(() => {
    api<Menu>('desk')
      .then((m) => {
        setMenu(m)
        setConfig({ model: m.model, backend: m.source.snapshot ? 'snapshot' : 'local', broad: true })
      })
      .catch(() => setError(true))
    const back = () => {
      const page = location.hash.slice(1)
      if (['lab', 'bench', 'history', 'preview', 'score'].includes(page)) setView(page as View)
      else setView('desk')
    }
    window.addEventListener('hashchange', back)
    return () => window.removeEventListener('hashchange', back)
  }, [])
  useEffect(() => {
    document.title =
      'Relay · ' +
      {
        desk: t('Support desk', '客服工作台'),
        lab: t('Memory lab', '经验实验室'),
        preview: t('New incident', '新故障实验'),
        bench: t('Benchmarks', '实验对照'),
        history: t('Run history', '处理记录'),
        score: t('Support scorecard', '客服成绩单'),
      }[view]
  }, [lang, view])
  const nav = (v: View) => {
    setView(v)
    location.hash = v
    window.scrollTo(0, 0)
  }
  const changeBudget = (n: number) => {
    if (!menu) return
    setMenu({
      ...menu,
      source: {
        ...menu.source,
        remaining: n,
        live: menu.source.live && n > 0,
        preview: menu.source.preview && n > 0,
      },
    })
    if (!n) setConfig((c) => ({ ...c, backend: menu.source.snapshot ? 'snapshot' : 'local' }))
  }
  if (error)
    return (
      <div className="load">
        <CircleAlert />
        {t('Cannot reach the local desk.', '无法连接本机服务。')}
        <button className="outline" onClick={() => location.reload()}>
          {t('Retry', '重试')}
        </button>
      </div>
    )
  if (!menu)
    return (
      <div className="load">
        <LoaderCircle className="spin" />
        Relay
      </div>
    )
  const items = [
    ['desk', Inbox, t('Support desk', '客服工作台')],
    ['lab', BookOpenCheck, t('Memory lab', '经验实验室')],
    ['bench', ChartNoAxesColumn, t('Benchmarks', '实验对照')],
    ['history', History, t('History', '处理记录')],
  ] as const
  const showSource = view === 'desk' || view === 'lab'
  const BackendIcon = showSource
    ? { meko: Cloud, local: Laptop, snapshot: Database }[config.backend]
    : Settings2
  return (
    <>
      <header className="app-header">
        <div className="header-inner">
          <a className="brand" href="#desk" onClick={() => nav('desk')} aria-label="Relay">
            <img src="/relay.svg" alt="" />
            Relay
          </a>
          <nav>
            {items.map(([id, Icon, name]) => (
              <button
                aria-current={
                  view === id || (view === 'preview' && id === 'lab') || (view === 'score' && id === 'bench')
                    ? 'page'
                    : undefined
                }
                key={id}
                onClick={() => nav(id)}
              >
                <Icon size={17} />
                {name}
              </button>
            ))}
          </nav>
          <div className="header-tools">
            <button
              className="source-button"
              disabled={busy}
              onClick={() => setPrefs(true)}
              title={t('Run settings', '运行设置')}
            >
              <BackendIcon size={16} />
              <span>{showSource ? word(backendNames[config.backend]) : t('Desk settings', '接待设置')}</span>
              <ChevronDown size={13} />
            </button>
            <button
              className="lang"
              lang={lang === 'en' ? 'zh' : 'en'}
              onClick={() => changeLanguage(lang === 'en' ? 'zh' : 'en')}
            >
              <Languages size={16} />
              {lang === 'en' ? '中文' : 'EN'}
            </button>
            {showSource && (
              <button
                disabled={busy}
                className="icon config-button"
                onClick={() => setPrefs(true)}
                aria-label={t('Run settings', '运行设置')}
              >
                <Settings2 size={18} />
              </button>
            )}
          </div>
        </div>
      </header>
      <main className="frame">
        <div hidden={view !== 'desk'}>
          <Desk
            menu={menu}
            config={config}
            busy={busy}
            onBusy={setBusy}
            hidden={hidden}
            setHidden={setHidden}
            jump={jump}
            onSettings={() => setPrefs(true)}
            onBudget={changeBudget}
            lab={(k) => {
              setActive(k)
              nav('lab')
            }}
          />
        </div>
        {view === 'lab' && (
          <Lab
            menu={menu}
            coach={setCoach}
            active={active}
            setActive={setActive}
            hidden={hidden}
            setHidden={setHidden}
            tryIt={(id) => {
              setJump({ id })
              nav('desk')
            }}
          />
        )}
        {view === 'preview' && (
          <Preview
            key={lang}
            live={!!menu.source.preview && menu.source.remaining > 0}
            onBudget={changeBudget}
          />
        )}
        {view === 'bench' && <Bench />}
        {view === 'score' && <Scorecard />}
        {view === 'history' && <HistoryPage />}
      </main>
      {prefs && <Preferences menu={menu} config={config} onSet={setConfig} close={() => setPrefs(false)} />}
      {coach && (
        <Handoff
          id={coach}
          hidden={hidden.includes(coach)}
          live={config.backend === 'meko' && menu.source.live && menu.source.remaining >= 2}
          model={config.model}
          onBudget={changeBudget}
          close={() => setCoach(null)}
          goLive={(id) => {
            setHidden((list) => list.filter((x) => x !== coach))
            setCoach(null)
            setJump({ id })
            nav('desk')
          }}
        />
      )}
    </>
  )
}

function Root() {
  const [lang, setLang] = useState<Lang>(() => {
    const requested = new URLSearchParams(location.search).get('lang')
    return requested === 'zh' || requested === 'en'
      ? requested
      : localStorage.getItem('relay.language') === 'zh'
        ? 'zh'
        : 'en'
  })
  useEffect(() => {
    document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en'
    localStorage.setItem('relay.language', lang)
  }, [lang])
  return (
    <LanguageContext.Provider value={lang}>
      <App changeLanguage={setLang} />
    </LanguageContext.Provider>
  )
}
createRoot(document.getElementById('root')!).render(<Root />)
import './responsive.css'
