# Cross-Category Autoresearch Program

Goal: improve the browser-safe cross-category purchase propensity model while preserving the edge artifact contract.

## Fixed Contract

- Do not edit `training/build_cross_category_journey_table.py` unless the user explicitly asks.
- Do not change feature order unless the SDK contract and `feature_cols.json` migration are handled intentionally.
- The exported bundle must still contain:
  - `model.onnx`
  - `model.lightgbm.txt`
  - `feature_cols.json`
  - `feature_defaults.json`
  - `metrics.json`
  - `model_metadata.json`
- Keep the default memory cap at or below 8 GiB.
- Prefer changes inside `training/train_cross_category_lightgbm.py`.

## Experiment Loop

1. Read the latest `training/autoresearch/best.json` if it exists.
2. Make one small, reversible change.
3. Run one bounded experiment through the runner:

```bash
python training/autoresearch_runner.py run --name short-description
```

4. Inspect the JSON output.
5. If `improved` is `true`, keep the change and write a short note explaining why it helped.
6. If `improved` is `false`, revert only the experimental code change and try a different small idea.

## Default Fitness Metric

The runner uses:

```text
model: constrained_edge_candidate
partition: validation
segment: all
metric: pr_auc
direction: maximize
min_delta: 0.0005
```

Use validation metrics for the ratchet. Treat test metrics as a final check only.

## Good Research Directions

- Tune LightGBM parameters for the constrained model: `num_leaves`, `max_depth`, `learning_rate`, `min_data_in_leaf`, `feature_fraction`, `bagging_fraction`.
- Improve batched training policy: `batch_rounds`, multi-pass scheduling, or separate settings for reference vs constrained model.
- Add calibration experiments that do not change ranking quality or artifact compatibility.
- Add metric guards for view rows and cart rows separately.
- Keep ONNX artifact size under 2 MiB and runtime validation passing.

## Bad Research Directions

- Training on IDs, timestamps, future labels, or leakage columns.
- Optimizing against test metrics directly.
- Making the browser artifact depend on server-side features.
- Raising memory limits above the user budget.
- Large refactors without a measured metric win.

## Useful Commands

Run one default trial:

```bash
python training/autoresearch_runner.py run --name baseline
```

Run a faster smoke trial:

```bash
python training/autoresearch_runner.py run \
  --name smoke \
  --command "python training/train_cross_category_lightgbm.py --device cuda --training-mode batched --memory-limit-gb 8 --eval-rows 100000 --max-training-rows 300000 --batch-rows 100000 --batch-rounds 5 --output-dir {output_dir}"
```

Print the best trial:

```bash
python training/autoresearch_runner.py best
```

Run the autonomous loop for 5,000 indexed trials:

```bash
python training/autoresearch_runner.py loop --iterations 5000 --name-prefix overnight
```

Run staged search: 100 trials first, then automatically continue to 300 only
if the best validation score improves enough:

```bash
python training/autoresearch_runner.py staged --name-prefix staged-hp
```

Resume after stopping:

```bash
python training/autoresearch_runner.py loop --iterations 5000 --name-prefix overnight --resume
```

The default loop varies `--seed` and samples these hyperparameters per trial:

- `learning_rate`
- `feature_fraction`
- `bagging_fraction`
- `min_data_in_leaf`
- `constrained_num_leaves`
- `constrained_max_depth`
- `reference_num_leaves`
- `reference_max_depth`
- `batch_rows`
- `batch_rounds`

For custom searches, pass a different `--command` template that uses `{trial_index}`,
`{trial_seed}`, or any sampled hyperparameter placeholder.
