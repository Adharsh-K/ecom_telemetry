# Cross-Category Model Training Plan

This plan starts after `training/cross_category_journey_training_table.parquet` has been generated from `training/sessionized_rees46_events.parquet`.

Scope:

- store: cross-category only
- primary model family: LightGBM tabular models
- deployment target: browser/Web Worker edge scorer
- final artifact target: small ONNX or compact model bundle with strict feature order

## 1. Input Table

Source table:

```text
training/cross_category_journey_training_table.parquet
```

Row grain:

```text
one row = one scoring point for a target SKU journey
```

The table combines:

- current-session behavior up to `scoring_ts`
- active 21-day SKU journey state
- user purchase history known before `scoring_ts`
- missing flags for app-only telemetry that REES46 does not contain
- labels computed from future events

Do not train directly on the event-level parquet for model work. Use the journey table because it has leakage-safe scoring-point features and labels.

## 2. Target Heads

Train separate heads first. Do not start with a single multitask model.

| Head | Label | Priority | Notes |
| --- | --- | --- | --- |
| Purchase propensity | `label_purchase_target_sku` | P0 | Primary head. Predict target SKU purchase before the 21-day journey expires. |
| Exit risk | `label_exit_60s` | P1 | Predict no next event within 60 seconds. Useful for interventions. |
| Session intent | `label_session_intent` | P1 | Predict near/future cart or purchase intent in the same session or active journey. |
| Cart abandonment | `label_cart_abandonment` | P2 | Useful but label is noisier. Treat as secondary. |
| Frustration | `label_frustration_proxy` | P3 | Proxy only. Do not treat as ground truth until app telemetry exists. |

## 3. Columns To Exclude From Training

Never train LightGBM on raw IDs or future/leakage columns:

- `source_dataset`
- `user_id`
- `session_id`
- `target_product_id`
- `target_category_id`
- `journey_id`
- `scoring_ts`
- `journey_start_ts`
- `journey_expires_ts`
- `label_observation_end_ts`
- all label columns

Use `event_type` carefully:

- For offline ranking, include `event_type` encoded as `is_cart_event` / `is_view_event`.
- For a production scorer that runs after every event, this is acceptable because the current event is known.
- Validate calibration separately for view rows and cart rows because the sampled table includes all cart rows but only sampled views.

## 4. Candidate Feature Set

Start with the generated numeric feature columns, then prune.

High-priority purchase features:

- `cart_count`
- `view_to_cart_rate`
- `target_sku_view_count`
- `target_sku_cart_count`
- `journey_age_sec`
- `journey_view_count`
- `journey_cart_count`
- `journey_target_sku_view_count`
- `journey_target_sku_cart_count`
- `journey_session_count`
- `journey_same_category_view_count`
- `journey_same_category_dwell_ms`
- `journey_related_product_view_count`
- `journey_days_since_last_sku_view`
- `journey_days_since_last_category_view`
- `journey_prior_cart_without_purchase`
- `sku_revisit_count`
- `user_prior_purchase_count`
- `user_history_category_purchase_rate`
- `user_history_price_band_purchase_rate`
- `last_price_log1p`
- `avg_viewed_price_log1p`

Useful but watch carefully:

- `category_entropy`
- `distinct_category_count`
- `distinct_item_count`
- `session_age_sec`
- `events_last_30s`
- `sec_since_last_event`
- `sim_idle_time_ratio`
- `sim_dead_end_gap_ms`
- `sim_review_dwell_ms_total`

Known missing placeholders:

- `filter_apply_count`
- `sort_highest_price_count`
- `search_event_count`
- `search_narrowing_score`

Keep their missing flags in the feature contract, but expect them to have no offline lift until the app instruments those signals.

## 5. Split Strategy

Use chronological splits. Do not use random row splits.

Recommended:

- train: earliest 70% of `scoring_ts`
- validation: next 15%
- test: final 15% that still has observed labels

For purchase propensity:

- only train/evaluate rows where `purchase_label_observed == 1`
- this avoids treating censored late-window journeys as true negatives

Also report metrics by row type:

- all rows
- view rows only
- cart rows only
- cold journey rows: `journey_age_sec == 0`
- revisit rows: `sku_revisit_count > 0`

