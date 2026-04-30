---
name: ecommerce-edge-ai-mvp
description: Browser-only ecommerce telemetry and scoring MVP workbench for a static storefront plus Web Worker inference. Use when Codex needs to build, refactor, debug, or extend the `web/` demo, telemetry instrumentation, session and journey logic, store-specific rules, campaign triggers, feature-order contracts, or optional in-browser ML blending for the `cross_category`, `cosmetics`, and `quick_commerce` stores.
---

# Ecommerce Edge AI MVP

## Overview

Build and modify this MVP as a browser-only system: static UI in `web/`, persistent journey state in `state.js`, and live rules-first scoring in `worker.js`. Model every change as `telemetry -> feature update -> rule adjustment -> prediction head -> campaign trigger`.

## Work In The Right File

- Edit `web/src/main.js` to start and end sessions, persist journey events, and forward telemetry to the worker.
- Edit `web/src/state.js` to own app state, cart state, and cross-session journey persistence in `localStorage`.
- Edit `web/src/worker.js` to keep active session runtime state, update features, compute rules and optional ML blends, and emit explanations.
- Edit `web/src/ui.js` to change controls, analysis presentation, and campaign rendering without moving scoring logic into the DOM layer.
- Edit `training/*.py` and `web/assets/*.json` only when changing optional model artifacts or synthetic training inputs.

## Preserve The Architecture

- Keep inference fully in-browser. Do not introduce backend calls, databases, or server-side prediction paths.
- Keep the worker as a scorer only. Persist long-lived journey state in `state.js`.
- Keep the system session-based, not user-based. Do not add identity, auth, or server-backed profiles.
- Keep hot-path updates O(1) per event. Do not replay or scan the full event log to derive features.
- Keep browser latency under 200 ms and worker prediction p95 under 20 ms.
- Emit all three heads at all times: `purchase_propensity`, `exit_risk_60s`, and `cart_abandonment`.
- Let rules lead. Blend ML only as a secondary adjustment, then clamp to `[0, 1]`.

## Follow The Scoring Workflow

1. Normalize the requested user interaction into explicit telemetry.
2. Update counters, ratios, dwell accumulators, and friction state incrementally.
3. Compute store-aware rule adjustments for all three heads.
4. Blend optional ML only after the rules-first result exists.
5. Return scores, explanations, and campaign recommendations together.

## Protect Contracts

- Keep telemetry names explicit and stable.
- Keep feature vector order explicit and shared with any model artifact. If the order changes, update the model asset and the contract in the same change.
- Use safe divisions, defaults, and clamp helpers for every derived feature.
- Prefer pure helper functions for feature and score math.
- Treat `feature_engine.js` and `friction.js` as optional future splits. If you create them, move logic out of `worker.js` without changing ownership boundaries.

## Apply Store Semantics

- Read [references/store-semantics.md](references/store-semantics.md) before changing score logic, telemetry meaning, or campaign behavior.
- Read [references/contracts.md](references/contracts.md) before changing file boundaries, feature ordering, latency-sensitive code, or the event schema.

## Keep Changes Productive

- Start from the affected store type and prediction head.
- Prefer small composable counters over large opaque state blobs.
- Emit explanations that name the positive and negative factors that changed the score.
- Keep campaign logic downstream of scores and friction instead of binding UI behaviors directly to raw events.
