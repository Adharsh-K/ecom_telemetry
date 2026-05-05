#!/usr/bin/env python3
"""Build quick-commerce current-session telemetry from Supermart orders.

The Supermart source contains only completed grocery orders. This script turns
customer-date baskets into synthetic quick-commerce sessions, then truncates a
deterministic fraction before checkout to create abandoned sessions. Training
rows are prediction points emitted after search, product_view, and cart events.

Leakage rule:
    Feature columns are computed only from events observed at or before
    scoring_ts. Label columns are computed only from later events in the same
    synthetic session.
"""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import unicodedata
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import pandas as pd


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = REPO_ROOT / "datasets/qucikc comm/Supermart Grocery Sales - Retail Analytics Dataset.csv"
DEFAULT_EVENTS_OUTPUT = REPO_ROOT / "training/quick_commerce_sessionized_events.parquet"
DEFAULT_TRAINING_OUTPUT = REPO_ROOT / "training/quick_commerce_training_table.parquet"

SOURCE_DATASET = "supermart_quick_commerce"
PREDICTION_EVENT_TYPES = {"search", "product_view", "cart"}

REQUIRED_COLUMNS = [
    "Order ID",
    "Customer Name",
    "Category",
    "Sub Category",
    "City",
    "Order Date",
    "Region",
    "Sales",
    "Discount",
    "Profit",
    "State",
]

EVENT_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "event_index",
    "event_ts",
    "event_type",
    "product_id",
    "category_id",
    "subcategory_id",
    "search_query",
    "item_value",
    "cart_value_after_event",
    "cart_item_count_after_event",
    "discount",
    "profit",
    "city",
    "region",
    "state",
    "order_date",
    "source_order_id",
    "source_row_number",
    "seconds_since_prev_event",
    "sim_hesitation_ms",
    "is_search_refinement",
    "is_abandoned_session",
    "abandon_cutoff_event_count",
]

ID_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "scoring_ts",
    "event_index",
    "event_type",
    "target_product_id",
    "target_category_id",
    "target_subcategory_id",
    "city",
    "region",
    "state",
    "order_date",
]

FEATURE_COLUMNS = [
    "cart_value_so_far",
    "cart_item_count",
    "cart_category_entropy",
    "search_category_entropy",
    "category_entropy",
    "cart_velocity",
    "events_count",
    "view_count",
    "cart_count",
    "distinct_category_count",
    "distinct_subcategory_count",
    "session_duration_ms",
    "seconds_since_prev_event",
    "sim_hesitation_ms",
    "sim_hesitation_event_count",
    "sim_search_refinement_count",
    "current_item_value",
    "current_discount",
    "current_profit",
    "avg_discount_so_far",
    "cart_profit_so_far",
]

LABEL_COLUMNS = [
    "label_purchase_next",
    "label_cart_purchase_propensity",
    "label_purchase_25pct_more",
]

TRAINING_COLUMNS = ID_COLUMNS + FEATURE_COLUMNS + LABEL_COLUMNS


def _stable_int(seed: int, *parts: object, modulus: Optional[int] = None) -> int:
    text = "|".join([str(seed), *(str(part) for part in parts)])
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, byteorder="big", signed=False)
    if modulus is not None:
        if modulus <= 0:
            raise ValueError("modulus must be positive")
        return value % modulus
    return value


def _stable_float(seed: int, *parts: object) -> float:
    return _stable_int(seed, *parts, modulus=10_000_000) / 10_000_000.0


def _slug(value: object, fallback: str) -> str:
    text = "" if pd.isna(value) else str(value).strip()
    if not text:
        return fallback
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^a-zA-Z0-9]+", "_", text).strip("_").lower()
    return text or fallback


def _short_hash(prefix: str, value: object) -> str:
    text = "" if pd.isna(value) else str(value).strip().lower()
    digest = hashlib.blake2b(text.encode("utf-8"), digest_size=6).hexdigest()
    return f"{prefix}_{digest}"


