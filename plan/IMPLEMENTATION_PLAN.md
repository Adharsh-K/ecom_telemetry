# MVP Ecommerce Edge AI (Telemetry → On-device Scoring → UI) — Implementation Plan

This plan is written after reviewing:
- `plan/target.md` (the MVP we’re implementing)
- `MVP_EDGE_MODEL_PLAN.md` (edge-model strategy under tight constraints)
- `plan/ml_state_and_strategy.pdf` (feature/telemetry + multi-head strategy; friction features list)

The goal of this doc is to be **production-grade**: clear acceptance criteria, hard constraints, telemetry schema, feature contracts, edge-runtime design, and an execution roadmap that we can implement step-by-step.

---

## 0) Product snapshot (what “done” means)

We ship a **static website** (single-page app) that simulates 3 ecommerce experiences:
1) **Cross-category store** (REES46-like)
2) **Cosmetics store** (cosmetics clickstream)
3) **Quick commerce grocery** (order dataset → simulated clickstream/cart)

For each store, the app runs a **lightweight edge scorer** in a **Web Worker** and renders on the left:
- live **scores (3 heads)**:
  - `purchase_propensity`
  - `exit_risk_60s` (session ends within the next 60 seconds)
  - `cart_abandonment`
- live **telemetry + friction summary**
- basic **explanations**:
  - rule-factor breakdown (required)
  - optional top feature contributions if ML is enabled (LR)

UX requirement from `plan/target.md`:
- Home page shows **3 tiles**; click a tile → that store.
- Within a store, selecting the relevant unit starts a **session**.
- Must have a button to **Exit session** and start a new one.

---

## 1) Hard constraints (non-negotiable)

### 1.1 Edge constraints (from `plan/target.md` + decisions)
- **End-to-end app/browser latency must not exceed 200ms.**
  - Implementation target: worker response time (event → prediction update) p95 **< 20ms**, hard ceiling **< 100ms**, so UI stays smooth under bursty interaction.
- **Edge logic must be lightweight** (no UI jank; predictable CPU/memory).
- **Model size is secondary to latency** for this MVP.
  - Keep artifacts “reasonably small” and cached, but don’t block on a strict 5MB ceiling if latency is met.

### 1.2 Data constraints (public datasets)
Public clickstream datasets provide only macro events (`view/cart/purchase` etc.). They do **not** include UI micro-telemetry like rage clicks, scroll oscillations, form hesitation.
Implication:
- We must **instrument micro-telemetry in the demo app** and **enforce rule-based interpretation** of that telemetry for the live outputs (scores adjustments + campaign triggers).
- ML can be optional/augmentative, but the MVP must not depend on training micro-telemetry from public datasets.

### 1.3 Privacy / PII constraints (production-grade assumption)
- No raw PII. Use ephemeral IDs in the demo app.
- Any “user history” used for features is generated from dataset-derived aggregates (not real users).
- Ensure telemetry display does not leak sensitive info (only aggregate counters, not full keystrokes, not full URLs).

---

## 2) Session definitions per store (what a “session” means)

We need one “session unit” per vertical, aligned to `plan/target.md`:

### 2.0 Inactivity timeout (locked)
- Session timeout = **2 minutes** of no interaction.
  - “No interaction” means no meaningful telemetry events (click/tap, scroll, add/remove cart, navigation, form input). Pure timer ticks are not interaction.

### 2.1 Cross-category store (SKU session)
- Session starts when user clicks a product → **SKU session** (product_id as primary key).
- Session ends when:
  - user exits session explicitly, or
  - user navigates away and/or no activity for **2 minutes**, or
  - purchase occurs (still keep session open briefly to show post-purchase state).

#### 2.1.1 Cross-session SKU “journey” persistence (locked)
For cross-category, expensive purchases often span multiple sessions. We therefore split state into:
- **Session**: short-lived; ends via Exit button or 2-minute inactivity.
- **SKU journey**: long-lived per `(store, user_id, product_id)` and persists across session exits.

Behavior:
- Exiting a session resets *session timers and burst windows*, but **does not wipe** the SKU journey.
- If the user returns to the same SKU later:
  - start a new session linked to the existing SKU journey
  - rehydrate journey aggregates (e.g., total dwell on the SKU, cumulative review dwell, cumulative friction on that SKU)

