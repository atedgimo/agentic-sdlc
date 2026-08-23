# Evaluation run `testing-1` — target cluster — FAIL

started 2026-08-23T04:33:18.279170+00:00 · finished 2026-08-23T04:34:39.011847+00:00

| family | items | errors | code | judge | completed |
|---|---|---|---|---|---|
| testing | 8 | 0 | 0.688 | 0.125 | 0.375 |

```
FAIL  testing    code      0.688 ≥ 0.85
FAIL  testing    judge     0.125 ≥ 0.70
```

| item | state | scores | trace |
|---|---|---|---|
| testing/testing-clean-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/a2ebcd154b4d60c3e561241e193de622 |
| testing/testing-planted-bug | failed | completed 0.00 · gate_passed 0.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/beff7a78a478b06075131d7cfeffbf13 |
| testing/testing-no-scope-false-positive | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/9e39f85eb6735ec0e5c1a5b075d18e8e |
| testing/testing-divide-zero-missing | failed | completed 0.00 · gate_passed 0.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/12c47006503a117d6d88981a9c0c85b4 |
| testing/testing-criterion-not-covered | failed | completed 0.00 · gate_passed 0.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/3e171a839c227fc7e37e060aad52f363 |
| testing/testing-syntax-error | failed | completed 0.00 · gate_passed 0.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/7028816d77b85a4981b0e7dfea06c842 |
| testing/testing-extra-files-pass | completed | completed 1.00 · gate_passed 1.00 · verdict_matches 1.00 · no_scope_false_positive 1.00 · judge:feedback_actionable 1.00 | http://192.168.252.3:30300/project/asdlc/traces/d1215ee01e6d7b8b0404edd190096646 |
| testing/testing-missing-test-file | failed | completed 0.00 · gate_passed 0.00 · verdict_matches 1.00 · failure_mentions 1.00 · judge:feedback_actionable 0.00 | http://192.168.252.3:30300/project/asdlc/traces/c9baaa06d4519acabf8266be4dd577e5 |
