# Store Recommendations

## Cross Category

### Signal In The Dataset

REES46 and RetailRocket provide useful funnel and catalog signals:

- views
- cart events
- purchases or transactions
- item and category identifiers
- price or category context in some cases

They do not directly contain browser micro-telemetry such as review dwell, tab switching, rage clicks, or hesitation. Those signals are part of the live edge product, not strongly present in the public training data.

### Is Event Order Important

Order matters somewhat, but not usually enough to justify a deployed sequence model for the MVP. For this store type, a large share of intent can be captured from session summaries, revisit counts, price context, category spread, and funnel progression.

### Can Engineered Features Capture It

Usually yes. Strong candidates include:

- SKU revisit indicators
- category entropy
- price-band exploration
- comparison-like breadth proxies
- view-to-cart progression
- session depth
- dwell-derived proxies when available in first-party telemetry

### Simplest Suitable Family

Use LightGBM or logistic regression on engineered tabular features. Prefer logistic regression if the interaction structure is mild and calibration is more important than raw complexity. Prefer LightGBM if non-linear interactions between price, category spread, and funnel depth matter materially.

### Distillation View

If a richer teacher adds lift, distill back into a smaller tabular student. The likely deployed student remains logistic regression or a very small tree model.

### Main Risk

Public datasets underrepresent the exact micro-behaviors that drive the live product, so offline scores may miss review dwell, comparison, and frustration effects unless they are approximated with proxies.

## Cosmetics

### Signal In The Dataset

The useful signal is usually browsing depth, filter-heavy exploration, category affinity, and cart formation within a narrower retail context. Public datasets can approximate this through category sequences, add-to-cart behavior, and session breadth, but they do not fully express cosmetic-specific decision cues such as shade exploration or regimen building.

### Is Event Order Important

Usually less than in quick commerce. For most cosmetics flows, the main predictive value comes from what was explored and how broadly, not the exact order of every event.

### Can Engineered Features Capture It

Usually yes. Useful features include:

- filter count and filter diversity
- browsing depth
- multi-category basket growth
- search refinement intensity
- repeated category returns
- cart additions per session stage

Category entropy should not be treated as inherently negative here.

### Simplest Suitable Family

Use LightGBM or logistic regression over tabular session features. The goal is cart conversion or basket completion, so a structured tabular model is usually the right default.

### Distillation View

If a stronger tabular teacher shows clear gain, distill into logistic regression when possible. The edge target should remain small, stable, and easy to keep aligned with the SDK feature contract.

### Main Risk

The public data may not capture focused-category retail behaviors cleanly enough, so label definitions and session scope matter more than model sophistication.

## Quick Commerce

### Signal In The Dataset

The strongest signal is usually in the current session:

- rapid add-to-cart bursts
- short inter-event times
- basket growth velocity
- checkout entry timing
- session momentum

This is the store type where order and recency most plausibly matter.

### Is Event Order Important

Yes, often materially. Quick commerce behavior is fast and bursty, and the difference between browsing and imminent conversion can depend on short event sequences rather than just totals.

### Can Engineered Features Capture It

Often partly. Good summary features can approximate momentum:

- adds per minute
- last-N event composition
- time since last cart event
- checkout latency
- basket velocity
- event burst ratios

If these features preserve most of the signal, a deployed sequence model may still be unnecessary.

### Simplest Suitable Family

Start by asking whether last-N summary features are enough. If they are, stay with LightGBM or logistic regression. If not, use a sequence teacher offline, because this is the one store type where order genuinely deserves consideration.

### Distillation View

If a sequence teacher wins, distill to a small tabular or shallow student that consumes recency-aware engineered features. Avoid assuming the raw sequence teacher should ship to the browser.

### Main Risk

Quick-commerce public data may be too coarse or too different from the live SDK event schema, so the apparent benefit of sequence models can be distorted by proxy labels and missing friction telemetry.
