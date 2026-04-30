# MVP Edge Model Plan (Browser/App) — **< 5MB** model artifact

This plan is derived from:
- `ecommerce_datasets_model_suitability.md`
- `ml_state_and_strategy.pdf` (last updated **2026-04-01**)

## Summary (what we’re building for MVP)

We ship a **very lightweight on-device scorer** that runs in a **Web Worker** and consumes a fixed, small **tabular feature vector** computed from clickstream events. The model artifact stays **< 5MB** and is designed to be useful *before* we have site-specific training data.

Recommended MVP choice:
- **Student (edge):** calibrated **Logistic Regression** (KBs), or a **tiny LightGBM** if LR is too weak.
- **Teacher (offline, optional):** larger LightGBM / neural tabular / sequence model used only for **distillation**.
- **Dataset (MVP):** train on **REES46 only**, use other datasets later for sanity checks.

---

## 1) Clarifying “TabPFN offline”

When I say “use TabPFN offline”, I mean:

1) **Don’t run TabPFN in the browser.**
2) Use TabPFN **server-side / notebook-side** for:
   - a *small-data* baseline (e.g., RetailRocket-like regimes)
   - a **teacher** that produces soft probabilities
3) Train a **tiny student model** (LR or tiny LightGBM) to mimic the teacher (**distillation**) and ship *only the student* to the edge.

Why: TabPFN-style inference is transformer-like (heavier latency/memory) and is not the best fit for a strict **<5MB** edge artifact MVP.

---

## 2) Hard constraints and implications

**Hard constraints**
- Model artifact size: **< 5MB**
- Runs alongside app/browser without UI jank: **Web Worker** inference
- MVP bias: ship pipeline + instrumentation over perfect AUC

**Implications**
- Default to **tabular models** (LR / small trees) over sequence transformers.
- Prefer **fewer, higher-signal features** (10–20) vs large contracts (46+).
- Treat Mamba/sequence modeling as **offline teacher** or later gated head.

---

## 3) Do we need all 4 datasets? (No for MVP)

You do **not** need all four public datasets to ship an MVP.

### Recommended MVP dataset strategy

**Train on 1 dataset** that matches the MVP model type:
- MVP is tabular summary scoring ⇒ train on **REES46** first.

**Use 1–2 datasets later** only to sanity-check generalization:
- **RetailRocket**: small, clean tabular sanity check.
- **Taobao**: mixed behavior; optional for later.
- **Otto**: sequence-heavy; useful mainly if/when you validate sequence adds lift.

### Why not “train on everything” immediately?
- Multi-dataset training requires more schema unification + debugging.
- MVP value is the **edge runtime + feature contract + telemetry**, not maximizing offline accuracy on public data.

---

## 4) MVP model family choice under **<5MB**

### Option A (recommended MVP): Calibrated Logistic Regression

Pros
- Artifact size typically **KBs** (weights + bias + scaler stats).
- Inference is a dot product + sigmoid ⇒ extremely fast.
- Very stable in browsers; easy to implement without ONNX if desired.

Cons
- May underfit non-linear interactions unless features already capture them.

When to choose: default MVP; especially if you’re shipping without site-specific retraining.

### Option B: Tiny LightGBM (constrained to fit <5MB)

Pros
- Non-linear splits can outperform LR without huge models.
- Still fast at inference (especially with small tree count).

Cons
- ONNX size can grow quickly if you let trees/leaves blow up.

When to choose: if LR is clearly too weak on offline validation.

### What not to ship for MVP (given <5MB)
- **Mamba / sequence models** as the always-on edge model (too heavy for browser MVP unless proven necessary + carefully gated).
- **TabPFN** on-device (teacher-only).

---

## 5) Staying under 5MB: concrete levers

### 5.1 If using Logistic Regression
Size is almost never a problem. Main risks are:
- feature drift / missing handling
- poor calibration

Mitigations:
- store `mean`/`std` per feature in the artifact
- define missing policy: `0` + optional missing indicator
- add a tiny calibration step:
  - **Platt scaling** (2 params) or
  - **isotonic LUT** (e.g., 128–256 entries; still tiny JSON)

### 5.2 If using LightGBM
ONNX size is dominated by:
- number of trees
- number of leaves per tree

To enforce <5MB:
- reduce `num_boost_round` (e.g., **50–300**)
- reduce `num_leaves` (e.g., **8–32**)
- cap `max_depth` (e.g., **3–6**)
- increase `min_data_in_leaf` to prevent huge trees
- reduce features to **10–20**

Guardrail:
- add a build step that checks exported artifact size and fails if `> 5MB`.

Note: quantization usually helps neural nets more than tree models. For trees, the big win is **smaller trees**.

### 5.3 Decide what “<5MB” means (and enforce it)
Pick (and document) one:
- **Raw artifact** must be <5MB
- **Compressed download** must be <5MB (e.g., Brotli)
- or enforce **both** (recommended if you can)

---

## 6) MVP feature contract (keep it small)

The PDF describes a 46-feature contract and an additional 30 “friction” features instrumented but not trained. For MVP under <5MB:

### MVP v0 contract recommendation: 10–20 features
Start with cheap, robust, cross-site features:
- Counts: `view_count`, `cart_count`, `distinct_item_count`
- Recency/velocity: `sec_since_last_event`, `events_last_30s`, `views_last_30s`, `carts_last_30s`
- Session structure: `session_age_sec`
- Intent ratios: `view_to_cart_rate`, `cart_to_view_ratio`
- Optional price (if reliably available): `last_price_log1p`, `avg_viewed_price_log1p`

