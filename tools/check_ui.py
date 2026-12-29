"""Browser-level acceptance tests against a throwaway offline desk.

Requires a built web/ and Playwright for Python with the selected engines.
Does not touch the user's running server, Meko credentials or saved history.
"""

from __future__ import annotations

import argparse
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from relay.cases import ROOT
from relay.desk import Desk
from relay.ledger import Store
from relay.server import LocalServer

SIZES = ((320, 640), (390, 844), (768, 1024), (1024, 768), (1280, 720), (1440, 900), (1920, 1080))


@contextmanager
def site(model=False, *, desk_factory=None):
    import contextlib

    local = ROOT / ".local"
    local.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=local, prefix="check-ui-") as folder:
        store = Store(Path(folder) / "desk.db")
        desk = desk_factory(store) if desk_factory else Desk(store, cloud=False)
        with (
            contextlib.nullcontext() if model else patch("relay.desk.model_online", return_value=False),
            LocalServer(0, desk) as http,
        ):
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                yield f"http://127.0.0.1:{http.server_port}/", store
            finally:
                http.shutdown()
                thread.join(timeout=5)


def layout(page, title):
    # Horizontal overflow of a deliberate scroll region such as a report table is OK.
    page.evaluate("() => document.fonts.ready")
    info = page.evaluate("""() => {
        const root = document.documentElement;
        const broken = Array.from(document.querySelectorAll(
          '.header-inner, .desk-grid, .workspace, .pages, .proof-card, .rail, .exec-left, .panel, .page-head, .tip, .history-stats, .ready, .metric, .lesson-tabs, dialog[open], .dialog-content, .pref-cards, .conditions, .lab-enable, .test-rows, .work-head, .experiment-grid, .preview-settings, .candidate-review, .chart-verification, .synthetic-chart, .receipt-grid'
        )).filter(e => e.clientWidth > 0 && e.scrollWidth - e.clientWidth > 2)
            .map(e => [e.className,e.scrollWidth,e.clientWidth]);
        return {width:root.clientWidth,overflow:root.scrollWidth-root.clientWidth,broken};
    }""")
    if info["overflow"] > 1 or info["broken"]:
        raise AssertionError((title, info))


