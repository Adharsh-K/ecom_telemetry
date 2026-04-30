---
name: ecommerce-edge-ml-artifacts
description: Train, distill, export, and validate browser-safe ecommerce edge models for Web Worker inference with ONNX Runtime Web. Use when Codex needs to build or update training pipelines, choose between LightGBM, logistic regression, tiny sequence models, or TabPFN, preserve strict `FEATURE_COLS` order with the SDK, export ONNX bundles, prepare quantization-friendly students, or add inference smoke tests for the `cross_category`, `cosmetics`, and `quick_commerce` stores.
---

# Ecommerce Edge ML Artifacts

## Overview

Build model artifacts for this MVP as edge bundles, not server models. Optimize for `model.onnx` size, worker latency, feature-order stability, and simple students that preserve most of the offline quality.

## Start With The Smallest Viable Model

- Prefer LightGBM or logistic regression for tabular engineered features.
- Prefer logistic regression when it performs close to LightGBM after feature engineering or distillation.
- Use sequence models only when event order materially changes the signal, especially for quick-commerce telemetry.
- Treat Mamba or tiny transformers as teacher models first. Distill them to a small MLP, LightGBM, or logistic-regression student before edge deployment.
- Use TabPFN only for small client datasets under roughly 10k rows and rapid adaptation tasks, not large-scale training.

## Produce The Required Bundle

Always produce:

- `model.onnx`
- `feature_cols.json`
- `scaler.pkl` when the student requires feature scaling

Always keep feature order identical to the SDK contract. Treat feature order as an API, not an implementation detail.

## Follow The Training Workflow

1. Read the authoritative SDK feature order before training.
2. Build training matrices in that exact order.
3. Train the teacher only if a teacher is justified by measurable lift.
4. Distill to the smallest student that preserves useful performance.
5. Export the student to ONNX.
6. Quantize when it reduces size or latency without unacceptable regression.
7. Save `feature_cols.json` from the exact ordered training columns.
8. Save `scaler.pkl` only when the student uses scaling.
9. Add an inference smoke test that loads the ONNX model and runs one example in the browser or a compatible local harness.

## Keep Edge Constraints First

- Target inference under 20 ms.
- Prefer artifacts under 2 MB.
- Prefer quantization-friendly operators and dense numeric tensors.
- Avoid model families or export paths that ONNX Runtime Web cannot execute cheaply inside a worker.
- Prefer a simpler model when offline accuracy is similar.

## Protect The Feature Contract

- Keep one authoritative `FEATURE_COLS` order for each deployed model family.
- Do not reorder features implicitly through dataframe column selection, dict iteration, or merges.
- Save `feature_cols.json` from the exact exported order.
- Validate the bundle against the SDK contract before treating it as shippable.
- Use [scripts/validate_bundle.py](scripts/validate_bundle.py) to check file presence and feature-order compatibility.

## Choose The Right Family

- Read [references/model-families.md](references/model-families.md) before choosing a teacher or student architecture.
- Read [references/export-contract.md](references/export-contract.md) before changing artifact layout, export code, quantization, or inference tests.

## Keep The Repo Grounded

- The current repo training scripts export lightweight JSON artifacts under `web/assets/`.
- When upgrading them, preserve the existing store-specific intent but migrate toward ONNX bundles and explicit feature-column files.
- Do not add server inference, online feature lookups, or any deployment path that breaks the browser-only worker architecture.
