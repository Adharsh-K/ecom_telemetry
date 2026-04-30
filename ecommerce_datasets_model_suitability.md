# Ecommerce Clickstream Datasets and Model Suitability

This document summarizes four major public ecommerce clickstream datasets and which model families perform best on each.

---

## 1. REES46

**Events:** view, cart, purchase  
**Scale:** ~20M events

### Key Attributes
- event_time
- event_type
- product_id
- category_id, category_code
- brand
- price
- user_id, session_id

**Signal Type:** Strong tabular signals (price, category, funnel)

**Best Model:** LightGBM / tabular GBDT

---

## 2. Otto Group Recommender Dataset

**Events:** click, cart, order  
**Scale:** ~200M events

### Key Attributes
- ts (timestamp)
- type (click/cart/order)
- aid (item id)
- session id

**Signal Type:** Pure sequence (no price, no category)

**Best Model:** Sequence models (Mamba / tiny transformer)

---

## 3. Taobao User Behavior

**Events:** pv, cart, fav, buy  
**Scale:** 100M+ events

### Key Attributes
- behavior_type
- item_id
- category_id
- time
- user_id

**Signal Type:** Mixed tabular + sequence

**Best Model:** Hybrid (LightGBM + sequence head)

---

## 4. RetailRocket

**Events:** view, addtocart, transaction  
**Scale:** ~2M events

### Key Attributes
- visitorid
- itemid
- event
- timestamp
- transactionid
- categoryid

**Signal Type:** Small clean tabular dataset

**Best Model:** LightGBM or TabPFN (small data regime)

---

## Model Comparison Summary

| Dataset | Signal Type | LightGBM | TabPFN | Mamba / Sequence |
|----------|-------------|-----------|--------|-------------------|
| REES46 | Tabular (price, category, funnel) | Excellent | Not suitable | Not needed |
| Otto | Pure sequence | Weak | Not suitable | Excellent |
| Taobao | Mixed | Good | Not suitable | Good |
| RetailRocket | Small tabular | Good | Good | Weak |

---

## Key Insight

LightGBM performs best when the signal is in engineered summary features.  
Sequence models shine when the order of events is the primary signal.
