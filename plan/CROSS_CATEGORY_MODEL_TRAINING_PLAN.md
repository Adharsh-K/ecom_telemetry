# Cross-Category Model Training Plan

This plan starts after `training/cross_category_journey_training_table.parquet` has been generated from `training/sessionized_rees46_events.parquet`.

## Current Status

- `training/cross_category_journey_training_table.parquet` generation is complete.
- The next step is model training and edge-candidate comparison.
- Do not train directly on event-level parquet. Model work starts from the journey training table because its rows are scoring points with leakage-safe feature and label timestamps.

Scope:

- store: cross-category only
- primary model family: LightGBM tabular models
- deployment target: browser/Web Worker edge scorer
- final artifact target: small ONNX or compact model bundle with strict feature order

## Rules vs Model Boundary

The trained model learns only from parquet features available at `scoring_ts`. This keeps offline training aligned with the browser scorer, where the model receives an ordered numeric vector for the current scoring point.

Browser micro-telemetry remains a rules-first layer when public REES46 data has no equivalent signal. Live app signals can share names with training placeholders, but their rule adjustments are not learned from REES46 unless real browser telemetry is collected later and added to the training table with the same timestamp discipline.

The final browser decision should be documented as:

```text
final_score = clamp(model_score + rule_adjustment)
```

Rule adjustments should remain explicit, bounded, and inspectable. Cover at least:

- review dwell
- similar-item dwell
- SKU revisit
- high category entropy
- high-price sort/filter behavior
- rage clicks
- repeated clicks
- idle behavior
- checkout hesitation
- pagehide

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

Start with the generated numeric feature columns, then prune. Keep `feature_cols.json` as the authoritative ordered model input contract for any exported artifact.

### Trainable Dataset Features

These are available from REES46-derived parquet rows at `scoring_ts` and should be eligible for LightGBM training after leakage and ID exclusions:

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
- `category_entropy`
- `distinct_category_count`
- `distinct_item_count`
- `session_age_sec`
- `events_last_30s`
- `sec_since_last_event`
- `user_prior_purchase_count`
- `user_history_category_purchase_rate`
- `user_history_price_band_purchase_rate`
- `last_price_log1p`
- `avg_viewed_price_log1p`

### Simulated/Proxy Features In Parquet

These columns can be present in the parquet as explicit proxies. They may help keep the contract close to the browser SDK, but inspect their feature importance and calibration impact carefully because they are not native public-data measurements:

- `sim_review_dwell_ms_total`
- `sim_idle_time_ratio`
- `sim_dead_end_gap_ms`
- `sim_pagehide_count`

### Browser-Only Placeholders

These names can remain in the feature contract with deterministic defaults and missing flags, but expect no offline lift until the app collects real telemetry. Live browser values for these signals should first feed the rules layer, not be treated as learned REES46 features:

- `filter_apply_count`
- `sort_highest_price_count`
- `search_event_count`
- `search_narrowing_score`
- DOM friction fields such as rage clicks, repeated clicks, dead clicks, error-click targets, focus churn, form hesitation, and pointer/scroll friction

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

Default path:

1. Train an unconstrained LightGBM as the quality reference.
2. Train a constrained LightGBM as the deployable edge candidate.
3. Ship the constrained LightGBM only if artifact size and worker latency pass the edge gates.
4. Keep distillation as a later fallback if the constrained LightGBM misses size or latency targets, not as the default path for this plan.

Acceptance gates for a browser edge candidate:

- inference p95 under 20 ms in a Web Worker
- preferred artifact under 2 MB
- stable `FEATURE_COLS` order
- no raw IDs in the model input
- deterministic defaults for missing values
- model output calibrated enough for threshold decisions

Do not promote the unconstrained reference model to the browser unless it also satisfies the same worker latency, artifact size, feature-order, and calibration gates.

## 10. Bundle Contract

The trained model bundle must include:

- model artifact: `model.onnx` or compact equivalent
- `feature_cols.json`
- `model_metadata.json`
- optional `calibration.json`
- optional `feature_defaults.json`

`feature_cols.json` is the authoritative ordered model input contract. The browser scorer must build its numeric vector in exactly this order. Browser rule features can share names with training placeholders, but live rule adjustments are not learned from REES46 unless real browser telemetry is collected later.

`model_metadata.json` should include:

- training table path
- feature contract version
- label name
- row policy
- date split boundaries
- model family
- constrained LightGBM params
- metrics
- artifact size
- calibration status
- sample view stride when sampled views are used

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

1. Inspect parquet schema, row counts, label columns, missing flags, and label positive rates.
2. Confirm all planned `FEATURE_COLS` exist or have deterministic defaults.
3. Confirm excluded ID, timestamp, and leakage columns are not included in the training matrix.
4. Filter `purchase_label_observed == 1` for the purchase head.
5. Build reproducible chronological train/validation/test splits from `scoring_ts`.
6. Train the purchase head first.
7. Train an unconstrained LightGBM quality reference.
8. Train a constrained LightGBM edge candidate.
9. Evaluate PR-AUC, ROC-AUC, log loss, Brier score, lift@1%, lift@5%, and lift@10%.
10. Check calibration separately for view rows and cart rows.
11. Inspect top features and confirm missing placeholders are not misleading the model.
12. Export a bundle with `model.onnx` or compact equivalent, `feature_cols.json`, `model_metadata.json`, optional `calibration.json`, and optional `feature_defaults.json`.
13. Validate that the ordered browser feature vector matches `feature_cols.json`.
14. Validate the artifact in a worker-compatible runtime, confirm inference output is finite, and confirm p95 latency remains under 20 ms.
15. Confirm missing/default feature policy is deterministic before promoting the bundle.

## 13. Readiness Checks

Markdown validation:

- The plan must no longer read as if parquet generation is still pending.
- The constrained LightGBM must be the default browser edge path.
- Rules and ML must be clearly separated.

Training readiness:

- `training/cross_category_journey_training_table.parquet` loads successfully.
- All `FEATURE_COLS` exist or have deterministic defaults.
- Excluded ID, timestamp, future, and label columns are not used as model inputs.
- Label positive rates are reported for each trained head.
- Chronological splits are reproducible and recorded in `model_metadata.json`.
- View-row and cart-row calibration are checked separately.

Edge readiness:

- The artifact loads in a worker-compatible runtime.
- Ordered feature vectors match `feature_cols.json`.
- Inference output is finite for representative rows and default-filled rows.
- Worker p95 inference remains under 20 ms.
- Missing/default feature policy is deterministic and documented.

## 14. Risks

- REES46 lacks native review, filter, sort, search narrowing, new-tab, and DOM friction telemetry.
- Frustration is a proxy, not a ground-truth label.
- Category entropy should not be overvalued for cross-category purchase intent.
- Sampled view rows can distort probabilities without weighting/calibration.
- Censored late-window journeys must not be used as negative purchase examples.
- Rule adjustments can drift from model calibration if they are not bounded and monitored separately.
