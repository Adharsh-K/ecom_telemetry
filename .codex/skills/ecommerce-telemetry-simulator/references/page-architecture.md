# Page Architecture

## Current Repo Baseline

The current `web/` app already provides:

- store selection on the home page
- dataset loading from `web/assets/*.json`
- main-thread telemetry forwarding in `web/src/main.js`
- browser-side session and journey state in `web/src/state.js`
- worker-side scoring in `web/src/worker.js`
- a compact analysis panel in `web/src/ui.js`

The simulator skill should evolve this structure, not replace it with a framework.

## Recommended View Model

Keep a route-like page state in `appState`, for example:

- `home`
- `category`
- `product`
- `cart`
- `checkout`

Support selected store, category, search query, filters, active sort, selected SKU, cart, and active panel state in browser memory.

## Layout Expectations

Each store flow should feel like a real ecommerce page:

- sticky header with logo, search, category nav, and cart affordance
- left score panel that stays visible for testing
- left or top filter rail on category pages
- product grid with many cards and secondary click targets
- product detail with image gallery, offers, reviews, Q&A-like blocks, and similar products
- cart page with editable quantities and recommendation modules
- checkout form with enough inputs to generate hesitation and friction signals

## Rendering Strategy

Prefer reusable functions that render:

- store shell
- header
- breadcrumbs
- filter groups
- sort bar
- product cards
- product gallery
- review blocks
- similar-product strips
- cart items
- checkout sections
- score panel

Use string-template rendering or DOM construction consistently. Keep the patterns simple and predictable.

## Store-Specific Emphasis

- `cross_category`: prioritize category switching, product comparison, similar-item exploration, and SKU revisit behavior.
- `cosmetics`: prioritize search, filters, shade or variant browsing, multi-category browsing, and cart-building behavior.
- `quick_commerce`: prioritize category rails, fast add-to-cart flows, basket growth, and checkout entry speed.

## Session Controls

Always expose:

- start by choosing a store
- end session
- restart or return home

The simulator is for repeated test loops, so recovery and reset paths matter more than production-grade navigation edge cases.