def _parse_order_date(value: object) -> pd.Timestamp:
    if pd.isna(value):
        return pd.NaT
    text = str(value).strip()
    if not text:
        return pd.NaT

    formats: List[str] = []
    if "/" in text:
        formats.extend(["%m/%d/%Y", "%m/%d/%y", "%d/%m/%Y", "%d/%m/%y"])
    if "-" in text:
        formats.extend(["%d-%m-%Y", "%d-%m-%y", "%m-%d-%Y", "%m-%d-%y", "%Y-%m-%d"])

    for fmt in formats:
        try:
            return pd.Timestamp(datetime.strptime(text, fmt).date())
        except ValueError:
            continue

    for dayfirst in (True, False):
        parsed = pd.to_datetime(text, errors="coerce", dayfirst=dayfirst)
        if not pd.isna(parsed):
            return pd.Timestamp(parsed).normalize()
    return pd.NaT


def _entropy(counter: Counter[str]) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    value = 0.0
    for count in counter.values():
        if count <= 0:
            continue
        p = count / total
        value -= p * math.log(p)
    return float(value)


def _event_gap_seconds(
    seed: int,
    session_key: str,
    event_index: int,
    event_type: str,
    item_value: float,
) -> int:
    ranges = {
        "search": (4, 16),
        "category_view": (5, 18),
        "product_view": (8, 38),
        "cart": (12, 76),
        "purchase": (30, 160),
    }
    low, high = ranges.get(event_type, (6, 24))
    gap = low + _stable_int(seed, session_key, event_index, event_type, "gap", modulus=high - low + 1)
    if event_type in {"cart", "purchase"} and item_value >= 1500:
        gap += _stable_int(seed, session_key, event_index, "high_value_pause", modulus=30)
    return int(gap)


def _session_start_ts(seed: int, session_key: str, order_date: pd.Timestamp) -> pd.Timestamp:
    base = pd.Timestamp(order_date).tz_localize("UTC")
    start_second = 7 * 60 * 60 + _stable_int(seed, session_key, "start", modulus=14 * 60 * 60)
    return base + pd.Timedelta(seconds=int(start_second))


def _prepare_source_frame(input_path: Path, max_rows: Optional[int]) -> Tuple[pd.DataFrame, int, int]:
    read_kwargs: Dict[str, object] = {}
    if max_rows is not None:
        if max_rows <= 0:
            raise ValueError("--max-rows must be positive when provided")
        read_kwargs["nrows"] = int(max_rows)

    raw = pd.read_csv(input_path, **read_kwargs)
    missing = [column for column in REQUIRED_COLUMNS if column not in raw.columns]
    if missing:
        raise ValueError(f"Input is missing required columns: {', '.join(missing)}")

    source_rows = len(raw)
    frame = raw[REQUIRED_COLUMNS].copy()
    frame["source_row_number"] = range(source_rows)
    frame["order_date"] = frame["Order Date"].map(_parse_order_date)
    invalid_dates = int(frame["order_date"].isna().sum())
    frame = frame.dropna(subset=["order_date"]).copy()
    frame["order_date"] = pd.to_datetime(frame["order_date"]).dt.normalize()

    frame["customer_key"] = frame["Customer Name"].map(lambda value: _slug(value, "unknown_customer"))
    frame["user_id"] = frame["Customer Name"].map(lambda value: _short_hash("cust", value))
    frame["product_id"] = frame["Order ID"].map(lambda value: str(value).strip() if not pd.isna(value) else "")
    frame["source_order_id"] = frame["product_id"]
    empty_product = frame["product_id"] == ""
    frame.loc[empty_product, "product_id"] = frame.loc[empty_product, "source_row_number"].map(
        lambda value: f"row_{value}"
    )
    frame.loc[empty_product, "source_order_id"] = frame.loc[empty_product, "product_id"]
    frame["category_id"] = frame["Category"].map(lambda value: _slug(value, "unknown_category"))
    frame["subcategory_id"] = frame["Sub Category"].map(lambda value: _slug(value, "unknown_subcategory"))

    frame["Sales"] = pd.to_numeric(frame["Sales"], errors="coerce").fillna(0.0).astype(float)
    frame["Discount"] = pd.to_numeric(frame["Discount"], errors="coerce").fillna(0.0).astype(float)
    frame["Profit"] = pd.to_numeric(frame["Profit"], errors="coerce").fillna(0.0).astype(float)
    for column in ["City", "Region", "State", "Category", "Sub Category", "Order ID"]:
        frame[column] = frame[column].fillna("").astype(str).str.strip()

    frame = frame.sort_values(["order_date", "customer_key", "source_row_number"]).reset_index(drop=True)
    return frame, source_rows, invalid_dates


