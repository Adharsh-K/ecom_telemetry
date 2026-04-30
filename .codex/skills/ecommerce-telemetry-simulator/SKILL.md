---
name: ecommerce-telemetry-simulator
description: Build and evolve a realistic browser-only ecommerce simulator for testing an Edge AI telemetry SDK with plain HTML, CSS, and vanilla JavaScript. Use when Codex needs to refactor or extend the `web/` storefront into home, category, product, cart, and checkout flows; add dense clickable and scrollable UI surfaces; wire realistic telemetry events; render dataset-driven products; or preserve the left-side live score panel and session controls across the `cross_category`, `cosmetics`, and `quick_commerce` stores.
---

# Ecommerce Telemetry Simulator

## Overview

Turn this repo's current browser demo into a telemetry-rich simulator, not a production storefront. Prioritize realistic user flows, many interactive DOM surfaces, reusable rendering helpers, and explicit telemetry wiring over polish or framework complexity.

## Work Within The Current Repo Shape

- Edit `web/src/main.js` to own route transitions, event wiring, worker messaging, and session lifecycle.
- Edit `web/src/state.js` to store route state, cart state, selected category and product, and persistent journey state.
- Edit `web/src/ui.js` to render the simulator pages and attach DOM handlers without moving telemetry logic into the worker.
- Edit `web/style.css` to create realistic storefront layouts with sticky headers, filter rails, grids, detail sections, and checkout forms.
- Edit `web/src/assets.js` and `web/assets/*.json` to keep rendering dataset-driven.
- Keep `web/src/worker.js` focused on scoring. Do not move UI or routing logic there.

## Build Realistic Pages

Expose these page states for every store:

- home
- category or search results
- product detail
- cart
- checkout

It is acceptable to implement them as route-like state transitions in a single-page app, but they must behave like distinct pages with different layouts and telemetry surfaces.

## Preserve The Simulator Rules

- Use plain HTML, CSS, and vanilla JS only.
- Keep the simulator browser-only. Do not add backend calls or frameworks.
- Make the UI feel familiar to a marketplace shopper, closer to Amazon or Flipkart than to a landing page.
- Keep the left-side live score panel and the end-session or restart controls visible during store flows.
- Prefer interactivity over visual novelty.
- Add many DOM elements that users can click, scroll, focus, filter, sort, and hesitate on.

## Design For Telemetry

Treat every surface as an event source.

- Search bars should emit realistic search events.
- Filters and sort controls should emit filter and sort telemetry.
- Category rails, breadcrumbs, badges, tabs, and image thumbnails should be clickable.
- Product detail pages should include reviews, similar products, image galleries, offer blocks, and expandable details.
- Cart and checkout should include editable quantities, promo inputs, address fields, payment sections, and pause-prone forms.
- Scrollable areas should be large enough to generate dwell and scroll behaviors.

## Follow The UI Workflow

1. Load the store dataset.
2. Render the chosen store shell with header, navigation, content page, and score panel.
3. Transition between page states using reusable render helpers.
4. Emit telemetry from user actions, scroll state, idle behavior, visibility changes, hesitation, and frustration.
5. Send telemetry through the existing main-thread bridge to the worker scorer.
6. Re-render score explanations and campaigns without blocking the interaction flow.

## Evolve The Current Demo Safely

- The current app mostly switches between `home` and a compact `store` view.
- Expand that into richer route state instead of bolting every surface into one screen.
- Keep dataset-driven rendering; do not hardcode one-off products into the UI.
- Reuse helper render functions for cards, lists, filters, review blocks, cart items, and checkout sections.
- Keep session restart behavior explicit and easy to trigger for repeated testing.

## Apply Telemetry-First Thinking

- Prefer explicit event names and narrow context payloads.
- Emit telemetry from actual DOM behavior instead of fake buttons where possible.
- Simulate rage clicks, review dwell, tab switching, scroll oscillation, idle time, and checkout hesitation through user interactions and timers tied to visible surfaces.
- Keep telemetry generation realistic enough to exercise the Edge AI SDK, not just to increment counters.

## Use The References

- Read [references/page-architecture.md](references/page-architecture.md) before reshaping views, layout, routing, or store shells.
- Read [references/telemetry-surfaces.md](references/telemetry-surfaces.md) before wiring events, dwell tracking, or friction interactions.