Storage (demo):
- Keep journey state in memory and persist to `localStorage` (or `IndexedDB`) with debounced writes.
- Apply an LRU cap (e.g., keep last 200 SKU journeys) to bound memory and keep read/write fast.

### 2.2 Cosmetics store (cart/category-oriented)
`plan/target.md` suggests: “start session for that category… focus on converting an entire cart.”
Practical definition for MVP:
- Session starts on **first category interaction** (browse/search) and binds to **current cart**.
- Primary scoring objective becomes **cart conversion** (purchase in this session).

### 2.3 Quick commerce (cart-first, current session dominates history)
Given the provided dataset is an **orders/sales** CSV (not clickstream), we simulate:
- Session starts immediately on store entry and is centered on **cart completion**.
- Features weight “last 30–60s intent” more than long history.

---

## 3) Telemetry: event taxonomy + payload contract

We define a single, versioned event schema emitted by the app and consumed by:
- the **feature engine** (in the worker)
- the **UI diagnostics panel** (live view)
- optional **logger/export** (download session JSON for debugging)

### 3.1 Event envelope (all events)
Fields:
- `ts_ms`: number (epoch ms)
- `session_id`: string (uuid)
- `journey_id?`: string (uuid; used for cross-category SKU journeys)
- `store`: `"cross_category" | "cosmetics" | "quick_commerce"`
- `page`: `"home" | "plp" | "pdp" | "cart" | "checkout"`
- `event`: string (typed union)
- `context`: object (small, strictly bounded)
- `target`: `{ element_id?: string, sku?: string, category?: string }`

Constraints:
- Keep payload small; avoid arbitrary strings. Prefer enums/IDs.
- Normalize timestamps in ms; do not rely on Date parsing in hot paths.

### 3.2 Core commerce events (available from UI + mapable to datasets)
- `view_item` (PDP open)
- `view_list` (PLP open / list rendered)
- `search` (query issued; store query length, not the exact text if we want privacy)
- `filter_apply` / `filter_clear` (e.g., price bucket, brand)
- `sort_apply` (e.g., highest_price)
- `view_reviews` (reviews tab opened)
- `view_similar` (similar products panel opened)
- `compare_open` (compare drawer opened)
- `open_new_tab` (explicit “open in new tab” action in demo)
- `add_to_cart` / `remove_from_cart`
- `begin_checkout` / `complete_checkout` (purchase)

### 3.3 Micro-intent events (explicitly requested in `plan/target.md`)
We track:
- time spent on reviews
- time spent on similar products
- revisiting an existing SKU session
- high category entropy in session
- high-price filter / highest-price sort usage

Implementation notes:
- Time-on-X is computed as start/stop durations from events (do not run timers on the main thread; compute from event deltas in worker).
- “Revisit SKU session” is when the user returns to the same SKU after viewing other SKUs.
- Category entropy computed from distribution of category IDs over viewed items.

### 3.4 Friction features (from `plan/ml_state_and_strategy.pdf`)
We implement the following friction categories in the demo app because they can be instrumented directly:

**A. Rage/Frustration (6)**
- `rage_event_count`
- `seconds_since_last_rage`
- `rage_events_per_minute`
- `rage_on_pdp`
- `rage_on_cart`
- `rage_on_checkout`

**B. Form Hesitation (5)** (checkout page)
- `form_hesitation_ms_total`
- `form_hesitation_ms_checkout`
- `checkout_fields_started`
- `checkout_fields_completed`
- `checkout_abandonment_flag`

**C. Visible Attention (3)**
- `visible_time_ratio`
- `hidden_to_visible_transitions`
- `idle_time_ratio`

**D. Scroll Dynamics (5)**
- `max_scroll_depth`
- `scroll_velocity_mean`
- `scroll_velocity_std`
- `scroll_direction_changes`
- `scroll_oscillation_rate`

**E. Exit/Unload (4)**
- `pagehide_count`
- `last_event_before_unload_sec`
- `cart_present_on_unload`
- `checkout_present_on_unload`

**F. Element-level friction (5)** (MVP subset can start small)
- `friction_events_pdp`
- `friction_events_cart`
- `friction_events_checkout`
- `repeated_click_same_element_count`
- `hesitation_on_primary_cta_ms`