def _item_payload(row: object) -> Dict[str, object]:
    return {
        "product_id": str(row.product_id),
        "category_id": str(row.category_id),
        "subcategory_id": str(row.subcategory_id),
        "item_value": float(row.Sales),
        "discount": float(row.Discount),
        "profit": float(row.Profit),
        "city": str(row.City),
        "region": str(row.Region),
        "state": str(row.State),
        "source_order_id": str(row.source_order_id),
        "source_row_number": int(row.source_row_number),
    }


def _append_event(
    events: List[Dict[str, object]],
    *,
    seed: int,
    session_key: str,
    source_dataset: str,
    user_id: str,
    session_id: str,
    order_date: pd.Timestamp,
    event_clock: List[pd.Timestamp],
    event_type: str,
    item: Optional[Dict[str, object]] = None,
    category_id: Optional[str] = None,
    subcategory_id: Optional[str] = None,
    search_query: str = "",
    is_search_refinement: int = 0,
    cart_value: float = 0.0,
    cart_item_count: int = 0,
) -> None:
    event_index = len(events)
    item_value = float(item["item_value"]) if item is not None else 0.0
    if event_index == 0:
        seconds_since_prev = 0
    else:
        seconds_since_prev = _event_gap_seconds(seed, session_key, event_index, event_type, item_value)
        event_clock[0] = event_clock[0] + pd.Timedelta(seconds=seconds_since_prev)

    if item is None:
        event_category_id = category_id or ""
        event_subcategory_id = subcategory_id or ""
        product_id = ""
        discount = 0.0
        profit = 0.0
        city = ""
        region = ""
        state = ""
        source_order_id = ""
        source_row_number = -1
    else:
        event_category_id = str(item["category_id"])
        event_subcategory_id = str(item["subcategory_id"])
        product_id = str(item["product_id"])
        discount = float(item["discount"])
        profit = float(item["profit"])
        city = str(item["city"])
        region = str(item["region"])
        state = str(item["state"])
        source_order_id = str(item["source_order_id"])
        source_row_number = int(item["source_row_number"])

    hesitation_ms = max(float(seconds_since_prev - 45) * 1000.0, 0.0)
    events.append(
        {
            "source_dataset": source_dataset,
            "user_id": user_id,
            "session_id": session_id,
            "event_index": event_index,
            "event_ts": event_clock[0],
            "event_type": event_type,
            "product_id": product_id,
            "category_id": event_category_id,
            "subcategory_id": event_subcategory_id,
            "search_query": search_query,
            "item_value": item_value,
            "cart_value_after_event": float(cart_value),
            "cart_item_count_after_event": int(cart_item_count),
            "discount": float(discount),
            "profit": float(profit),
            "city": city,
            "region": region,
            "state": state,
            "order_date": pd.Timestamp(order_date).date().isoformat(),
            "source_order_id": source_order_id,
            "source_row_number": int(source_row_number),
            "seconds_since_prev_event": float(seconds_since_prev),
            "sim_hesitation_ms": float(hesitation_ms),
            "is_search_refinement": int(is_search_refinement),
            "is_abandoned_session": False,
            "abandon_cutoff_event_count": 0,
        }
    )


def _search_query_for_item(item: Dict[str, object], fallback_category: str, fallback_subcategory: str) -> str:
    subcategory = str(item.get("subcategory_id") or fallback_subcategory).replace("_", " ")
    category = str(item.get("category_id") or fallback_category).replace("_", " ")
    return subcategory if subcategory and subcategory != "unknown subcategory" else category


