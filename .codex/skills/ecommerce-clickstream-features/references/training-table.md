# Training Table Schema

## Grain Selection

Choose one grain and state it explicitly:

| Grain | Use When | Label Timing |
| --- | --- | --- |
| session-level | predicting whether a session converts, carts, or churns | label from events after the full session or after a fixed cutoff |
| prediction-point | scoring live SDK behavior after each event or after milestones | label from future events after the scoring timestamp |
| user-item | predicting SKU intent or revisit likelihood | label from future interaction with the same item |

For edge SDK alignment, prefer prediction-point rows when simulating live behavior, because the SDK scores incrementally during a session.

## Recommended Columns

| Column | Type | Notes |
| --- | --- | --- |
| `source_dataset` | categorical | REES46, RetailRocket, Otto, Taobao |
| `user_id` | identifier | hash or surrogate for training joins |
| `session_id` | identifier | native or derived |
| `scoring_ts` | timestamp | timestamp for feature snapshot |
| `event_index` | integer | position in session at scoring time |
| `session_duration_ms` | numeric | elapsed duration at scoring time |
| `events_count` | integer | total observed events so far |
| `view_count` | integer | views/detail views so far |
| `cart_count` | integer | cart additions so far |
| `purchase_count_so_far` | integer | usually zero before conversion prediction |
| `distinct_item_count` | integer | product breadth |
| `distinct_category_count` | integer | category breadth |
| `category_entropy` | numeric | SDK contract feature |
| `price_sensitivity` | numeric | SDK contract feature |
| `review_dwell_time_ms` | numeric | native or proxy |
| `similar_product_dwell_ms` | numeric | same-category/similar-item dwell |
| `sim_rage_click_count` | integer | simulated friction |
| `sim_hesitation_ms` | numeric | simulated friction |
| `sim_hesitation_event_count` | integer | simulated friction |
| `cart_velocity` | numeric | cart adds per minute or inverse time-to-cart |
| `revisit_count` | integer | prior sessions or prior item/category views |
| `comparison_behavior` | numeric | comparison score or count |
| `missing_price_rate` | numeric | quality indicator |
| `missing_category_rate` | numeric | quality indicator |
| `label_cart_next` | binary | cart occurs after scoring point |
| `label_purchase_next` | binary | purchase occurs after scoring point |
| `label_abandon` | binary | no cart/purchase after meaningful engagement |

## Added Raw/Intermediate Columns

Add these to the processed event table before aggregation:

| Column | Purpose |
| --- | --- |
| `normalized_event_type` | consistent event vocabulary across datasets |
| `derived_session_id` | reproducible sessionization |
| `event_index` | sequence order |
| `prev_event_type`, `next_event_type` | transition features |
| `seconds_since_prev_event`, `seconds_until_next_event` | dwell and hesitation basis |
| `is_repeat_item_view` | comparison/revisit proxy |
| `is_same_category_switch` | comparison proxy |
| `is_cart_after_delay` | indecision proxy |
| `is_rapid_repeat_interaction` | rage-click proxy |
| `dwell_time_ms` | capped time until next event |
| `metadata_join_quality` | tracks item/category/price join completeness |

## Preprocessing Output Checklist

- State the dataset-specific raw columns used.
- State the sessionization rule.
- State which SDK features are native, derived, simulated, or unavailable.
- Provide event-level added columns before aggregate training columns.
- Include leakage controls for labels and future metadata.
- Keep identifiers separate from model features if the downstream table should not train on IDs.
