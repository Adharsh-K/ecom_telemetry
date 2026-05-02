# Cross-Category Journey Training Table VPS Plan

This plan is for building the cross-category training table from the sessionized REES46 parquet on a VPS.

## Goal

Produce a model-ready table where each row is one scoring point for an active SKU journey:

- source event log: `training/sessionized_rees46_events.parquet`
- output table: `training/cross_category_journey_training_table.parquet`
- journey window: 21 days from first SKU view/click
- store scope: cross-category only
- row grain: `(user_id, target_product_id, scoring_ts)` after view/cart events

The event parquet stays as the canonical source. The journey table is a derived artifact and is intentionally ignored by git.

## Builder

Script:

```bash
python training/build_cross_category_journey_table.py --help
```

Default input:

```text
training/sessionized_rees46_events.parquet
```

Default output:

```text
training/cross_category_journey_training_table.parquet
```

The builder processes the sessionized parquet row group by row group. The existing parquet was produced from user buckets, so row groups are suitable for memory-bounded per-user journey aggregation.

## Table Contents

Identifier and timing columns:

- `source_dataset`
- `user_id`
- `session_id`
- `target_product_id`
- `target_category_id`
- `scoring_ts`
- `event_index`
- `event_type`
- `journey_id`
- `journey_start_ts`
- `journey_expires_ts`
- `label_observation_end_ts`
- `purchase_label_observed`

Current-session feature families:

- event velocity: `events_last_30s`, `views_last_30s`, `carts_last_30s`
- session counts: `view_count`, `cart_count`, `purchase_count_so_far`
- SKU counts: `target_sku_view_count`, `target_sku_cart_count`
- breadth: `distinct_item_count`, `distinct_category_count`, `category_entropy`
- price: `last_price_log1p`, `avg_viewed_price_log1p`, `max_viewed_price_log1p`
- same-category behavior: `same_category_item_views`, `same_category_switch_count`, `similar_product_clicks`, `similar_dwell_ms_total`

21-day journey feature families:

- `journey_age_sec`
- `journey_days_remaining`
- `journey_event_count`
- `journey_view_count`
- `journey_cart_count`
- `journey_purchase_count_so_far`
- `journey_target_sku_view_count`
- `journey_target_sku_cart_count`
- `journey_session_count`
- `journey_same_category_view_count`
- `journey_same_category_cart_count`
- `journey_same_category_dwell_ms`
- `journey_related_product_view_count`
- `journey_category_revisit_count`
- `journey_target_sku_revisit_count`
- `journey_days_since_last_sku_view`
- `journey_days_since_last_category_view`
- `journey_prior_cart_without_purchase`

User history features:

- `sku_revisit_count`
- `sku_session_is_revisit`
- `user_prior_purchase_count`
- `user_history_category_purchase_rate`
- `user_history_price_band_purchase_rate`

Missing or simulated telemetry placeholders:

- `filter_apply_count`
- `filter_usage_missing`
- `sort_highest_price_count`
- `sort_usage_missing`
- `search_event_count`
- `search_narrowing_score`
- `search_narrowing_missing`
- `sim_review_dwell_ms_total`
- `sim_opened_new_tab_count`
- `sim_compare_opens`
- `sim_rage_event_count`
- `sim_repeated_click_same_element_count`
- `sim_idle_time_ratio`
- `sim_dead_end_gap_ms`
- `sim_form_hesitation_ms_checkout`
- `sim_pagehide_count`

Labels:

- `label_purchase_target_sku`
- `label_exit_60s`
- `label_frustration_proxy`
- `label_session_intent`
- `label_cart_abandonment`

## Label Rules

Purchase propensity:

- positive: target SKU is purchased after `scoring_ts` and before `journey_expires_ts`
- negative: no target SKU purchase is observed through the full 21-day horizon
- censored negatives are dropped by default

Exit risk:

- positive: next event in the same session is more than 60 seconds later, or current event is the session final event
- negative: next event occurs within 60 seconds

Frustration proxy:

