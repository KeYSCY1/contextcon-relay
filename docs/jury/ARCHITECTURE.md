# How a fix travels between agents

**Two customers report the same upgrade prompt. Only one owns CSV.** A specialist can teach the next agent how to find a missing entitlement. Each customer still needs an independent account check. The [32 public cases](../agents/research/products-cases.json) use synthetic accounts, reports, files and deliveries.

## What the specialist teaches

In [Memory lab](http://127.0.0.1:18450/?lang=en#lab), a human demonstrates a repair. The [workshop](../../relay/workshop.py) replays each step on a fresh workspace. After a verified repair, the [procedure builder](../../relay/experience.py) keeps mandatory checks and searches for the smallest additional set of conditions that separates successful repairs from counterexamples. It tests the candidate on further variations, including cases where a change would be unsafe.

The workshop recognizes three templates. Each procedure specifies a read, the facts required and one permitted operation. The browser checks the exact revision against the [reviewed release](../agents/runs/release.json). Approval here applies only to this exercise.

| Symptom | Evidence to inspect | Why the next agent might stop |
|---|---|---|
| Upgrade prompt after payment | Read past the ten-item summary. P01 has CSV in position 11. | P02 has the same message but lacks the entitlement. |
| Conflicting plan updates | Compare event order with the current grant. | An incomplete ledger cannot establish access. |
| Daily report went quiet | Check the pause reason, owner, connection and recipients. | An unapproved recipient blocks delivery. |

## What crosses the network

The [Meko integration](../../relay/cloud.py) stages synthetic procedures with `memory_add`. The operator reviews the exact text and explicitly authorizes `memory_promote` in a separate CLI step. A private registry binds each approved revision to its original memory ID and datapack. The [release builder](../../relay/release.py) also stores an aggregate review as an artifact. A second session checks its bytes against the local replay.

With live verification enabled, two agents under one Meko account open separate conversations. Each searches for a preset topic through `context_search`, then `knowledgebase_search` if needed. Relay checks provenance, exact text, digest and procedure tests before accepting a hit. The [live handoff](../../relay/transfer.py) saves a sanitized decision summary, reports model usage when applicable and checks the originating conversation. It records retrieval, use and recovery separately.

**Local examples** run with bundled procedures. **Meko snapshot** searches a previously verified copy offline. **Meko Cloud** makes fresh requests. A cloud miss never imports a bundled fix. In the [six-group handoff trial](../agents/runs/handoff-03.json), all 12 searches needed direct knowledge lookup. Five of six repeats also recovered when the matching fix was removed in local replay.

## Who can change the workspace

The [engine](../../relay/engine.py) uses rules or local Qwen to interpret the request. An eligible procedure can avoid additional model calls. The [workspace service](../../relay/world.py) checks access again at commit time. Verification reruns export as the customer or checks exactly one delivery at the next simulated slot. The [grader](../../relay/grader.py) also checks forbidden attempts. SQLite or PostgreSQL stores local run summaries and steps.

Technical access cannot establish consent. Preset tickets reproduce the V2 benchmark. Edited messages stay local and use the V3 reader when the model is enabled. In the [second independent test](../agents/runs/consent-v2.json), V3 still wrote in 3 of 288 withheld runs. The editor therefore adds a narrow single-instruction check and an operator review even with the model off. A suggested customer reply is only a draft. An operator cannot approve it as a repair. The [one-use review](../../relay/reviews.py) expires in five minutes. In one running desk service, each valid new edited message supersedes the prior review for that ticket across all tabs. The final operator check rejects a withdrawal received before it, even while a model is still thinking. Separate desk processes do not share review state. A later message cannot undo an action that already passed the final check. Use synthetic data only.

[History lookup](../../relay/precedent.py) is a separate audit. A three-source context query finds potential matches, then the original stored summary is checked against a separately retrieved and approved procedure. Only the checked counts are shown. Historical messages and personal memories cannot grant access or authorize action.

## A new fix with a measurable publication boundary

In the [blank-chart experiment](../../relay/refinement.py), the teacher learns exceptions from 79 local configurations. The remaining 65 can veto a proposed procedure. During the [approved run](../agents/runs/preview-transfer-02.json), the original repair would have failed on 16 configurations. A three-condition exception removed those errors. This is a rule inferred from interventions in a finite simulator.

The [separate Meko release](../../relay/portable.py) stores a short searchable lesson and a 1,377-byte artifact with the decision rule and all 144 test outcomes. Neither [pre-publication lookup](../agents/runs/preview-cold.json) returned the exact text. [Two new agents](../agents/runs/preview-transfer-02.json) under the same account subsequently found the reviewed lesson and verified the artifact. The receiving process can run with the learning function disabled. The new customer has different order totals and must independently grant permission. All business actions remain local.

The chart release has its own registry and explicit online button. The ordinary desk cannot execute a chart repair. A diagram or fact table retrieved from the cloud grants no account access.

## Can another process use a procedure it was never programmed to recognize?

[The reader](../../relay/receiver.py) imports only the standard library. An independent reviewer supplies the release identity, field vocabulary, allowed action, revision and hashes. Only the retrieval adapter has the account configuration. A fresh interpreter started with isolated imports receives the matching record, retrieved evidence and current observations through standard input. It checks the full table, rejects unrecognized fields, and proposes an existing action or stops. It receives neither a learning function nor a way to perform business actions. Process separation controls imports and inputs. It does not establish a security sandbox.

The [trial](../../tools/receiver_trial.py) runs an independent business service that checks both authorization and customer-visible results. The old procedure still passes its own historical table on a simulated older product. On today's product that version triggers 16 ineffective writes. Fresh tests matter even after a version passes provenance checks. This experimental reader is separate from the interactive chart replay.