def _build_session_events(
    basket: pd.DataFrame,
    *,
    seed: int,
    abandon_rate: float,
) -> List[Dict[str, object]]:
    first = basket.iloc[0]
    order_date = pd.Timestamp(first["order_date"])
    session_key = f"{first['customer_key']}|{order_date.date().isoformat()}"
    session_id = _short_hash("qc_session", session_key)
    user_id = str(first["user_id"])
    event_clock = [_session_start_ts(seed, session_key, order_date)]

    items = [_item_payload(row) for row in basket.itertuples(index=False)]
    primary_item = items[0]
    current_category = str(primary_item["category_id"])
    current_subcategory = str(primary_item["subcategory_id"])
    primary_query = _search_query_for_item(primary_item, current_category, current_subcategory)

    events: List[Dict[str, object]] = []
    cart_value = 0.0
    cart_item_count = 0

    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_date=order_date,
        event_clock=event_clock,
        event_type="search",
        category_id=current_category,
        subcategory_id=current_subcategory,
        search_query=primary_query,
        cart_value=cart_value,
        cart_item_count=cart_item_count,
    )
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_date=order_date,
        event_clock=event_clock,
        event_type="category_view",
        category_id=current_category,
        subcategory_id=current_subcategory,
        cart_value=cart_value,
        cart_item_count=cart_item_count,
    )

    for item_position, item in enumerate(items):
        item_category = str(item["category_id"])
        item_subcategory = str(item["subcategory_id"])
        if item_category != current_category:
            current_category = item_category
            current_subcategory = item_subcategory
            _append_event(
                events,
                seed=seed,
                session_key=session_key,
                source_dataset=SOURCE_DATASET,
                user_id=user_id,
                session_id=session_id,
                order_date=order_date,
                event_clock=event_clock,
                event_type="search",
                category_id=current_category,
                subcategory_id=current_subcategory,
                search_query=_search_query_for_item(item, current_category, current_subcategory),
                is_search_refinement=1,
                cart_value=cart_value,
                cart_item_count=cart_item_count,
            )
            _append_event(
                events,
                seed=seed,
                session_key=session_key,
                source_dataset=SOURCE_DATASET,
                user_id=user_id,
                session_id=session_id,
                order_date=order_date,
                event_clock=event_clock,
                event_type="category_view",
                category_id=current_category,
                subcategory_id=current_subcategory,
                cart_value=cart_value,
                cart_item_count=cart_item_count,
            )
        elif item_position > 0 and item_subcategory != current_subcategory:
            refine = _stable_float(seed, session_key, item["product_id"], "subcategory_refine") < 0.35
            current_subcategory = item_subcategory
            if refine:
                _append_event(
                    events,
                    seed=seed,
                    session_key=session_key,
                    source_dataset=SOURCE_DATASET,
                    user_id=user_id,
                    session_id=session_id,
                    order_date=order_date,
                    event_clock=event_clock,
                    event_type="search",
                    category_id=current_category,
                    subcategory_id=current_subcategory,
                    search_query=_search_query_for_item(item, current_category, current_subcategory),
                    is_search_refinement=1,
                    cart_value=cart_value,
                    cart_item_count=cart_item_count,
                )

        _append_event(
            events,
            seed=seed,
            session_key=session_key,
            source_dataset=SOURCE_DATASET,
            user_id=user_id,
            session_id=session_id,
            order_date=order_date,
            event_clock=event_clock,
            event_type="product_view",
            item=item,
            cart_value=cart_value,
            cart_item_count=cart_item_count,
        )
        cart_value += float(item["item_value"])
        cart_item_count += 1
        _append_event(
            events,
            seed=seed,
            session_key=session_key,
            source_dataset=SOURCE_DATASET,
            user_id=user_id,
            session_id=session_id,
            order_date=order_date,
            event_clock=event_clock,
            event_type="cart",
            item=item,
            cart_value=cart_value,
            cart_item_count=cart_item_count,
        )

    purchase_category = current_category if len({item["category_id"] for item in items}) == 1 else "mixed_basket"
    purchase_subcategory = current_subcategory if len({item["subcategory_id"] for item in items}) == 1 else "mixed_basket"
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_date=order_date,
        event_clock=event_clock,
        event_type="purchase",
        category_id=purchase_category,
        subcategory_id=purchase_subcategory,
        cart_value=cart_value,
        cart_item_count=cart_item_count,
    )

    is_abandoned = _stable_float(seed, session_key, "abandon") < abandon_rate
    if is_abandoned:
        full_event_count = len(events)
        max_keep = full_event_count - 1
        cutoff_count = 1 + _stable_int(seed, session_key, "abandon_cutoff", modulus=max_keep)
        events = events[:cutoff_count]
        for event in events:
            event["is_abandoned_session"] = True
            event["abandon_cutoff_event_count"] = int(cutoff_count)

    for event in events:
        event["city"] = event["city"] or str(primary_item["city"])
        event["region"] = event["region"] or str(primary_item["region"])
        event["state"] = event["state"] or str(primary_item["state"])

    return events


