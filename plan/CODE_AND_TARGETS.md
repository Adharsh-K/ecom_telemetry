# Code And Targets

This document explains:
- what the product is trying to do
- how the current codebase is structured
- where each target is implemented
- what is complete vs still rough

## Product target

Build a browser MVP for an ecommerce edge-intelligence system with 3 store types:
- `cross_category`
- `cosmetics`
- `quick_commerce`

The app should:
- look and behave like a real ecommerce site
- start a session when the user begins interacting with a product/store flow
- track telemetry and friction in real time
- compute 3 live heads:
  - `purchase_propensity`
  - `exit_risk_60s`
  - `cart_abandonment`
- maintain persistent product journeys across sessions
- show store/session analysis in the UI
- support multiple cart items / quantities
- trigger recommended actions / campaigns from the scores

## Main design decisions

### Rules-first scoring

The MVP is rules-first.

That means the final live scores are driven primarily by:
- current session behavior
- friction signals
- journey signals across sessions

Why:
- public datasets do not include browser-level telemetry like rage clicks, hesitation, or real dwell behavior
- rules are transparent, fast, and easy to tune in-browser

### ML augmentation

ML is optional augmentation, not the primary source of truth.

Current meaning:
- `ML augmentation purchase_propensity` = model-only score
- `purchase_propensity` = final blended score after rules/journey adjustments and optional ML blend

## Current frontend structure

### `web/index.html`

Static shell for the demo app.

### `web/style.css`

Global layout and styling.

Current UI goals implemented here:
- catalog on the left
- analysis on the right
- responsive layout
- journey tiles
- tabs for analysis sections

### `web/src/main.js`

Main browser controller.

Responsibilities:
- boot app
- load assets
- load optional ML artifact
- create and talk to the worker
- start/end sessions
- forward telemetry events
- persist journey events through state helpers
- render UI with store/journey/session data

### `web/src/state.js`

Persistent browser-side state and journey storage.

Responsibilities:
- app state
- session state
- cart state
- persistent product journeys in `localStorage`
- migration/normalization of older saved journey records

Important rule:
- journey data lives here, not in the worker

This was changed because worker-only journey state caused resets.

### `web/src/ui.js`

All DOM rendering for:
- home page
- store page
- catalog
- analysis panel
- session tab
- journey tab

The Journey tab uses persisted journey data from `state.js`, not worker-local session state.

### `web/src/worker.js`

Scoring worker.

Responsibilities:
- hold active session-only runtime state
- consume telemetry
- compute rules-first scores
- optionally blend ML scores
- return analysis payloads back to the UI

Important rule:
- the worker is a scorer, not the owner of persistent journeys

### `web/src/assets.js`

Loads JSON assets for catalogs and user history.

### `web/assets/*.json`

Static data assets:
- product catalogs
- user history
- optional model artifacts

## Scoring model

### Final heads

The worker outputs:
- `purchase_propensity`
- `exit_risk_60s`
- `cart_abandonment`

### Rule signals used today

Positive intent:
- product views
- add to cart
- review dwell
- similar-product dwell
- open in new tab
- repeated interest across sessions

Negative / friction:
- rage clicks
- repeated click frustration
- pagehide
- checkout hesitation
- price-sorting / high-price signals in some contexts

### Journey signal

Journey data is per `(storeId, sku)`.

Persisted fields currently include:
- total views
- total cart adds
- total review dwell
- total similar dwell
- distinct session count
- timestamps for first seen / last seen

Important product assumption:
- if the same SKU is revisited from a new session, that is a stronger intent signal

### ML augmentation

Current ML sources:
- optional global LR artifact loaded from `web/assets/model_lr.json`
- quick-commerce-specific lightweight LR-style score in the worker

The final purchase score may blend:
- rules-only score
- model score

That is why the displayed `purchase_propensity` can differ from the displayed ML purchase score.

## Session and journey behavior

### Session

A session is short-lived runtime state.

Current behavior:
- begins when a product is explicitly viewed/selected
- ends when session exit is triggered or a new product session replaces it

### Journey

A journey is long-lived and survives session exit.

Current behavior:
- created per product per store
- stored in `localStorage`
- updated whenever telemetry for that product is recorded
- shown in Journey tab even after session ends

## Training code

### `training/train_lr_rees46.py`

Trains a lightweight logistic regression student on REES46 session aggregates.

Current exported head:
- purchase only

### `training/generate_quick_synth.py`

Generates synthetic quick-commerce clickstream sessions for demo/training use.

### `training/train_lr_quick_synth.py`

Trains a lightweight LR student on the synthetic quick-commerce sessions.

## Current target mapping

### Implemented

- 3 store types
- realistic catalog-style UI
- right-side analysis panel
- session tab
- journey tab
- persistent journeys in browser storage
- telemetry-driven rules scoring
- optional ML artifact loading
- campaign recommendations
- multi-quantity cart state
- synthetic quick-commerce ML hook

### Partially implemented / rough

- journey detail currently uses persisted aggregate facts, but not a fully separate per-SKU predicted history model
- session replacement rules are still simple
- checkout/cart UI is still simulated rather than a full commerce flow
- cross-category / cosmetics-specific behavioral tuning still needs refinement
- product-page realism is still lighter than a real commercial storefront

### Not fully implemented yet

- full trained multi-head model for all 3 heads
- full distilled teacher/student pipeline for TabPFN / Mamba teachers
- stricter latency instrumentation and benchmarks
- richer per-category / per-store feature contracts
- complete debugging of all journey edge cases

## Known sources of confusion

### Why journey was resetting

Earlier, journey identity was persisted but journey facts were only in worker memory.
That meant session changes or reloads appeared to reset journey behavior.

Now:
- persistent facts live in `state.js`
- worker receives a snapshot and scores against it

### Why purchase propensity and ML purchase propensity differ

Because they are not the same metric:
- ML purchase propensity = model-only score
- purchase propensity = final score after rules/journey/optional ML blend

## Recommended next work

1. Stabilize journey semantics completely:
   - verify every product/store creates a persistent journey reliably
   - verify distinct session count increments correctly

2. Improve storefront realism:
   - PDP-like pages
   - cart drawer / cart page
   - more filters, recommendations, and category browsing

3. Train a real student artifact and wire clearer score labels:
   - `rules_only_purchase`
   - `ml_only_purchase`
   - `final_purchase_propensity`

4. Add instrumentation/debug panel:
   - active session id
   - selected journey id
   - current journey snapshot
   - last telemetry event
