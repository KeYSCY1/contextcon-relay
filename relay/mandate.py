"""Decide when a longer message can go to operator review without another reply.

Only a current, standalone direction plus consistent local and model reviews can
take this path. No message, matched text or model label is an authorization token.
"""

from __future__ import annotations

import re
from dataclasses import replace

from . import delegation, engine, followup, intake, request

# The original exact-message gate remains the default for bare complaints, other
# languages, quoted or conflicting directions, and any text outside this grammar.
_UNSAFE = "|".join(
    (
        followup._VETO,
        request._INSTRUCTION,
        request._OUTSIDE,
        request._SCOPE,
        request._INFO,
        request._THIRD_PARTY,
        request._DIFFERENT_DELIVERY,
        delegation._HOLD,
        delegation._CURRENT_HOLD,
        delegation._CONFLICT,
        delegation._EXPLICIT_VETO,
        intake._DEFER,
        intake._CHANGE_RECIPIENT,
        intake._DIFFERENT_PERSON,
        r"""["“”‘「」『』《》\[\]{}<>:：@;/；\\]|(?<!\w)['’]|['’](?!\w)""",
    )
)

_EN_START = (
    r"(?:(?:so |now )?(?:(?:could|can|would|will) you (?:please )?|please |"
    r"i (?:need|want) you to |(?:please )?go ahead and ))?"
)
_EN_FINISH = (
    r"(?: for (?:me|us))?(?: in this (?:account|workspace)| (?:for|on) (?:this|my) report)?"
    r"(?: now| right (?:away|now)| immediately| today| straight away| at this point| while i['’]m here)?"
)
_EN_POSSESSIVE = r"(?:(?:my|our|its|this|the) )?"
_EN_DESCRIPTOR = r"(?:(?:manual|current|existing|normal|regular|usual|original|failed|broken|daily|recurring|scheduled|saved) ){0,3}"
_EN_ACTION = r"(?:fix|repair|restore|restart|resume|re-?enable|reinstate|reactivate|unlock|refresh|unpause|bring back|sort out)"
_EXPORT = (
    r"(?:csv |report )?(?:export|download)s?(?: access| button| feature| option| lock| function)?"
    r"|csv|it|that|this"
)
_DIGEST = (
    r"report(?: e-?mails?| delivery| schedule)?|digest|schedule|delivery|subscription|send|run"
    r"|e-?mail(?: schedule| delivery)?|it|that"
)
_ZH_START = (
    r"(?:(?:现在|马上|立即|立刻|直接|尽快|趁我在线|可以|就|给我|为我|替我|帮我|帮忙|"
    r"请|麻烦|劳驾|劳烦|拜托|你们?|客服|这边|给)){1,7}"
)
_ZH_ACTION = (
    r"(?:修好|修复|恢复|修通|处理好|解决|处理掉|弄好|修|处理|重开|重启|重新开启|重新启动|重新打开|解除暂停)"
)
_ZH_OWN = r"(?:(?:我(?:自己)?的?|这张|这个|这项|这份|本|当前|现在的|原(?:定|来|先)?的?)){0,2}"
_ZH_EXPORT = r"(?:(?:月报|报表)的?)?(?:csv)?(?:导出|下载)(?:功能|权限|失效的问题)?"
_ZH_DIGEST = (
    r"(?:每日|每天|定时|自动)?(?:日报|报表|邮件|发送|投递|推送|日程|计划)(?:邮件|计划|发送|推送|投递)?"
)
_ZH_FINISH = r"(?:一下)?(?:吧|谢谢)?"


def _patterns(en, zh):
    noun = _EN_POSSESSIVE + _EN_DESCRIPTOR + "(?:" + en + ")"
    action = (
        rf"(?:{_EN_ACTION} {noun}(?: on (?:its|the) (?:existing|original) schedule)?"
        rf"|get {noun} (?:working|going|running)(?: again)?"
        rf"|take care of (?:it|that|this))"
    )
    obj = _ZH_OWN + "(?:" + zh + ")"
    verb = rf"(?:把)?{obj}{_ZH_ACTION}|{_ZH_ACTION}(?:一下)?(?:{obj})?"
    return (
        re.compile(_EN_START + action + _EN_FINISH, re.I),
        re.compile(
            _ZH_START
            + r"(?:按原(?:来|定)?(?:的)?(?:计划|安排|时间和原名单|时间|名单))?(?:"
            + verb
            + ")"
            + _ZH_FINISH,
            re.I,
        ),
    )


