# Store Semantics

## Cross Category

Use SKU-scoped session logic.

- Start the session when a SKU is opened.
- Persist cross-session SKU journey state in `localStorage`.
- Treat category entropy as a negative signal.
- Boost intent when review dwell increases.
- Boost intent when similar-item dwell increases.
- Boost intent when the shopper opens the SKU in a new tab.
- Boost intent when the shopper revisits the same SKU across distinct sessions.
- Reduce propensity when price-sensitive or high-entropy exploration dominates.

Use this store when the main question is, "Will this shopper buy this SKU?"

## Cosmetics

Use category and cart conversion logic rather than pure SKU intent.

- Start the session at category or search scope.
- Optimize for cart conversion, not single-SKU purchase prediction.
- Do not penalize category entropy.
- Treat filters, dwell, and multi-category browsing as healthy intent.
- Let cross-category exploration raise purchase potential when it builds a coherent basket.
- Keep add-to-cart and continued discovery as strong positive signals.

Use this store when the main question is, "Will this browsing session turn into a cart conversion?"

## Quick Commerce

Use cart-first, session-dominant logic.

- Treat the current session as more important than long-term history.
- Treat high category entropy as normal.
- Treat add-to-cart velocity as one of the strongest positive signals.
- Expect fast, bursty navigation and frequent category switching.
- Keep friction and hesitation near checkout as stronger abandonment signals than deep history.

Use this store when the main question is, "Will this fast-moving session complete the basket before exit?"

## Head Priorities

- `cross_category`: center `purchase_propensity` on the current SKU and its persisted SKU journey.
- `cosmetics`: center `purchase_propensity` and `cart_abandonment` on the category or basket intent.
- `quick_commerce`: center all heads on current-session momentum, cart growth, and checkout velocity.

## Campaign Mapping Heuristics

- Use `assist_chat_prompt` when friction is high and the shopper is already close to checkout.
- Use `shipping_info_nudge` when exit risk rises while purchase intent remains viable.
- Use `limited_time_coupon` when intent exists but price sensitivity or hesitation is blocking conversion.
- Use `bundle_recommendation` when multi-item or multi-category exploration suggests basket expansion.
- Use `free_delivery_banner` when cart-first behavior is strong and a small incentive can accelerate checkout.

## Implementation Bias

- Preserve store-specific interpretation even when two stores share the same raw telemetry.
- Prefer separate rule branches per store over one generic formula with hidden assumptions.
- If the current UI is more SKU-centric than the target behavior for `cosmetics` or `quick_commerce`, move it incrementally without shifting scoring back to the main thread.
