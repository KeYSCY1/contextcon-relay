# Walk through Relay

The [2 minute 46 second video](https://github.com/KeYSCY1/contextcon-relay/releases/tag/v1.0.0) uses recorded interface states from the working product. It enlarges selected details and shortens network waits. Narration is synthetic. You can reproduce the business checks locally. [Start the server](SETUP.md) and open the [English desk](http://127.0.0.1:18450/?lang=en#desk).

| Video time | What to try | What would disprove the result |
|---|---|---|
| 0:00 | Run P01, then P02 with the same message. | A working CSV on the unpaid account, or no customer check after refreshing the paid account. |
| 0:32 | In Memory lab, open Missing entitlements and Teach a fix. Inspect the workspace and read all entitlements. Refresh the cache. Verify as customer. Review the ten conditions. | Treating a tool acknowledgment as a completed repair. |
| 0:50 | Replay the approved procedure. Inspect the customer, a replay with the fix hidden and the lookalike. | A different revision passing the check, or a write on the lookalike. |
| 1:08 | In the [chart lab](http://127.0.0.1:18450/?lang=en#preview), load the approved Meko version. Inspect the report, rebuild the index and verify the result. Check every combination. | An untested rule reaching another agent. The first rule should be blocked on 16 failures. |
| 1:24 | Learn the exception and retest. Note the 79 settings used for learning and 65 checked after the rule was fixed. | A rule that needs the remaining 65 labels to fit. |
| 1:41 | Try the revised procedure with another agent. Compare New customer, One fact changed and Permission withdrawn. | Identical totals for different customers, or a write after permission is withdrawn. |
| 1:58 | In [Benchmarks](http://127.0.0.1:18450/?lang=en#bench), compare First issue, then Same ticket, fix hidden. | Claiming higher reliability from a difference of one automatic repair. |
| 2:16 | Edit the P01 message to “My CSV export stopped working.” Run it. Try Customer agrees, review the draft and run again. | The draft or the initial run changing the workspace before operator confirmation. |

The current build also offers **Use & check reply** in the editor. This combines the two steps shown in the recording. You still choose a customer reply and confirm a proposed action separately.

**Try withdrawing approval.** Open two tabs on one running desk. On P01, edit the first message to “Please fix my CSV export now.” and run it without confirming. In the other tab submit “Do not change my CSV export.” for P01. Go back to the first tab and try to confirm. The desk should reject the outdated review and display an empty editor. Use two tabs on the same server.

## Reading the comparison at 1:58

| 24 pairs | Seconds | Tokens | Steps |
|---|---:|---:|---:|
| First occurrence | 2.18 | 735 | 9.83 |
| Repeat with the fix | 1.58 | 191 | 8.63 |
| Identical repeat with that fix hidden | 2.27 | 789 | 10.17 |

**18/24 pairs completed both parts.** The first trace could reconstruct an already approved fix and the second agent used it successfully. The three fixes existed before these trials. These counts measure reconstruction and reuse, with no new publications in the trial.

## What the two agents received

The opening desk comparison in the video uses a verified local Meko snapshot and a local model. The handoff and chart checks marked **Meko · Live verification** contact the real service. The demonstration reconstructs an already reviewed version. A separate human decision authorized sharing. None of the buttons in the lab can publish knowledge.

At 1:48 the chart receipt records the live verification just completed. The **Desk settings** control sets the source for the next desk run. The desk can revert to a local snapshot when its live ticket allowance runs out.

![Live Meko replay showing two confirmed message reads, a successful repair and a protected control](lab.png)

The local rule agent asks for help when the matching fix is withheld. In the recorded live handoff, the model also solved the hidden replay. Across [24 pairs](EVIDENCE.md), the consistent improvement was lower inference cost. The omitted row in this particular dialog is a local replay of the returned candidates, not another cloud request.

## What the first agent learned

![New customer with different order totals and four controls in the offline chart exercise](preview.png)

Try the setting change, then compare the six order totals with the first customer's chart. The agent has to read the new workspace. The highlighted pair comes from the 65 validation-only configurations. The challenge changes the renderer while holding the other five settings fixed.

Both [reader sessions](../agents/runs/preview-transfer-02.json) opened under the same Meko account. The readers differed from one another and from the publisher. They fetched the exact lesson and file. Each could run the procedure without fitting it again. The screenshot above is the offline replay. [Optional live setup](SETUP.md) requires a separately provisioned space.