_PATTERNS = {
    "export": _patterns(_EXPORT, _ZH_EXPORT),
    "digest": _patterns(_DIGEST, _ZH_DIGEST),
}
# Following clauses must be inert, even if earlier words sound decisive.
_COURTESY = re.compile(
    r"(?:thank you|thanks|thanks in advance|many thanks|谢谢|谢谢你们?|多谢|辛苦了|拜托了|感激不尽)", re.I
)
_SAME_PLAN = re.compile(
    r"keep (?:the |my |our )?(?:(?:saved|original|current|usual|same|existing) )?"
    r"(?:distribution list|recipients|time|send time|list|delivery time)"
    r"(?: and (?:the )?(?:(?:saved|original|current|usual|same|existing) )?"
    r"(?:distribution list|recipients|time|send time|list|delivery time))?"
    r"(?: unchanged| exactly as saved| as is)?|"
    r"(?:发送时间|投递时间|时间|名单|收件人|收件名单)(?:和|、)?"
    r"(?:时间|名单|收件人|收件名单)?(?:都|均|一概|也)?(?:照旧|不变|保持原样|还是(?:原来|原先)?(?:那几个|那些|原来的))|"
    r"(?:按|沿用|用)原(?:来|先)?的?(?:时间|名单|收件人|计划|设置)(?:和原?(?:名单|时间|收件人))?|"
    r"the (?:old|saved|current|existing) (?:send time|time|recipients|list|distribution list)"
    r"(?: and (?:send time|time|recipients|list|distribution list))? (?:is|are) (?:still )?(?:correct|right|unchanged)",
    re.I,
)
# A background clause has to be accounted for in full. Unknown names, dates,
# hypothetical language, quotations and arbitrary instructions do not qualify.
# English uses whole words. Chinese uses whole terms, with no unmatched gaps.
_COMMON = """
i we've i've we our my this the us it its is been has was are have had got get after since from but
weekend subscription subscriptions billing features old previous latest screen setting page trying try
posted receipt visible shows show switched active paid renewed successfully vanished returned
today twice several repeated duplicate confirmation message notices notice they're it's
with for now on to all at and a as an in of that still even though just again last yesterday week days
today morning every day already earlier first time new plan plans changed changes upgrade upgraded
switched switch twice paid balance charge charged payment went through cleared success successfully
report reports file button option feature access account workspace service data working worked
stopped failed failing fails error broken locked grey gray out greyed can't cannot won't isn't unable
doesn't disappeared shows showing unavailable blocked keeps asking asked asks paywall checkout
把 都 到 花 最新 自动 那个 给 再次 没法 进行 还在 重新 依旧
钱 已经 已 付 支付 付过 付款 付清 结清 款项 了 扣 扣款 付费 款 费 完 成功 升级 套餐 变化 换 变更 切换 过 改了 改完
订阅 续费 生效 重复 确认 消息 通知 一样 不一样 两条 两次 新 旧 不同 新的 原来 原先 换完 变动 变了 之后
刚 刚才 刚刚 也 又 还能 还是 仍然 仍 一直 但是 但 却 可是 可 自从 以后 这次 现在 已经
页面 提示 显示 购买 提醒 加购 报表 表 这张 这个 这份 文件 功能 按钮 工作区 账号 帐号 就
已扣款 此前 发现 看到 试 尝试 试了 一次 多次 重新 一遍 因为 明明 依然 用 对账 的时候 随后
浏览器 重启了 又 重新登录 才 每次 每回 一会儿 好 可以处理
我 的 我们 这里 这边 本次 本 当前 今天 昨天 这几天 好几天 好久 一周 每次
无法 不能 失败 报错 出错 不行 失效 不可用 不好用 锁 被 锁定 灰 灰色 坏 点 不了
"""
_EXPORT_WORDS = """
csv downloads download downloading export exports exporting downloaded tried
导出 下载 导 出不来 不了 导不出来 导不了 不能导出 导不出 下不了 下不来
点击 手动 另存为 另存 存成 只读 点不开 灰掉 变灰 禁用
"""
_DIGEST_WORDS = """
email emails digest automatic automatically delivery daily regular scheduled recurring schedule
went quiet arriving paused missing inbox arrive delivered hasn't haven't received getting coming
alert notification send sending arriving hasn't they arrives by automatic usual regularly
那份 那封 那张 这封 这张 这两天 平常 按时 每早 早上 再也 一封 昨晚 漏发 没到 发送失败
日报 每日 每天 日 报表 定时 自动 邮件 邮箱 发送 推送 送达 投递 寄来 寄 来
中断 断 停 停发 暂停 停止 停了 不来 没 没有 没收到 收不到 收到 未收到 好几天
"""
_WORDS = {
    key: frozenset((_COMMON + words).split())
    for key, words in (("export", _EXPORT_WORDS), ("digest", _DIGEST_WORDS))
}
_COURTESY_ONLY = frozenset("hi hello 您好 你好 谢谢 多谢 劳驾 辛苦了".split())


