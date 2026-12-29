"""Synthetic development checks for the local lexical retriever.

These fixtures are separate from any product tickets. They should not be used
for blind evaluation, judging Meko, or estimating performance on real users.
"""

import unittest
from copy import deepcopy
from math import log

from relay.retrieval import canonical_query, rank

CARDS = [
    {
        "id": "a",
        "title": "Export blocked after plan upgrade",
        "tags": ["csv", "entitlements"],
        "body": "Check the complete permission list for the current workspace.",
    },
    {
        "id": "b",
        "title": "Team seats and member roles",
        "tags": ["seat", "assignment"],
        "body": "Check group permissions and the user's active license.",
    },
    {
        "id": "c",
        "title": "Subscription sync delay",
        "tags": ["webhook", "authorization"],
        "body": "Inspect delivery of the billing event after payment.",
    },
    {
        "id": "d",
        "title": "Scheduled report paused",
        "tags": ["schedule", "daily"],
        "body": "Check why a recurring CSV job has stopped.",
    },
    {
        "id": "e",
        "title": "Stale session",
        "tags": ["cache", "login"],
        "body": "Verify the report in a new browser session before refreshing.",
    },
]

# Five literal, five morphological, five Chinese, two mixed and three misspelled
# examples. The words and the markup contain no card identifiers.
POSITIVE = [
    ("literal", "CSV export blocked after upgrade", "a"),
    ("literal", "Team seat assignment", "b"),
    ("literal", "subscription webhook delay", "c"),
    ("literal", "My daily report is paused", "d"),
    ("literal", "stale session in the browser", "e"),
    ("forms", "Upgraded, but exporting still fails", "a"),
    ("forms", "Assigning licenses to teams", "b"),
    ("forms", "Subscriptions are not synchronizing after I paid", "c"),
    ("forms", "Scheduling has been suspended", "d"),
    ("forms", "The browsers keep showing cached sessions", "e"),
    ("zh", "我升级了套餐可是还是导不出来", "a"),
    ("zh", "团队成员的席位怎么分配", "b"),
    ("zh", "付款后授权同步有延迟", "c"),
    ("zh", "定时报表暂停了", "d"),
    ("zh", "浏览器里显示的是旧会话，可能是缓存", "e"),
    ("mixed", "工作区升级后 CSV 导出一直失败", "a"),
    ("mixed", "为什么 nightly CSV 定时任务暂停了", "d"),
    ("typo", "My exprot failed", "a"),
    ("typo", "schedulled reports", "d"),
    ("typo", "my sesion is stale", "e"),
]
NEGATIVE = [
    "",
    "   ",
    "How are you?",
    "The team needs help",
    "unknown feature",
    "Please check my account",
    "怎么修改头像",
    "今天天气怎么样",
    "I need a password reset",
    "Reset the printer after a paper jam",
    "my report is broken",
    "billing address and tax ID changes",
    "Where is my billing address?",
    "How can I change my email address?",
    "Please list all my paid subscriptions",
    "Can I order a duplicate invoice?",
    "Please send my bill again",
    "Which team do I contact for help?",
]


# A separate challenge set for the report, not a promise of semantic recall.
# Some off-topic prompts deliberately share a topic noun with a relevant card.
CHALLENGE = [
    ("The upgrade still won't let me export a spreadsheet", "a"),
    ("我已付费，为什么高级功能还是导不出", "a"),
    ("CSV doesn't work after renewal", "a"),
    ("Which teammate has a seat?", "b"),
    ("添加了同事但未分配许可证", "b"),
    ("I invited a colleague. How can I add them to the shared group?", "b"),
    ("Why isn't authorization synchronized?", "c"),
    ("续费之后权益一直没同步", "c"),
    ("The callback is running late", "c"),
    ("我的周报为什么停止推送了", "d"),
    ("The recurring job stopped", "d"),
    ("No report in my inbox this morning", "d"),
    ("重新登录后还是旧的内容，是否要刷新浏览器", "e"),
    ("The web client keeps old sessions", "e"),
    ("A fresh tab works but cached data won't change", "e"),
    ("Book a window seat on tomorrow's flight", None),
    ("How do I export contacts from my phone?", None),
    ("我想导出手机相册", None),
    ("我想退订短信服务", None),
    ("Can I change my home address?", None),
    ("My colleague wants a restaurant recommendation", None),
    ("I want to register a username", None),
    ("My laptop fan is loud", None),
    ("The office chair needs repair", None),
    ("Weather report for today", None),
]


def dev_scores(mode):
    hits = 0
    recall = 0
    for _, text, correct in POSITIVE:
        candidates = [c["id"] for c in rank(text, CARDS, mode=mode)]
        hits += candidates[:1] == [correct]
        recall += correct in candidates
    abstain = sum(not rank(text, CARDS, mode=mode) for text in NEGATIVE)
    return hits, recall, abstain


def report():
    for mode in ("bm25", "hybrid"):
        print(mode, "dev top1/top3/reject", dev_scores(mode), len(POSITIVE), len(NEGATIVE))
        hits = recalled = rejected = total = negatives = 0
        for text, expected in CHALLENGE:
            result = [x["id"] for x in rank(text, CARDS, mode=mode)]
            if expected is not None:
                total += 1
                hits += result[:1] == [expected]
                recalled += expected in result
            else:
                negatives += 1
                rejected += not result
        print(mode, "challenge top1/top3/reject", (hits, recalled, rejected), total, negatives)


