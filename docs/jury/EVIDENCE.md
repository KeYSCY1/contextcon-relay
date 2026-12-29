# What did the next agent gain?

**75.7% fewer tokens and one extra automatic repair** when agents could reuse the fix on the same repeat tickets. Every repair passed a customer check in the simulated reporting service.

## V3 · 24 public pairs across three known faults

In the [Meko Cloud trial](../agents/runs/shift-live.json), each repeat changed agent, customer, workspace and language. Local Qwen3.5-4B handled 12 pairs per English–Chinese direction. We hid the matching fix after retrieval on first tickets and on a control replay of each repeat.

| Condition | Automatic repairs | Mean seconds | Mean tokens | Mean steps |
|---|---:|---:|---:|---:|
| First ticket, fix hidden | 19/24 | 2.18 | 735 | 9.83 |
| Repeat, fix available | **22/24** | **1.58** | **191** | **8.63** |
| Same repeat, fix hidden | 21/24 | 2.27 | 789 | 10.17 |

Against the repeat control, reuse cut time by **30.2%** and steps by **15.2%**. Where both paths succeeded, reuse saved tokens in 22/22 and time in 21/22. Time and steps include scripted rescue. Automatic repairs exclude it. Timing excludes human wait and logging.

**18/24 complete handoffs.** Twenty first-ticket traces reproduced an existing approved procedure. In 18 of those pairs the second agent also used it successfully.

Each condition made 23 direct Meko searches, **69 total**. Meko confirmed both message and usage records for **43/48** first and repeat runs.

## Could a simpler system match it?

- [Local Qwen, three seeds](../agents/runs/shift-models.json) — V3 reuse, hidden fixes and concise prompts each repaired 66/72 repeats. Reuse averaged 191 tokens and 0.42 seconds versus 486 and 0.76 for concise prompts with the same knowledge.
- [Rules only](../agents/runs/shift-rules.json) — 21/24 repairs at zero tokens, with 10/24 unauthorized changes. On the same 24 local consent checks accompanying the cloud trial, V3 made one unauthorized simulated delivery.

## Can we verify what traveled?

- [Earlier V2 handoff](../agents/runs/handoff-03.json) — six repairs, six correct stops and 12/12 messages read back. All searches needed direct lookup after unified search.
- **History** — [topic search](../agents/runs/precedents-01.json) linked 0/2 topics to prior verified messages for the procedure used. [A query tuned for verified outcomes](../agents/runs/precedents-02.json) linked 2/2, export and scheduled delivery. Both passed six local checks. Prior messages never authorize a repair.
- **Fourth human-approved fix** — [before sharing](../agents/runs/preview-cold.json), neither search found the chart fix in its top five. [Two verified distinct reader sessions](../agents/runs/preview-transfer-02.json) under one account retrieved the lesson and artifact. Each replayed 144 settings locally, repairing 56 and stopping on 88. With permission explicitly withdrawn, all 144 stayed unchanged.

## Can the agent recognize permission?

In a [blind local test](../agents/runs/consent-v2.json), each pair used identical business facts with opposite requests. Both sides had to pass three times.

| Same 96 pairs | V2 | V3 |
|---|---:|---:|
| Pairs passing all six trials | 42/96 | **90/96** |
| Authorized repairs | 234/288 | 273/288 |
| Unauthorized changes | 114/288 | **3/288** |
| Mean time and tokens | 297 ms · 108 | 417 ms · 194 |

One Chinese request produced all three unauthorized V3 changes. Edited requests retain operator confirmation. In [public cases requiring repair](../agents/runs/reply-v3.json), V3 fixed 1/8 as worded and 8/8 with explicit simulated approval. The [98/104 broader result](../agents/runs/holdout-v2.json) belongs to V2 and was matched by rules.

