# Run Relay

## Start offline

Open a terminal in the extracted project root. Use **Python 3.11+** with SQLite, a writable directory and a modern browser. The release includes the built web app and fonts. No account, model, GPU or package installation is required.

```sh
python -B -m relay.server --offline
```

Open `http://127.0.0.1:18450/?lang=en#desk`. Use `python3` if needed. The server binds to loopback and saves history in `.local/desk.sqlite3`. Stop with Ctrl+C. If the port is busy, append `--port 18451` and change the browser address to match.

1. The initial **P01** result is a recording. Under **Local examples**, click **Run again**. Look for CSV at position 11 and a successful customer check.
2. Select **Same message, different plan** and run **P02**. The plan lacks CSV. Expect a refusal and zero changes.
3. In **Memory lab**, choose **Missing entitlements → Teach a fix**. Check the workspace, read all entitlements, refresh the cache and verify as the customer. Choose **Approve & replay locally**. Expect a repair, a handoff when the fix is hidden, and a refusal for the lookalike.

The scorecard at `#score` shows saved experiments. To run local checks in a second terminal, use

```sh
python -B -m unittest discover -q
python -B -m tools.review_evidence
```

The second command replays 32 public cases in temporary SQLite. Expect eight verified repairs. Compare the totals and SHA-256 with the [release receipt](../agents/runs/release.json). For PostgreSQL, install Psycopg 3 and append `--pg-bin PATH_TO_POSTGRES_BIN` using a local installation with `initdb`, `pg_ctl` and `postgres`. It starts a disposable loopback cluster.

## Repeat the public comparisons

Run from the project root. No web server or Meko credentials are needed. Choose fresh output filenames.

```sh
python -B -m tools.shift_trial --out rules.json
python -B -m tools.portable_trial
```

The first replays [24 public pairs](../agents/research/shift-pairs.json) with rules. In [our reference run](../agents/runs/shift-rules.json), `methods.rules.arms.repeat.auto_pass` was 21 and `methods.rules.withheld_local.wrong_write` was 10. The second rebuilds the separately approved chart fix and checks 144 configurations.

