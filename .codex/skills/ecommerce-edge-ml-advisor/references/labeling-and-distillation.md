# Labeling And Distillation

## Labeling Strategy

Start from the business question, not the dataset convenience.

- For `cross_category`, prefer SKU purchase propensity within the SKU-scoped session.
- For `cosmetics`, prefer cart conversion or basket completion within the category-scoped journey.
- For `quick_commerce`, prefer near-term purchase or checkout completion within the current session.

Keep label definitions consistent with how the edge score will be interpreted in-product.

## Label Quality Risks

Public datasets often give only coarse outcomes:

- purchase happened or not
- cart happened or not
- transaction happened or not

They usually do not expose:

- hesitation
- comparison intent
- review dwell
- visibility loss
- frustration

That means offline labels can supervise the broad conversion target, but not every micro-telemetry effect the live system wants to react to.

## Feature Strategy

Prefer features that are:

- stable across sessions
- cheap to compute online
- aligned with the TypeScript SDK contract
- easy to preserve in exact order

When richer live telemetry exists but the public dataset lacks it, treat those live signals as rule-based augmenters or future retraining inputs rather than pretending the public training data already captures them.

## Choosing A Teacher

Use a richer teacher only when it changes the recommendation materially.

- For tabular problems, a richer tree-based teacher is usually enough.
- For quick-commerce sequence-heavy questions, a sequence teacher can be justified if order clearly adds signal.
- For very small datasets, a small-data specialist can be used as a teacher or benchmark, but only when the dataset regime is genuinely small.

Do not recommend a teacher by default if the simple model is already adequate.

## Choosing A Student

The deployed student should usually be:

- logistic regression when the problem is mostly linear after feature engineering
- a very small tree model when specific non-linear interactions survive simplification

The student must respect:

- strict feature order
- small artifact size
- low-latency ONNX execution in a worker

## Distillation Logic

Use distillation to separate learning complexity from deployment complexity.

The reasoning pattern is:

1. identify the strongest teacher worth considering
2. ask what behavior it captures that the simple baseline misses
3. decide whether that behavior can be compressed into engineered features
4. recommend the smallest student that preserves enough of that behavior

If the answer to step three is yes, the student should stay tabular.

## Deployment Bias

Always end with the edge question:

- can the student fit the latency target
- can it fit the size target
- can the feature order stay stable
- can the same features be produced cheaply in the live SDK

If any answer is weak, downgrade model complexity before recommending deployment.
