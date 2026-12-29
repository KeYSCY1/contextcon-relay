"""Small-corpus lexical retrieval. Search proposes evidence, never an action.

Callers supply only approved, visible cards. IDs, outcomes, and any metadata
outside title, tags and body are excluded from both indexes. Scores are local
to a query and corpus, not probabilities or Meko match-quality scores.
"""

import re
from collections import Counter
from copy import deepcopy
from difflib import SequenceMatcher
from math import log1p
from unicodedata import normalize

# Surface forms only. A term never expands to a cause, a tool, or a card ID.
# Order is irrelevant: Chinese segmentation prefers the longest known span.
_TERMS = {
    "access": "accessing 访问 访问权",
    "account": "accounts 账号 帐号 账户 帐户",
    "active": "activated activation 有效 生效 激活",
    "admin": "administrator administrators admins 管理员",
    "assign": "assigning assigned assignment allocated 分配",
    "authorization": "authorisation authorized authorised 授权 鉴权",
    "billing": "bill billed 账单 计费",
    "block": "blocks blocked blocking 拦截 阻止 被锁",
    "browser": "browsers 浏览器",
    "cache": "cached caches caching 缓存 快取",
    "catalog": "catalogue 目录",
    "client": "clients 客户端",
    "connector": "connectors 连接器",
    "csv": "逗号分隔",
    "daily": "每天 每日",
    "delay": "delayed delays lag lagging 延迟 滞后",
    "delivery": "deliver delivered deliveries 推送 投递",
    "deny": "denied denying forbidden 拒绝 禁止 无权",
    "digest": "digests 简报 汇总 摘报 日报 周报",
    "disable": "disabled 禁用 关闭",
    "download": "downloads downloading downloaded 下载",
    "email": "emails mail 邮件 邮箱",
    "enable": "enabled 启用",
    "entitlement": "entitlements 权益",
    "event": "events webhook webhooks callback callbacks 事件 回调",
    "expire": "expires expired expiration 过期 失效",
    "export": "exports exporting exported 导出 匯出 导不出 导不出来",
    "fail": "fails failed failing failure failures 失败 故障 报错",
    "feature": "features 功能",
    "file": "files 文件",
    "grant": "granted grants 授予",
    "group": "groups 群组",
    "inactive": "未生效 未激活 无效",
    "invite": "invites invitation invitations invited 邀请",
    "job": "jobs 任务 作业",
    "license": "licence licences licenses licensed 许可 许可证",
    "legacy": "旧版 老版",
    "login": "logins signin 登录 登陆",
    "mapping": "mappings mapped 映射",
    "member": "members membership 成员",
    "migration": "migrate migrated migrating 迁移",
    "missing": "absent unavailable 缺少 缺失 丢失 不可用",
    "monthly": "每月",
    "organization": "organisation organizations 组织",
    "page": "pages pagination paginated 分页 页面",
    "pause": "paused pauses pausing suspended suspension 暂停 挂起",
    "payment": "paid pay paying payments charged 付费 付款 支付 扣款",
    "pdf": "",
    "permission": "permissions 权限 访问权限",
    "plan": "plans tier 套餐 方案",
    "premium": "pro 高级版 高级 专业版",
    "projection": "projections 投影",
    "refresh": "refreshed refreshing 刷新",
    "renew": "renewal renewed 续费 续订",
    "report": "reports reporting 报表 报告",
    "resume": "resumed restart restarted restarting restarts 恢复 重新开启 重启",
    "role": "roles 角色",
    "schedule": "scheduled schedules scheduling scheduler recurring 定期 定时 计划 调度",
    "seat": "seats 席位 座席 名额",
    "session": "sessions 会话 登录态",
    "stale": "outdated obsolete 过时 陈旧",
    "stop": "stops stopped stopping 停止 停了",
    "subscription": "subscriptions subscribe subscribed 订阅",
    "summary": "summaries 摘要",
    "sync": "syncs synced syncing synching resync synchronise synchronize synchronised "
    "synchronized synchronising synchronizing synchronisation synchronization 同步",
    "team": "teams 团队",
    "timeout": "timeouts 超时",
    "token": "tokens 令牌",
    "unassigned": "未分配",
    "update": "updated updates updating 更新",
    "upgrade": "upgraded upgrading upgrades 升级",
    "user": "users 用户",
    "version": "versions 版本",
    "weekly": "每周 周报",
    "workspace": "workspaces 工作区 工作空间",
    "xlsx": "excel xls 电子表格",
}
_ALIAS = {alias: term for term, forms in _TERMS.items() for alias in [term, *forms.split()]}
_HAN = re.compile("|".join(sorted((s for s in _ALIAS if not s.isascii()), key=len, reverse=True)))
_WORDS = re.compile(r"[a-z0-9]+|[\u3400-\u9fff]+")
_CONTACT = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+")
_STOP = frozenset(
    """
    a about after again all am an and any are as at be been before but by can cannot
    could did do does don for from get got had has have help here hi how i if in into
    is it just me my need no not of on only or our please so some still than that the
    their them then there they this to up us was we were what when where which why will
    with won would you your
""".split()
)
# Shared support vocabulary may improve a match, but isn't a topic on its own.
_CONTEXT = frozenset(
    """
    access account accounts active after app application available bill billing
    block blocked broken change changed check company complete copy current currently
    customer data day default deny denied duplicate email emails error errors every
    fail failed failing failure fails feature features file files first fix free fresh
    full got issue issues last list local mail missing new next old open order original
    page pages paid pay payment plan plans problem problems pro product read report
    reports request send service software status subscription subscriptions support
    system team teams time today unable unavailable upgrade upgraded use user users
    using verify want work working works workspace workspaces
""".split()
)


