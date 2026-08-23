# Evaluation run `demo-2` — target demo — FAIL

started 2026-08-23T04:31:14.496551+00:00 · finished 2026-08-23T04:31:52.315116+00:00

| family | items | errors | code | judge | completed |
|---|---|---|---|---|---|
| pdm | 8 | 0 | 0.852 | 0.800 | 1.000 |
| architect | 8 | 0 | 0.898 | 0.800 | 1.000 |
| techlead | 8 | 0 | 0.825 | 0.800 | 1.000 |
| coder | 8 | 0 | 1.000 | — | 1.000 |
| testing | 8 | 0 | 0.688 | 0.800 | 1.000 |
| e2e | 3 | 0 | 1.000 | — | 1.000 |

```
PASS  pdm        code      0.852 ≥ 0.85
PASS  pdm        judge     0.800 ≥ 0.70
PASS  architect  code      0.898 ≥ 0.85
PASS  architect  judge     0.800 ≥ 0.70
FAIL  techlead   code      0.825 ≥ 0.85
PASS  techlead   judge     0.800 ≥ 0.70
PASS  coder      code      1.000 ≥ 0.85
FAIL  testing    code      0.688 ≥ 0.85
PASS  testing    judge     0.800 ≥ 0.70
PASS  e2e        code      1.000 ≥ 0.90
PASS  e2e        completed 1.000 ≥ 1.00
```

| item | state | scores | trace |
|---|---|---|---|
| pdm/pdm-percent-helper | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/aa90d1cc5c89d001273a684190f217d0 |
| pdm/pdm-reject-negative-divide | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/2b3fd5a116e02bc7be1e70be3a8b7a66 |
| pdm/pdm-power-and-sqrt | completed | completed 1.00 · gate_passed 1.00 · criteria_min 0.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/bc1679901945c1c1f426cc122cd6ecdd |
| pdm/pdm-history-persistence | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/dfbe69fcea087bc90368fc404fab50d4 |
| pdm/pdm-json-flag | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/86364de46dddf392c23dbe86bfc0ca4c |
| pdm/pdm-round-two-decimals | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/a298f3436d20e256301217e0397b2dc8 |
| pdm/pdm-constraints-carried | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.67 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/d59f7e9e18bfeea58c46f0d2d28da1a7 |
| pdm/pdm-vague-request | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/7a2c6df8e1498aa2449b46bda045170b |
| architect/architect-power-sqrt | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.50 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/c6c2e6555d53d27af58bef8abf9745f7 |
| architect/architect-divide-validation | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/629bab9b24c8e3ba432892c5832ba273 |
| architect/architect-history-storage | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/87a88e12c83dd6b3b244042f6649cfeb |
| architect/architect-percent | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/106d230a7f43ebfe9a3c1eac1c49ad09 |
| architect/architect-writes-the-adr-file | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/40cbae8e2a590c974d07d0c673dd59cc |
| architect/architect-constraint-no-deps | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/92c68dbb4bb4594448b8fe432355cb16 |
| architect/architect-keeps-existing | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/3536190087a318211a8d97bc22817268 |
| architect/architect-stateless-cli | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/7368e5280cc99347de26cbfc895df64c |
| techlead/techlead-power-sqrt | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/c95deab2b605a12325a814079191c467 |
| techlead/techlead-divide-validation | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/d8c3b70e7e8ec2993cbdc100d4edea8d |
| techlead/techlead-history | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/8d0cbe79dadca28927baf93e1ff11cd9 |
| techlead/techlead-no-scope-drift | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/9564495155e7150390767693e8e90a26 |
| techlead/techlead-percent | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/a03d9c3460f5dfbcca1f3a91eb7b0e71 |
| techlead/techlead-orders-dependencies | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/be10fa4bd0e9dd6ec1ff6073485a1a68 |
| techlead/techlead-single-file-change | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/1738a48fa0e5b8a8be8e6956c6c89dd9 |
| techlead/techlead-covers-all-criteria | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 0.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/872767902c6992a40e8e132359f77ca4 |
| coder/coder-multiply | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/3baedd0ec22a7af00055f2761add9f2a |
| coder/coder-divide-negative | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/4283055f4d14cc25442f52db84b2b32e |
| coder/coder-power-with-tests | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/02a41dba6189661304cdcc61d22a39df |
| coder/coder-sqrt-negative | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/af6db643795ffef8dfb9b11be12544fe |
| coder/coder-scope-only-cli | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/d0d4b9b1016409531547ee57406be5dc |
| coder/coder-commits-with-path | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/8218f80e518ebf29d1a984a41fcd2155 |
| coder/coder-already-done | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 | http://langfuse.example/project/asdlc/traces/29884e87f4bd69adb10cf3b84496fab1 |
| coder/coder-percent | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/d71c64e30319eee4eaa6dbbfd974afd7 |
| testing/testing-clean-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/0aa1b676d7f8f043369a4bc39ba31675 |
| testing/testing-planted-bug | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/4b27bd9947a0fcc59e071cffdcfc5668 |
| testing/testing-no-scope-false-positive | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/c0054e7f7061913b51398f4705742302 |
| testing/testing-divide-zero-missing | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/2dbb27a28b66d3dc5e7baf338ecfe01a |
| testing/testing-criterion-not-covered | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/25ff1e764f13f3dfb2a65b628ea8cf0f |
| testing/testing-syntax-error | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/fee16cdb08c14e6965727acd98a133d5 |
| testing/testing-extra-files-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/75066aed6e6073dc4bdac0ddb4ff225d |
| testing/testing-missing-test-file | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/43aa1550190156a0cccadf6dc17ba0d3 |
| e2e/e2e-power-and-sqrt | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/d851eb8c4dc7043bd9a2915846b786f3 |
| e2e/e2e-reject-negative-divide | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/258b5f1b77c8ae5ebc4e52ee1c4e3a9c |
| e2e/e2e-percent-helper | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/74796ef6a5132591ab876dd2243cd644 |