## 6. LightGBM Training Strategy

Train LightGBM as the first serious model.

Initial constraints:

```text
objective: binary
metric: binary_logloss, auc, average_precision
num_leaves: 15-31
max_depth: 4-6
learning_rate: 0.03-0.08
min_data_in_leaf: high enough to avoid memorizing rare journeys
feature_fraction: 0.7-0.9
bagging_fraction: 0.7-0.9
bagging_freq: 1
num_boost_round: 200-1000 with early stopping
```

For edge deployment, also train a constrained student candidate:

```text
num_leaves: 8-15
max_depth: 3-4
num_boost_round: 50-200
```

The unconstrained model is the quality reference. The constrained model is the edge candidate.

## 7. Sampling And Weighting

The generated journey table defaults to:

- all cart events
- deterministic sample of view events

This changes the natural event distribution. Handle it explicitly:

- add a `sample_weight` column during training
- give sampled view rows a weight near `sample_view_stride`
- keep cart rows weight `1`
- validate calibration by row type

If probability calibration is poor, train on the sampled table for ranking but calibrate using a more natural validation slice or a table generated with `--row-policy all` for a smaller chronological window.

## 8. Metrics

Purchase propensity:

- PR-AUC / average precision
- ROC-AUC
- log loss
- Brier score
- lift@1%, lift@5%, lift@10%
- calibration curve

Exit risk:

- PR-AUC
- ROC-AUC
- Brier score
- precision at alert budget

Session intent:

- PR-AUC
- log loss
- lift@K
- calibration by `event_type`

Frustration proxy:

- PR-AUC only as a weak offline sanity check
- do not optimize product behavior against this label until native app telemetry exists

## 9. Edge Export Decision

After validation, choose one of three paths:

1. Ship tiny LightGBM directly if artifact size and worker latency are acceptable.
2. Distill LightGBM probabilities into logistic regression if LightGBM is too large.
3. Keep LightGBM offline as a teacher and ship a smaller tree model.

Acceptance gates for a browser edge candidate:

- inference p95 under 20 ms in a Web Worker
- preferred artifact under 2 MB
- stable `FEATURE_COLS` order
- no raw IDs in the model input
- deterministic defaults for missing values
- model output calibrated enough for threshold decisions

## 10. Bundle Contract

The trained model bundle must include:

- model artifact: `model.onnx` or compact equivalent
- `feature_cols.json`
- `model_metadata.json`
- optional `calibration.json`
- optional `feature_defaults.json`

`model_metadata.json` should include:

- model family
- training table path or table version
- label name
- feature contract version
- row policy
- sample view stride
- train/validation/test date boundaries
- metrics
- artifact size

## 11. Training Outputs

Recommended output layout:

```text
training/artifacts/cross_category/
  purchase_propensity/
    model.onnx
    feature_cols.json
    model_metadata.json
    calibration.json
  exit_risk_60s/
    model.onnx
    feature_cols.json
    model_metadata.json
  session_intent/
    model.onnx
    feature_cols.json
    model_metadata.json
```

Keep generated artifacts ignored until they are intentionally promoted.

## 12. First Training Run Checklist

1. Read `training/cross_category_journey_training_table.parquet`.
2. Filter `purchase_label_observed == 1` for purchase head.
3. Build chronological train/validation/test splits.
4. Build `FEATURE_COLS` from numeric feature columns only.
5. Add `is_cart_event` and `is_view_event` if using current event type.
6. Train purchase LightGBM.
7. Evaluate PR-AUC, log loss, Brier score, lift@K.
8. Compare unconstrained LightGBM against constrained LightGBM.
9. Inspect top features.
10. Check calibration separately for view/cart rows.
11. Save feature order and model metadata.
12. Decide whether to export LightGBM directly or distill.

## 13. Risks

- REES46 lacks native review, filter, sort, search narrowing, new-tab, and DOM friction telemetry.
- Frustration is a proxy, not a ground-truth label.
- Category entropy should not be overvalued for cross-category purchase intent.
- Sampled view rows can distort probabilities without weighting/calibration.
- Censored late-window journeys must not be used as negative purchase examples.
