# Quick Commerce Instacart Model Plan

## Summary

Use the public Instacart grocery-order dataset as a quick-commerce **basket intelligence prior**, not as direct clickstream. Instacart can teach reorder affinity, aisle and department co-occurrence, basket-size patterns, shopping cadence, and time-of-day behavior. It cannot teach live search, product-view, add-to-cart timing, checkout hesitation, rage clicks, page visibility, delivery threshold friction, or true cart abandonment.

The browser MVP should therefore combine:

- **Instacart-derived model signal** for grocery basket structure and reorder intent.
- **Live telemetry/rule signal** for current-session momentum and friction.
- **Small edge artifacts** that keep the existing Web Worker + ONNX deployment contract.

The primary goal is to replace the current quick-commerce `cart_purchase_propensity` alias with a real trained cart-completion head while keeping the model lightweight enough for browser inference.

## Scope

In scope:

- Quick-commerce grocery flow only.
- Instacart-derived basket priors.
- Synthetic event-time session generation from completed grocery orders.
- Separate trained heads for cart completion and basket growth.
- ONNX export into the existing quick-commerce asset layout.
- Browser rules for telemetry signals that Instacart does not contain.

Out of scope:

- Cosmetics.
- Cross-category SKU journey modeling.
- Shipping a sequence model directly to the browser.
- Claiming synthetic abandonment labels as real-world abandonment accuracy.
- Personalized pricing, uplift modeling, or bandit optimization in the MVP.

## Product Targets

### Primary Head

`cart_purchase_propensity`

Probability that the current quick-commerce cart/session will complete checkout.

This should become a real trained head and should no longer be an alias of `purchase_propensity`.

### Secondary Heads

`cart_abandonment`

Probability that a cart with items will end without checkout completion.

`purchase_25pct_more`

Probability that the user will add at least 25% more items before checkout. This is useful for "complete your basket" nudges and free-delivery threshold prompts.

### Optional Later Heads

`next_best_department`

Predict likely missing grocery department from the current cart and user history.

`next_reorder_item`

Recommend likely reorder items from prior baskets. This should begin as an offline recommendation/ranking experiment, not an always-on edge scoring head.

## What Instacart Can And Cannot Teach

| Area | Instacart Signal | Use In MVP |
| --- | --- | --- |
| Reorder behavior | Strong: repeated product purchases across orders | User and product reorder features |
| Basket size | Strong: items per order across user history | Cart completion and basket-growth priors |
| Aisle/department affinity | Strong: product metadata has aisle and department | Co-occurrence and missing-category features |
| Shopping cadence | Strong: order number, day/hour, days since prior order | Repeat-cadence features |
| In-session order | Weak: product add order exists, but not true browsing sequence | Synthetic cart-building snapshots only |
| Search/product views | Missing | Simulate for training; replace with browser telemetry live |
| Abandoned carts | Missing | Generate synthetic labels with explicit metadata |
| Checkout friction | Missing | Rule layer from live telemetry |
| Rage clicks/idle/pagehide | Missing | Rule layer from live telemetry |

## Dataset Inputs

Expected Instacart files:

```text
orders.csv
order_products__prior.csv
order_products__train.csv
products.csv
aisles.csv
departments.csv
```

Expected source fields:

| File | Key Fields |
| --- | --- |
| `orders.csv` | `order_id`, `user_id`, `eval_set`, `order_number`, `order_dow`, `order_hour_of_day`, `days_since_prior_order` |
| `order_products__prior.csv` | `order_id`, `product_id`, `add_to_cart_order`, `reordered` |
| `order_products__train.csv` | `order_id`, `product_id`, `add_to_cart_order`, `reordered` |
| `products.csv` | `product_id`, `product_name`, `aisle_id`, `department_id` |
| `aisles.csv` | `aisle_id`, `aisle` |
| `departments.csv` | `department_id`, `department` |

## Proposed Files

Add new scripts instead of modifying the current Supermart path:

```text
training/build_quick_commerce_instacart_priors.py
training/build_quick_commerce_instacart_sessions.py
training/train_quick_commerce_instacart_lightgbm.py
training/compare_quick_commerce_instacart_onnx.py
```