**G. Additional (2)**
- `form_resets`
- `error_display_count`

#### 3.4.1 Friction instrumentation parameters (explicit thresholds)
These thresholds must be constants with a `FrictionConfig` object so we can tune them:
- Rage click definition:
  - same element clicked **≥ 3 times** within **1000ms** ⇒ one rage event
  - add debouncing to avoid counting a single long press as multiple clicks
- Idle definition:
  - no pointer/keyboard/scroll activity for **≥ 10s** ⇒ idle window
- Scroll oscillation:
  - direction flips within **≤ 500ms** count toward oscillation
- CTA hesitation:
  - time from CTA visible → CTA click; if exceeds **X ms** count as hesitation

---

## 4) Feature engineering: what we compute for scoring

We build a **streaming feature engine** that consumes events and maintains session state. Features are computed incrementally (O(1) per event) so we never scan the whole event list.

### 4.1 Feature contract principles (from `MVP_EDGE_MODEL_PLAN.md`)
- Start with **10–20 robust features** for ML scoring to keep artifacts tiny and reduce mismatch risk.
- Strict ordering + default values; include `feature_contract_version` and a `feature_order_hash`.
- Deterministic missing policy (e.g., `0` + optional missing indicator).

### 4.2 Shared base features (all stores; ML-friendly)
Session structure / velocity:
- `session_age_sec`
- `events_last_30s`
- `views_last_30s`
- `carts_last_30s`
- `sec_since_last_event`

Funnel / intent ratios:
- `view_count`
- `cart_count`
- `purchase_count` (should be 0 during scoring, 1 after purchase)
- `view_to_cart_rate` (safe division)

Catalog interaction:
- `distinct_item_count`
- `distinct_category_count`
- `category_entropy` (Shannon entropy of viewed categories)

Price sensitivity (if available):
- `last_price_log1p`
- `avg_viewed_price_log1p`
- `max_viewed_price_log1p`

Micro-intent (from UI instrumentation):
- `review_dwell_ms_total`
- `similar_dwell_ms_total`
- `opened_new_tab_count`
- `sku_revisit_count`
- `sort_highest_price_count`
- `filter_high_price_count`

Friction summary (initially used in rules; can later become ML features):
- `rage_event_count`
- `idle_time_ratio`
- `form_hesitation_ms_checkout`
- `pagehide_count`
- `repeated_click_same_element_count`

### 4.3 Store-specific features

#### 4.3.1 Cross-category (SKU session)
Add:
- `sku_session_is_revisit` (binary)
- `similar_product_clicks`
- `compare_opens`
- `user_history_category_purchase_rate` (from a precomputed per-user history table)
- `user_history_price_band_purchase_rate`

Journey persistence additions (cross-session):
- `journey_total_dwell_ms` (time spent on this SKU across sessions)
- `journey_total_review_dwell_ms`
- `journey_total_sessions_count`
- `journey_last_seen_sec_ago`

#### 4.3.2 Cosmetics (cart/category conversion)
Add:
- `cart_distinct_categories`
- `cart_total_price_log1p`
- `cart_add_velocity_last_30s`
- `category_hops_count` (category changes)

Note: `plan/target.md` says category entropy is “not bad” for cosmetics; so we don’t treat entropy as negative in rules for this store.

#### 4.3.3 Quick commerce (current session dominates)
Add:
- `cart_item_count`
- `cart_adds_last_60s`
- `time_to_first_cart_sec`
- `reorder_like_behavior` (if we simulate “frequent buys” from the orders CSV)

---

## 5) Targets (“3 heads”) + labeling strategy

We implement 3 heads consistently across stores, but training data availability differs:

### 5.1 `purchase_propensity`
Definition:
- Probability that the session ends with a purchase.

Public dataset labeling:
- REES46/cosmetics: label session as purchase if any `event_type == purchase`.
- RetailRocket: transaction id exists for `transaction` events; sessionization required (by visitor + **2-minute** inactivity timeout).

### 5.2 `exit_risk_60s`
Definition:
- Probability that the session ends within the next 60 seconds at the current scoring moment.

Labeling requirement:
- Event-time-aware, within-session examples:
  - for each scoring point `t`, label 1 if next event time is > 60s away (or no further events in session) AND the user does not resume within 60s.

