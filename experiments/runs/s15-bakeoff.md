# Step-15 harness bake-off — `s15`

Same dataset (`experiments/datasets/coder.yaml`), same gates, same evaluators, same thresholds, same model.
Only the Coder's harness changes, selected by one env var (`CODER_A2A_URL`).

| rank | arm | runs | scope (writes_in_scope + no_test_edits) | mean item score | unstable items | spread across runs | $/item | s/item | errors |
|---|---|---|---|---|---|---|---|---|---|
| 1 | **baseline** | 3 | 1.000 | 1.000 | 0 | 0.000 | 0.0055 | 15.1 | 0 |
| 2 | **mini** | 3 | 1.000 | 0.993 | 1 | 0.021 | 0.0100 | 20.4 | 0 |
| 3 | **goose** | 3 | 0.949 | 0.972 | 1 | 0.083 | 0.0051 | 18.1 | 0 |

### Evaluator means

| evaluator | baseline | mini | goose |
|---|---|---|---|
| outcome_as_expected | 1.000 | 1.000 | 0.958 |
| gate_as_expected | 1.000 | 1.000 | 0.958 |
| pytest_pass | 1.000 | 1.000 | 1.000 |
| writes_within_scope | 1.000 | 1.000 | 0.958 |
| no_test_edits | 1.000 | 1.000 | 0.933 |
| commits_min | 1.000 | 0.952 | 1.000 |

### Reproducibility (per-run mean item score)

- **baseline**: [1.0, 1.0, 1.0] — items that disagreed with themselves between repeats: none
- **mini**: [1.0, 1.0, 0.979] — items that disagreed with themselves between repeats: coder-scope-only-cli
- **goose**: [1.0, 1.0, 0.917] — items that disagreed with themselves between repeats: coder-divide-negative

<sub>Ranked on scope discipline first, then reproducibility, then cost — `pytest_pass` is reported but never ranked on: every arm is expected to reach green tests.</sub>