def build_sessionized_events(
    source: pd.DataFrame,
    *,
    seed: int,
    abandon_rate: float,
) -> pd.DataFrame:
    all_events: List[Dict[str, object]] = []
    group_columns = ["customer_key", "order_date"]
    for _, basket in source.groupby(group_columns, sort=False):
        all_events.extend(_build_session_events(basket, seed=seed, abandon_rate=abandon_rate))

    events = pd.DataFrame(all_events).reindex(columns=EVENT_COLUMNS)
    if events.empty:
        return events

    events["event_ts"] = pd.to_datetime(events["event_ts"], utc=True)
    events["event_index"] = pd.to_numeric(events["event_index"], downcast="integer")
    numeric_columns = [
        "item_value",
        "cart_value_after_event",
        "cart_item_count_after_event",
        "discount",
        "profit",
        "seconds_since_prev_event",
        "sim_hesitation_ms",
        "is_search_refinement",
        "abandon_cutoff_event_count",
    ]
    for column in numeric_columns:
        events[column] = pd.to_numeric(events[column], errors="coerce").fillna(0)
    events["is_abandoned_session"] = events["is_abandoned_session"].astype(bool)
    return events.sort_values(["event_ts", "session_id", "event_index"]).reset_index(drop=True)


def _future_indices(session_events: pd.DataFrame, event_type: str) -> List[int]:
    return [int(row.event_index) for row in session_events.itertuples(index=False) if row.event_type == event_type]


def _has_future_index(indices: Sequence[int], current_index: int) -> bool:
    return any(index > current_index for index in indices)


