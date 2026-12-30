# Claims withdrawn, and what each one was worth

A claim is a promise that a verdict is on its way. When the run behind it is cancelled or its verdict is
refused, the promise is void and the claim file is removed in the same breath, so the register cannot read
"claimed and never produced" as a red against a tree nobody measured.

This file is written by a person and is therefore NOT evidence of a verdict. It exists so that a withdrawn
claim reads as what happened rather than as a sweep that silently produced nothing. Verdicts live in
`gate-verdicts/`, written by the runs that measured the trees.

| sha        | run       | when (UTC)       | what happened                                                                                                                                                                                                                                    |
| ---------- | --------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 027e9565   | -         | 2026-12-30 ~18:20 | Claim withdrawn with its run. The run was a dispatch duplicate on a tree the push had already queued; it was cancelled rather than allowed to spend fifty minutes measuring a sha that another run was already covering. No verdict was expected. |
| 84fdf972   | -         | 2026-12-30 ~18:20 | Same: a cancelled duplicate. Its own tree was already measured by a push-triggered run.                                                                                                                                                          |
| 65883dcc   | -         | 2026-12-30 ~18:20 | Same: a cancelled duplicate.                                                                                                                                                                                                                     |
| 21bee28b   | -         | 2026-12-30 ~18:20 | Same: a cancelled duplicate.                                                                                                                                                                                                                     |
| 209f2e36   | 52805535727 | 2026-12-30 18:06 | Cancelled as superseded: 209f2e3 was a black reformat of two files with no behaviour in it, and 7d523aa was the tip. Eleven minutes in, nothing measurable produced, nothing lost.                                                              |
| d995308d68 | 52804236867 | 2026-12-30 18:34 | **THE SWEEP COMPLETED AND ITS VERDICT WAS REFUSED, so this is not "no verdict is coming".** The run measured all 234 chunks and closed RED: "231 green, 3 red ... chunk(s) 103, 104, 134". The recorder then refused to publish the verdict because the record it would join carries two verdicts naming commits the clone could not resolve: 4a5a51641efd and 59830d71c6c0. Those two are now anchored as tags, so a later sweep can publish. The three red chunks were: 103 `test_gate_last_green.py::test_the_record_is_a_commit_this_repository_knows`, 104 `test_gate_verdict_is_carried.py::test_the_recorder_reads_the_red_names_a_one_red_sweep_prints`, 134 `test_opening_balances_operational.py::test_an_expiry_sweep_after_approval_does_not_move_the_difference`. The first two are the record's own soundness question and were true of the record, not of that tree; the third is a defect in the tree. |

The claim for d995308 is the one this file was created for: the sweep was measured, the record declined to
publish it, and the difference matters to whoever reads the register tomorrow.
