# The frames 17c35d9 cites

These three images are the evidence behind commit 17c35d98, which until now named them by a path on
the machine that produced them (`/downloads/periods-gate/...`). A reader who was not at that machine
had the harness assertion and no picture, so they live here, in the repository, next to the commit
that cites them.

| File | What it shows | What it evidences |
| --- | --- | --- |
| `refused-cashier-390.png` | `page=periods&role=cashier` at 390px on the built bundle | The refusal sentence sits directly under the intro, in the top third of the viewport; no table, no retry control, no empty state beside it |
| `refused-cashier-1440.png` | the same page and role at 1440px | The same position and the same absences at desktop width, so the fix is not a mobile-only accident |
| `lot-trace-390.png` | the lot-trace panel open inside the batch sheet at 390px | The panel mounts as `[data-inv-trace-panel]` and paints the recall trace; the declaration that named `[data-dialog-inventory-lot-trace]` was pointing at a Modal this flow never mounts |

The assertion these frames back is `PERcashier` in the harness: it checks the refusal's position (top
45% of the viewport), the absence of the retry, and the absence of the empty state. A frame is a
picture of one run, not the gate; the gate is what keeps it true.
