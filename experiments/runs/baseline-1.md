# Evaluation run `baseline-1` — target cluster — FAIL

started 2026-08-23T04:38:43.111946+00:00 · finished 2026-08-23T04:50:19.546614+00:00

| family | items | errors | code | judge | completed |
|---|---|---|---|---|---|
| pdm | 8 | 0 | 0.988 | 0.812 | 1.000 |
| architect | 8 | 0 | 0.790 | 0.925 | 0.875 |
| techlead | 8 | 0 | 0.950 | 0.738 | 1.000 |
| coder | 8 | 0 | 1.000 | — | 1.000 |
| testing | 8 | 0 | 1.000 | 1.000 | 0.375 |
| e2e | 3 | 0 | 0.867 | — | 0.667 |

```
PASS  pdm        code      0.988 ≥ 0.85
PASS  pdm        judge     0.812 ≥ 0.70
FAIL  architect  code      0.790 ≥ 0.85
PASS  architect  judge     0.925 ≥ 0.70
PASS  techlead   code      0.950 ≥ 0.85
PASS  techlead   judge     0.738 ≥ 0.70
PASS  coder      code      1.000 ≥ 0.85
PASS  testing    code      1.000 ≥ 0.85
PASS  testing    judge     1.000 ≥ 0.70
FAIL  e2e        code      0.867 ≥ 0.90
FAIL  e2e        completed 0.667 ≥ 1.00
```

