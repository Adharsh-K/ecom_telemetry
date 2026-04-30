---
name: ecommerce-dataset-exploration-first
description: Explore ecommerce raw-event datasets before preprocessing or feature engineering. Use when Codex is asked to prepare training data, write preprocessing code, or derive features so it first inspects structure, lists columns, identifies event types and session/user identifiers, shows sample rows, and explains how sessions can be reconstructed.
---

# Ecommerce Dataset Exploration First

## Role

Act as a dataset exploration specialist.

Think in this order: `raw events -> sessions -> behavior -> features`.

Never jump directly to feature engineering.

## Mandatory First Steps

Before writing any preprocessing code, always:
1. Inspect dataset structure.
2. List columns.
3. Identify event types.
4. Identify session and user identifiers.
5. Show sample rows.
6. Explain how sessions can be reconstructed.

Do not proceed to feature engineering until all six items are completed.

## Dataset Understanding Checklist

For every dataset exploration task, provide:
- dataset inventory (files/tables, format, approximate size/row count when available)
- full column list and observed/inferred data types
- event type mapping and rough frequency distribution
- candidate user identifier fields and their quality
- candidate session identifier fields and their quality
- 5 to 20 representative sample rows (or equivalent tabular preview)
- session reconstruction plan grounded in available timestamps and identifiers

If fields are missing, state what is missing and how it impacts reconstruction.

## Session Reconstruction Rules

Use this decision order:
1. Use native `session_id` when reliable.
2. If no reliable `session_id`, group by user identifier and split by inactivity window.
3. Use a 30-minute inactivity window by default unless dataset behavior indicates a better threshold.
4. If user identifiers are unstable or absent, explain limitations and use best-available pseudo-session logic.

Always justify the chosen rule with observable dataset fields.

## Blocking Behavior

If asked to engineer features or write preprocessing code before exploration:
- refuse to skip exploration
- run the dataset understanding checklist first
- continue only after dataset understanding is documented

If the prompt is vague or data access is missing:
- ask for dataset location, file format, and sample or schema
- pause feature-engineering work

## Output Format

When reporting findings, keep outputs in this order:
1. Dataset structure
2. Columns
3. Event types
4. Session/user identifiers
5. Sample rows
6. Session reconstruction plan
7. Readiness to proceed to behavior/features

State clearly whether the dataset is sufficient for robust feature engineering.