Rules:
- every feature must have a deterministic default
- feature order is fixed and hashed (to prevent mismatches)

If you already compute 46 features at the edge, the MVP can still ship by:
- selecting a stable subset (feature gating)
- training a small student on only that subset

---

## 7) Distillation: “use heavier models” without shipping them

Distillation is the best way to explore TabPFN/Mamba/Transformers while still shipping a <5MB model.

### 7.1 Define teachers (offline only)
Choose based on what you want the teacher to capture:

Teacher T1 (recommended): **Large LightGBM**
- Same feature style as student; easiest and most reliable teacher.

Teacher T2 (optional): **FT-Transformer / tabular transformer**
- Only if you have time; use to test “do neural tabular models add anything?”

Teacher T3 (optional): **Sequence teacher (Mamba/tiny transformer)**
- Use only if a sequence experiment shows lift beyond summary features.

Teacher T4 (optional): **TabPFN**
- Use for small-data regimes and cold-start experiments only.

### 7.2 Student (edge, <5MB)
Student S1 (recommended): **Logistic Regression**
- Distillation often works surprisingly well when features are good.

Student S2: **Tiny LightGBM**
- Use if LR can’t approximate the teacher enough.

### 7.3 Loss (concrete)
For each example `x` with label `y` and teacher prob `p_t`:
- student outputs `p_s`
- optimize: `L = α * BCE(y, p_s) + (1-α) * BCE(p_t, p_s)`

Start with `α = 0.5` and adjust.

Practical MVP outcome:
- Student becomes “teacher-shaped” while staying tiny and cheap.

---

## 8) Where Mamba fits under MVP constraints

From `ecommerce_datasets_model_suitability.md`, Otto is “pure sequence” and suggests Mamba/tiny transformers. Under <5MB and browser constraints:

**MVP recommendation**
- Do not ship Mamba as always-on.
- If you want sequence signal now:
  1) train a sequence teacher offline (Otto)
  2) distill into a tiny student that sees only summary + a few last-N handcrafted sequence stats

**Later (post-MVP)**
- add a gated sequence head that runs only when needed (and only if it proves lift).

---

## 9) MVP deliverables (what “done” means)

### Outputs
- `purchase_propensity` score (probability-like, calibrated if feasible)

Optional heads (only if cheap):
- `cart_abandonment` (can be derived, but can also be a separate head later)

### Edge runtime requirements
- inference in **Web Worker**
- deterministic feature ordering + versioning
- fallback behavior if model load fails (rules or default score)

### Telemetry (even before site-specific labels)
- feature distribution summaries (min/mean/max or percentiles)
- score distribution + drift checks
- contract version + hash reported per session

---

## 10) Detailed implementation plan (ordered to ship fastest)

### Step 1 — Freeze MVP problem statement (½ day)
Decide:
- Are we scoring once per session, or continuously during session?
- Is “<5MB” compressed, raw, or both?
- Do we need probability calibration now, or just ranking?

Output:
- `SPEC_MVP.md` with these decisions.

### Step 2 — Define MVP feature contract (1 day)
Output:
- `FEATURES_MVP_v0.json` (ordered features, types, defaults, transforms)
- A short doc describing how each feature is computed.

Acceptance:
- feature computation is streaming-friendly
- missing handling is deterministic

### Step 3 — Build REES46 adapter + label pipeline (2–4 days)
Output:
- sessionized training table with:
  - `features[]`
  - label `purchase_in_session`
  - train/val split with stable seed

Acceptance:
- reproducible preprocessing
- basic data sanity checks (label rate, missingness)

### Step 4 — Train student baseline (1 day)
Train **Logistic Regression** first.

Output:
- `student_lr_v0` artifact (weights + scaler + metadata)
- report: AUC-ROC / AUC-PR + basic calibration

Acceptance:
- artifact size << 5MB
- stable metrics (no leakage, no split issues)

### Step 5 — Train teacher + distill (2–5 days, optional but recommended)
Train a larger LightGBM teacher offline, distill into LR (or tiny LightGBM).

Output:
- `teacher_lgbm_full` (offline only)
- `student_lr_distilled_v1` (edge)
- report: baseline vs distilled

Acceptance:
- student improves either ranking or calibration without increasing size meaningfully

### Step 6 — Edge artifact format + contract hashing (1–2 days)
Choose:
- LR custom artifact (fastest) **or**
- ONNX for unified runtime

Output:
- `model.manifest.json`:
  - model type, version
  - feature order hash
  - artifact bytes/url
  - optional calibration info

Acceptance:
- loader rejects mismatched feature hash
- artifact size check enforced

### Step 7 — Web Worker inference harness (2–4 days)
Output:
- worker that loads model + predicts from feature vector
- warmup path + caching (memory or IndexedDB)

Acceptance:
- no main-thread inference
- p95 latency meets target on a reference device

### Step 8 — Shadow mode + telemetry (1–3 days)
Output:
- drift/health signals (feature distribution + score distribution)
- versioned reporting for contract + model

Acceptance:
- can detect “wrong feature order / wrong defaults” quickly in production

---

## 11) Next iterations (post-MVP, when you have real traffic)

In the PDF, the big promised gains come from **richer features** and **extra heads**:
- incorporate the already-instrumented “friction” features once you have volume
- add per-tenant calibration maps (tiny JSON)
- consider multi-head (purchase + churn + exit risk) once labels exist
- only then decide whether sequence modeling is worth the edge cost