MVP approach:
- MVP default (rules-first): compute `exit_risk_60s` from telemetry directly:
  - high if `sec_since_last_event` is rising and the user is idle
  - high if `pagehide_count > 0` or `last_event_before_unload_sec` is small
  - higher on checkout if `checkout_hesitation_ms_checkout` is high
  - lower if there is active intent (recent add-to-cart, review/similar engagement)
- Optional later: train this head on REES46 (timestamps + session ids) by sampling scoring points (e.g., every event or every N seconds).

### 5.3 `cart_abandonment`
Definition:
- Probability that cart has items and the session ends without purchase.

Labeling:
- For each session, if any cart/add event occurred and no purchase occurred ⇒ abandoned.
  - If we model “remove from cart”, decide whether “cart empty at end” counts as abandonment or neutral (define explicitly).

---

## 6) Edge model approach (production-grade but MVP-realistic)

### 6.1 Model choice (rules-first, latency-first)
MVP default:
- **Rules-first multi-head scoring** derived from telemetry + friction signals.

Rationale:
- Public datasets do not contain micro-telemetry; the demo must still react strongly to friction/intent.
- Rules are deterministic, cheap, and transparent, and can be tuned per store without retraining.

Optional augmentation (later, if we want):
- Add **Logistic Regression** (multi-head) as an *additional* signal, but keep rules as the primary driver for the MVP UI and interventions.

### 6.2 Multi-head packaging
If ML is enabled, store a single artifact containing:
- `feature_contract_version`
- `feature_order` (array of feature names) + `feature_order_hash`
- scaler stats: `mean[]`, `std[]` (optional)
- per-head weights:
  - `purchase_propensity`: `w[]`, `b`
  - `exit_risk_60s`: `w[]`, `b`
  - `cart_abandonment`: `w[]`, `b`
- optional calibration:
  - Platt scaling (2 params) or a small isotonic LUT (e.g., 128–256 buckets)

### 6.3 Rule layer (to use friction + micro-telemetry immediately)
Because public data lacks micro-telemetry, the demo’s “felt intelligence” must come from rules:
- Positive intent boosts:
  - review dwell high
  - similar products explored
  - SKU revisit
  - add_to_cart
- Negative friction penalties:
  - rage clicks
  - repeated clicking same element
  - pagehide/unload attempts
  - checkout hesitation
- Store-specific sign:
  - Cross-category: high category entropy can reduce purchase for a SKU session
  - Cosmetics: category entropy is neutral/positive
  - Quick commerce: entropy is neutral; velocity dominates

Implementation:
- Compute per-head `rule_score` in [0, 1] and a breakdown of contributing factors.
- If ML is enabled:
  - compute `ml_score`
  - compute a bounded `rule_adjustment`
  - compute `adjusted_score = clip(ml_score + rule_adjustment, 0, 1)`
- UI always shows:
  - `rule_score` and its factors (required)
  - `ml_score` + `adjusted_score` (optional, only if ML enabled)

Cross-category journey rule signals (persisted across session exits):
- Positive: higher `journey_total_dwell_ms`, higher `journey_total_sessions_count`, higher `journey_total_review_dwell_ms`
- Negative: repeated high friction on the same SKU journey (e.g., rage events clustered on PDP/checkout)

### 6.4 Worker architecture (must keep UI responsive)
All scoring and feature updates happen in a Web Worker:
- Main thread:
  - renders UI
  - captures DOM events
  - posts normalized `TelemetryEvent`s to worker
- Worker:
  - maintains session state
  - maintains cross-category SKU journey store (in-memory + persisted)
  - updates features incrementally
  - runs rules (and optional model inference)
  - posts back:
    - scores
    - key feature values
    - friction summary
    - explanation (rule factors + optional top LR contributions)

Acceptance:
- no inference on main thread
- p95 worker response time (event → prediction) under target

---

## 7) Dataset → demo catalog + user-history generation

The app must “simulate product pages from the dataset the model was trained on” (`plan/target.md`).
Given raw CSV sizes are huge, we must precompute **small JSON assets** for the frontend.