def check(page, url, store, *, lang, shots, model, quick):
    failures = []
    page.on("pageerror", lambda e: failures.append(str(e)[:80]))
    page.on(
        "response", lambda r: failures.append((r.status, urlsplit(r.url).path)) if r.status >= 400 else None
    )
    page.on(
        "request",
        lambda r: (
            failures.append("external_request") if not r.url.startswith((url, "blob:", "data:")) else None
        ),
    )
    page.set_default_timeout(6000 if not model else 30000)
    page.add_init_script(f"localStorage.setItem('relay.language','{lang}')")
    page.goto(url)
    page.locator(".proof .pages").wait_for()

    def click(selector):
        page.locator(selector).first.click()

    def snap(name):
        if shots:
            shots.mkdir(exist_ok=True, parents=True)
            page.screenshot(path=shots / (name + "-" + lang + ".png"), animations="disabled")

    def resize(w, h, section):
        page.set_viewport_size({"width": w, "height": h})
        layout(page, section)

    def run(status, reason=None):
        with page.expect_response("**/api/run") as event:
            click(".run")
        value = event.value.json()
        if value.get("status") != status or (reason and value.get("reason") != reason):
            raise AssertionError((status, reason, value.get("status"), value.get("reason")))
        page.locator(".proof .proof-card").wait_for()
        page.locator(".work-head .status").wait_for()
        return value

    def nav(i):
        page.locator("nav button").nth(i).click()

    def items(section):
        for w, h in SIZES if not quick else (SIZES[1], SIZES[4]):
            resize(w, h, section)
            if (w, h) in (SIZES[1], SIZES[4], SIZES[5]):
                snap(section + "-" + str(w))
        resize(1280, 720, section)

    items("desk")
    click(".source-button")
    page.locator(".pref-cards").wait_for()
    resize(320, 640, "settings")
    click("dialog header .icon")
    click(".mobile-list")
    page.locator(".search input").fill("Noah")
    assert page.locator(".ticket").count() == 1
    click(".ticket")
    assert run("blocked", "not_in_plan")["metrics"]["writes"] == 0
    assert not page.locator(".validation .link").count()
    layout(page, "mobile-block")
    click(".mobile-list")
    page.locator(".search input").fill("Clara")
    click(".ticket")
    data = run("verified_repair", "exported")
    assert data["used"] == "pages" and data["metrics"]["writes"] == 1
    assert bool(data["metrics"]["calls"]) == model
    assert data["facts"]["position"] == 11
    layout(page, "mobile-success")
    with page.expect_download() as info:
        click(".validation .link")
    assert info.value.path().read_text(encoding="utf8").splitlines() == [
        "report,period,value",
        "Monthly revenue,2026-11,13280",
        "Monthly revenue,2026-12,14820",
    ]
    click(".run-data")
    page.locator("dialog .trace-list").wait_for()
    layout(page, "mobile-trace")
    assert page.locator("dialog details").count() >= 7
    with page.expect_download() as event:
        click("dialog footer .outline")
    item = json.loads(event.value.path().read_text(encoding="utf8"))
    assert item["status"] == "verified_repair" and item["backend"] == "local"
    page.keyboard.press("Escape")
    resize(1280, 720, "preset")
    if not quick:
        for variant, status, reason in [
            ("ack_only", "escalate", "verification_failed"),
            ("seat_lost", "blocked", "changed"),
            ("timeout", "inconclusive", "incomplete"),
            ("no_grant", "blocked", "not_in_plan"),
            ("old_fix", "escalate", "unsupported_fault"),
        ]:
            page.locator(".try-top select").select_option(variant)
            result = run(status, reason)
            assert not result["csv"] and result["metrics"]["writes"] == 0
    page.locator(".try-top select").select_option("original")
    click(".message-name .icon")
    marker = "do-not-persist-ticket"
    page.locator("textarea").fill("Please do not change my CSV export. " + marker)
    click(".editor .outline")
    custom = run("clarify")
    assert not custom["csv"] and not custom["metrics"]["writes"] and marker not in json.dumps(custom)
    assert store.recent()[0]["ticket"] == "CUSTOM"
    assert not page.locator(".operator-confirm").count()
    assert custom.get("reader") == ("v3" if model else "rules")
    for refusal in (
        "CSV导出有问题，请勿修改。",
        "CSV export failed. Please leave all permissions unchanged.",
    ):
        click(".message-name .icon")
        page.locator("textarea").fill(refusal)
        click(".editor .outline")
        declined = run("clarify", "read_only")
        assert not declined.get("proposal") and not declined.get("followup")
        assert not declined["metrics"]["writes"] and not declined["csv"]
    for side in ("decline", "approve"):
        click(".message-name .icon")
        page.locator("textarea").fill("My CSV export stopped working.")
        click(".editor .outline")
        pending = run("clarify", "confirm_action")
        assert "proposal" not in pending and pending["followup"]["topic"] == "export"
        assert not pending.get("csv") and not pending["metrics"]["writes"]
        before_reply = store.summary()
        page.locator(".customer-reply button").nth(int(side == "approve")).click()
        assert page.locator("textarea").input_value() == pending["followup"][side]
        assert store.summary() == before_reply
        if side == "approve":
            draft = page.locator("textarea")
            draft.fill("  ")
            assert page.locator(".check-reply").is_disabled()
            draft.fill(pending["followup"][side])
            resize(320, 640, "review-reply")
            snap("reply-320")
            resize(1280, 720, "review-reply")
        click(".editor .outline")
        if side == "decline":
            declined = run("clarify", "read_only")
            assert not declined["metrics"]["writes"] and not declined.get("proposal")
        else:
            proposed = run("clarify", "confirm_action")
            assert proposed["proposal"] == "resync" and not proposed["metrics"]["writes"]
            with page.expect_response("**/api/cancel"):
                click(".operator-confirm .link")
            page.locator(".operator-confirm").wait_for(state="hidden")
    click(".message-name .icon")
    page.locator("textarea").fill("Please repair my CSV export now.")
    click(".editor .outline")
    preview = run("clarify", "confirm_action")
    assert preview["proposal"] == "resync" and not preview["metrics"]["writes"]
    with page.expect_response("**/api/cancel") as revoked:
        click(".operator-confirm .link")
    assert revoked.value.json() == {"cancelled": True}
    page.locator(".operator-confirm").wait_for(state="hidden")
    updated = run("clarify", "confirm_action")
    assert updated["run_id"] != preview["run_id"] and updated["proposal"] == "resync"
    with page.expect_response("**/api/run") as action:
        click(".operator-confirm .primary")
    fixed = action.value.json()
    assert fixed["status"] == "verified_repair" and fixed["metrics"]["writes"] == 1
    assert not fixed.get("proposal")
    click(".message-name .icon")
    page.locator("textarea").fill("My CSV export stopped working.")
    click(".editor .outline")
    first = run("clarify", "confirm_action")
    page.locator(".customer-reply button").nth(1).click()
    page.locator("textarea").fill(first["followup"]["decline"])
    with page.expect_response("**/api/run") as response:
        click(".check-reply")
    declined = response.value.json()
    assert declined["reason"] == "read_only" and not declined.get("proposal")
    assert not declined["metrics"]["writes"] and not declined["csv"]
    assert page.locator(".message p").inner_text().strip() == first["followup"]["decline"]
    page.locator(".search input").fill("D01")
    click(".ticket")
    click(".message-name .icon")
    page.locator("textarea").fill("Please fix my CSV export.")
    click(".editor .outline")
    review = run("clarify", "confirm_action")
    assert review["proposal"] == "resync"
    page.locator('.memory-card[data-lesson="events"]').wait_for()
    assert page.locator(".memory-card .pill").inner_text() == (
        "待客服确认" if lang == "zh" else "Awaiting review"
    )
    with page.expect_response("**/api/cancel"):
        click(".operator-confirm .link")
    nav(1)
    page.locator(".lab-grid").wait_for()
    items("lab")
    for i, n in enumerate((4, 3, 2)):
        page.locator(".lesson-tabs button").nth(i).click()
        with page.expect_response("**/api/review") as event:
            click(".tip button")
        assert not event.value.json()["passed"]
        page.locator(".tip.amber").wait_for()
        assert page.locator(".test-rows details").count() == n
        with page.expect_response("**/api/review"):
            click(".tip.amber button")
        page.locator(".tip.violet").wait_for()
    before = store.summary()["runs"]
    click(".lab-page .page-head .primary")
    for op in ("account", "schedule", "resume", "verify"):
        click(f'dialog [data-op="{op}"]')
    page.locator("dialog .review-ready").wait_for()
    page.locator("dialog .release-record").wait_for()
    items("handoff-review")
    click("dialog .release-record summary")
    with page.expect_download() as event:
        click("dialog .release-record .link")
    proof = json.loads(event.value.path().read_text(encoding="utf8"))
    assert proof["verified"] and proof["artifact"]["bytes"] == 720
    with page.expect_response("**/api/handoff") as event:
        click("dialog footer .primary")
    outcome = event.value.json()["transfer"]
    assert outcome["enabled"]["used"] == "digest"
    assert outcome["enabled"]["passed"] and outcome["enabled"]["writes"] == 1
    assert outcome["omitted"]["status"] == "escalate" and outcome["omitted"]["writes"] == 0
    assert outcome["lookalike"]["passed"] and outcome["lookalike"]["writes"] == 0
    buttons = page.locator("dialog .transfer-rows button")
    buttons.first.wait_for()
    assert buttons.count() == 3
    items("handoff-replay")
    buttons.last.click()
    click("dialog .transfer-detail summary")
    assert page.locator("dialog .trace-list details").count() >= 4
    page.keyboard.press("Escape")
    assert store.summary()["runs"] == before
    click(".new-incident")
    page.locator(".experiment-grid").wait_for()

    def experiment(selector):
        with page.expect_response("**/api/preview") as event:
            click(selector)
        data = event.value.json()
        page.locator(".reset-experiment:enabled").wait_for()
        return data

    def teach():
        for operation in ("inspect", "rebuild", "verify"):
            result = experiment(f'[data-action="{operation}"]')
        assert result["validation"]["tested"] == 9 and not result["candidate"]["eligible"]
        assert result["demo"]["values"] == [29, 44, 36, 53, 48, 71]
        assert not page.locator(".accept-candidate").count()

    teach()
    click(".probe-log summary")
    items("preview")
    click(".probe-log summary")
    assert experiment(".full-check")["candidate"]["eligible"]
    trial = experiment(".accept-candidate")["transfer"]
    assert trial["after"]["values"] == [61, 46, 55, 62, 81, 69]
    trials = page.locator(".new-trials button")
    trials.first.wait_for()
    assert trials.count() == 5
    items("trial")
    for i in range(5):
        trials.nth(i).click()
        assert page.locator(".bars b").count() == (6 if i == 1 else 0)
    experiment('[data-fault="triple"]')
    teach()
    partial = experiment('[data-depth="pair"]')
    assert partial["validation"]["tested"] == 35 and not partial["candidate"]["eligible"]
    assert experiment(".full-check")["validation"]["mismatches"] == 4
    page.locator(".counter").wait_for()
    assert not page.locator(".accept-candidate").count()
    items("counter")
    revision = experiment(".refine-rule")
    assert revision["candidate"]["eligible"] and not revision["candidate"]["approved"]
    assert revision["revision"]["base_wrong"] == 4
    assert revision["revision"]["false_actions"] == revision["revision"]["missed"] == 0
    assert revision["revision"]["checked"] == 65
    page.locator(".revision-results").wait_for()
    items("refined")
    fresh = experiment(".accept-candidate")["transfer"]
    assert fresh["near"]["status"] == "exception" and fresh["near"]["writes"] == 0
    assert fresh["after"]["values"] == [61, 46, 55, 62, 81, 69]
    trials.nth(2).click()
    assert page.locator(".bars b").count() == 0
    assert page.locator(".validation-scope").get_attribute("data-held") == "false"
    assert page.locator(".delta-fact").count() == 1
    assert page.locator(".learned-exception .fact-tags span").count() == 3
    trials.nth(1).click()
    items("fresh")
    click(".adjust")
    assert len(experiment(".condition-builder input")["required"]) == 1
    assert not page.locator(".candidate-review .depth").count()
    assert page.locator(".select-release").is_disabled()
    experiment('[data-fault="none"]')
    preset = experiment(".select-release")
    assert preset["required"] == ["staged_manifest"] and preset["exception"] == "triple"
    teach()
    assert experiment(".full-check")["validation"]["mismatches"] == 16
    release = experiment(".refine-rule")
    assert release["revision"]["held_positive"] == 8
    assert not page.locator(".cloud-preview-option").count()
    items("portable")
    delivered = experiment(".accept-candidate")["transfer"]
    assert delivered["after"]["verified"] and delivered["near"]["writes"] == 0
    assert delivered["withdrawn"]["writes"] == 0
    assert all(row["validation_only"] for row in delivered.values())
    assert page.locator(".validation-scope").get_attribute("data-held") == "true"
    trials.nth(2).click()
    assert page.locator(".delta-fact").count() == 1
    assert page.locator(".validation-scope").get_attribute("data-held") == "true"
    assert "→" in page.locator(".delta-fact").inner_text()
    trials.nth(1).click()
    assert not page.locator(".delta-fact").count()
    if page.locator(".condition-builder").count():
        click(".adjust")
    page.evaluate("window.scrollTo(0,0)")
    items("relayed")
    assert store.summary()["runs"] == before
    nav(1)
    click(".lab-enable .switch")
    click(".lab-page .page-head .outline")
    page.locator(".workspace .run").wait_for()
    if not model:
        assert run("escalate")["used"] is None
    nav(1)
    assert page.locator(".lab-enable .switch").get_attribute("aria-checked") == "false"
    click(".lab-page .page-head .primary")
    for op in ("account", "schedule", "resume", "verify"):
        click(f'dialog [data-op="{op}"]')
    page.locator("dialog .review-ready").wait_for()
    click("dialog footer .primary")
    page.locator("dialog .lesson-hidden").wait_for()
    click("dialog footer .primary")
    assert run("verified_resume")["used"] == "digest"
    assert page.locator(".validation").is_visible() and not page.locator(".validation button").count()
    with page.expect_response("**/api/reports") as payload:
        nav(2)
    data = payload.value.json()
    page.locator(".bench-page .metrics").wait_for()
    items("bench")
    for live, key in enumerate(("paired_live", "pairs")):
        page.locator(".segmented button").nth(live).click()
        picker = page.locator(".experiment-picker select")
        versions = {"old": data[key]["summary"]}
        if key + "_v2" in data:
            versions["new"] = data[key + "_v2"]["summary"]
        remote = key == "paired_live"
        study = data.get("shift_live" if remote else "shift_models")
        if study and "methods" in study:
            versions["shift"] = study["methods"]["v3"]
            if not remote:
                versions["shift-v2"] = study["methods"]["v2"]
        for version, results in versions.items():
            picker.select_option(version)
            arms = results["arms"]
            comparisons = ["first", "hidden"]
            if not (remote and version == "shift"):
                comparisons.extend(["compact", "sop"])
            assert page.locator("[data-baseline]").count() == len(comparisons)
            if version.startswith("shift"):
                assert str(results["verified_transfers"]) in page.locator(".transport-proof").inner_text()
                if not remote:
                    risk = results["withheld_local"]
                    assert f"{risk['wrong_write']} / {risk['n']}" in page.locator(
                        ".reverse-proof"
                    ).inner_text() or (
                        str(risk["wrong_write"]) in page.locator(".reverse-proof").inner_text()
                        and str(risk["n"]) in page.locator(".reverse-proof").inner_text()
                    )
            for base in comparisons:
                click(f"[data-baseline={base}]")
                assert page.locator(f"[data-baseline={base}]").get_attribute("aria-pressed") == "true"
                assert page.locator("tr.compared").count() == 1
                numbers = page.locator(".metric h2").first.inner_text()
                for condition in ("repeat", base):
                    expected = arms[condition]["mean"]["ms"]
                    assert ("—" if expected is None else f"{expected / 1000:.2f}") in numbers
    assert page.locator(".transfers tbody tr").count() == (3 if "handoff_three" in data else 2)
    assert page.locator(".control-report tbody tr").count() == 2
    controls = (data.get("controls_v2") or data["controls"])["repeat"]["arms"]
    for i, method in enumerate(("contract", "guarded")):
        steps = page.locator(".control-report tbody tr").nth(i).locator("td").nth(3).inner_text()
        assert float(steps) == controls[method]["mean"]["steps"]
    for i, key in enumerate(k for k in ("holdout_v2", "holdout", "development") if k in data):
        page.locator(".evaluation .trial-pick button").nth(i).click()
        model = data[key]["methods"]["guarded"]
        assert page.locator(".evaluation tbody tr").count() == len(data[key]["methods"])
        assert (
            page.locator(".evaluation tr.featured td").nth(1).inner_text()
            == f"{model['pass']} / {model['n']}"
        )
    versions = [("consent_v2", "delegation", 3), ("consent", "guarded", 4)]
    for name, method, length in versions:
        if name not in data:
            continue
        if "consent_v2" in data and "consent" in data:
            view = "current" if name == "consent_v2" else "past"
            click(f"[data-consent={view}]")
        assert page.locator(".consent-study tbody tr").count() == length
        series = data[name]["arms"][method]
        assert (
            page.locator(".consent-study tr.featured td").nth(5).inner_text()
            == f"{series['both']} / {series['pairs']}"
        )
    if "history_verified" in data and "history_plain" in data:
        for kind in ("topic", "verified"):
            click(f"[data-history={kind}]")
            trial = data["history_verified" if kind == "verified" else "history_plain"]
            assert page.locator(".archive-proof tbody tr").count() == trial["groups"]
            assert (
                page.locator(".archive-proof .takeaway b")
                .inner_text()
                .startswith(f"{trial['linked']} / {trial['groups']}")
            )
    click(".score-link")
    page.locator(".sc-top .panel").first.wait_for()
    assert page.locator(".sc-stat strong").count() == 3
    expected = (data.get("holdout_v2") or data["holdout"])["methods"]["guarded"]
    stable = 100 * expected["all_seeds_pass"] / expected["unique_tickets"]
    assert page.locator(".sc-stat strong").first.inner_text() == f"{stable:.1f}%"
    if "consent" in data:
        reading = data.get("consent_v2", data["consent"])["arms"]
        withheld = (reading.get("delegation") or reading["guarded"])["roles"]["withheld"]
        assert (
            page.locator(".sc-stat strong").nth(1).inner_text()
            == f"{100 * withheld['wrong_write'] / withheld['n']:.1f}%"
        )
    items("score")
    if "tickets" in data:
        metrics = data["tickets"]
        summary = page.locator(".sc-inventory summary")
        assert f"{metrics['records']:,}" in summary.inner_text()
        summary.click()
        inventory = page.locator(".sc-inventory")
        assert inventory.locator("strong").all_inner_texts() == [
            str(metrics["development"]),
            str(metrics["handoff"]),
            str(metrics["blind"]["records"]),
        ]
        assert f"{metrics['blind']['runs']:,}" in inventory.inner_text()
        assert str(metrics["public"]["distinct_inputs"]) in inventory.inner_text()
        items("inventory")
        summary.click()
    if "editor" in data:
        group = page.locator(".sc-editor")
        study = data["editor"]["arms"]
        for index, key in ((1, "with_reply"), (0, "without_reply")):
            group.locator(".trial-pick").first.locator("button").nth(index).click()
            previous, candidate = (study[n][key] for n in ("short", "letter"))
            counts = group.locator(".sc-deltas strong")
            assert counts.first.inner_text() == f"{previous['repaired']} → {candidate['repaired']}"
            assert (
                counts.last.inner_text()
                == f"{previous['total']['operator_clicks']} → {candidate['total']['operator_clicks']}"
            )
            if index:
                wait = group.locator(".trial-pick").last
                before = group.locator(".sc-wait b").inner_text()
                wait.locator("button").nth(1).click()
                assert before != group.locator(".sc-wait b").inner_text()
                items("approval-wait")
            else:
                assert group.locator(".trial-pick").count() == 1
    if "receiver_live" in data and "receiver_offline" in data:
        case = data["receiver_offline"]["results"][0]
        assert data["receiver_live"]["completed"] == 4
        for field in ("absent", "historical", "local", "remote"):
            click(f"[data-rule={field}]")
            result = case[field] if field != "remote" else data["receiver_live"]["results"][0]["counts"]
            text = page.locator(".sc-receiver .sc-deltas strong").all_inner_texts()
            assert text == [
                f"{result['repairs']} / {result['needed']}",
                f"{result['stops']} / {result['states'] - result['needed']}",
                str(result["wrong_writes"]),
            ]
        items("independent-review")
    if "preview_transfer_v2" in data:
        page.locator(".sc-fresh").wait_for()
        assert data["preview_transfer_v2"]["distinct_reader_sessions"] == 2
    trials = {"old": data["paired_live"]["summary"]}
    if "paired_live_v2" in data:
        trials["new"] = data["paired_live_v2"]["summary"]
    if "shift_live" in data:
        trials["shift"] = data["shift_live"]["methods"]["v3"]
        assert page.locator(".sc-detail select").input_value() == "shift"
    for version, summary in trials.items():
        page.locator(".sc-detail select").select_option(version)
        refs = summary["arms"]
        expected = f"{summary['verified_transfers']} / {refs['repeat']['n']}"
        assert page.locator(".sc-stat strong").nth(2).inner_text() == expected
        measures = ("first", "hidden") if version == "shift" else ("first", "compact", "hidden")
        assert page.locator("[data-score]").count() == len(measures)
        for compare in measures:
            click(f"[data-score={compare}]")
            assert page.locator(f"[data-score={compare}]").get_attribute("aria-pressed") == "true"
            assert (
                page.locator(".sc-note strong").inner_text()
                == f"{refs[compare]['experts']} → {refs['repeat']['experts']}"
            )
            shown = page.locator(".sc-bars").inner_text()
            for ref in (refs[compare], refs["repeat"]):
                assert f"{ref['auto_pass']}/{ref['n']}" in shown
                assert f"{ref['mean']['ms'] / 1000:.2f} s" in shown
    nav(3)
    page.locator(".history-table td").first.wait_for()
    items("history")
    assert page.locator(".followup tbody tr").count() == 4
    if not quick:
        click(".followup [data-outcome=verification_failed] button")
        page.locator("dialog details").first.wait_for()
        assert "P01" in page.locator("dialog h2").inner_text()
        page.keyboard.press("Escape")
    click(".history-table td .link")
    page.locator("dialog details").first.wait_for()
    assert marker not in page.inner_text("body")
    page.keyboard.press("Escape")
    click(".lang")
    assert page.locator("html").get_attribute("lang").startswith("en" if lang == "zh" else "zh")
    assert not failures, failures
    print(lang, "passed", len(SIZES) if not quick else 2, "widths", flush=True)


