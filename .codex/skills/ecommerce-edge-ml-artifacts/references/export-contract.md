# Export Contract

## Required Outputs

Every shippable edge artifact bundle must contain:

- `model.onnx`
- `feature_cols.json`
- `scaler.pkl` if preprocessing requires scaling

Avoid hidden preprocessing that only exists in notebook code.

## Feature Columns

- Serialize `feature_cols.json` as an ordered JSON array of strings.
- Generate it from the exact training matrix order used for export.
- Keep it aligned with the TypeScript SDK `FEATURE_COLS`.
- Fail validation if order changes unexpectedly.

Example:

```json
[
  "view_count",
  "cart_count",
  "session_age_sec",
  "carts_per_view"
]
```

## ONNX Export Rules

- Export the deployable student, not the large teacher.
- Prefer standard ops that ONNX Runtime Web handles efficiently.
- Keep input tensors dense and numerically stable.
- Capture any required preprocessing explicitly in the bundle workflow.
- Quantize only after verifying that the exported graph is numerically acceptable.

## Distillation Rules

Use this sequence:

1. train the teacher
2. measure lift over a simple baseline
3. train the smaller student against labels or teacher outputs
4. export the student to ONNX
5. quantify the regression after quantization

If the student is close enough to the teacher and much smaller, ship the student.

## Inference Smoke Test

Always include a smoke test snippet in the training change. It should:

1. load `feature_cols.json`
2. build one ordered input vector
3. load `model.onnx`
4. run a single inference
5. assert output tensor shape and finite values

For browser delivery, prefer a test path that mirrors `onnxruntime-web` worker execution as closely as practical.

## Current Repo Migration Note

The current training scripts export JSON coefficient bundles into `web/assets/`. When migrating toward ONNX, keep the same business intent and feature order while upgrading the artifact format and validation discipline.