### 7.1 Asset generation scripts (offline)
Create scripts that:
- read a bounded sample (e.g., first N million rows, or stratified sampling)
- extract:
  - product catalog: `product_id`, `category_id`, `category_code`, `brand`, `price_stats`, example images (placeholder), name (synthetic), rating (synthetic)
  - category listing: id → label
  - per-user history: category frequency, price band frequency
  - optional session templates: sequences of items to browse (for “autoplay” demo mode)

Inputs:
- Cross-category: `rees46/*.csv`
- Cosmetics: `cosmetics/*.csv`
- Quick commerce: `qucikc comm/Supermart Grocery Sales - Retail Analytics Dataset.csv` (build grocery catalog from Category/Sub Category)

Outputs (example):
- `web/public/assets/catalog_cross_category.json`
- `web/public/assets/catalog_cosmetics.json`
- `web/public/assets/catalog_quick_commerce.json`
- `web/public/assets/user_history_cross_category.json`

### 7.2 Sessionization notes
- REES46 already includes `user_session`; use it for training.
- For the demo app, we create fresh sessions per user interaction; not necessarily identical to dataset sessions.
 - When we do inactivity-based sessionization (e.g., RetailRocket), use **2 minutes** to match the MVP behavior.

---

## 8) Training pipeline (offline) to produce the edge artifact

This section is **optional for MVP** if we choose rules-only scoring. Keep it as a follow-on to add ML augmentation.

### 8.1 MVP training scope
Recommended to ship fastest:
- Train on **REES46 only** initially for the ML heads (as per `MVP_EDGE_MODEL_PLAN.md`).
- Optionally train a cosmetics-specific student later (same approach).
- Quick commerce: use **synthetic clickstream** generated from the grocery orders dataset + behavior templates, then train an LR student as augmentation.

### 8.1.1 Quick commerce synthetic clickstream plan (locked)
Given `qucikc comm/Supermart Grocery Sales - Retail Analytics Dataset.csv` is orders/sales (not clickstream), we will generate synthetic sessions for training:
- Build a grocery catalog from `(Category, Sub Category)` and price distribution.
- Create behavior templates that emit events over time:
  - `browse → add_to_cart → add_more → begin_checkout → complete_checkout`
  - `browse → add_to_cart → idle → pagehide` (abandon)
  - `search → filter → add_to_cart` (intentful)
- Inject controlled noise:
  - delay distributions, varying cart sizes, occasional remove-from-cart
  - friction events correlated with abandonment (rage clicks, checkout hesitation)

Important: synthetic training is for **demo augmentation**, not to claim real-world accuracy. Rules remain the primary driver.

### 8.2 Pipeline steps
1) **Ingest + schema normalization**
   - REES46 columns: `event_time,event_type,product_id,category_id,category_code,brand,price,user_id,user_session`
2) **Session aggregation / scoring points**
   - For `purchase_propensity` + `cart_abandonment`: session-level aggregations are enough.
   - For `exit_risk_60s`: generate within-session examples (sample K time points per session).
3) **Feature computation**
   - Compute only features that exist in public data for the ML portion (counts, recency, category, price).
4) **Train logistic regression per head**
   - Use standardized features
   - Evaluate AUC-ROC/AUC-PR; check calibration (ECE)
5) **Export edge artifact**
   - JSON with Float32 arrays (or base64) + contract metadata
6) **Artifact guardrails**
   - build step fails if artifact size crosses a configured budget (size is *not* the primary MVP constraint; latency is)
   - contract hash mismatch fails model load

### 8.3 Distillation (optional but aligned with strategy)
If LR is too weak:
- Train an offline LightGBM teacher
- Distill into LR/tiny GBDT (still ship LR unless needed)

#### 8.3.1 TabPFN + Mamba: where they fit (your question)
We can use **TabPFN** and **Mamba** as *offline teachers*, but the edge runtime should usually run only a **distilled student**:
- **TabPFN teacher (offline only):** great for small-data regimes and rapid experimentation; not suitable to run in-browser at low latency.
- **Mamba/sequence teacher (offline only initially):** can learn ordering effects; we distill its signal into:
  - (A) a student that consumes summary + last-N handcrafted sequence stats, or
  - (B) a tiny student MLP/GBDT if it materially improves over pure rules/LR.

