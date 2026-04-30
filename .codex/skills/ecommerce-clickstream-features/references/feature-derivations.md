# Feature Derivations

Use this mapping format: raw events -> behavioral interpretation -> feature column.

## Core SDK Features

| Feature Column | Raw Events | Behavioral Interpretation | Derivation |
| --- | --- | --- | --- |
| `category_entropy` | category sequence within session | breadth of category exploration | entropy over event counts by `category_id`; compute over views and detail views unless cart intent is requested |
| `price_sensitivity` | viewed/carted item prices, purchases | preference for lower prices or price spread sensitivity | compare median viewed price, carted price, purchased price, and user's historical price band when identity exists |
| `review_dwell_time` | review-page events if present; otherwise product-detail dwell proxy | consideration effort around social proof | native review dwell if available; otherwise product detail duration before next event, capped to reduce idle inflation |
| `similar_product_dwell` | repeated category/item-neighbor views | comparison time across related products | total dwell on products in same category or similarity group before cart/purchase |
| `cart_velocity` | cart events and timestamps | speed of basket building | cart additions per minute or time from first view to first cart |
| `session_duration` | first and last event timestamp | engagement span | `max(event_ts) - min(event_ts)` per session |
| `revisit_count` | repeated user sessions or repeated SKU views | return interest | count prior sessions or prior item/category views before current prediction point |
| `comparison_behavior` | alternating item/category views, repeated same-category detail views | active comparison before decision | count distinct same-category items viewed, back-and-forth item switches, and repeated SKU inspections |

## Simulated Friction Signals

Public datasets usually do not contain direct friction telemetry. Prefix simulated fields with `sim_`.

| Simulated Column | Pattern | Interpretation | Suggested Rule |
| --- | --- | --- | --- |
| `sim_rage_click_count` | rapid repeated same event or same item interactions | frustration or repeated attempts | count 3+ same-item or same-action events within 2-5 seconds where timestamps are fine-grained |
| `sim_hesitation_ms` | long gap before cart, checkout, or purchase | indecision before commitment | time between last meaningful view and cart/purchase, capped and separated from session idle gaps |
| `sim_hesitation_event_count` | many views before cart or purchase | prolonged consideration | number of views/detail views between first product view and first cart/purchase |
| `sim_repeated_sku_views` | same SKU viewed multiple times in session | uncertainty or comparison return | count repeat views after the first same-session SKU view |
| `sim_cart_indecision` | view -> view -> cart delays, add/remove loops | weak confidence or cart friction | count cart removals, re-adds, and delay from first cartable view to cart |
| `sim_dead_end_gap_ms` | long gap after search/filter/category view without cart | exploration stall | next-event gap after exploration event, capped by session timeout |

## Dwell And Gap Rules

- Compute dwell as time until the next event in the same session.
- Cap dwell at a defensible threshold such as 5 or 10 minutes to reduce idle noise.
- Treat the final event dwell as missing unless page unload or session end telemetry exists.
- Separate hesitation from inactivity: a 45 minute gap should usually create a new session, not a 45 minute hesitation.

## Store-Specific Interpretation

| Store Type | Important Caution |
| --- | --- |
| `cross_category` | high category entropy often means low focused intent; repeated SKU/category views are strong comparison signals |
| `cosmetics` | category exploration can be normal discovery; filter/category breadth should not automatically mean friction |
| `quick_commerce` | high category entropy is normal basket building; recency and cart velocity matter more than long comparison loops |

## Transformation Suggestions

- Add event-order columns: `event_index`, `seconds_since_prev_event`, `seconds_until_next_event`.
- Add session aggregates: counts by event type, distinct items, distinct categories, first/last event type.
- Add item-context columns: `is_repeat_item_view`, `same_category_view_rank`, `price_percentile_in_category`.
- Add prediction-point snapshots if training rows are generated mid-session rather than only at session end.
- Add missingness flags: `price_missing`, `category_missing`, `dwell_imputed`.
