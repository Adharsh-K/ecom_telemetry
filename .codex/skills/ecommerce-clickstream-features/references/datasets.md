# Dataset And Session Reference

## Canonical Event Stream

Normalize raw datasets into one event table before feature derivation:

| Column | Meaning |
| --- | --- |
| `event_ts` | event timestamp in UTC or normalized local time |
| `user_id` | stable user, visitor, or customer identifier |
| `session_id` | native or derived session identifier |
| `event_type` | normalized action: `view`, `detail_view`, `cart`, `remove_cart`, `purchase`, `search`, `click`, `rating`, `unknown` |
| `item_id` | product or SKU identifier |
| `category_id` | product category or taxonomy node |
| `price` | event-time item price when available |
| `quantity` | quantity when available |
| `source_dataset` | REES46, RetailRocket, Otto, Taobao |

## Dataset Notes

| Dataset | Useful Native Signals | Common Gaps | Session Guidance |
| --- | --- | --- | --- |
| REES46 | events, users, items, timestamps, item metadata depending on export | native friction telemetry, often limited dwell detail | use native session if present; otherwise user + 30 minute inactivity |
| RetailRocket | `visitorid`, `event`, `itemid`, `timestamp`, category tree, item properties, transactions | price may require property extraction; no hover/review/rage signals | derive session from `visitorid` + inactivity |
| Otto | session/event stream with products and event types | users are session-scoped; revisit across sessions is weak | use provided session IDs; do not infer long-term user revisits unless linked identity exists |
| Taobao | user behavior logs with user, item, category, behavior type, timestamp | event granularity varies; price may be absent | use user + inactivity or day boundary depending timestamp quality |

## Sessionization Procedure

1. Parse timestamps and sort by user then time.
2. Standardize event names to the canonical event vocabulary.
3. If a native `session_id` exists, validate monotonic ordering and event span; keep it unless clearly broken.
4. If not, create `session_id = user_id + session_index`.
5. Increment `session_index` when time gap exceeds 30 minutes.
6. For sparse daily logs, use a stricter day boundary rule and disclose the choice.
7. Drop or quarantine events with missing timestamp, user, and item when they cannot contribute to sequence features.

## Required Preprocessing Checks

- Deduplicate exact repeated rows unless duplicates represent meaningful repeated clicks.
- Keep rapid repeated same-item interactions for simulated rage-click and comparison proxies.
- Preserve original event order within identical timestamps using file order if available.
- Join item/category/price metadata as event-time features; avoid leaking future prices or later metadata states when possible.
- Mark missing price/category with indicator columns instead of silently imputing away the gap.
