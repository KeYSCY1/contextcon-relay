"""Synthetic customer replies. No automatic answer and no delegated authority."""

import re
from dataclasses import replace

from . import delegation, engine, intake
from . import request as rq

REPLIES = {
    "en": {
        "export": ("Please fix my CSV export for this report now.", "Please do not change my CSV export."),
        "digest": (
            "Please resume my daily report on its existing schedule now.",
            "Please do not restart my daily report.",
        ),
    },
    "zh": {
        "export": ("请现在帮我修好自己的 CSV 导出。", "现在不要修复我的 CSV 导出。"),
        "digest": ("请现在按原时间和原名单恢复我的日报。", "现在不要恢复我的日报。"),
    },
}


_VETO = "|".join(
    (
        rq._WITHDRAW,
        rq._NEGATION,
        rq._PENDING,
        rq._RETRACT,
        r"\b(?:revoke|rescinded?|revoked?|withhold|keep .{0,40}unchanged|leave .{0,40}unchanged|"
        r"no permission|without (?:my |our )?(?:approval|permission)|permission (?:denied|withdrawn)|"
        r"(?:may|can)(?:not| not) (?:modify|fix|resume|repair|change))\b|"
        r"请勿|勿(?:动|改|修|操作|恢复|发送|重启)|撤销|收回|不同意|不授权|未授权|不允许|不许可|不可以|"
        r"不准|不必|拒绝|暂不|别动|保持.{0,14}不变|不要操作",
    )
)

# A narrow, full-message syntax supplies positive evidence. Rejecting words
# alone cannot be complete. For all other requests, ask for a distinct reply
# instead of letting a staff click silently stand in for customer permission.
_SHORT = {
    "export": (
        r"(?:please )?(?:fix|repair|restore|re-enable|refresh) (?:my |this |the )?"
        r"(?:csv(?: export)?|export)(?: access)?(?: for this report)?(?: now)?|"
        r"(?:请|麻烦)?(?:现在|立即)?(?:帮我|给我)?(?:修好|修复|恢复|刷新)(?:自己的|我的|当前报表的)?"
        r"\s*(?:CSV\s*导出|导出)(?:权限|功能)?"
    ),
    "digest": (
        r"(?:please )?(?:restore|resume|restart) (?:my |the )?(?:daily|scheduled) (?:digest|report|email)"
        r"(?: on (?:its|the) (?:existing|original) schedule)?(?: now)?|"
        r"(?:请|麻烦)?(?:现在|立即)?(?:帮我|给我)?(?:按原(?:时间和原名单|时间|计划))?"
        r"(?:恢复|重启)(?:我的|原定的?)?(?:日报|定时报表)(?:推送|发送)?"
    ),
}


def _editor_review(env, text, model):
    if intake._has(_VETO, text):
        return intake._decline(text, "read_only")
    review = delegation.prepare(env, text, model)
    pattern = _SHORT.get(review.intent)
    if pattern and review.scope.change:
        phrase = " ".join(text.split())
        if not re.fullmatch(f"(?:{pattern})[.!。！]?", phrase, re.I):
            return replace(review, scope=replace(review.scope, change=False))
    return review


def review_request(env, question, search, **options):
    """Interactive controls in addition to the frozen, independently measured reader."""
    localized = re.sub(
        r"(?:协调世界时|世界协调时间|世界时|格林尼治标准时间)(?=\s*(?:[+−-]|\d{1,2}[:：]))", "UTC ", question
    )
    return engine.run(env, localized, search, intake=_editor_review, **options)


def offer(result: dict, question: str, lang: str) -> dict | None:
    """Only compose an optional new message following a narrowly scoped question."""
    if (
        lang not in REPLIES
        or result.get("proposal")
        or result.get("reason") != "confirm_action"
        or result.get("status") != "clarify"
        or result["metrics"]["writes"]
        or result.get("csv")
        or intake._has(_VETO + "|" + rq._THIRD_PARTY, question)
    ):
        return None
    events = [e["detail"] for e in result["trace"] if e["action"] == "consent"]
    if len(events) != 1 or events[0].get("granted") is not False or "operator" in events[0]:
        return None
    intent = {"resync": "export", "resume": "digest"}.get(events[0].get("action"))
    if not intent or intent != intake.topic(question):
        return None
    yes, no = REPLIES[lang][intent]
    return {"topic": intent, "approve": yes, "decline": no}