class RetrievalTest(unittest.TestCase):
    def test_hybrid_topics(self):
        for kind, text, expected in POSITIVE:
            with self.subTest(kind=kind, text=text):
                self.assertEqual([c["id"] for c in rank(text, CARDS, 1, mode="hybrid")], [expected])

    def test_no_padding(self):
        for mode in ("hybrid", "bm25"):
            for text in NEGATIVE:
                with self.subTest(mode=mode, text=text):
                    self.assertEqual(rank(text, CARDS, mode=mode), [])
            self.assertEqual(len(rank("webhook", CARDS, limit=50, mode=mode)), 1)
            self.assertEqual(rank("webhook", CARDS, limit=0, mode=mode), [])
            self.assertEqual(rank("webhook", CARDS, limit=-1, mode=mode), [])
            self.assertEqual(rank("webhook", [], mode=mode), [])
            self.assertEqual(rank("webhook", [dict(id="x", title="", tags=[], body="")], mode=mode), [])

    def test_raw_bm25_is_literal(self):
        self.assertEqual(rank("席位", CARDS), [])
        self.assertEqual(rank("exprot", CARDS), [])
        self.assertEqual(rank("exporting", CARDS), [])
        cards = [
            dict(id="one", title="alpha", tags=[], body="beta"),
            dict(id="two", title="gamma", tags=[], body="beta"),
        ]
        result = rank("alpha", cards)
        self.assertAlmostEqual(result[0]["score"], log(2), places=7)
        self.assertEqual(rank("alpha alpha alpha", cards), result)
        self.assertEqual(rank("alpha", cards, mode="bm25"), result)

    def test_lexical_order_and_copies(self):
        cards = [
            dict(id="second", title="zinc", tags=["glass"], body="door"),
            dict(id="first", title="zinc", tags=["glass"], body="door"),
        ]
        before = deepcopy(cards)
        result = rank("zinc", cards, mode="hybrid")
        self.assertEqual([r["id"] for r in result], ["second", "first"])
        self.assertEqual([r["id"] for r in rank("zinc", cards, 1)], ["second"])
        result[0]["tags"].append("changed")
        self.assertEqual(cards, before)
        self.assertNotIn("score", cards[0])

    def test_metadata_is_never_an_index(self):
        cards = [
            dict(
                id="gold",
                title="toy product",
                tags=["toy"],
                body="green",
                confidential_note="secret",
                expected="key",
                score=999,
            )
        ]
        for mode in ("bm25", "hybrid"):
            self.assertEqual(rank("secret gold key", cards, mode=mode), [])
            self.assertLess(rank("toy", cards, mode=mode)[0]["score"], 999)
        with self.assertRaises(ValueError):
            rank("toy", cards, mode="cosine")

    def test_canonical_query(self):
        self.assertEqual(canonical_query("  升级后 ＣＳＶ 导出失败，csv exports "), "upgrade csv export fail")
        self.assertEqual(canonical_query("团队成员的席位"), "team member seat")
        self.assertEqual(canonical_query("天气怎么样"), "")
        self.assertEqual(canonical_query("the report is broken"), "")
        self.assertEqual(canonical_query("Amy <export@example.org> https://example.org/cache"), "")
        self.assertEqual(canonical_query("CSV on workspace 12345"), "csv workspace")
        self.assertEqual(canonical_query("entitlements 未分配"), "entitlement unassigned")
        value = canonical_query("浏览器 sessions 和 登录态")
        self.assertEqual(canonical_query(value), value)

    def test_fuzzy_is_discounted_and_short_tokens_do_not_fuzz(self):
        self.assertLess(
            rank("exprot", CARDS, mode="hybrid")[0]["score"], rank("export", CARDS, mode="hybrid")[0]["score"]
        )
        self.assertEqual(rank("CVS", CARDS, mode="hybrid"), [])
        self.assertEqual(rank("zinc door glass cable auto", CARDS, mode="hybrid"), [])

    def test_unknown_english_topics_remain_locally_searchable(self):
        cards = [dict(id="unrelated", title="Telescope", tags=["lens"], body="Focus knob")]
        self.assertEqual(rank("focus", cards, mode="hybrid")[0]["id"], "unrelated")
        self.assertEqual(canonical_query("focus"), "")

    def test_broad_question_keeps_multiple_candidates(self):
        result = rank("CSV", CARDS, mode="hybrid")
        self.assertEqual({c["id"] for c in result}, {"a", "d"})
        self.assertGreaterEqual(result[0]["score"], result[1]["score"])

    def test_incidental_body_match_does_not_fill_a_gap(self):
        docs = [dict(id="example", title="Lighting", tags=["lamp"], body="Keep the cabinet dry")]
        for mode in ("bm25", "hybrid"):
            self.assertEqual(rank("cabinet hinge", docs, mode=mode), [])
            self.assertEqual(len(rank("dry cabinet", docs, mode=mode)), 1)
            self.assertEqual(len(rank("cabinet lamp", docs, mode=mode)), 1)


if __name__ == "__main__":
    unittest.main()