Add outputs:

```text
training/quick_commerce_instacart/
  instacart_products.parquet
  instacart_user_order_history.parquet
  instacart_basket_priors.parquet
  quick_commerce_instacart_events.parquet
  quick_commerce_instacart_training_table.parquet
  artifacts/
    cart_purchase_propensity/
    purchase_25pct_more/
    cart_abandonment/
```

Promoted web artifacts:

```text
web/quick-commerce/assets/models/cart_purchase_propensity/
  model.onnx
  model.lightgbm.txt
  feature_cols.json
  feature_defaults.json
  metrics.json
  model_metadata.json

web/quick-commerce/assets/models/purchase_25pct_more/
  model.onnx
  model.lightgbm.txt
  feature_cols.json
  feature_defaults.json
  metrics.json
  model_metadata.json
```

## Data Processing Plan

### 1. Build Product Metadata

Join `products`, `aisles`, and `departments`.

Output columns:

```text
product_id
product_name
aisle_id
aisle
department_id
department
global_purchase_count
global_reorder_count
global_reorder_rate
avg_add_to_cart_order
```

Use this table for:

- Product display in the quick-commerce storefront.
- Reorder-rate priors.
- Aisle and department co-occurrence features.
- User history summaries.

### 2. Build User Order History

For each order, create one row with:

```text
user_id
order_id
order_number
eval_set
order_dow
order_hour_of_day
days_since_prior_order
product_ids
aisle_ids
department_ids
reordered_flags
basket_size
reorder_count
reorder_share
```

Sort by `user_id`, then `order_number`.

Important leakage rule:

For a target order, user history features may only use orders with lower `order_number`.

### 3. Build Basket Priors

Create reusable prior tables:

`product_prior`

```text
product_id
global_purchase_count
global_reorder_rate
avg_cart_position
department_id
aisle_id
```

`user_product_prior`

```text
user_id
product_id
user_product_order_count
user_product_reorder_rate
days_since_user_last_ordered_product
```

`user_department_prior`

```text
user_id
department_id
user_department_order_count
user_department_share
days_since_user_last_ordered_department
```

`user_aisle_prior`

```text
user_id
aisle_id
user_aisle_order_count
user_aisle_share
days_since_user_last_ordered_aisle
```

`cooccurrence_prior`

```text
anchor_product_id
candidate_product_id
cooccurrence_count
cooccurrence_rate
lift
```

For edge features, avoid shipping large lookup tables initially. Use priors offline to train the model, then distill into small features that the browser can compute or approximate.

## Synthetic Session Generation

Instacart has completed orders, not clickstream. Generate synthetic quick-commerce sessions from each target order.

For each user target order:

1. Use prior orders as user history.
2. Use target order contents as the eventual completed basket.
3. Reveal target basket items over a simulated session.
4. Emit scoring rows after each synthetic event.
5. Generate a controlled subset of abandoned sessions by truncating before checkout.

### Synthetic Event Types

Use a canonical quick-commerce event stream:

```text
session_start
search
category_view
product_view
cart
remove_cart
begin_checkout
complete_checkout
pagehide
idle
```

### Session Templates

`normal_reorder_basket`

User adds multiple previously ordered items quickly, then checks out.

`exploratory_basket`

User searches or views categories, adds a mix of new and known items, may add more before checkout.

`small_cart_abandon`

User adds one or two low-affinity items, idles, then exits.

`checkout_hesitation_abandon`

User has a meaningful cart, begins checkout, hesitates or pagehides, then abandons.

`delivery_threshold_recovery`

User is below a free-delivery threshold, receives a nudge, adds more items, then checks out.

### Prediction Points

Emit training rows after:

```text
search
category_view
product_view
first cart event
second cart event
50% of eventual basket
begin_checkout
idle/pagehide
```

Do not include future target-order products in features except through labels.

## Labels

### `label_cart_purchase_propensity`

`1` if the synthetic session completes checkout.

`0` if the synthetic session is truncated or abandoned.

Because Instacart only contains completed orders, this label is partly synthetic. Store the abandonment generation policy in `model_metadata.json`.

### `label_cart_abandonment`

Only defined for rows where cart is nonempty.