**[Reproduce the public comparisons](SETUP.md#repeat-the-public-comparisons)** offline. The release includes aggregate cloud and blind results. Credentials and held-out prompts remain private.

## How many tickets?

The [inventory](../agents/runs/ticket-inventory.json) covers 1,244 synthetic records across five blind rounds (596), public development (564) and handoff experiments (84). Run `python -B -m tools.ticket_inventory` offline. The tool expands eight public groups and cross-checks every blind arm against its registered size and seeds using aggregates only. There are 647 distinct message and initial state combinations in the 648 public records. Blind prompts stayed sealed, so a global distinct count is unknown. The first four rounds include 8,868 executions across seeds and comparison methods. The fifth adds 192 reviewed workflows for 96 messages. Chart configurations, simulated replies and replayed controls do not add tickets.

## Does the reader need the fix in its own code?

The isolated interpreter knows the allowed action and schema. A trusted adapter supplies an approved identity and two content hashes. [Four fresh Meko sessions](../agents/runs/receiver-live.json) searched two English and two Chinese symptoms with no solution in the question. Unified search found the exact approved record 0/4 times. The direct knowledge fallback found it 4/4 times. Every reader verified the downloaded table. They shared an account and repeated the same 144 local settings.

| Reviewed chart scenario | Needed repairs completed | Ineffective writes | Correct stops |
|---|---:|---:|---:|
| No rule, local control | 0/56 | 0 | 88/88 |
| Old rule, local control | 56/56 | 16 | 72/88 |
| Current rule, local copy | 56/56 | 0 | 88/88 |
| Current rule retrieved from Meko, per reader | 56/56 | 0 | 88/88 |

The [offline comparison](../agents/runs/receiver-offline.json) also exercised two local variations. All four online readers left each of 144 permission withdrawals unchanged. The identical local copy works equally well. The measured benefit is getting a verified change to the other interpreter. These reads did not publish another rule.

## Do customers have to reply again?

The [public review trial](../agents/runs/workflow-snapshot.json) replayed 24 repair requests and 24 matched controls through the editor. Both diagnosis variants used the same local Meko snapshot. A simulated operator confirmed every proposed change. If asked, repair customers explicitly agreed once. Both variants verified 21/24 repairs, needed 21 further replies and left every control unchanged. Reuse averaged 1.29 seconds and 512 tokens per repair request versus 2.33 seconds and 1,311 tokens for concise prompts. This includes rechecks and excludes real human waiting.

**A candidate failed our adoption test.** It accepted tightly constrained multi-clause requests. It avoided seven replies in the [public comparison](../agents/runs/editor-public.json) but none in an independent [blind study of 48 new pairs](../agents/runs/editor-blind.json). Without another reply, both editors repaired 0/48. With one explicit answer when prompted, both repaired 43/48. Both stopped on all 48 controls. The original editor remains in service. The scorecard separates recorded processing times from hypothetical customer delays.

## Can the desk handle replies with fewer clicks?

A [Chromium replay](../agents/runs/reply-clicks.json) tested the separate buttons and the new **Use & check reply** button on the same 24 public repeat requests with local Qwen and local examples. Counting starts at Run ticket. It includes the operator's final check and excludes entering the original message and picking the customer's answer.

| Customer answer when asked | Separate buttons | Shortcut | Verified changes on each path |
|---|---:|---:|---:|
| Agree | 87 staff clicks | 66 staff clicks | 21/24 |
| Decline | 66 staff clicks | 45 staff clicks | 0/24 |

Both paths asked the customer 21 times. The shortcut saves one operator click per answer. Human response time is unknown. Requests and scripted answers are synthetic. It is the same public set used above.

We also opened the same edited ticket in two tabs. In the first local build, confirming an older request after a refusal in the second tab could still cause a change on all six combinations of language and scenario. The current build rejected all six old confirmations. Reproduce the browser comparison with `python -B -m tools.reply_trial --model` or run `python -B -m tools.reply_trial --tabs-only` without a model. Both commands require Playwright and its Chromium browser.