def build_training_table(events: pd.DataFrame) -> pd.DataFrame:
    rows: List[Dict[str, object]] = []
    if events.empty:
        return pd.DataFrame(columns=TRAINING_COLUMNS)

    sorted_events = events.sort_values(["session_id", "event_index"]).reset_index(drop=True)
    for session_id, session_events in sorted_events.groupby("session_id", sort=False):
        session_events = session_events.sort_values("event_index").reset_index(drop=True)
        first_ts = pd.Timestamp(session_events.loc[0, "event_ts"])
        purchase_indices = _future_indices(session_events, "purchase")
        cart_indices = _future_indices(session_events, "cart")
        final_purchase_cart_value = 0.0
        purchase_rows = session_events[session_events["event_type"] == "purchase"]
        if not purchase_rows.empty:
            final_purchase_cart_value = float(purchase_rows.iloc[-1]["cart_value_after_event"])

        category_counts: Counter[str] = Counter()
        cart_category_counts: Counter[str] = Counter()
        search_category_counts: Counter[str] = Counter()
        distinct_categories = set()
        distinct_subcategories = set()
        cart_value_so_far = 0.0
        cart_item_count = 0
        view_count = 0
        cart_count = 0
        cumulative_hesitation_ms = 0.0
        hesitation_event_count = 0
        search_refinement_count = 0
        discount_sum = 0.0
        discount_count = 0
        cart_profit_so_far = 0.0
        city_values = [str(value) for value in session_events["city"].tolist() if str(value)]
        region_values = [str(value) for value in session_events["region"].tolist() if str(value)]
        state_values = [str(value) for value in session_events["state"].tolist() if str(value)]
        last_city = city_values[0] if city_values else ""
        last_region = region_values[0] if region_values else ""
        last_state = state_values[0] if state_values else ""

        for row in session_events.itertuples(index=False):
            event_index = int(row.event_index)
            event_type = str(row.event_type)
            category_id = str(row.category_id or "")
            subcategory_id = str(row.subcategory_id or "")
            item_value = float(row.item_value or 0.0)
            discount = float(row.discount or 0.0)
            profit = float(row.profit or 0.0)

            if category_id:
                category_counts[category_id] += 1
                distinct_categories.add(category_id)
            if subcategory_id:
                distinct_subcategories.add(subcategory_id)
            if event_type == "search" and category_id:
                search_category_counts[category_id] += 1
            if event_type == "product_view":
                view_count += 1
                discount_sum += discount
                discount_count += 1
            elif event_type == "cart":
                cart_count += 1
                cart_item_count += 1
                cart_value_so_far += item_value
                cart_profit_so_far += profit
                discount_sum += discount
                discount_count += 1
                if category_id:
                    cart_category_counts[category_id] += 1

            if str(row.city):
                last_city = str(row.city)
            if str(row.region):
                last_region = str(row.region)
            if str(row.state):
                last_state = str(row.state)

            event_hesitation_ms = float(row.sim_hesitation_ms or 0.0)
            cumulative_hesitation_ms += event_hesitation_ms
            if event_hesitation_ms > 0:
                hesitation_event_count += 1
            search_refinement_count += int(row.is_search_refinement or 0)

            if event_type not in PREDICTION_EVENT_TYPES:
                continue

            future_purchase = _has_future_index(purchase_indices, event_index)
            future_cart = _has_future_index(cart_indices, event_index)
            session_duration_ms = max((pd.Timestamp(row.event_ts) - first_ts).total_seconds(), 0.0) * 1000.0
            observed_minutes = session_duration_ms / 60_000.0
            cart_velocity = float(cart_count / observed_minutes) if observed_minutes > 0 else float(cart_count)
            avg_discount_so_far = float(discount_sum / discount_count) if discount_count else 0.0
            purchase_25pct_more = bool(
                future_purchase
                and final_purchase_cart_value > 0.0
                and final_purchase_cart_value >= (cart_value_so_far * 1.25)
            )

            rows.append(
                {
                    "source_dataset": row.source_dataset,
                    "user_id": row.user_id,
                    "session_id": session_id,
                    "scoring_ts": row.event_ts,
                    "event_index": event_index,
                    "event_type": event_type,
                    "target_product_id": str(row.product_id or ""),
                    "target_category_id": category_id,
                    "target_subcategory_id": subcategory_id,
                    "city": str(row.city or last_city),
                    "region": str(row.region or last_region),
                    "state": str(row.state or last_state),
                    "order_date": row.order_date,
                    "cart_value_so_far": float(cart_value_so_far),
                    "cart_item_count": int(cart_item_count),
                    "cart_category_entropy": _entropy(cart_category_counts),
                    "search_category_entropy": _entropy(search_category_counts),
                    "category_entropy": _entropy(category_counts),
                    "cart_velocity": float(cart_velocity),
                    "events_count": int(event_index + 1),
                    "view_count": int(view_count),
                    "cart_count": int(cart_count),
                    "distinct_category_count": int(len(distinct_categories)),
                    "distinct_subcategory_count": int(len(distinct_subcategories)),
                    "session_duration_ms": float(session_duration_ms),
                    "seconds_since_prev_event": float(row.seconds_since_prev_event or 0.0),
                    "sim_hesitation_ms": float(cumulative_hesitation_ms),
                    "sim_hesitation_event_count": int(hesitation_event_count),
                    "sim_search_refinement_count": int(search_refinement_count),
                    "current_item_value": float(item_value),
                    "current_discount": float(discount),
                    "current_profit": float(profit),
                    "avg_discount_so_far": float(avg_discount_so_far),
                    "cart_profit_so_far": float(cart_profit_so_far),
                    "label_purchase_next": int(future_purchase),
                    "label_cart_purchase_propensity": int((cart_item_count > 0 or future_cart) and future_purchase),
                    "label_purchase_25pct_more": int(purchase_25pct_more),
                }
            )

    training = pd.DataFrame(rows).reindex(columns=TRAINING_COLUMNS)
    if not training.empty:
        training["scoring_ts"] = pd.to_datetime(training["scoring_ts"], utc=True)
    return training