`1` if the synthetic session ends without checkout completion.

`0` if the session completes checkout.

### `label_purchase_25pct_more`

At scoring time `t`:

`1` if final basket item count is at least 25% larger than current cart item count.

`0` otherwise.

For empty carts, either exclude the row for this head or define a separate early-session segment. Prefer excluding empty-cart rows for the first version.

## Synthetic Abandonment Policy

The abandonment policy must be explicit and deterministic under a seed.

Inputs:

```text
base_abandon_rate
cart_item_count
cart_reorder_share
basket_similarity_to_user_history
seconds_since_last_cart
checkout_hesitation_ms
cart_value_proxy
delivery_threshold_gap
remove_from_cart_count
new_item_share
```

Recommended behavior:

- Higher abandon probability for one-item carts.
- Higher abandon probability for low reorder share.
- Higher abandon probability after long checkout hesitation.
- Higher abandon probability after remove-from-cart events.
- Lower abandon probability when cart resembles previous baskets.
- Lower abandon probability when cart contains several frequently reordered items.
- Medium abandon risk when cart is below free-delivery threshold.

Metadata must include:

```json
{
  "abandonment_labels": "synthetic",
  "abandonment_policy_version": "instacart_synth_v1",
  "base_abandon_rate": 0.25,
  "seed": 20260504
}
```

## Feature Contract

Keep the browser feature contract small and streaming-friendly.

### User History Features

```text
user_order_count
user_avg_basket_size
user_median_days_between_orders
user_reorder_ratio
user_top_department_share
user_top_aisle_share
days_since_prior_order
same_hour_as_usual
same_dow_as_usual
```

### Current Cart Features

```text
cart_item_count
cart_distinct_aisles
cart_distinct_departments
cart_reorder_item_count
cart_reorder_share
cart_value_proxy
cart_entropy_department
cart_entropy_aisle
cart_contains_frequent_item
cart_contains_new_item
```

### Basket Prior Features

```text
avg_item_reorder_rate
max_item_reorder_rate
avg_pair_cooccurrence_score
department_affinity_score
aisle_affinity_score
missing_usual_department_count
basket_similarity_to_user_history
```

### Session Momentum Features

```text
session_age_sec
events_last_30s
cart_adds_last_60s
seconds_since_last_cart
time_to_first_cart_sec
search_refinement_count
product_view_count
remove_from_cart_count
checkout_hesitation_ms
```

### Browser-Only Friction Features

These should remain mostly rule-layer signals until real first-party logs exist:

```text
rage_event_count
idle_time_ratio
pagehide_count
repeated_click_same_element_count
checkout_hesitation_ms
```

## Model Strategy

### MVP Edge Model

Use tiny LightGBM or logistic regression.

Recommended first version:

- `cart_purchase_propensity`: tiny LightGBM.
- `purchase_25pct_more`: tiny LightGBM or logistic regression.
- `cart_abandonment`: rules-first initially, then a separate tiny model once synthetic labels are stable.

### Offline Teacher

Use larger LightGBM first.

Why:

- The Instacart MVP feature set is mostly tabular.
- LightGBM can capture non-linear interactions between reorder share, basket similarity, cart size, and timing.
- It is easier to distill into an edge-safe student than a raw sequence model.

### Sequence Teacher

Add only after the tabular path is solid.

Candidate sequence inputs:

```text
previous_order_department_sequences
previous_order_aisle_sequences
previous_order_product_sequences
current_cart_add_sequence
```

Candidate teacher tasks:

- Predict cart completion.
- Predict next added department.
- Predict next likely reorder item.

Deployment rule:

Do not ship the sequence teacher to the browser for MVP. Distill its predictions into the same small tabular feature contract.

## Training And Validation

### Split Rules

Use user/order-aware temporal splitting:

- Train on earlier orders.
- Validate on later orders.
- Test on held-out latest orders.

Avoid leakage:

- No target-order products in user history features.
- No final basket size in features.
- No future synthetic events in scoring rows.
- No abandoned-session outcome in features.

### Metrics

Core metrics:

```text
PR-AUC
ROC-AUC
log_loss
Brier score
expected_calibration_error_10_bin
lift_at_1pct
lift_at_5pct
lift_at_10pct
```

