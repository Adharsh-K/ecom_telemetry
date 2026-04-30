# Model Families

## LightGBM And Logistic Regression

Use for `cross_category` and `cosmetics` first.

- Start with engineered tabular features.
- Train LightGBM when nonlinear interactions are likely to matter.
- Distill to logistic regression when the lift from LightGBM is small enough that edge simplicity wins.
- Prefer logistic regression as the default production student for low-latency edge bundles.
- Export the deployed student to ONNX.

Use this family when feature order is fixed and most signal already lives in aggregates, ratios, dwell metrics, or friction counts.

## Mamba Or Tiny Transformer

Use for `quick_commerce` only when event order and recency are central to the signal.

- Train on the last `N` telemetry events or a compact sequence representation.
- Keep the teacher small enough to train and evaluate efficiently.
- Avoid raw deployment unless the exported model is genuinely tiny and comfortably within the edge budget.
- Distill sequence behavior into a smaller MLP, tree model, or logistic-regression student for production.

Use this family when order matters more than pooled counts.

## TabPFN

Use only for small client datasets.

- Keep usage below roughly 10k rows.
- Use for rapid adaptation and quick experiments.
- Avoid as the default path for large offline training.
- Distill the result if the final deployable student must be smaller or more controllable.

Use this family when the dataset is small and iteration speed matters more than pipeline uniformity.

## Decision Bias

- If tabular features already encode the needed behavior, stay with LightGBM or logistic regression.
- If order matters but deployment cost is strict, train a sequence teacher and ship a distilled student.
- If quality is similar, choose the smaller and simpler artifact.
- If ONNX export or quantization is awkward, treat that as a negative factor during model selection, not an afterthought.
