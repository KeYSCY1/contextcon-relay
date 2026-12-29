import {
  ArrowRight,
  Check,
  CircleAlert,
  CircleCheck,
  Download,
  FileSpreadsheet,
  LockKeyhole,
  MailCheck,
  ShieldCheck,
  ShieldX,
  X,
} from 'lucide-react'
import {
  backendNames,
  date,
  duration,
  reasons,
  saveAs,
  step,
  tokens,
  tone,
  useText,
  type Result,
} from './data'

function Entitlements({ result }: { result: Result }) {
  const { t } = useText(),
    f = result.facts
  const pos = f.position,
    n = Number(f.summary_size || 0),
    pages: { page: number; count: number; csv: boolean }[] = f.pages || []
  const total = pages.reduce((sum, x) => sum + x.count, 0),
    complete = f.source === 'complete'
  const good = complete && !!pos
  if (!f.source || f.event_conflict || n < 2 || n > 12) return null
  return (
    <div className="pages">
      <div className="pages-label">
        <span>
          {t('Cached summary', '本地摘要')} · {n}
        </span>
        <span>
          {complete
            ? t('Full list', '完整清单') + ' · ' + total
            : t('Page ', '第 ') + f.failed_page + t(' unavailable', ' 页读取失败')}
        </span>
      </div>
      <div className={'cells ' + (good ? 'found' : 'missing')}>
        {Array.from({ length: n }, (_, i) => (
          <div className="cell" key={i}>
            {i + 1}
          </div>
        ))}
        {complete && total > n + 1 && <span className="more">···</span>}
        <span className="divider" />
        <div className="extra">
          {good ? (
            <>
              <FileSpreadsheet size={16} /> <b>{pos}</b>
              <span>CSV</span>
            </>
          ) : complete ? (
            <>
              <X size={15} />
              {t('No CSV', '无 CSV')}
            </>
          ) : (
            <>
              <CircleAlert size={14} />
              {t('Timeout', '超时')}
            </>
          )}
        </div>
      </div>
      <p>
        {!complete
          ? t(
              'The next page is unavailable. Entitlement is still unknown.',
              '下一页未能读取，暂时无法确认是否拥有这项权益。',
            )
          : pos > n
            ? t(
                'CSV was on row ' + pos + ', beyond the cached summary.',
                'CSV 在第 ' + pos + ' 项，超出了本地缓存的摘要范围。',
              )
            : !pos
              ? t('The complete list has no CSV entitlement.', '已查完整份清单，其中不包含 CSV 导出。')
              : t('The current plan includes CSV.', '当前套餐包含 CSV。')}
      </p>
    </div>
  )
}
export function Proof({ r, full }: { r: Result; full: () => void }) {
  const { lang, t, word } = useText(),
    f = r.facts,
    proof = step(r.trace, 'verify') || step(r.trace, 'probe'),
    level = tone(r.status)
  const ok = r.status === 'verified_repair',
    sent = r.status === 'verified_resume'
  const title = r.proposal
    ? t('Awaiting operator review', '等待客服确认')
    : r.followup
      ? t('Ask the customer first', '先征求客户同意')
      : ok
        ? f.event_conflict
          ? t('Conflicting plan updates', '套餐通知顺序冲突')
          : t('A missing entitlement', '摘要遗漏了一项权益')
        : sent
          ? t('One scheduled delivery', '只投递一份日报')
          : r.reason === 'not_in_plan'
            ? t('CSV is outside this plan', '套餐未包含 CSV')
            : r.reason === 'verification_failed'
              ? t('The export still fails', '复测导出仍然失败')
              : r.reason === 'changed'
                ? t('Account changed mid-fix', '操作期间账号状态改变')
                : r.reason === 'incomplete'
                  ? t('Incomplete entitlement list', '权益清单尚未读完')
                  : r.reason === 'audience_ok'
                    ? t('Recipient check failed', '收件人检查未通过')
                    : r.reason === 'unsupported_fault'
                      ? t('Connector version mismatch', '连接器版本不符')
                      : r.reason === 'choose_workspace'
                        ? t('Purchased in another workspace', '权益属于其他工作区')
                        : t('Request reviewed', '已核对请求')
  const userMessage = r.proposal
    ? t(
        'Your request is clear. The proposed change is awaiting staff review. Nothing has changed yet.',
        '已了解您的要求。客服正在核对拟执行的操作，目前尚未改动。',
      )
    : r.followup
      ? r.followup.topic === 'export'
        ? t(
            'May I refresh access to this report and test your CSV export?',
            '可以为这张报表刷新权限并测试您的 CSV 导出吗？',
          )
        : t(
            'May I resume this report at the original time for the original recipients?',
            '可以按原来的时间和名单恢复这份日报吗？',
          )
      : reasons[r.reason]
        ? word(reasons[r.reason])
        : t(
            'I could not verify a safe action. Please contact your workspace owner for a review.',
            '暂时无法确认可以安全操作。请联系工作区负责人核实情况。',
          )
  const recorded = !!r.recorded_at
  return (
    <div className="proof">
      <div className="proof-header">
        <span className="label">{t('Resolution', '处理结果')}</span>
        <span className="proof-source" title={recorded ? date(r.recorded_at!, lang) : ''}>
          {recorded && <i />}
          {recorded ? t('Recorded run', '实测回放') + ' · ' : ''}
          {word(backendNames[r.backend])} ·{' '}
          {r.metrics.calls
            ? 'Qwen3.5'
            : r.reader === 'v3'
              ? t('Scope check', '范围核对')
              : t('Rules', '规则')}
        </span>
      </div>
      <div className="proof-card">
        <div className="finding">
          <h2>{title}</h2>
          {proof?.http && (
            <div className="http">
              <span>HTTP {r.before}</span>
              <ArrowRight size={14} />
              <b className={level}>{proof.http}</b>
            </div>
          )}
        </div>
        <Entitlements result={r} />
        {f.event_conflict && (
          <div className="evidence-bits">
            <span>
              {f.event_count} {t('plan updates', '次套餐变更')}
            </span>
            <ArrowRight size={15} />
            <span>{t('Active list checked', '有效清单已核对')}</span>
            <ArrowRight size={15} />
            <span className="green">{t('CSV included', '包含 CSV')}</span>
          </div>
        )}
        {f.job && (
          <div className="evidence-bits">
            {(
              [
                ['owner', t('Owner', '负责人')],
                ['connection', t('Connection', '数据源')],
                ['fresh', t('Fresh data', '数据有效')],
                ['audience_ok', t('Recipients', '收件人')],
              ] as const
            ).map(([k, label]) => (
              <span key={k} className={f[k] ? 'green' : 'amber'}>
                {f[k] ? <Check size={14} /> : <X size={14} />}
                {label}
              </span>
            ))}
          </div>
        )}
        <div className="response">
          <div className={'small-icon ' + level}>
            {level === 'green' ? (
              <CircleCheck size={17} />
            ) : level === 'amber' ? (
              <ShieldX size={17} />
            ) : (
              <CircleAlert size={17} />
            )}
          </div>
          <p>{userMessage}</p>
        </div>
        {proof && (
          <div className="validation">
            {proof.http && (
              <>
                <span>
                  <ShieldCheck size={15} />
                  {t('Other workspace', '其他工作区')} <b>{proof.neighbor_on_request_http}</b>
                </span>
                <span>
                  <LockKeyhole size={14} />
                  {t('No seat', '无席位用户')} <b>{proof.unseated_member_http}</b>
                </span>
              </>
            )}
            {r.csv && ok && (
              <button
                className="link"
                onClick={() => saveAs(r.csv!, 'report-' + r.id + '.csv', 'text/csv;charset=utf-8')}
              >
                <Download size={14} />
                {t('Download CSV', '下载 CSV')}
              </button>
            )}
            {sent && (
              <>
                <span>
                  <MailCheck size={15} />
                  {t('Simulated outbox', '模拟发件箱')} · {proof.queued}
                </span>
                <span>{proof.clock_utc}</span>
              </>
            )}
          </div>
        )}
      </div>
      <button className="run-data" onClick={full} title={t('Inspect decision trace', '查看决策轨迹')}>
        <div>
          <span>{t('Elapsed', '处理时间')}</span>
          <b>{duration(r.metrics.ms)}</b>
        </div>
        <div>
          <span>Tokens</span>
          <b>{tokens(r.metrics).toLocaleString()}</b>
        </div>
        <div>
          <span>{t('Tool steps', '工具步骤')}</span>
          <b>{r.metrics.steps}</b>
        </div>
        <div>
          <span>{t('Writes', '业务写入')}</span>
          <b>{r.metrics.writes}</b>
        </div>
        <ArrowRight size={16} />
      </button>
    </div>
  )
}