Segment metrics:

```text
all
early_session_rows
cart_empty_rows
cart_nonempty_rows
small_cart_rows
large_cart_rows
high_reorder_share_rows
low_reorder_share_rows
new_item_rows
frequent_item_rows
checkout_rows
below_delivery_threshold_rows
```

### Promotion Gates

Promote only if:

- ONNX runtime validation passes.
- Feature order matches `feature_cols.json`.
- `feature_defaults.json` covers every feature.
- Artifact size is under 2 MB.
- Browser worker p95 inference remains under 20 ms.
- Validation PR-AUC improves over the current quick-commerce baseline or gives a cleaner true cart-specific head.
- Calibration is good enough for offer thresholds.
- No critical segment regresses badly.

## Edge Integration

The quick-commerce worker should blend:

```text
final_score = clip(calibrated_model_score + bounded_rule_adjustment, 0, 1)
```

Model should dominate:

- Reorder likelihood.
- Basket similarity to user history.
- Missing usual aisle/department.
- Basket completion probability.
- Add-more probability.

Rules should dominate:

- Rage clicks.
- Repeated click frustration.
- Checkout hesitation.
- Pagehide.
- Idle windows.
- Delivery-threshold friction.
- Offer cooldown behavior.

## Campaign Policy

Use scores to drive helpful quick-commerce interventions.

### Recommended Actions

`free_delivery_threshold_banner`

Show when the cart is close to a free-delivery threshold and propensity is medium/high.

`complete_your_basket`

Show when `purchase_25pct_more` is high.

`buy_again_module`

Show frequent reordered products or missing usual departments.

`assist_checkout_prompt`

Show when cart abandonment risk is high and checkout hesitation is high.

`substitution_or_stock_help`

Later action if stockout/substitution signals are added.

### Guardrails

- Max two interventions per session.
- At least 60 seconds between interventions.
- Do not show discounts by default.
- Do not show interventions after checkout completion.
- Prefer convenience nudges before coupons.
- Log every intervention reason for future evaluation.

## Implementation Order

1. Add Instacart dataset path configuration.
2. Build product metadata table.
3. Build user order history table.
4. Build product/user/department/aisle priors.
5. Generate synthetic event-time sessions.
6. Generate `quick_commerce_instacart_training_table.parquet`.
7. Train `cart_purchase_propensity`.
8. Train `purchase_25pct_more`.
9. Export ONNX bundles.
10. Run ONNX parity checks.
11. Promote web artifacts.
12. Replace `cart_purchase_propensity` alias with the real trained head.
13. Wire campaign rules to the new heads.
14. Add sequence-teacher experiments only after the tabular model is stable.

## Acceptance Criteria

The first completed version is acceptable when:

- A reproducible Instacart-derived training table exists.
- `cart_purchase_propensity` is trained separately and no longer aliased.
- `purchase_25pct_more` is trained and exported.
- Both exported models pass ONNX runtime smoke tests.
- The quick-commerce worker can load the new bundle without feature mismatch.
- `metrics.json` includes all core and segment metrics.
- `model_metadata.json` clearly marks synthetic abandonment assumptions.
- Browser latency remains within the existing edge target.

## Main Risks

### Synthetic Abandonment Bias

Instacart does not contain abandoned carts. Any abandonment label is simulated and can overfit to the policy. Keep abandonment metadata explicit and avoid overclaiming offline accuracy.

### Clickstream Mismatch

Instacart order data does not represent live browsing. The model should not be expected to understand search, views, rage clicks, or checkout friction unless those signals are added from browser telemetry.

### Large Lookup Tables

User-product and product-product priors can become too large for browser delivery. Use them during training, then compress into aggregate features for the edge model.

### Leakage

The target order is easy to leak into features. Enforce strict order-number boundaries and event-time scoring rows.

### Over-Intervention

Quick-commerce users move fast. Campaign triggers must be sparse and useful; otherwise the demo will feel noisy.

## Strategic Principle

Instacart should provide grocery intent and basket structure. The browser should provide real-time friction and session momentum. The deployed edge model should stay small, deterministic, and easy to explain.
