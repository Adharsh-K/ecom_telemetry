# Mamba + TabPFN + LightGBM Model Suite Plan

  ## Summary

  - Build a teacher comparison suite for the current cross-category purchase head: promoted LightGBM, TabPFN teacher, and Mamba sequence teacher.
  - Do not ship Mamba or TabPFN directly. Use them as offline teachers, then distill each into the same browser-safe 62-feature edge student and choose the best quantized ONNX candidate.
  - Use validation PR-AUC + edge gates as the winner rule, with current promoted LightGBM validation PR-AUC 0.761199 as the baseline.
  - Keep the existing edge contract: model.onnx, feature_cols.json, feature_defaults.json, model_metadata.json, strict feature order, target artifact under 2 MB, p95 inference under 20 ms.
  - Rationale: TabPFN is documented around small tabular regimes and has scaling/inference limits at larger datasets; Mamba is useful for sequence signal, but final deployment should remain a small distilled
    edge model.

  ## Key Changes

  - Add a new model-suite training entrypoint, training/train_cross_category_model_suite.py, that reuses the existing LightGBM feature contract and chronological split logic.
  - Add three teacher paths:
      - LightGBM teacher: current promoted model plus optional best autoresearch artifact as the tabular baseline.
      - TabPFN teacher: train/evaluate on deterministic stratified samples capped at 10,000 rows per trial, preserving label/event-type/time balance.
      - Mamba teacher: build leakage-safe event sequences from training/sessionized_rees46_events.parquet, using only events at or before scoring_ts; use sequence length 64.
  - Add student distillation:
      - Train one small MLP student per teacher using the current 62 ordered features only.
      - Student target is blended hard label + teacher probability, with default alpha=0.7 teacher / 0.3 label.
      - Export unquantized ONNX, then quantized int8 ONNX.
  - Add suite outputs under training/artifacts/cross_category/model_suite/:
      - suite_metrics.json
      - teacher_metrics.json
      - student_metrics.json
      - selected/ containing the chosen quantized bundle
      - rejected/ metadata explaining why non-winners failed.

  ## Selection Rules

  - Compute all metrics on the same chronological validation and test partitions:
      - PR-AUC, ROC-AUC, log loss, Brier score, lift@1%, lift@5%, lift@10%.
      - Segment checks: all rows, view rows, cart rows, cold journeys, revisit rows.
  - Pick the final quantized candidate by:
      1. Highest validation PR-AUC.
      2. Tie-breaker: higher lift@1%.
      3. Tie-breaker: smaller ONNX artifact.
  - Promote the selected quantized student only if:
      - Validation PR-AUC is at least baseline - 0.002.
      - Quantized PR-AUC drop versus its unquantized student is no worse than 0.002.
      - No segment PR-AUC regresses by more than 0.01 versus the current LightGBM baseline.
      - ONNX runtime smoke test passes with finite outputs.
      - Artifact size is under 2 MB.
  - If no quantized student passes those gates, keep the current promoted LightGBM artifact and write selected_decision.json with decision: keep_current_lightgbm.

  ## Implementation Details

  - CLI:

    python training/train_cross_category_model_suite.py \
      --input training/cross_category_journey_training_table.parquet \
      --sessionized-input training/sessionized_rees46_events.parquet \
      --output-dir training/artifacts/cross_category/model_suite \
      --teachers lightgbm,tabpfn,mamba \
      --tabpfn-rows 10000 \
      --mamba-train-rows 500000 \
      --eval-rows 1000000 \
      --sequence-length 64 \
      --student mlp \
      --quantize int8

  - Data flow:
      - Use full timestamp scan to define train/validation/test boundaries.
      - Apply purchase_label_observed == 1.
      - Build the exact same feature_cols.json order as the current LightGBM artifact.
      - For Mamba only, build event sequences from sessionized data; never add those sequence tokens to the final browser feature contract.
  - Student interface:
      - Input: same 62 float features.
      - Output: purchase probability.
      - Export files: model.onnx, model.quantized.onnx, feature_cols.json, feature_defaults.json, model_metadata.json.
  - Promotion:
      - Copy the winning quantized bundle to training/artifacts/cross_category/purchase_propensity.
      - Preserve the prior promoted artifact under training/artifacts/cross_category/archive/<timestamp>/.

  ## Test Plan

  - Smoke tests:
      - Run full suite with --tabpfn-rows 1000 --mamba-train-rows 5000 --eval-rows 5000.
      - Verify each teacher produces finite validation predictions.
      - Verify each student exports ONNX and quantized ONNX.
  - Leakage tests:
      - Assert Mamba sequence events are always event_ts <= scoring_ts.
      - Assert label/timestamp/ID columns are excluded from student features.
  - Contract tests:
      - Assert selected feature_cols.json exactly matches the current promoted feature order.
      - Run ONNX inference on representative row and default-filled row.
      - Compare unquantized vs quantized student predictions: mean absolute diff, p99 diff, max diff.
  - Acceptance test:
      - Produce suite_metrics.json.
      - Print final decision: selected teacher source, selected student, quantized metrics, artifact size, and whether it replaced current LightGBM.

  ## Assumptions

  - Scope is cross-category purchase propensity only.
  - Compute budget is practical one-day, not a multi-day architecture sweep.
  - Mamba and TabPFN are offline teachers only.
  - Final browser artifact must remain ONNX-compatible and use the current 62-feature edge contract.
  - Primary winner metric is validation PR-AUC, guarded by edge size, latency, quantization parity, and segment-regression gates.
