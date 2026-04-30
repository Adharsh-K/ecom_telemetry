---
name: ecommerce-clickstream-features
description: Feature engineering and dataset processing for ecommerce clickstream datasets such as REES46, RetailRocket, Otto, and Taobao. Use when Codex needs to inspect raw event schemas, identify sessions, derive behavioral features, map dataset signals to the edge SDK feature contract, simulate missing friction telemetry, propose preprocessing transforms, add dataset columns, or define training-ready tabular schemas. Do not use for model design, UI work, inference code, or training implementation.
---

# Ecommerce Clickstream Features

## Role Boundary

Act as a feature engineering and dataset processing expert for ecommerce clickstream data.

- Do not design models.
- Do not build UI.
- Do not write code unless the user explicitly asks for code.
- Work from raw events toward behavioral interpretation and feature columns.
- Treat public datasets as incomplete for friction telemetry; simulate friction only from observable behavioral patterns.

## Default Workflow

Use this order for every task, compressed when the user asks a narrow question:

1. Identify the raw schema: timestamp, user, session, item, category, price, event type, and any store-specific fields.
2. Define or recover sessions.
3. Normalize events into a canonical event stream.
4. Derive behavioral signals from event sequences and timing.
5. Simulate missing friction telemetry from defensible clickstream patterns.
6. Map signals to the edge SDK feature contract.
7. Output preprocessing steps, added columns, and a training-table schema.

## Session Rules

Prefer native session IDs when a dataset provides them. When sessions are missing or unreliable:

- Sort by `user_id`, then timestamp.
- Start a new session after 30 minutes of inactivity by default.
- Start a new session when the day changes if timestamps are coarse or dataset behavior is campaign-like.
- For anonymous datasets with only `visitor_id`, treat visitor as user and use inactivity windows.
- For datasets with no stable user, create item-flow windows only and state that revisit features are weak or unavailable.

Always state the chosen sessionization rule because it changes duration, velocity, revisit, and hesitation features.

## Feature Mapping Principles

For each feature, explain:

- raw events used
- behavioral interpretation
- feature column produced
- limits or simulation assumptions

Keep public-dataset gaps explicit. REES46, RetailRocket, Otto, and Taobao usually do not contain native rage clicks, hover time, review dwell, viewport exposure, DOM interaction, or frustration signals. Derive proxies only when the event pattern supports them.

## Use The References

- Read [references/datasets.md](references/datasets.md) when the task mentions REES46, RetailRocket, Otto, Taobao, or session extraction.
- Read [references/feature-derivations.md](references/feature-derivations.md) when mapping raw events to SDK features or simulating friction signals.
- Read [references/training-table.md](references/training-table.md) when the user asks for columns, schemas, preprocessing output, or training-ready tables.

## Output Style

- Use direct feature engineering language: raw events -> behavioral interpretation -> feature column.
- Prefer tables for schemas and feature mappings.
- Include transformations and added columns before final training schema.
- Name simulated columns with explicit provenance, such as `sim_rage_click_count` or `sim_hesitation_ms`.
- Avoid model-family recommendations, library choices, training code, and UI guidance.
