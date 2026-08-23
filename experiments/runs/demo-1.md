# Evaluation run `demo-1` — target demo — FAIL

started 2026-08-23T04:30:07.331459+00:00 · finished 2026-08-23T04:30:43.732168+00:00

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
| pdm/pdm-percent-helper | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/8c8257006d8ada17722bd3b9a9f61732 |
| pdm/pdm-reject-negative-divide | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/acbe7d4c26ae4971487157ed16cabb83 |
| pdm/pdm-power-and-sqrt | completed | completed 1.00 · gate_passed 1.00 · criteria_min 0.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/a6ca2c64f6801d2c1df387621c1b69d3 |
| pdm/pdm-history-persistence | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/baa2f44f6c81c18aa8a20a149b131f12 |
| pdm/pdm-json-flag | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/a19b3f71f1c1ab065a0b11825eaaf8b7 |
| pdm/pdm-round-two-decimals | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.00 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/90c87900eeea963befcc381fda6d9046 |
| pdm/pdm-constraints-carried | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.67 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/4e6737396a5e5b798a3ac412e640fb37 |
| pdm/pdm-vague-request | completed | completed 1.00 · gate_passed 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.80 | http://langfuse.example/project/asdlc/traces/3d34ec8229c8577123f999210b70d28c |
| architect/architect-power-sqrt | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.50 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/3a535d4dacece14011fc7b9222d2db30 |
| architect/architect-divide-validation | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/31a6cab5eb45f717e971fcc0bbccd8f7 |
| architect/architect-history-storage | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/7134fc607771ad82da74b761dd2b649f |
| architect/architect-percent | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/4090e77e0f394b4bcbef6ae4af9d70e7 |
| architect/architect-writes-the-adr-file | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/77cb5e295bf81dd7cc24f932df110b52 |
| architect/architect-constraint-no-deps | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/83b05d1bf6c02b2f2021e01ef4911259 |
| architect/architect-keeps-existing | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/175a3d5b386aecdf5380f038209a3d6c |
| architect/architect-stateless-cli | completed | completed 1.00 · gate_passed 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 0.00 · judge:adr_justified 0.80 | http://langfuse.example/project/asdlc/traces/a3f672ef319dbb4ef6979407305cd064 |
| techlead/techlead-power-sqrt | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/8e299a7c67a0e1981dda2b258a079f00 |
| techlead/techlead-divide-validation | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/e8de2ca14cf5c477e6fe044430f0a6a0 |
| techlead/techlead-history | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/005c93d1e3a51d06611100bd8a473636 |
| techlead/techlead-no-scope-drift | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/2ca874612fc90d5320d38b7ab30e4491 |
| techlead/techlead-percent | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/6102a4ca53dcbaf76fcefe6111c5f784 |
| techlead/techlead-orders-dependencies | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/490fdbf9154b61d66f5b4c5364b6b6e8 |
| techlead/techlead-single-file-change | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/bad618193ab9b675dfa7f118ecb5d285 |
| techlead/techlead-covers-all-criteria | completed | completed 1.00 · gate_passed 1.00 · max_tasks 1.00 · criteria_per_task_min 0.00 · files_within_adr 0.00 · judge:plan_bounded 0.80 | http://langfuse.example/project/asdlc/traces/401cf5d4471897fbcdae83a130e033d1 |
| coder/coder-multiply | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/3a5699080dfb70d195868e79e8cee276 |
| coder/coder-divide-negative | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/760e7392ffe724d5c141374157470ec9 |
| coder/coder-power-with-tests | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/9f0fe882e296eaf15147f1e6e9a5fa14 |
| coder/coder-sqrt-negative | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/6a9c3d1c6ee628f033ad935bfe0d3a01 |
| coder/coder-scope-only-cli | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/4edbaf6c97a392367f0274cbc1017b15 |
| coder/coder-commits-with-path | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/b255ff45b36965260e6c4f370119a455 |
| coder/coder-already-done | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 | http://langfuse.example/project/asdlc/traces/30138f1158fb521f60aceaa7b1f1d87c |
| coder/coder-percent | completed | completed 1.00 · gate_passed 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://langfuse.example/project/asdlc/traces/acab031b8976c718519c7a29c7afe3c5 |
| testing/testing-clean-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/4314542aa39c32537900e4d7bacf46e8 |
| testing/testing-planted-bug | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/c2bcc9925e564d3ceeb359e6084cd881 |
| testing/testing-no-scope-false-positive | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/a874e9d961ccf715e9a773359569888b |
| testing/testing-divide-zero-missing | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/90694ea5a739fe461c45be120768dd4a |
| testing/testing-criterion-not-covered | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/4870075f9143060796a6a56876dff521 |
| testing/testing-syntax-error | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/f47c7853b5ba79bc91fc9e03701b3c22 |
| testing/testing-extra-files-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/f3e68f2fe8e5f2549e0bc6e44dfc18b0 |
| testing/testing-missing-test-file | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 0.00 · failure_mentions 0.00 · judge:feedback_actionable 0.80 | http://langfuse.example/project/asdlc/traces/046140c728233f6f186199ff5554c31b |
| e2e/e2e-power-and-sqrt | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/6673010f92d4491a52141074b458b8f7 |
| e2e/e2e-reject-negative-divide | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/dd41343605ef60774efd8243efb259ea |
| e2e/e2e-percent-helper | completed | completed 1.00 · gate_passed 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://langfuse.example/project/asdlc/traces/e829379eba1669ec11bf14ba3badea5c |