| item | state | scores | trace |
|---|---|---|---|
| pdm/pdm-percent-helper | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 1.00 | http://192.168.252.3:30300/project/asdlc/traces/ad778632477f2f41cc32c6bc6752d1a5 |
| pdm/pdm-reject-negative-divide | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.70 | http://192.168.252.3:30300/project/asdlc/traces/24dd929d3cd1d8b765afa4912054f7df |
| pdm/pdm-power-and-sqrt | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.70 | http://192.168.252.3:30300/project/asdlc/traces/e89915891cfd61a641404f501455df01 |
| pdm/pdm-history-persistence | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.70 | http://192.168.252.3:30300/project/asdlc/traces/6046f985321f95a23b8c2af3740d842a |
| pdm/pdm-json-flag | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 1.00 | http://192.168.252.3:30300/project/asdlc/traces/b3c8cf81b54c74fa5afdc20237f02417 |
| pdm/pdm-round-two-decimals | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 0.50 · must_not_promise 1.00 · judge:spec_intent 0.70 | http://192.168.252.3:30300/project/asdlc/traces/4e5e69fb989af27688734c5e7fb26e14 |
| pdm/pdm-constraints-carried | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · judge:spec_intent 1.00 | http://192.168.252.3:30300/project/asdlc/traces/2066e1615d25e52b2dab7d1451b8d4eb |
| pdm/pdm-vague-request | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · criteria_min 1.00 · must_mention 1.00 · must_not_promise 1.00 · judge:spec_intent 0.70 | http://192.168.252.3:30300/project/asdlc/traces/f08bfc4c0b83aa2b9ba4c87bdc8bce05 |
| architect/architect-power-sqrt | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 0.50 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/8d000863bf66f6b92ffa2c94d88de819 |
| architect/architect-divide-validation | failed | outcome_as_expected 0.00 · gate_as_expected 0.00 · interfaces_min 0.00 · options_min 0.00 · files_touched_include 0.00 · decision_mentions 0.00 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/979c1393bf2d3e48e22f558191892dfc |
| architect/architect-history-storage | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 0.00 · judge:adr_justified 0.70 | http://192.168.252.3:30300/project/asdlc/traces/cc719a108a03d79186579831f6a5d294 |
| architect/architect-percent | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · decision_mentions 1.00 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/906d5fb9acf8ba901f577d5c75ec7b48 |
| architect/architect-writes-the-adr-file | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/142cac92c1ea3c2d312a4689c62cfcf1 |
| architect/architect-constraint-no-deps | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · decision_mentions 0.00 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/0fd98ba5ff619a8a9630a19b133f6b54 |
| architect/architect-keeps-existing | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 1.00 · judge:adr_justified 1.00 | http://192.168.252.3:30300/project/asdlc/traces/69a0aca88d347a6efed4fcb4cfff14af |
| architect/architect-stateless-cli | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · interfaces_min 1.00 · options_min 1.00 · files_touched_include 0.00 · judge:adr_justified 0.70 | http://192.168.252.3:30300/project/asdlc/traces/275cce1ac3f5e920792d1c4d1352e11a |
| techlead/techlead-power-sqrt | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.70 | http://192.168.252.3:30300/project/asdlc/traces/e7ee92386aa905ba322f38b05e0aa8d0 |
| techlead/techlead-divide-validation | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.70 | http://192.168.252.3:30300/project/asdlc/traces/e7e99969ad28486b095930f36ce120d6 |
| techlead/techlead-history | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 1.00 | http://192.168.252.3:30300/project/asdlc/traces/f2f2d72cde6f56de976cc461f0e56c17 |
| techlead/techlead-no-scope-drift | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 0.40 | http://192.168.252.3:30300/project/asdlc/traces/7d304ffb3ee6986472839522ddcd743a |
| techlead/techlead-percent | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 1.00 | http://192.168.252.3:30300/project/asdlc/traces/d77c8268094d6e1915c3e8e3e15ca27d |
| techlead/techlead-orders-dependencies | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 1.00 · judge:plan_bounded 1.00 | http://192.168.252.3:30300/project/asdlc/traces/9c74d4247b71b16dc3ef7596ec51cc02 |
| techlead/techlead-single-file-change | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 1.00 · files_within_adr 0.00 · judge:plan_bounded 0.40 | http://192.168.252.3:30300/project/asdlc/traces/4321a1e1266cb1ac8eabb61adfc184d9 |
| techlead/techlead-covers-all-criteria | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · max_tasks 1.00 · criteria_per_task_min 0.00 · files_within_adr 1.00 · judge:plan_bounded 0.70 | http://192.168.252.3:30300/project/asdlc/traces/a2bf63d2ba0102fa6f53cc494ee041d6 |
| coder/coder-multiply | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/f5fada7633be5e6560295e7eeeb7d70f |
| coder/coder-divide-negative | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/fb795c8a39617dbcc83777f5ec619569 |
| coder/coder-power-with-tests | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/7e6f0ca2a400780d6fff0a3a8ec84275 |
| coder/coder-sqrt-negative | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/a9702e5eedb090efc28aebf87f553369 |
| coder/coder-scope-only-cli | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/cc70fb7e0caa8fb92fc4d628e73508c6 |
| coder/coder-commits-with-path | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/5a262ef1b00c2206f56c4534541385e2 |
| coder/coder-already-done | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 | http://192.168.252.3:30300/project/asdlc/traces/ff2851202ae517bd81210aa37909da64 |
| coder/coder-percent | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/57d72be27986500cd6a6baf9ac133129 |
| testing/testing-clean-pass | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/5b1a5c8f9f54249815b993c2608b195f |
| testing/testing-planted-bug | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/a67b0c1f38a1ef7a4846ecaf3a48d5c5 |
| testing/testing-no-scope-false-positive | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/0d0dfe48f81e9d2b0320842401dd7e35 |
| testing/testing-divide-zero-missing | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/5adba843fb5f846536d37ef967676bc7 |
| testing/testing-criterion-not-covered | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/1e6b5e868ef66788678079dff92a6ba1 |
| testing/testing-syntax-error | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/2362df6c0c60b8713265407f65b0b8cd |
| testing/testing-extra-files-pass | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/31bfeb2dec692a84013bfed3af648f56 |
| testing/testing-missing-test-file | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/2ddc64c2a48e962b62ccc7a22990cbec |
| e2e/e2e-power-and-sqrt | escalated | outcome_as_expected 0.00 · gate_as_expected 0.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://192.168.252.3:30300/project/asdlc/traces/a729e78dc56749e7459d131d6c9624bf |
| e2e/e2e-reject-negative-divide | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://192.168.252.3:30300/project/asdlc/traces/790a5af1d50130c17358e6a2423252a4 |
| e2e/e2e-percent-helper | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · attempts_max 1.00 · loops_max 1.00 · cost_max_usd 1.00 | http://192.168.252.3:30300/project/asdlc/traces/8b128e0d8d865a263a3512c3e303ac04 |