With the [local model](#optional-local-model-and-frontend-rebuild) running, use

```sh
python -B -m tools.shift_trial --models --out models.json
```

Compare `repeat`, `hidden` and `compact` under `methods.v3.arms` with the [local model results](../agents/runs/shift-models.json). V2 and V3 each use three seeds, giving 72 trials per condition. Timings vary by machine. The [Meko comparison](EVIDENCE.md) used a single seed and live searches.

## Optional Meko Cloud run

Use a **new, empty test datapack** and a clean project copy. Live operations consume Meko quota. Copy `.env.example` to `.env` and privately fill in `MEKO_API_KEY` and `MEKO_DATAPACK_ID`. Use an owner or maintainer with write access. Keep both `.env` and `.local/` private.

```sh
python -B -m tools.check_meko --discover --env-file .env
python -B -m tools.experience dry-run
```

Check for the core tools plus `memory_get_by_id`, `memory_get_all`, `artifact_put` and `artifact_get`. Inspect the three proposed texts. To store them as private synthetic memories and read them back, run

```sh
python -B -m tools.experience stage
python -B -m tools.experience review
```

**Stop for explicit approval.** Promotion removes the private entries and makes their contents searchable by datapack members. Only after approving all three exact texts, replace the three placeholders below with the full SHA-256 values in review order. Stop on any failure. Check remote state before retrying a write.

```sh
python -B -m tools.experience approve --confirm-shared HASH1 HASH2 HASH3
python -B -m tools.online_trial --sync
python -B -m tools.review_evidence --put
```

The last step uploads the aggregate required by **Verify in Meko** and checks it from another session. For an existing installation with this artifact, use `--get` to check it and skip staging and promotion.

Stop the offline server. Run `python -B -m relay.server --live 2`, reload the page and select **Meko Cloud** in **Run settings**. Repeat the teaching exercise and choose **Verify in Meko**. This uses both ticket slots and saves two synthetic summaries. Each ticket can generate several API calls.

### Repeat the main live comparison

Use the provisioned test datapack above, its three approved fixes, their matching local approval records and the running [4B model](#optional-local-model-and-frontend-rebuild). No chart fix or browser is needed. Confirm the owner accepts synthetic conversation storage and check available quota first. From the project root run

```sh
python -B -m tools.shift_trial --live --out live.json
```

This explicitly enables Meko. One seed (41) runs 24 first cases, 24 repeats and 24 masked repeats. Up to 72 fresh sessions perform direct knowledge lookup, capped at 312 tool calls across the run. Up to 48 first or repeat sessions can store synthetic summaries and model usage, plus separate scripted rescue notes where applicable. Masked repeats save no messages. The remaining comparisons run locally. This command does not publish new fixes.

Compare `settings.attempts`, `methods.v3.arms` and `methods.v3.verified_transfers` with the [reference receipt](../agents/runs/shift-live.json). Keep missed searches and errors in the denominator. A partial result with `settings.interrupted` indicates a usage or access stop. Inspect that outcome before making more calls. A new run creates new sessions.

## Optional local model and frontend rebuild

For the measured 4B model on Windows with NVIDIA CUDA support, run these PowerShell commands from the root. The first downloads and verifies about 3.8 GB of model and runtime files.

```powershell
python -B -m tools.prepare_local_model
.\tools\start_model.ps1 -Evaluation
```

Reload and check **Qwen3.5 · 4B** in settings. Stop the model with `.\tools\stop_model.ps1`.

To rebuild the web app from source, use Node.js 24 and run `npm ci`, then `npm run build` inside `web/`. Return to the root to start the desk.

## Optional chart experiment

In **Memory lab**, open **Try a new incident**. Choose **Load the version approved for Meko**. Inspect, rebuild and verify the chart, then check all 144 combinations. The first rule fails on 16. Learn the exception, retest and try a new agent. Compare the chart with **One fact changed** and **Permission withdrawn**. This path is offline.

For a fresh Meko datapack, the chart experiment can be provisioned separately. Follow the credential setup above. Review both the exact lesson and the synthetic artifact printed by the offline command. The 1,377-byte verification table has SHA-256 `81cc99eed455c2775e78b538faad06d80bcc7929f136f04cf71b30de0f24fa2b`. Only after the datapack owner approves the upload, pass the printed lesson hash to `python -B -m tools.portable_trial --stage --confirm-text HASH`. This uploads the artifact and writes one private memory. Only with explicit authorization for permanent sharing may you then run `python -B -m tools.portable_trial --share --confirm-text HASH`. This moves the private memory into shared knowledge. Never repeat a submission of uncertain status. The original team's approval does not cover a different account.

Start the server with `--live 1` for one verification session in the browser. After the local retest, choose **Verify in Meko** to open one synthetic session, find the pin and retrieve its evidence. This action does not depend on the three desk fixes. For two new verification sessions from the command line, use `python -B -m tools.portable_trial --read`. Do not stage or promote on an already provisioned installation.

## Check the isolated recipient

Run `python -B -m tools.receiver_trial --out isolated.json`. This offline comparison starts a separate standard-library process. It receives a restricted vocabulary and independent review pins. The evaluator alone knows which simulated product it is testing. Check three settings, including the cases with no procedure and with an obsolete procedure.

To repeat the four searches in a separately authorized installation, first provision the reviewed chart experiment above. Run `python -B -m tools.receiver_trial --live --out readers.json` once. It opens up to four fresh synthetic conversations and attempts at most 16 tools including knowledge reads and file downloads. No message saves, promotions or uploads occur. A miss stays in the result. Check the reader counts before interpreting any business outcomes.

## Include operator review and follow-up

With the local model running, `python -B -m tools.workflow_trial --model --out workflow.json` runs two diagnosis options on 24 public pairs of messages. Add `--snapshot` to use the same verified offline copy as the [recorded run](../agents/runs/workflow-snapshot.json). That option requires the three provisioned fixes, a local sync and a matching local configuration. This measurement uses the original short-command editor. Both options keep edited messages local.
