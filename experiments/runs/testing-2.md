# Evaluation run `testing-2` — target cluster — PASS

started 2026-08-23T04:36:29.939143+00:00 · finished 2026-08-23T04:37:54.796593+00:00

| family | items | errors | code | judge | completed |
|---|---|---|---|---|---|
| testing | 8 | 0 | 1.000 | 1.000 | 0.375 |

```
PASS  testing    code      1.000 ≥ 0.85
PASS  testing    judge     1.000 ≥ 0.70
```

| item | state | scores | trace |
|---|---|---|---|
| testing/testing-clean-pass | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/b6c9082fd006a893733c3640e86c956e |
| testing/testing-planted-bug | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/061527e55779feec3acd70ec9d596a96 |
| testing/testing-no-scope-false-positive | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/f0390cc213aee91086eeabb5c7432f57 |
| testing/testing-divide-zero-missing | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/ee9df62b0854436fda05c29a8222bf94 |
| testing/testing-criterion-not-covered | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/bb8520216075bed260b5edbe5f480bfb |
| testing/testing-syntax-error | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/ef9fabf5b4f989055113febc157d31f9 |
| testing/testing-extra-files-pass | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/f90db8058fc83280c25d08e35847e8d9 |
| testing/testing-missing-test-file | failed | outcome_as_expected 1.00 · gate_as_expected 1.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/218f20fc63d3f594ddab065d6608394c |
