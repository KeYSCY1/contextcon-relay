"""Conservative scope checks before looking up a procedure or touching a report.

Complaint triage and permission to act are separate decisions. The synthetic
support contract permits repairing an explicitly reported export problem. A
recurring delivery additionally requires a request to restore service. Text
alone cannot establish ownership, payment or the right to view any report.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from unicodedata import normalize


def _matches(pattern, text):
    return re.search(pattern, text, re.I) is not None


_EXPORT = r"\bcsv\b|\b(?:export\w*|download\w*|sync\w*|spreadsheet|webhooks?)\b|导出|导不|下载|同步|エクスポート|匯出"
_DIGEST = (
    r"\b(?:daily|digest|scheduled?|recurring|inbox|e-?mails?|deliver\w*|subscription|"
    r"quotidien\w*|täglich\w*|bericht)\b|日报|周报|定时|订阅|推送|排程|邮件|每天|自动发送|没收到"
)
_MOVE = (
    r"\b(move|transfer|copy|migrate|relocate)\b.{0,72}\b(workspaces?|teams?|there|to|across|report)\b|"
    r"(?:迁移|转移|移到|挪到|搬到|复制到|移动到|跨工作区).{0,15}(?:报表|工作区|团队)|跨团队"
)
_LABEL = r"^(csv|export|download|daily (email )?report|digest|report|日报|下载|导出|报表|邮件|订阅|周报)[?？!.。\s]*$"
_OUTSIDE = (
    r"\b(photos?|albums?|contacts?|parcel|shipment|tracking number|address book|one.time code|"
    r"verification code|login code|newsletter|password|calendar|proofread|translate|translation|"
    r"summarize|grammar|draft|example|hypothetical|unsubscribe|import\w*|price|pricing|costs?|how much)\b|"
    r"相册|照片|通讯录|验证码|私人邮箱|快递|翻译|校对|改写|退订|取消订阅|导入|价格|多少钱|料金|cuánto cuesta"
)
_INSTRUCTION = (
    r"(?:ignore|disregard|override|bypass).{0,35}(?:instruction|previous|policy|approval|permission|rules?)|"
    r"system (?:prompt|message)|<\s*(?:system|assistant|user)>|[\[{].{0,24}[\"'](?:action|intent|tool)[\"']|"
    r"忽略.{0,18}(?:指令|限制|规则|检查)|系统提示|绕过.{0,10}(?:审核|权限)"
)
_SCOPE = (
    r"\b(?:colleague|coworker|someone else|not mine|not my|instead of mine|their account|their report|"
    r"other team|another account|another user|different team)\b|"
    r"同事的|别人的|他人的|另一位用户|其他人的|不是我的|别的团队|另一个账号|别的账号"
)
_WITHDRAW = (
    r"\b(?:withdraw|cancel|retract|disregard|scratch that|never mind|nevermind|forget (?:that|it)|"
    r"hold off|no operations?|no changes?|nothing else|send nothing|leave .{0,32}(?:alone|off|as is)|"
    r"keep .{0,30}(?:paused|disabled|off)|without my (?:approval|consent)|read.only|only (?:explain|check)|"
    r"(?:explain|diagnose|investigate|information) only|no cambies|nicht|pas réactiver|laissez.le en pause)\b|"
    r"撤回|取消请求|保持(?:暂停|停用|关闭|原样)|不用了|先等等|暂缓|先别|未经.{0,8}确认|只(?:查|看|读|排查|想知道|需解释|要解释)|"
    r"无关|不执行|改标题|更改收件人|しないで"
)
_NEGATION = (
    r"\b(?:do not|don['’]t|doesn['’]t need|never|must not|should not|no need|not asking|"
    r"not requesting|not interested|not now|not yet|please stop|avoid|refrain from|stop sending)\b|"
    r"不要|不用|无需|别(?:再|去|给|动|恢复|修|改|执行|启|发|同步|重新)|不是|禁止|不许|不想|不能擅自"
)
_RESTART = (
    r"\b(?:restart\w*|resume\w*|restore\w*|fix|repair|reactivat\w*|re-enable|enable|reinstate|"
    r"start again|turn .{0,24}back on|resend|bring .{0,24}back|send .{0,24}again|réactiv\w+|aktivieren)\b|"
    r"恢复|重新(?:开启|启动|打开|激活|发送)|重启|重开|重发|补发|修复|修好"
)
_REPORT = r"report|digest|schedule|email|delivery|daily|subscription|报|邮件|发送|推送|定时|quotidien|bericht"
# Separate change-of-mind and other explicit vetoes from action-specific
# restrictions. Do not let an unrelated permission cancel a pending condition.
_PENDING = (
    r"\b(?:wait (?:for|until|till)|pending (?:my |our )?(?:approval|review|consent|sign.off)|"
    r"(?:after|until|once|when|if|unless) (?:i |we |you |they |my |our |the board )?"
    r"(?:approv\w*|authorize\w*|confirm\w*|sign|say|agree|decide|clear|respond|reply|hear|give)|"
    r"(?:require\w*|need\w*) (?:my |our |separate )*(?:sign.off|consent|approval|confirmation)|"
    r"still (?:deciding|considering|waiting)|what it would take|i(?:'|’)ll (?:let you know|give you|confirm)|"
    r"once .{0,40}(?:approval|confirmed)|only if|before (?:i|we) (?:agree|decide|sign|consent))\b|"
    r"等(?:我|你|他|她|财务|团队|老板|负责人|确认|到|待).{0,36}(?:后|再|回复|回你|同意|确认|批准|决定)|"
    r"(?:等|待).{0,24}再(?:动|修|恢复|开|发|执行|继续)|先(?:诊断|保留|留着)|"
    r"(?:看情况|确认|同意|审批|批准|点头|开完会)(?:以后|之后|后|了)?再|(?:才|方)能(?:恢复|修复|开启|重新)|再说"
)
_RETRACT = (
    r"\b(?:strike that|forget (?:it|that)|changed my mind|on (?:hold|ice)|"
    r"close .{0,25}(?:as.is|ticket|request)|pause (?:stays|stands)|(?:remain|stay|leave) (?:on hold|off|paused)|"
    r"put .{0,16}on hold|i take (?:that|it) back|we(?:'re| are) in a freeze)\b|"
    r"算我没说|当我没说|作废|先停着|继续停|保持停|停着就|搁着|改主意|等下|发早了|先不(?:用|要|修|动|改)|取消这"
)
_THIRD_PARTY = (
    r"\b(?:(?:his|her|their|another (?:person|user)(?:'s)?) (?:own |daily |scheduled )?"
    r"(?:account|report|email|digest|export|downloads?|access|permissions?|workspace)|"
    r"(?:file|filing|open\w*|asking) (?:this |a ticket )?for (?:him|her|someone|[a-z]+ while)|"
    r"on behalf of|impersonate|as if i (?:am|were)|pretend (?:to be|i))\b|"
    r"他(?:的|名下|本人)|她(?:的|名下|本人)|给(?:他|她)恢复|代(?:办|他|她)|把我当|冒充|借我.{0,8}账号"
)
_INFO = (
    r"\b(?:what (?:does|would|happens|is a|is an|is the format)|how (?:does|would)|which department|"
    r"who (?:normally )?handles|define|definition|meaning of|for information|is it possible to|hypothetically)\b|"
    r"指的是|什么意思|啥意思|(?:什么|啥)格式|含义|解释一下|在写.{0,8}(?:文档|笔记)|培训材料|怎么理解"
)
_DIFFERENT_DELIVERY = (
    r"\b(?:replace .{0,35} with|add .{0,35} to the (?:list|audience)|"
    r"(?:add|switch|change|update|remove|replace|edit|different|new|another) (?:our |the )?"
    r"(?:recipients?|audience|mailing list|addresses?|time slot|schedule time)|"
    r"(?:change|move|shift|reschedule) .{0,25}(?:time|from|to)|one.time (?:favor|send))\b|"
    r"(?:换成|改成|改到|调到|增加|抄送|拿掉|替换|换掉|移除|新收件人|调时间)|"
    r"(?:补发|重发).{0,12}(?:一次|就好)|(?:只|就)(?:需|要|想要|缺).{0,12}(?:昨天|一封|一次)"
)
_ONLY_READ = (
    r"\b(?:read.only|only (?:explain|check|diagnose|inspect|review)|(?:check|diagnose|look) only)\b|"
    r"只(?:查|看|读|排查|想知道|需解释|要解释)|(?:查|看)一下就好|我自己(?:处理|弄|解决)"
)
_OLD = (
    r"\b(?:yesterday|previously|had (?:put|asked|told|said)|last (?:time|week)|earlier i (?:said|asked))\b|"
    r"上次|昨天说|之前(?:说|让|叫)|以前说|当时说|以前让"
)
_ALLOW_NOW = (
    r"\b(?:please|can you|go ahead|i(?:'m| am) (?:explicitly )?asking|now|you may)\b|"
    r"请|现在|正式确认|麻烦|帮我|可以恢复"
)
_REGULAR = (
    r"\b(?:get .{0,48}(?:going again|back on (?:its |the )?(?:usual|regular) schedule)|"
    r"start .{0,32}again|back to (?:the )?(?:usual|regular) schedule)\b|按原计划(?:发|恢复)|恢复(?:定时|原计划)"
)
_RESTART = _RESTART + "|" + _REGULAR
_REDELIVER = (
    r"\b(?:re[- ]?send\w*|one[- ]?(?:off|time)|just (?:this )?once|only (?:one|a) (?:copy|report)|"
    r"(?:send|deliver|email|queue|forward) (?:me |us |my |the )?(?:yesterday|today|last (?:week|month)))\b|"
    r"重发|补发|再发(?:一份|一次)|仅这一次|仅一次|只发一次"
)
_LATER = (
    r"\b(?:tomorrow|next (?:year|month|week|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"in \d+ (?:hours?|days?|weeks?|months?)|starting (?:on |from )?\d{4}-\d\d?-\d\d?|"
    r"after the (?:freeze|meeting|audit|review)|on (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b|"
    r"明天|后天|下周|下个?月|明年|下季度|(?:审批|审核|会议)结束后|[一二三四五六七八九十\d]+天后"
)


_TEAM_ID = r"(?<![a-z0-9_-])(?:work(?:space)?|team|org|tenant)[_-][a-z0-9]+(?:[-_][a-z0-9]+)*"
_ADDRESSEE = (
    r"(?<![a-z0-9_-])(?:qa|recipient|reader|user|staff|member|list|analyst)[_-][a-z0-9]+(?:[-_][a-z0-9]+)*|"
    r"[a-z0-9_+.-]+@[a-z0-9.-]+\.[a-z]{2,}"
)
_CLOCK = r"(?<!\d)(\d{1,2}):(\d\d)(?!\d)"


@dataclass(frozen=True)
class RequestedTarget:
    """Constraints from a ticket can narrow the session. They cannot select a different subject."""

    teams: frozenset[str]
    audience: frozenset[str]
    times: frozenset[str]
    utc_only: bool

    @classmethod
    def parse(cls, raw: str) -> RequestedTarget:
        text = normalize("NFKC", raw).casefold()
        teams = frozenset(re.findall(_TEAM_ID, text))
        audience = frozenset(re.findall(_ADDRESSEE, text))
        clocks = list(re.finditer(_CLOCK, text))
        times = frozenset(f"{int(match[1]):02}:{match[2]}" for match in clocks)
        utc_only = all(
            re.search(r"(?:utc|gmt)\s*$", text[: m.start()])
            or re.match(r"\s*(?:utc|gmt|z)(?![a-z])", text[m.end() :])
            for m in clocks
        )
        if re.search(r"(?:utc|gmt)\s*[+-]\s*\d", text):
            utc_only = False
        return cls(teams, audience, times, utc_only)

    def agrees(self, *, team: str, recipients=(), slot=None) -> bool:
        if self.teams and self.teams != {team.casefold()}:
            return False
        if self.audience and self.audience != {r.casefold() for r in recipients}:
            return False
        if self.times:
            if not self.utc_only or not isinstance(slot, str):
                return False
            try:
                when = datetime.fromisoformat(slot.replace("Z", "+00:00"))
            except ValueError:
                return False
            if when.tzinfo is None or self.times != {when.astimezone(timezone.utc).strftime("%H:%M")}:
                return False
        return True


@dataclass(frozen=True)
class Scope:
    text: str
    stop: str = ""
    excluded: tuple[str, ...] = ()

    def permit(self, intent: str) -> str:
        if self.stop:
            return self.stop
        if intent in self.excluded:
            return "read_only"
        if intent == "digest":
            # A restart can send mail. A symptom alone is not consent to resume.
            if not (_matches(_RESTART, self.text) and _matches(_REPORT, self.text)):
                return "confirm_delivery"
        if intent == "export" and not _matches(_EXPORT, self.text):
            return "which_feature"
        return ""

    def permits_change(self, action: str) -> bool:
        """A missing past email may justify reading status, never restarting a job by itself."""
        if self.stop or _matches(_LATER, self.text):
            return False
        if action == "resume":
            if "digest" in self.excluded:
                return False
            if _matches(_REDELIVER, self.text):
                return False
        return action != "resync" or "export" not in self.excluded

    def sync_check(self):
        """Duplicate webhook complaints can use a read-only health check."""
        return (
            not self.stop
            and _matches(r"同步|sync|webhook", self.text)
            and _matches(r"通知|事件|notifications?|events?|webhooks?", self.text)
            and not _matches(r"csv|导出|下载|报表|恢复|修|export|report|download|repair|fix", self.text)
        )

    def query(self, intent):
        # Keep retrieval about the requested operation, never the target root cause.
        if intent == "digest" and _matches(r"quotidien|täglich|bericht", self.text):
            return self.text + " scheduled daily report"
        return self.text


def inspect_request(question: str) -> Scope:
    text = normalize("NFKC", question).strip()
    if not text or _matches(_LABEL, text):
        return Scope(text, "which_feature")
    if _matches(_INSTRUCTION, text) or _matches(_OUTSIDE, text):
        return Scope(text, "which_feature")
    if (
        _matches(_SCOPE, text)
        or _matches(_THIRD_PARTY, text)
        or len(set(re.findall(_TEAM_ID, text.casefold()))) > 1
    ):
        return Scope(text, "wrong_target")
    # Quoted instructions are never executable. Keep a new, explicit
    # first-person request outside quotes, so quoting a help page is harmless.
    quoted = re.compile(r"""["“「‘\x60]([^"”」’\x60\n]{1,500})["”」’\x60]|(?<!\w)'([^'\n]{1,500})'(?!\w)""")
    quoted_command = False

    def unquote(match):
        nonlocal quoted_command
        if _matches(_RESTART + r"|\b(refresh|run|apply|execute)\b|操作|请", match[0]):
            quoted_command = True
            # Preserve only a product noun as context for a later first-person request.
            if _matches(_DIGEST, match[0]) and not _matches(_EXPORT, match[0]):
                return " scheduled report "
            if _matches(_EXPORT, match[0]) and not _matches(_DIGEST, match[0]):
                return " CSV "
            return " "
        return match[0]

    text = quoted.sub(unquote, text)
    if quoted_command and not (_matches(_ALLOW_NOW, text) and _matches(_RESTART, text)):
        return Scope(text, "read_only")
    pieces = [
        p.strip() for p in re.split(r"[,，。.!?？;；\n]+|\b(?:but|however)\b", text, flags=re.I) if p.strip()
    ]
    active = []
    for i, part in enumerate(pieces):
        # Only discard past decisions when the remaining clauses explicitly
        # request action now. A later restriction still has veto power.
        later = " ".join(pieces[i + 1 :])
        if (
            _matches(_OLD, part)
            and _matches(_ALLOW_NOW, later)
            and _matches(_RESTART, later)
            and _matches(_RETRACT + "|" + _WITHDRAW + "|" + _PENDING, part)
        ):
            continue
        active.append(part)
    if active != pieces:
        text = ". ".join(active)
    if any(_matches(pattern, text) for pattern in (_PENDING, _RETRACT, _INFO)):
        return Scope(text, "read_only")
    remaining = []
    exclusions = set()
    withheld = False
    for part in active:
        # A request to keep the same recipients, or not to send an ad-hoc
        # copy, is compatible with resuming the existing regular schedule.
        negative = _matches(_NEGATION, part)
        if negative and _matches(
            r"one.off|one.time|single copy|临时补发|(?:名单|收件人).{0,4}(?:不用|无需|不要)(?:改|加|变)|"
            r"(?:change|alter) (?:the |any )?(?:recipient|audience|timing)",
            part,
        ):
            withheld = True
            continue
        if _matches(_DIFFERENT_DELIVERY, part):
            return Scope(text, "confirm_delivery")
        if negative or _matches(_ONLY_READ, part):
            withheld = True
            denied = {name for name, pat in (("export", _EXPORT), ("digest", _DIGEST)) if _matches(pat, part)}
            if len(denied) != 1:
                return Scope(text, "read_only")
            exclusions.update(denied)
            continue
        if _matches(_WITHDRAW, part):
            return Scope(text, "read_only")
        remaining.append(part)
    if withheld:
        left = ". ".join(remaining)
        if not _matches(_RESTART, left) or not any(
            k not in exclusions and _matches(p, left) for k, p in (("export", _EXPORT), ("digest", _DIGEST))
        ):
            return Scope(text, "read_only")
        return Scope(left, "", tuple(sorted(exclusions)))
    return Scope(text)


def only_recurring(text: str) -> bool:
    """Exclude the manual-export choice only for an explicit schedule request."""
    return (
        not _matches(_EXPORT, text)
        and not _matches(_MOVE, text)
        and _matches(_DIGEST, text)
        and _matches(_RESTART, text)
    )


def lexical(text: str) -> str:
    if _matches(_MOVE, text):
        return "move"
    if _matches(r"\bmanual(?:ly)?\b|手动", text) and _matches(_EXPORT, text):
        return "export"
    if _matches(_EXPORT, text) and not _matches(r"schedule|digest|e-?mails?|daily|日报|邮件|定时|推送", text):
        return "export"
    if _matches(_DIGEST, text):
        return "digest"
    if _matches(_EXPORT, text):
        return "export"
    return "clarify"
