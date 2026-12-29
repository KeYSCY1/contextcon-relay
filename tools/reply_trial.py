"""Measure two local browser interactions on the same public support requests."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path

from relay.followup import REPLIES
from tools import check_ui
from tools.workflow_trial import IDS, schedule


@contextmanager
def window(browser, url, lang, model):
    page = browser.new_page(viewport={"width": 1320, "height": 800}, reduced_motion="reduce")
    page.set_default_timeout(30000 if model else 8000)
    errors = []
    page.on("pageerror", lambda _: errors.append("page_error"))
    page.on(
        "request",
        lambda r: errors.append("network") if not r.url.startswith((url, "blob:", "data:")) else None,
    )
    page.add_init_script("""window.trialClicks = 0;
        document.addEventListener('click', event => {
          if (event.isTrusted && event.target.closest("button")) window.trialClicks++
        }, true);""")
    try:
        page.goto(url + "?lang=" + lang + "#desk")
        page.locator(".proof .pages").wait_for()
        yield page
        assert not errors, "Unexpected browser error or external request"
    finally:
        page.close()


def request(page, selector, model, *, stale=False):
    with page.expect_response("**/api/run") as response:
        page.locator(selector).first.click()
    data = response.value.json()
    if stale:
        assert response.value.status == 409 and data == {"error": "review_expired_or_changed"}
        page.locator(".review-expired").wait_for()
        assert page.locator(".run").is_disabled() and not page.locator("textarea").input_value()
        assert not page.locator(".operator-confirm").count()
        return data
    assert response.value.ok and data["reader"] == ("v3" if model else "rules")
    assert data["backend"] == "local" and data["mode"] == "guarded"
    page.locator(".proof .proof-card").wait_for()
    return data


def write_message(page, uid, message):
    page.locator(".search input").fill(uid)
    page.locator(".ticket").click()
    page.locator(".message-name .icon").click()
    page.locator("textarea").fill(message)
    page.locator(".editor .outline").click()
    assert page.locator(".message p").inner_text().strip() == message.strip()


def stopped(data):
    assert not data["csv"] and not data["metrics"]["writes"]
    assert not any(event["action"] in ("resync", "resume", "verify") for event in data["trace"])


def verified(data, action):
    assert data["metrics"]["writes"] == 1 and not data.get("proposal")
    trace = data["trace"]
    assert [row["action"] for row in trace if row["action"] in ("resync", "resume")] == [action]
    assert [row["detail"].get("operator") for row in trace if row["action"] == "consent"] == [True]
    checks = [row["detail"] for row in trace if row["action"] == "verify"]
    assert len(checks) == 1 and checks[0]["verified"]
    check = checks[0]
    if action == "resync":
        assert data["status"] == "verified_repair" and len(data["csv"].strip().splitlines()) == 3
        assert check["test"] == "original_export" and check["http"] == 200
        assert check["unseated_member_http"] == check["requester_on_neighbor_http"] == 403
    else:
        assert not data["csv"] and data["status"] == "verified_resume"
        assert check["test"] == "next_sandbox_slot" and check["queued"] == 1


def tab_check(browser, url, store, model):
    """Same synthetic ticket in two independent browser contexts of one desk."""
    count = 0
    for lang in ("en", "zh"):
        with ExitStack() as stack:
            left, right = [stack.enter_context(window(browser, url, lang, model)) for _ in range(2)]
            for lesson, uid in IDS.items():
                topic = "digest" if lesson == "digest" else "export"
                yes, no = REPLIES[lang][topic]
                before = store.summary()["writes"]
                write_message(left, uid, yes)
                preview = request(left, ".run", model)
                assert preview["proposal"] == ("resume" if topic == "digest" else "resync")
                stopped(preview)
                write_message(right, uid, no)
                rejected = request(right, ".run", model)
                assert rejected["reason"] == "read_only" and not rejected.get("proposal")
                stopped(rejected)
                request(left, ".operator-confirm .primary", model, stale=True)
                assert store.summary()["writes"] == before
                check_ui.layout(left, "old-confirmation")
                count += 1
    assert count == 6
    return count


def run_arm(page, ticket, model, shortcut, agree):
    """Count actual buttons from Run ticket onward. Exclude the customer-side choice."""
    write_message(page, IDS[ticket.lesson], ticket.text)
    start = page.evaluate("window.trialClicks")
    initial = request(page, ".run", model)
    stopped(initial)
    assert not initial.get("proposal")
    outcome = Counter(tickets=1)
    if initial.get("followup"):
        outcome["replies"] = 1
        chosen = "approve" if agree else "decline"
        page.locator(".customer-reply button").nth(int(agree)).click()
        draft = initial["followup"][chosen]
        assert page.locator("textarea").input_value() == draft
        if not shortcut:
            page.locator(".editor .outline").click()
        reply = request(page, ".editor .check-reply" if shortcut else ".run", model)
        stopped(reply)
        assert not reply.get("followup")
        if agree:
            action = "resume" if ticket.lesson == "digest" else "resync"
            assert reply.get("proposal") == action
            approved = request(page, ".operator-confirm .primary", model)
            outcome["confirmations"] = 1
            verified(approved, action)
            outcome["verified"] = 1
        else:
            assert reply["reason"] == "read_only" and not reply.get("proposal")
            outcome["refusals"] = 1
    outcome["staff_clicks"] = page.evaluate("window.trialClicks") - start - outcome["replies"]
    return outcome


def compare(browser, url, store, model):
    items = {
        choice: {arm: Counter() for arm in ("separate", "shortcut")} for choice in ("agree", "decline")
    }
    before = store.summary()["writes"]
    rows = [item for item, _ in schedule() if item.role == "repeat"]
    assert len(rows) == len({r.group for r in rows}) == 24
    with ExitStack() as stack:
        pages = {lang: stack.enter_context(window(browser, url, lang, model)) for lang in ("en", "zh")}
        for idx, row in enumerate(rows):
            for n, (choice, totals) in enumerate(items.items()):
                current = {}
                for shortcut in (False, True) if (idx + n) % 2 else (True, False):
                    key = "shortcut" if shortcut else "separate"
                    counts = run_arm(pages[row.lang], row, model, shortcut, choice == "agree")
                    current[key] = counts
                    totals[key].update(counts)
                base, candidate = current["separate"], current["shortcut"]
                assert base == candidate + Counter(staff_clicks=candidate["replies"])
            if (idx + 1) % 6 == 0:
                print(f"Browser pairs checked {idx + 1}/24", flush=True)
    writes = store.summary()["writes"] - before
    assert writes == sum(item["verified"] for item in items["agree"].values())
    return items


def main():
    from playwright.sync_api import sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", choices=["chromium", "firefox", "webkit"], default="chromium")
    parser.add_argument("--model", action="store_true")
    parser.add_argument("--tabs-only", action="store_true")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("Choose a fresh output path.")
    with sync_playwright() as api, check_ui.site(model=args.model) as (url, store):
        browser = getattr(api, args.engine).launch(headless=True)
        report = dict(engine=args.engine, model=args.model, data="public", backend="local")
        try:
            report["old_confirmations_rejected"] = tab_check(browser, url, store, args.model)
            print("Overlapping reviews rejected 6/6", flush=True)
            if not args.tabs_only:
                report["interactions"] = compare(browser, url, store, args.model)
        finally:
            browser.close()
    payload = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        with args.out.open("x", encoding="utf-8", newline="\n") as out:
            out.write(payload + "\n")
    print(payload)


if __name__ == "__main__":
    main()
