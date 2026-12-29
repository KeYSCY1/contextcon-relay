# Relay · A fix the next agent can verify

**ContextCon · Challenge 02 · Never Solve It Twice**

[Watch the demo](https://github.com/KeYSCY1/contextcon-relay/releases/tag/v1.0.0) · [Source and setup](https://github.com/KeYSCY1/contextcon-relay)

Two customers send the same upgrade complaint. One already owns CSV export. The other does not. Copying a successful reply would give the second customer bad advice. Relay teaches the next agent to read the complete plan, check permissions and retry the download as the customer.

A specialist can demonstrate a repair in a simulated reporting product. Relay checks the proposed procedure against variations of the failure. In one example, a chart repair looked successful but failed in 16 of 144 configurations. A rule learned from 79 configurations identified a three-way exception. The remaining 65 checked that it would handle both repairs and stops.

After human approval, Meko stores a shared lesson and a verification file. The next agent searches the knowledge base, checks the version and runs the procedure against fresh customer data. The trace shows which fix was used and why a similar request was blocked. Two distinct Meko sessions independently retrieved the new chart procedure and verified the file.

In 24 English–Chinese pairs with real Meko retrieval and local Qwen, repeat tickets averaged **1.58 seconds, 191 tokens and 8.63 steps**. Hiding the same fix on those same tickets raised the averages to **2.27 seconds, 789 tokens and 10.17 steps**. Reuse delivered 22 automatic repairs versus 21. Both paths finished at 22 with scripted assistance.

All customer activity was simulated. Typed requests still require operator confirmation. The public package runs offline with Python, includes the working application and explains how to connect a separate Meko datapack.

[Run it](SETUP.md) · [Watch for these decisions](DEMO.md) · [Check the measurements](EVIDENCE.md) · [Inspect the implementation](ARCHITECTURE.md)