def _background(phrase, intent):
    words = _WORDS[intent]
    if phrase.lower() in _COURTESY_ONLY or re.fullmatch(
        r"(?:我|我们)(?:在这儿|在线|在这里)?(?:等着|等|会|可以|能|来)(?:测试|验收|再次检查|复核|验证|检查|核对|下载)|"
        r"我(?:现在|已经|已)?(?:明确)?(?:同意|授权)(?:现在)?(?:修复|操作|恢复)?|"
        r"i (?:now )?(?:approve|authorize|agree to) (?:the |this )?repair(?: now)?",
        phrase,
        re.I,
    ):
        return True
    tokens = re.findall(r"[a-z]+(?:['’][a-z]+)?|[\u4e00-\u9fff]+|[^\s]", phrase.lower())
    if not tokens:
        return False
    # The same words can describe a symptom or a future condition. Do not
    # infer that a deadline or a prerequisite has already been met.
    if re.search(r"\bafter\b", phrase, re.I) and not re.search(
        r"\b(?:was|paid|upgraded|changed|switched|received|failed|locked|stopped|cleared)\b", phrase, re.I
    ):
        return False
    if re.search(r"(?:以后|之后|后)$", phrase):
        return False
    if re.search(r"后", phrase) and not re.search(r"已|了|过|刚|还是|仍|失败|报错|无法|不能|停", phrase):
        return False
    for token in tokens:
        if token.replace("’", "'") in words:
            continue
        if not re.fullmatch(r"[\u4e00-\u9fff]+", token):
            return False
        # Segmentation by reachable suffixes, not substring or character matching.
        reachable = {0}
        for end in range(1, len(token) + 1):
            if any(
                start in reachable and token[start:end] in words for start in range(max(0, end - 6), end)
            ):
                reachable.add(end)
        if len(token) not in reachable:
            return False
    return True


def direction(text: str, intent: str) -> bool:
    """Recognize one unambiguous request surrounded only by safe descriptions."""
    if intent not in _PATTERNS or not 0 < len(text) <= 480 or intake._has(_UNSAFE, text):
        return False
    if intent == "digest" and intake._has(delegation._ONE_COPY, text):
        return False
    if intake.topic(text) != intent:
        return False
    if intake._has(intake._DELIVERY if intent == "export" else intake._EXPORT, text):
        return False
    parts = re.split(r"[.!?。？！,，\n]+", text)
    pieces = [p.strip() for p in parts if p.strip()]
    if not 1 <= len(pieces) <= 9:
        return False
    if "?" in text or "？" in text:
        # One direct English request may use the interrogative polite form.
        qs = re.findall(r"([^.!?。？！,，\n]*)[?？]", text)
        if len(qs) != 1 or not re.match(r"^(?:can|could|would|will) you ", qs[0].strip(), re.I):
            return False
    en, zh = _PATTERNS[intent]
    matched = False
    for part in pieces:
        phrase = " ".join(part.split())
        compact = phrase.replace(" ", "")
        if _COURTESY.fullmatch(phrase) or (intent == "digest" and _SAME_PLAN.fullmatch(phrase)):
            continue
        if en.fullmatch(phrase) or (
            zh.fullmatch(compact) and re.search(r"请|帮我|给我|为我|替我|麻烦|劳烦|劳驾|拜托|你", compact)
        ):
            if matched:
                return False
            matched = True
        elif not _background(phrase, intent):
            return False
    return matched


def _review(env, text, model):
    # First require a narrow textual direction. The old full-message route and
    # a customer's refusal keep their original semantics in every other case.
    topic = intake.topic(text)
    if model is None or not direction(text, topic):
        return followup._editor_review(env, text, model)
    local = intake.prepare(env, text, None)
    if local.intent != topic or not local.scope.change or local.scope.stop:
        return followup._editor_review(env, text, model)
    result = delegation.prepare(env, text, model)
    if result.intent != topic or not result.scope.change:
        return replace(result, scope=replace(result.scope, change=False))
    return replace(result, grants=lambda action: local.grants(action) and result.grants(action))


def review_request(env, question, search, **options):
    if not callable(options.get("operator")):
        raise ValueError("Operator review required")
    localized = re.sub(
        r"(?:协调世界时|世界协调时间|世界时|格林尼治标准时间)(?=\s*(?:[+−-]|\d{1,2}[:：]))",
        "UTC ",
        question,
    )
    return engine.run(env, localized, search, intake=_review, **options)