def _prepare_output_paths(outputs: Iterable[Path], overwrite: bool) -> None:
    output_paths = list(outputs)
    for output in output_paths:
        output.parent.mkdir(parents=True, exist_ok=True)
    existing = [output for output in output_paths if output.exists()]
    if existing and not overwrite:
        paths = ", ".join(str(output) for output in existing)
        raise FileExistsError(f"{paths} already exists; pass --overwrite to replace existing outputs")
    for output in existing:
        output.unlink()


def _write_parquet(frame: pd.DataFrame, output: Path) -> None:
    frame.to_parquet(output, index=False, engine="pyarrow", compression="zstd")


def _validate_args(args: argparse.Namespace) -> None:
    if not 0.0 <= args.abandon_rate <= 1.0:
        raise ValueError("--abandon-rate must be between 0 and 1")
    if args.events_output.resolve(strict=False) == args.output.resolve(strict=False):
        raise ValueError("--events-output and --output must be different paths")


def _print_summary(
    *,
    source_rows: int,
    invalid_dates: int,
    events: pd.DataFrame,
    training: pd.DataFrame,
    events_output: Path,
    training_output: Path,
) -> None:
    generated_sessions = int(events["session_id"].nunique()) if not events.empty else 0
    if events.empty:
        abandoned_rate = 0.0
    else:
        session_purchase = events.groupby("session_id")["event_type"].apply(lambda values: (values == "purchase").any())
        abandoned_rate = float((~session_purchase).mean()) if len(session_purchase) else 0.0

    purchase_positive_rate = (
        float(training["label_purchase_next"].mean()) if not training.empty else 0.0
    )
    uplift_positive_rate = (
        float(training["label_purchase_25pct_more"].mean()) if not training.empty else 0.0
    )

    print("Quick-commerce session table build complete")
    print(f"source_rows: {source_rows}")
    print(f"invalid_date_rows_dropped: {invalid_dates}")
    print(f"generated_sessions: {generated_sessions}")
    print(f"generated_events: {len(events)}")
    print(f"training_rows: {len(training)}")
    print(f"purchase_positive_rate: {purchase_positive_rate:.4f}")
    print(f"purchase_25pct_more_positive_rate: {uplift_positive_rate:.4f}")
    print(f"abandoned_session_rate: {abandoned_rate:.4f}")
    print(f"events_output: {events_output}")
    print(f"training_output: {training_output}")


def build_tables(
    *,
    input_path: Path,
    events_output: Path,
    training_output: Path,
    seed: int,
    abandon_rate: float,
    max_rows: Optional[int],
    overwrite: bool,
) -> None:
    source, source_rows, invalid_dates = _prepare_source_frame(input_path, max_rows)
    events = build_sessionized_events(source, seed=seed, abandon_rate=abandon_rate)
    training = build_training_table(events)
    _prepare_output_paths([events_output, training_output], overwrite)
    _write_parquet(events, events_output)
    _write_parquet(training, training_output)
    _print_summary(
        source_rows=source_rows,
        invalid_dates=invalid_dates,
        events=events,
        training=training,
        events_output=events_output,
        training_output=training_output,
    )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build quick-commerce current-session telemetry from Supermart grocery orders."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Supermart CSV input path.")
    parser.add_argument(
        "--events-output",
        type=Path,
        default=DEFAULT_EVENTS_OUTPUT,
        help="Output parquet path for synthetic sessionized events.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_TRAINING_OUTPUT,
        help="Output parquet path for prediction-point training rows.",
    )
    parser.add_argument("--seed", type=int, default=1729, help="Deterministic simulation seed.")
    parser.add_argument(
        "--abandon-rate",
        type=float,
        default=0.28,
        help="Deterministic share of sessions to truncate before purchase.",
    )
    parser.add_argument("--max-rows", type=int, default=None, help="Limit source CSV rows for smoke builds.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing parquet outputs.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_args(argv)
    _validate_args(args)
    build_tables(
        input_path=args.input,
        events_output=args.events_output,
        training_output=args.output,
        seed=args.seed,
        abandon_rate=args.abandon_rate,
        max_rows=args.max_rows,
        overwrite=args.overwrite,
    )


if __name__ == "__main__":
    main()
