# Telemetry Surfaces

## Core Philosophy

Every page should contain visible, believable interaction surfaces that generate telemetry naturally. Avoid relying on debug-only buttons when a real UI control can produce the same signal.

## High-Value Event Sources

Map these UI behaviors into telemetry:

- product card click -> `view_item` or product navigation intent
- category page exposure -> `view_list`
- search submit -> `search`
- filter toggle -> `filter_apply`
- sort change -> `sort_apply`
- review section scroll and time-in-view -> `view_reviews` with dwell context
- similar-products carousel exploration -> `view_similar`
- compare affordance or spec table toggles -> `compare_open`
- open in new tab link -> `open_new_tab`
- add to cart button -> `add_to_cart`
- remove or decrease quantity -> `remove_from_cart`
- cart-to-checkout transition -> `begin_checkout`
- order submit simulation -> `complete_checkout`
- repeated rapid clicks on the same target -> `rage_click` or repeated-click friction
- oscillating scroll inside long panels -> scroll friction signals
- inactivity on checkout inputs -> hesitation
- tab hide or visibility loss -> `pagehide` or visibility-change telemetry

## Review Dwell

Make reviews long enough to scroll.

- Use multiple review cards with text, ratings, and secondary actions.
- Track time spent while the review container is visible or active.
- Emit dwell context when the user leaves the review area or navigates away.

## Similar Product Exploration

Include multiple similar-product entry points:

- horizontal strips
- sponsored cards
- "compare similar items"
- "customers also viewed"

Treat exploration as a meaningful signal, not filler.

## Rage And Friction Signals

Support friction instrumentation through real DOM behavior:

- repeated clicks on disabled or already-active controls
- rapid filter toggles
- quick repeated quantity changes
- scroll oscillation inside reviews or filter rails
- long pauses in checkout after field focus

## Idle And Visibility

Track:

- idle time on product detail and checkout
- tab switching or page visibility changes
- return-to-tab behavior

Use timers tied to active page state so the emitted telemetry reflects where the user actually paused.

## Practical Implementation Bias

- Prefer event delegation for dense lists and grids.
- Use data attributes to keep event payload mapping explicit.
- Keep telemetry payloads small: ids, store, sku, category, dwell milliseconds, filter names, sort key, and similar context fields.
- Keep rendering and telemetry plumbing separate: render the DOM in `ui.js`, wire event-to-telemetry translation in `main.js`.
