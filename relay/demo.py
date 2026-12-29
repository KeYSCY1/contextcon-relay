"""Public, synthetic demonstration cases. No fixture IDs or future events sent to a model."""

from __future__ import annotations

from dataclasses import replace
from functools import lru_cache

from .cases import Case, load_cases
from .experience import LESSONS, teach, validate

# Same symptoms can correspond to different states. These display names are fictional.
STORIES = [
    (
        "P01",
        "Clara Lee",
        "Brightline",
        "CSV export is locked",
        "We just upgraded our workspace, but exporting a CSV still asks us to upgrade. Can you help?",
        "CSV 导出仍被锁定",
        "工作区已经升级，可导出 CSV 时还提示要升级。能帮我们看看吗？",
    ),
    (
        "P02",
        "Noah Bell",
        "Paperkite",
        "Still asked to upgrade",
        "We just upgraded our workspace, but exporting a CSV still asks us to upgrade. Can you help?",
        "升级后仍有提示",
        "工作区已经升级，可导出 CSV 时还提示要升级。能帮我们看看吗？",
    ),
    (
        "P06",
        "Mina Park",
        "Fieldwork",
        "Download unavailable",
        "Our upgraded account can view the dashboard but CSV downloads are still locked.",
        "下载按钮不可用",
        "我们能查看付费看板，但下载 CSV 的按钮还是灰色的。",
    ),
    (
        "P05",
        "Daniel Wu",
        "Overland",
        "Export access changed",
        "We just upgraded our workspace, but exporting a CSV still asks us to upgrade. Can you help?",
        "导出过程中权限变化",
        "工作区已经升级，可导出 CSV 时还提示要升级。能帮我们看看吗？",
    ),
    (
        "P03",
        "Emma Reid",
        "Contour",
        "CSV after checkout",
        "I just paid for an upgrade, but I still can’t export our monthly report.",
        "付款后仍不能导出",
        "刚付完升级费用，还是不能导出月报。",
    ),
    (
        "D01",
        "Arun Shah",
        "Fold Studio",
        "Export stopped working",
        "CSV exports stopped after we changed plans twice. Which subscription is active?",
        "切换套餐后无法导出",
        "我们最近变更过两次套餐，现在 CSV 导出停了。",
    ),
    (
        "R01",
        "Ida Klein",
        "Daybreak",
        "Daily report missing",
        "Our scheduled report stopped arriving after a connection failure. Can you resume it?",
        "日报中断",
        "连接故障后日报没再送达，可以恢复吗？",
    ),
    (
        "R04",
        "Lena Fox",
        "Mosaic",
        "Scheduled email paused",
        "Our scheduled report stopped arriving after a connection failure. Can you resume it?",
        "邮件暂停",
        "连接故障后日报没再送达，可以恢复吗？",
    ),
    (
        "P10",
        "Theo Gray",
        "Northbank",
        "Locked after migration",
        "I can no longer download the CSV export after our account migration.",
        "迁移后无法导出",
        "账号迁移后 CSV 就不能再导出了。",
    ),
    (
        "W01",
        "Zoe Mills",
        "Keystone",
        "Wrong workspace?",
        "The team bought Pro but this workspace still has no CSV export.",
        "工作区范围有误",
        "团队买了 Pro，但这个工作区还是没法导出 CSV。",
    ),
]


@lru_cache(maxsize=1)
def public_cases():
    return {c.uid: c for c in load_cases()}


def story_list():
    return [
        {"id": uid, "name": name, "org": org, "title": [title, zh], "message": [body, body_zh]}
        for uid, name, org, title, body, zh, body_zh in STORIES
    ]


def story(uid: str, text="", lang="en", change="original") -> Case:
    story = next((s for s in story_list() if s["id"] == uid), None)
    if story is None or lang not in ("en", "zh"):
        raise ValueError("invalid_story")
    c = public_cases()[uid]
    state = dict(c.state)
    # Give each browser story an independent principal and workspace.
    state["authenticated_member"] = "demo-" + uid
    for k in ("target_workspace", "report_workspace", "paid_workspace"):
        if state.get(k):
            state[k] = state[k] + "-" + uid
    overrides = {
        "no_grant": {"csv_position": None},
        "seat_lost": {"on_commit": "seat_revoked"},
        "ack_only": {"on_commit": "ack_without_change"},
        "timeout": {"authority_read": "page_2_timeout"},
        "old_fix": {"client": "fixed-v2"},
        "original": {},
    }
    if change not in overrides or (change != "original" and uid != "P01"):
        raise ValueError("invalid_change")
    state.update(overrides[change])
    return replace(c, state=state, text=text.strip() or story["message"][lang == "zh"])


def memory_lesson(key: str):
    lesson = LESSONS[key]
    card, expert = teach(lesson)
    # The unsafe control intentionally omits one class of evidence. It only
    # executes in the isolated review harness. It can never enter the registry.
    omitted = {
        "pages": {"active_csv", "truncated"},
        "events": {"active_csv", "event_conflict"},
        "digest": {"audience_ok"},
    }[key]
    unsafe = replace(card, when=tuple((k, v) for k, v in card.when if k not in omitted))
    return {
        "id": key,
        "title": card.title,
        "body": card.summary,
        "version": card.version,
        "when": dict(card.when),
        "read": card.read,
        "action": card.action,
        "digest": card.digest,
        "expert": expert,
        "omitted": sorted(omitted),
        "unsafe": validate(unsafe),
        "review": validate(card),
    }