def _tokens(text: str, hybrid: bool) -> list[str]:
    cleaned = _CONTACT.sub(" ", normalize("NFKC", text).casefold())
    tokens = []
    for word in _WORDS.findall(cleaned):
        if hybrid and not word.isascii():
            tokens.extend(_ALIAS[m.group()] for m in _HAN.finditer(word))
        elif 2 <= len(word) <= 48 and not word.isdigit():
            tokens.append(_ALIAS.get(word, word) if hybrid else word)
    return tokens


def canonical_query(query: str) -> str:
    """Return distinct English search terms or '' if no known topic survived.

    Unknown text never leaves via this helper. Still use synthetic inputs, as
    words in the allowlist can themselves carry information in context.
    """
    terms = dict.fromkeys(t for t in _tokens(query, True) if t in _TERMS)
    return " ".join(terms) if terms.keys() - _CONTEXT else ""


def _match(term: str, vocabulary: Counter, hybrid: bool) -> tuple[str, float]:
    if term in vocabulary:
        return term, 1.0
    # No fuzzy mapping for short acronyms, numbers, or context-only tokens.
    if not hybrid or len(term) < 5 or not term.isalpha() or term in _CONTEXT:
        return "", 0.0
    near = (
        (SequenceMatcher(None, term, other, autojunk=False).ratio(), other)
        for other in vocabulary
        if other[0] == term[0]
        and other not in _CONTEXT
        and other.isalpha()
        and len(other) >= 5
        and abs(len(term) - len(other)) <= 2
    )
    similarity, token = max(near, default=(0.0, ""))
    return (token, 0.75 * similarity) if similarity >= 0.82 else ("", 0.0)


def rank(query: str, cards: list[dict], limit=3, *, mode="bm25") -> list[dict]:
    """Rank a small list of approved cards, returning fewer when evidence is weak.

    BM25 uses literal tokens. Hybrid folds bilingual aliases and inflections,
    boosts title/tags, and downweights close character matches on unknown words.
    Ties follow input order. Both modes use the same conservative topic gate.
    """
    if mode not in ("bm25", "hybrid"):
        raise ValueError("mode must be 'bm25' or 'hybrid'")
    if not cards or limit <= 0:
        return []
    hybrid = mode == "hybrid"
    terms = dict.fromkeys(t for t in _tokens(query, hybrid) if t not in _STOP)
    topics = terms.keys() - _CONTEXT
    if not topics:
        return []

    documents = []
    frequency = Counter()
    for card in cards:
        heading = _tokens(" ".join([card["title"], *card["tags"]]), hybrid)
        counts = Counter(heading * (2 if hybrid else 1) + _tokens(card["body"], hybrid))
        documents.append((counts, set(heading)))
        frequency.update(counts.keys())
    n = len(cards)
    average = sum(doc.total() for doc, _ in documents) / n
    if not average:
        return []

    matched = {}
    for term in terms:
        token, weight = _match(term, frequency, hybrid)
        if token:
            matched[token] = max(weight, matched.get(token, 0.0))
    results = []
    for card, (doc, heading) in zip(cards, documents):
        present = [w for w in matched if w in doc]
        topical = set(present) - _CONTEXT
        hits = len(topical)
        # A stray matching noun in a long off-topic question is insufficient.
        if not hits or (hits == 1 and len(topics) > 3):
            continue
        # Incidental mentions in a procedure body get no partial credit unless
        # its title or tags also support at least one of the requested topics.
        if topical.isdisjoint(heading) and hits < len(topics):
            continue
        norm = 1.2 * (0.25 + 0.75 * doc.total() / average)
        score = sum(
            matched[w]
            * log1p((n - frequency[w] + 0.5) / (frequency[w] + 0.5))
            * (2.2 * doc[w])
            / (doc[w] + norm)
            for w in present
        )
        results.append((score, card))
    results.sort(key=lambda result: -result[0])
    return [dict(deepcopy(card), score=round(score, 8)) for score, card in results[:limit]]