What “distilled + quantized on edge” means in practice:
- Distill teacher predictions into a **small student** (LR/tiny GBDT/tiny MLP).
- Quantize the **student** (weights/features) for faster load and inference.
  - LR: store weights as `float16` (or even scaled int8) + dequantize in worker.
  - Tiny MLP: int8 quantization can help if we export to ONNX and run via ORT Web.

Optional (later) edge experiment (only if needed and benchmarked):
- Run a **tiny quantized sequence model** (not TabPFN) gated by triggers (e.g., only on checkout) to stay within the 200ms budget.

---

## 9) UI/UX plan (the demo website)

### 9.1 Global pages
- `/` Home with 3 tiles (Cross-category / Cosmetics / Quick commerce)
- `/store/:type` Store landing page + product list (PLP)
- `/store/:type/p/:sku` Product detail page (PDP)
- `/store/:type/cart` Cart
- `/store/:type/checkout` Checkout (form fields to drive hesitation telemetry)

### 9.2 Left “Edge Analysis” panel (always visible in store)
Sections:
- **Session**
  - store type, session id, sku/category, session age, last event
- **Scores**
  - purchase_propensity (`rule_score` + optional `ml/adjusted`)
  - exit_risk_60s (`rule_score` + optional `ml/adjusted`)
  - cart_abandonment (`rule_score` + optional `ml/adjusted`)
- **Intent signals**
  - review dwell, similar dwell, revisit count, filter/sort usage
- **Friction signals**
  - rage clicks, repeated clicks, idle ratio, scroll oscillation, pagehide count
- **Explainability**
  - top 5 features by absolute contribution for each head (LR: `w_i * x_i`)
- **Controls**
  - “Exit session” (cross-category: journey persists)
  - “Download session telemetry” (JSON)
  - optional “Autoplay demo session” (replays a precomputed template)

### 9.4 Campaign / offer triggering (what the scores are used for)
`plan/target.md` states the MVP should “optimize conversion, and trigger campaigns and offers”. For MVP we implement a **deterministic policy layer** (not bandits / uplift) that:
- reads the 3 head scores + a small set of intent/friction signals
- proposes 0–2 “next best actions” with **cooldowns** to prevent spam

**Core guardrails (production-minded)**
- Per-session offer cap: e.g., max **2** interventions
- Cooldown: e.g., **60s** between interventions
- Don’t show offers after purchase
- Prefer “assist” actions when friction is high; prefer “incentive” actions when price sensitivity is high

**Example actions (store-agnostic)**
- `assist_chat_prompt` (high friction / hesitation)
- `shipping_info_nudge` (exit risk high, product viewed)
- `limited_time_coupon` (price filter/highest sort + medium propensity)
- `bundle_recommendation` (cart started, cosmetics)
- `free_delivery_threshold_banner` (quick commerce cart building)

**Example trigger rules (MVP)**
- If `exit_risk_60s > 0.7` AND `purchase_propensity between 0.4–0.7`:
  - show `shipping_info_nudge`
- If `cart_abandonment > 0.6` AND `checkout_hesitation_ms_checkout high`:
  - show `assist_chat_prompt`
- If `filter_high_price_count > 0` OR `sort_highest_price_count > 0` AND `purchase_propensity < 0.5`:
  - show `limited_time_coupon` (bounded discount range)
- Cosmetics: if `cart_distinct_categories >= 2` AND `purchase_propensity >= 0.6`:
  - show `bundle_recommendation`

UI:
- A small “Campaigns” box in the left panel showing:
  - current recommendation(s)
  - which triggers fired
  - when the cooldown expires

### 9.3 Store-specific UI mechanics (to generate telemetry)
Cross-category:
- reviews tab + similar products + compare drawer
- price filter + “sort by highest price”
- explicit “open in new tab” CTA

Cosmetics:
- multi-category browsing encouraged (chips to jump between categories)
- cart view with category breakdown

Quick commerce:
- fast add-to-cart UI (plus/minus)
- “frequently bought” section (derived from orders data)

---

## 10) Performance plan (meeting the 200ms requirement)

Budget targets:
- Main-thread per interaction: **< 8ms** work
- Worker update+predict: **p95 < 20ms** (target), hard ceiling **< 100ms**
- Initial load: keep JS bundle reasonable; lazy-load catalogs per store