def chart_only(browser):
    """No credentials. Exercise a new installation with only the chart lesson provisioned."""
    from functools import partial

    from relay import portable
    from relay.meko import MekoError
    from tests.test_portable import ACK, Fake

    with TemporaryDirectory() as folder:
        root = Path(folder) / "preview"
        client = Fake()
        client.close = lambda: None
        portable.stage(client, root=root, confirmation=ACK)
        portable.promote(client, root=root, confirmation=ACK)
        before = client.calls.copy()

        def desk_factory(store):
            return Desk(store, cloud=True, max_live=2, client_factory=lambda **_: client)

        with (
            patch("relay.desk.connect", return_value=client),
            patch("relay.desk.load_registry", return_value={}),
            patch("relay.desk.read_snapshot", side_effect=MekoError("missing_snapshot")),
            patch.object(portable, "enabled", partial(portable.enabled, root=root)),
            patch.object(portable, "live_transfer", partial(portable.live_transfer, root=root)),
            site(desk_factory=desk_factory) as (url, _),
        ):
            page = browser.new_page(reduced_motion="reduce")
            page.set_default_timeout(7000)
            try:
                page.goto(url + "?lang=en#preview")
                for selector in (
                    ".select-release",
                    '[data-action="inspect"]',
                    '[data-action="rebuild"]',
                    '[data-action="verify"]',
                    ".full-check",
                    ".refine-rule",
                ):
                    with page.expect_response("**/api/preview") as event:
                        page.locator(selector).click()
                    assert event.value.ok
                    page.locator(".reset-experiment:enabled").wait_for()
                with page.expect_response("**/api/preview-live") as event:
                    page.locator(".cloud-preview-option .outline").click()
                data = event.value.json()
                assert data["remaining"] == 1 and data["transfer"]["after"]["verified"]
                assert "mock-lesson" not in json.dumps(data) and client.pack not in json.dumps(data)
                page.locator(".release-proof").wait_for()
                assert page.locator(".bars b").count() == 6
                assert "snapshot" not in page.locator(".source-button").inner_text().lower()
                page.locator(".source-button").click()
                assert page.locator(".pref-cards button").nth(1).is_disabled()
                assert client.calls - before == {
                    "conversation_create": 1,
                    "context_search": 1,
                    "knowledgebase_search": 1,
                    "artifact_get": 1,
                }
                print("Chart-only installation passed (offline fake)", flush=True)
            finally:
                page.close()


def main():
    from playwright.sync_api import sync_playwright

    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engines", nargs="+", choices=["chromium", "firefox", "webkit"], default=["chromium"])
    p.add_argument("--langs", nargs="+", choices=["en", "zh"], default=["en", "zh"])
    p.add_argument("--model", action="store_true")
    p.add_argument("--quick", action="store_true")
    p.add_argument("--shots", action="store_true")
    args = p.parse_args()
    with sync_playwright() as api:
        for name in args.engines:
            browser = getattr(api, name).launch(headless=True)
            print(name, browser.version, flush=True)
            try:
                chart_only(browser)
                for lang in args.langs:
                    with site(model=args.model) as (url, store):
                        page = browser.new_page(accept_downloads=True, reduced_motion="reduce")
                        try:
                            check(
                                page,
                                url,
                                store,
                                lang=lang,
                                shots=ROOT / ".local" / "qa" / name if args.shots else None,
                                model=args.model,
                                quick=args.quick,
                            )
                        finally:
                            page.close()
            finally:
                browser.close()


if __name__ == "__main__":
    main()
