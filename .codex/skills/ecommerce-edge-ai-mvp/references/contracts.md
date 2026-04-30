# Contracts

## Hard Constraints

- Run the MVP as a static website plus a Web Worker.
- Run all scoring inside the worker.
- Keep end-to-end browser latency under 200 ms.
- Target worker prediction updates at p95 under 20 ms.
- Keep inference offline after page load. Do not call servers or APIs during scoring.
- Keep the system session-based, not user-based.
- Keep rules as the primary signal source. Blend ML only as an augmentation.

## File Ownership

- `web/src/main.js`: translate UI actions into telemetry, start and stop sessions, forward journey snapshots, and bridge worker responses back to the UI.
- `web/src/state.js`: own app state, cart state, `localStorage` journey persistence, and journey normalization and migration.
- `web/src/worker.js`: own active session runtime state, feature updates, rules-first scoring, optional ML blending, explanations, and campaign selection.
- `web/src/ui.js`: render state and expose controls only.
- `training/*.py`: train or export optional model artifacts for demo use.

Keep persistent journey ownership in `state.js`. Do not move journey storage into the worker.

## Canonical Scoring Pipeline

Model every change as:

1. telemetry event
2. O(1) feature update
3. store-specific rule adjustment
4. optional ML score
5. final clipped head scores
6. campaign trigger selection

When code starts to mix these layers together, split the helpers instead of adding more implicit coupling.

## Prediction Heads

Always emit:

- `purchase_propensity`
- `exit_risk_60s`
- `cart_abandonment`

Use one shared response payload that includes scores, explanations, and campaign recommendations.

## Telemetry Vocabulary

Prefer canonical event names when adding or refactoring instrumentation:

- `view_item`
- `view_list`
- `search`
- `filter_apply`
- `sort_apply`
- `view_reviews`
- `view_similar`
- `compare_open`
- `open_new_tab`
- `add_to_cart`
- `remove_from_cart`
- `begin_checkout`
- `complete_checkout`
- `rage_click`
- `repeated_click`
- `scroll_oscillation`
- `idle`
- `visibility_change`
- `checkout_hesitation`
- `pagehide`
- `unload`

The current repo also contains narrower demo events such as `sort_high_price` and `pagehide`. If you rename or consolidate events, update every producer and consumer in the same change.

## Friction Features

Treat these as first-class derived features:

- `rage_event_count`
- `repeated_click_same_element_count`
- `idle_time_ratio`
- `scroll_oscillation_rate`
- `form_hesitation_ms_checkout`
- `pagehide_count`

Update them incrementally. Avoid recomputing them from raw history in the hot path.

## Feature Engineering Rules

- Keep updates O(1) per event.
- Avoid scanning the full event history during inference.
- Keep feature ordering explicit.
- Use safe divisions and fallback defaults.
- Interpret the same raw event differently by store when needed.
- If you split out `feature_engine.js`, export one authoritative `FEATURE_ORDER` constant and reuse it everywhere a model artifact depends on order.

## Scoring Rules

- Start from a rules-first baseline per head.
- Apply positive and negative rule deltas using store-specific semantics.
- Blend ML after rule scoring. The intended pattern is `final_score = clip(ml_score + rule_adjustment)` or an equivalent explicit weighted blend.
- Keep explanations attached to each rule adjustment so the UI can surface why a score moved.

## Campaign Triggers

Map scores and friction into these campaign surfaces:

- `assist_chat_prompt`
- `shipping_info_nudge`
- `limited_time_coupon`
- `bundle_recommendation`
- `free_delivery_banner`

Choose campaigns from scores plus friction context. Do not fire campaigns directly from a single raw event unless that event is first represented in the score state.

## Performance Checklist

- Prefer counters, timestamps, ratios, and short rolling state over retained full logs.
- Keep objects small and predictable in the worker.
- Reuse helpers for clamping, normalization, and safe division.
- Avoid external libraries in the hot path.
- Keep expensive UI work off the worker critical path.

## Compatibility Notes

- The current repo already enforces `state.js` journey ownership and `worker.js` scoring ownership. Preserve that split.
- The current repo does not yet contain dedicated `feature_engine.js` or `friction.js` files. If you introduce them, do so as pure helper modules behind the same architecture.
