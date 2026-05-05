# Quick-Commerce Autoresearch Program

Goal: improve the browser-safe quick-commerce purchase model while keeping LightGBM as the first deployable edge artifact and using Mamba only as an offline teacher unless a distilled student passes edge checks.

## Fixed Contract

- Primary deployable model family: LightGBM binary classifiers exported to ONNX.
- Default output base: `web/quick-commerce/assets/models/`.
- Each deployable target bundle must contain:
  - `model.onnx`
  - `model.lightgbm.txt`
  - `feature_cols.json`
  - `feature_defaults.json`
  - `metrics.json`
  - `model_metadata.json`
- Do not train on IDs, timestamps, product/category/location strings, or labels.
- Feature order is `training/build_quick_commerce_session_table.py::FEATURE_COLUMNS` plus:
  - `is_search_event`
  - `is_product_view_event`
  - `is_cart_event`
- `label_cart_purchase_propensity` is treated as an alias of `label_purchase_next` while the generated table keeps those columns identical.

## Default Fitness Metric

The runner defaults to:

```text
target/model: purchase_propensity
partition: validation
segment: all
metric: pr_auc
direction: maximize
min_delta: 0.0005
```

Use validation metrics for the ratchet. Use test metrics only as a final guard before promotion.

## Hardware Profiles

`vps4090`:

- LightGBM CUDA is required by default.
- Memory cap defaults to 32 GiB.
- Staged search runs 100 LightGBM trials, then continues to 300 if best validation PR-AUC improves by at least `0.002`.
- If LightGBM plateaus, the staged runner starts Mamba teacher trials.

`local4060`:

- Same code path with lower trial counts and smaller Mamba batches.
- Use this profile for smoke checks and local iteration.

## Useful Commands

Build deployable LightGBM bundles:

```bash
python3 training/train_quick_commerce_lightgbm.py --device cuda --profile vps4090 --overwrite
```

Run one bounded LightGBM smoke build:

```bash
python3 training/train_quick_commerce_lightgbm.py --device cuda --profile local4060 --max-rows 3000 --overwrite --output-dir training/artifacts/quick_commerce/lightgbm_smoke
```

Run one autoresearch trial:

```bash
python3 training/quick_commerce_autoresearch_runner.py run --name baseline
```

Run staged GPU autoresearch:

```bash
python3 training/quick_commerce_autoresearch_runner.py staged --profile vps4090 --name-prefix qc-gpu
```

Run the offline Mamba teacher:

```bash
python3 training/train_quick_commerce_mamba_teacher.py --device cuda --profile vps4090 --distill-if-better
```

Print the current best trial:

```bash
python3 training/quick_commerce_autoresearch_runner.py best
```

## Search Space

LightGBM trials sample:

- `learning_rate`
- `num_leaves`
- `max_depth`
- `min_data_in_leaf`
- `feature_fraction`
- `bagging_fraction`
- `lambda_l1`
- `lambda_l2`
- `min_gain_to_split`
- class weighting on or off

Mamba teacher trials sample:

- sequence length `16|32|48`
- embedding size
- hidden dimension
- layer count
- dropout
- learning rate
- batch size
- teacher-label blend weight for distillation

## Promotion Rules

- Keep LightGBM as selected deployable artifact unless the Mamba teacher improves validation PR-AUC by at least `0.005`.
- Export a distilled tabular student only when ONNX Runtime validation passes and artifact size stays under the edge budget.
- Do not ship the Mamba checkpoint directly to the browser.