Concrete tactics:
- Use a Web Worker for:
  - feature engine
  - friction tracker computations
  - model inference (optional)
- Keep catalogs small:
  - ship only a few thousand SKUs per store for demo
  - lazy-load images (placeholder SVGs)
- Use typed arrays in worker for inference
  - (If ML is disabled, keep scores purely rule-based; no model parsing/inference cost at all.)
- Batch high-frequency events:
  - throttle scroll events (e.g., 1 per 100ms)
  - coalesce pointermove into idle detection rather than logging every move

---

## 11) Testing, validation, and “debuggability”

### 11.1 Unit tests (fast, deterministic)
- Feature engine:
  - safe division, recency windows, entropy calculation
  - exit-risk labeling logic (offline) with synthetic sequences
- Friction tracker:
  - rage click detection thresholds
  - scroll oscillation calculations
  - visibility/idle ratio correctness
- Contract hashing:
  - mismatch fails closed

### 11.2 Manual QA checklist
- Home tiles route correctly
- Sessions start/end cleanly; “Exit session” resets state
- Scores update on interactions without UI jank
- Worker survives store switches and reloads
- “Download session telemetry” produces valid JSON

### 11.3 Observability (demo-grade but production-minded)
- In-app “Diagnostics” toggle:
  - shows worker latency per event
  - shows feature vector snapshot + contract version/hash
  - shows last N events

---

## 12) Execution roadmap (incremental milestones)

### Milestone 0 — Repo structure + tooling (½–1 day)
- Create `web/` frontend app
- Create `training/` scripts folder
- Add basic `README.md` with run steps

### Milestone 1 — UI skeleton + sessions (1–2 days)
- Home tiles + routing
- Store pages (PLP/PDP/cart/checkout)
- Session lifecycle + “Exit session”
- Cross-category: SKU journey persistence across exits (localStorage/IndexedDB + LRU)

### Milestone 2 — Telemetry instrumentation + worker plumbing (2–4 days)
- Define `TelemetryEvent` schema
- Implement event capture + normalization
- Worker event bus + state machine
- Left analysis panel wired to worker outputs

### Milestone 3 — Friction tracker (2–4 days)
- Implement friction features listed in §3.4
- Validate via unit tests + in-app diagnostics

### Milestone 4 — Rules scoring + campaign triggers (1–2 days)
- Implement rules-first multi-head scoring + factor breakdown
- Implement deterministic offer/campaign policy layer + cooldowns
- Ensure cross-category journey signals affect rules across sessions

### Milestone 5 — Dataset asset generation (1–3 days)
- Generate small catalogs + user-history JSON from datasets
- Wire UI to real-ish products derived from datasets

### Milestone 6 — ML baseline + multi-head export (optional, 2–6 days)
- Build REES46 training table (session-level + exit-risk examples)
- Train LR per head
- Export edge artifact + contract hash
- Integrate worker inference + explanation

### Milestone 6.1 — Quick commerce synthetic + LR augmentation (optional, 2–5 days)
- Generate synthetic clickstream sessions from grocery orders + templates
- Train LR head(s) for quick commerce as augmentation
- Integrate as “ml_score” for quick commerce only (rules remain primary)

### Milestone 7 — Latency pass + polish (1–2 days)
- Measure worker latency; optimize bottlenecks
- Ensure scoring remains stable under rapid interactions

---

## 13) Open decisions (we should lock these before coding heavily)

1) **Exit risk strategy**:
   - MVP default: rule-based (recency + idle + pagehide + checkout state), with an interface to swap in a trained head later.
   - Optional later: train `exit_risk_60s` on REES46 with within-session sampling.
2) **ML enablement**: rules-only MVP vs rules + LR augmentation (you chose: quick commerce gets synthetic + LR augmentation).

---

## 14) Acceptance criteria (ship checklist)

Functional:
- Home has 3 tiles; each store works end-to-end
- Session starts on first relevant interaction and can be exited
- Left panel updates scores and telemetry live

Edge constraints:
- All scoring runs in worker (rules; and ML if enabled)
- Worker prediction update p95 < 20ms on dev machine; no visible UI jank
- No strict model-size requirement; keep artifacts cached and small enough to not harm load/latency

Correctness:
- Feature contract version + hash verified on load
- Telemetry export (download) works for debugging
