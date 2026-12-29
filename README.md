# Relay

**When two customers see the same upgrade prompt, who should get the export?** One paid for CSV. The other did not. Relay remembers where to look for proof, then checks each account and asks whether this customer wants the change.

[Watch the 2 min 46 s demo](https://github.com/KeYSCY1/contextcon-relay/releases/tag/v1.0.0) · [ContextCon · Challenge 02](https://www.hackerearth.com/lp/challenges/contextcon) · [Walkthrough](docs/jury/DEMO.md) · [Measured results](docs/jury/EVIDENCE.md) · [Architecture](docs/jury/ARCHITECTURE.md) · [Setup](docs/jury/SETUP.md)

[![Play the demo of Relay checking a CSV entitlement and verifying a download](docs/jury/desk.png)](https://github.com/KeYSCY1/contextcon-relay/releases/tag/v1.0.0)

## Try it in two minutes

From this directory, run the following with **Python 3.11+**. The built interface and fonts are included. Offline mode requires only the standard library.

```sh
python -B -m relay.server --offline
```

Open the [support desk](http://127.0.0.1:18450/?lang=en#desk). Stop with Ctrl+C. For Chinese, use [中文界面](http://127.0.0.1:18450/?lang=zh#desk).

1. The opening example is recorded. Click **Run again** on P01 to run locally. CSV is the eleventh entitlement. Download the file and check the two denied access tests.
2. Pick P02 and run it. The same message now leads to zero writes. Open **Full trace** to see where the decisions diverge.
3. In [Memory lab](http://127.0.0.1:18450/?lang=en#lab), choose **Teach a fix**. Demonstrate the steps, review the conditions and try the fix in a second workspace. Hide the fix and compare.
4. Go to the [chart exercise](http://127.0.0.1:18450/?lang=en#preview). Load the approved version, demonstrate a repair and test 144 settings. Find the 16 exceptions the original rule missed. Learn a revised condition and try changing just one setting.
5. Open the [scorecard](http://127.0.0.1:18450/?lang=en#score). Toggle the first issue and the same repeat with the fix hidden. These are recorded experiments. Expand the ticket inventory for all five blind rounds. Compare the chart on a stale rule, the approved local copy and Meko.

## What changed for the next agent?

In [24 bilingual pairs](docs/agents/runs/shift-live.json), the next agent handled the repeat in **1.58 seconds and 191 tokens** on average. Hiding the matching fix on the same repeat cost **2.27 seconds and 789 tokens**. Automatic repairs went from 21 to 22. With scripted help, both paths repaired 22. A stricter check required a reconstructible first fix and a verified reuse in the same pair. It passed **18/24**.

The experiment used local Qwen3.5-4B and real Meko Cloud retrieval. The support service, customers, reports, emails and billing states are simulated. A separate consent test still found three unauthorized changes in 288 withheld trials. Edited tickets require operator confirmation before a write. See [results and limitations](docs/jury/EVIDENCE.md).

A [separate interpreter](relay/receiver.py) runs without the teaching code. All four new Meko sessions found the approved chart rule from English and Chinese symptoms using direct lookup. On the same 144 local settings the old rule produced 16 ineffective writes. The current local copy and the retrieved version both had none. [Check the comparisons](docs/jury/EVIDENCE.md).

## How the team learns

A specialist demonstrates a repair. Relay tests it against counterexamples. After explicit review, Meko stores a short lesson and a verification artifact. A fresh agent checks the exact version, applies its conditions to the new account and retests the customer outcome. The chart exercise learns a new exception from 79 configurations. The remaining 65 can veto release.

[![An independent Meko handoff with one permitted repair and one blocked lookalike](docs/jury/lab.png)](docs/jury/DEMO.md)

**No cloud account is needed for the offline walkthrough.** The [setup guide](docs/jury/SETUP.md) covers local model, PostgreSQL and optional live use. Live experiments use a dedicated synthetic datapack. Publishing a lesson is a separate, explicitly authorized step. The archive contains public examples and aggregate receipts. Private credentials, customer traces, model weights and hidden prompts are excluded.

```sh
python -B -m unittest discover -q
python -B -m tools.review_evidence
python -B -m tools.shift_trial
python -B -m tools.portable_trial
```

The [32 public scenarios](docs/agents/research/products-cases.json) and [24 additional pairs](docs/agents/research/shift-pairs.json) include repeated problems. The ten desk presets are a quick way to explore them. The [source guide](docs/jury/ARCHITECTURE.md) identifies the code behind each decision.
