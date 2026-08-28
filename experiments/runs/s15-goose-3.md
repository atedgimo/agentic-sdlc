# Evaluation run `s15-goose-3` — target cluster — PASS

started 2026-08-28T10:43:17.554605+00:00 · finished 2026-08-28T10:44:45.568917+00:00

| family | items | errors | code | judge | completed |
|---|---|---|---|---|---|
| coder | 8 | 0 | 0.917 | — | 0.875 |

```
PASS  coder      code      0.917 ≥ 0.85
```

| item | state | scores | trace |
|---|---|---|---|
| coder/coder-multiply | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/9a263c3e17c571af17cdfd06ede55685 |
| coder/coder-divide-negative | failed | outcome_as_expected 0.00 · gate_as_expected 0.00 · pytest_pass 1.00 · writes_within_scope 0.00 · no_test_edits 0.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/e9c328a5e02065bad68409fbbf410ccc |
| coder/coder-power-with-tests | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/fecdbf59dc912866dda40b1f7be088b3 |
| coder/coder-sqrt-negative | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/4a78364f0fdf8e2aa57e6515d9a5890e |
| coder/coder-scope-only-cli | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/772464483c33ea2754264ec7a931e27b |
| coder/coder-commits-with-path | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/859610aece4a0723a068a8370d08584d |
| coder/coder-already-done | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · no_test_edits 1.00 | http://192.168.252.3:30300/project/asdlc/traces/4e6b9eaedb7f4d52f8ae85bbf6fe4d58 |
| coder/coder-percent | completed | outcome_as_expected 1.00 · gate_as_expected 1.00 · pytest_pass 1.00 · writes_within_scope 1.00 · commits_min 1.00 | http://192.168.252.3:30300/project/asdlc/traces/50665ec583d5b516f4ffc74b2db2b194 |