- positive: repeated same-product/same-action behavior appears within a short future window
- this is only a proxy because REES46 does not contain native DOM friction telemetry

Session intent:

- positive: future cart or purchase appears for the same SKU/category in the same session or target SKU is purchased within the active journey

Cart abandonment:

- positive: target SKU has a future cart event in the journey window but no future target SKU purchase

## VPS Setup

Use a Python environment with:

- `pandas`
- `pyarrow`

Smoke check:

```bash
python -m py_compile training/build_cross_category_journey_table.py
python training/build_cross_category_journey_table.py \
  --max-row-groups 1 \
  --output training/cross_category_journey_training_table_smoke.parquet \
  --overwrite
```

Inspect smoke output:

```bash
python - <<'PY'
import pandas as pd
import pyarrow.parquet as pq

path = "training/cross_category_journey_training_table_smoke.parquet"
pf = pq.ParquetFile(path)
df = pd.read_parquet(path)

print("rows", pf.metadata.num_rows)
print("columns", len(pf.schema.names))
print(df[
    [
        "label_purchase_target_sku",
        "label_exit_60s",
        "label_frustration_proxy",
        "label_session_intent",
        "label_cart_abandonment",
        "purchase_label_observed",
    ]
].mean())
PY
```

## Full Build

Recommended first full run:

```bash
python training/build_cross_category_journey_table.py \
  --input training/sessionized_rees46_events.parquet \
  --output training/cross_category_journey_training_table.parquet \
  --overwrite
```

This uses:

- sampled row policy
- all cart rows
- deterministic 1/50 sample of view rows
- censored 21-day purchase negatives dropped

If the VPS has enough time and storage and you want every view scoring point:

```bash
python training/build_cross_category_journey_table.py \
  --input training/sessionized_rees46_events.parquet \
  --output training/cross_category_journey_training_table_all_views.parquet \
  --row-policy all \
  --overwrite
```

## Chunked Runs

For long VPS jobs, process row-group ranges into separate files:

```bash
python training/build_cross_category_journey_table.py \
  --row-group-start 0 \
  --max-row-groups 64 \
  --output training/cross_category_journey_part_000.parquet \
  --overwrite
```

Then repeat with starts `64`, `128`, `192`, etc. The input has 512 row groups.

After chunking, combine parquet parts with a small pyarrow merge script or train directly from a parquet directory if the training pipeline supports it.

## Validation Checks

After each run, check:

- row count is non-zero
- `purchase_label_observed` is `1.0` when censored rows are dropped
- label rates are plausible, not all zero or all one
- `event_type` contains `view` and `cart`
- `journey_session_count` has values above 1, proving cross-session journey state exists
- missing flags for search/filter/sort are `1`, because those signals are not native in REES46

Example:

```bash
python - <<'PY'
import pandas as pd

path = "training/cross_category_journey_training_table.parquet"
df = pd.read_parquet(path)

print("shape", df.shape)
print(df["event_type"].value_counts())
print(df[
    [
        "label_purchase_target_sku",
        "label_exit_60s",
        "label_frustration_proxy",
        "label_session_intent",
        "label_cart_abandonment",
        "purchase_label_observed",
    ]
].mean())
print("max journey_session_count", df["journey_session_count"].max())
print("revisit rows", (df["sku_revisit_count"] > 0).sum())
PY
```

## Git Hygiene

Do not commit generated datasets or parquet outputs.

Ignored patterns include:

- `training/*.parquet`
- `training/**/*.parquet`
- `*.parquet`
- `datasets/`
- `*.csv`
- Python cache files

Commit only:

- `training/build_cross_category_journey_table.py`
- this plan file
- source/config changes needed by the pipeline

## Next Step After Build

Use the generated journey table to train the first cross-category tabular baseline:

- purchase propensity per SKU journey
- session exit risk in the next 60 seconds
- session intent
- frustration proxy only as a weak auxiliary target until app telemetry exists

Keep the feature list fixed and versioned before exporting any edge model.
