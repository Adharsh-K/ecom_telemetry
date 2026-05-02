#!/usr/bin/env python3
"""Build a cross-category, journey-aware training table from sessionized REES46.

The input is the event-level parquet produced by ``training/sessionizer.py``.
That parquet is already bucketed by user in row groups, so this script can
process one row group at a time while keeping per-user 21-day journey state.

Grain:
    one row = one scoring point for a target SKU after a view/cart event.

Leakage rule:
    feature columns are computed from events observed at or before scoring_ts.
    labels are computed from future events and are kept in separate columns.
"""

from __future__ import annotations

import argparse
import math
import multiprocessing as mp
import os
import shutil
import tempfile
import time
import zlib
from bisect import bisect_right, insort
from collections import defaultdict, deque
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Deque, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


JOURNEY_DAYS = 21
JOURNEY_SECONDS = JOURNEY_DAYS * 24 * 60 * 60
DWELL_CAP_SEC = 300.0
SIMILAR_DWELL_CAP_SEC = 120.0
DEFAULT_WORKERS = min(8, max(os.cpu_count() or 1, 1))

INPUT_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "event_index",
    "event_ts",
    "event_type",
    "product_id",
    "category_id",
    "price",
    "ingest_order",
]

LABEL_COLUMNS = [
    "label_purchase_target_sku",
    "label_exit_60s",
    "label_frustration_proxy",
    "label_session_intent",
    "label_cart_abandonment",
]

ID_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "target_product_id",
    "target_category_id",
    "scoring_ts",
    "event_index",
    "event_type",
    "journey_id",
    "journey_start_ts",
    "journey_expires_ts",
    "label_observation_end_ts",
    "purchase_label_observed",
]

FEATURE_COLUMNS = [
    "session_age_sec",
    "sec_since_last_event",
    "events_last_30s",
    "views_last_30s",
    "carts_last_30s",
    "view_count",
    "cart_count",
    "purchase_count_so_far",
    "view_to_cart_rate",
    "target_sku_view_count",
    "target_sku_cart_count",
    "distinct_item_count",
    "distinct_category_count",
    "category_entropy",
    "last_price_log1p",
    "avg_viewed_price_log1p",
    "max_viewed_price_log1p",
    "same_category_item_views",
    "same_category_switch_count",
    "similar_product_clicks",
    "similar_dwell_ms_total",
    "journey_age_sec",
    "journey_days_remaining",
    "journey_event_count",
    "journey_view_count",
    "journey_cart_count",
    "journey_purchase_count_so_far",
    "journey_target_sku_view_count",
    "journey_target_sku_cart_count",
    "journey_session_count",
    "journey_same_category_view_count",
    "journey_same_category_cart_count",
    "journey_same_category_dwell_ms",
    "journey_related_product_view_count",
    "journey_category_revisit_count",
    "journey_target_sku_revisit_count",
    "journey_days_since_last_sku_view",
    "journey_days_since_last_category_view",
    "journey_prior_cart_without_purchase",
    "sku_revisit_count",
    "sku_session_is_revisit",
    "user_prior_purchase_count",
    "user_history_category_purchase_rate",
    "user_history_price_band_purchase_rate",
    "sim_review_dwell_ms_total",
    "sim_opened_new_tab_count",
    "sim_compare_opens",
    "filter_apply_count",
    "filter_usage_missing",
    "sort_highest_price_count",
    "sort_usage_missing",
    "search_event_count",
    "search_narrowing_score",
    "search_narrowing_missing",
    "sim_rage_event_count",
    "sim_repeated_click_same_element_count",
    "sim_idle_time_ratio",
    "sim_dead_end_gap_ms",
    "sim_form_hesitation_ms_checkout",
    "sim_pagehide_count",
]

SCHEMA_COLUMNS = ID_COLUMNS + FEATURE_COLUMNS + LABEL_COLUMNS


@dataclass
class JourneyState:
    product_id: int
    category_id: Optional[int]
    start_ts: pd.Timestamp
    expires_ts: pd.Timestamp
    event_count: int = 0
    view_count: int = 0
    cart_count: int = 0
    purchase_count: int = 0
    target_sku_view_count: int = 0
    target_sku_cart_count: int = 0
    session_ids: Set[str] = field(default_factory=set)
    same_category_view_count: int = 0
    same_category_cart_count: int = 0
    same_category_dwell_ms: float = 0.0
    related_product_view_count: int = 0
    category_revisit_count: int = 0
    target_sku_revisit_count: int = 0
    last_sku_view_ts: Optional[pd.Timestamp] = None
    last_category_view_ts: Optional[pd.Timestamp] = None
    completed_purchase_ts: Optional[pd.Timestamp] = None


@dataclass
class UserHistoryState:
    product_view_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_view_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_purchase_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    price_band_purchase_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    total_purchase_count: int = 0
    total_price_band_purchase_count: int = 0


@dataclass
class SessionState:
    source_dataset: str
    user_id: str
    session_id: str
    first_ts: pd.Timestamp
    event_times: Deque[Tuple[pd.Timestamp, str]] = field(default_factory=deque)
    view_count: int = 0
    cart_count: int = 0
    purchase_count: int = 0
    target_view_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    target_cart_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_event_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_view_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_switch_counts: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    category_dwell_ms: Dict[int, float] = field(default_factory=lambda: defaultdict(float))
    similar_clicks: Dict[int, int] = field(default_factory=lambda: defaultdict(int))
    distinct_items: Set[int] = field(default_factory=set)
    distinct_categories: Set[int] = field(default_factory=set)
    last_price_log1p: float = float("nan")
    view_price_sum: float = 0.0
    view_price_count: int = 0
    view_price_max: float = float("nan")
    viewed_prices_sorted: List[float] = field(default_factory=list)
    sim_review_dwell_ms_total: float = 0.0
    sim_opened_new_tab_count: int = 0
    sim_compare_opens: int = 0
    sim_rage_event_count: int = 0
    sim_repeated_click_same_element_count: int = 0
    sim_idle_capped_seconds: float = 0.0
    sim_pagehide_count: int = 0
    first_cart_ts: Optional[pd.Timestamp] = None
    first_purchase_after_cart_ts: Optional[pd.Timestamp] = None


@dataclass
class SessionLabelContext:
    timestamps: List[pd.Timestamp]
    product_ids: List[int]
    category_ids: List[Optional[int]]
    event_types: List[str]
    exit_60s: List[int]
    frustration_proxy: List[int]
    funnel_positions_by_product: Dict[int, List[int]]
    funnel_positions_by_category: Dict[int, List[int]]
    any_funnel_positions: List[int]


@dataclass
class RowGroupResult:
    row_group_idx: int
    event_count: int
    user_count: int
    session_count: int
    emitted_rows: int
    elapsed_sec: float
    rss_mb: float
    part_path: Optional[str] = None
    label_purchase_positive: int = 0
    label_exit_positive: int = 0
    label_frustration_positive: int = 0
    label_intent_positive: int = 0
    label_cart_abandonment_positive: int = 0


@dataclass
class BuildTotals:
    event_count: int = 0
    user_count: int = 0
    session_count: int = 0
    emitted_rows: int = 0
    label_purchase_positive: int = 0
    label_exit_positive: int = 0
    label_frustration_positive: int = 0
    label_intent_positive: int = 0
    label_cart_abandonment_positive: int = 0

    def add(self, result: RowGroupResult) -> None:
        self.event_count += result.event_count
        self.user_count += result.user_count
        self.session_count += result.session_count
        self.emitted_rows += result.emitted_rows
        self.label_purchase_positive += result.label_purchase_positive
        self.label_exit_positive += result.label_exit_positive
        self.label_frustration_positive += result.label_frustration_positive
        self.label_intent_positive += result.label_intent_positive
        self.label_cart_abandonment_positive += result.label_cart_abandonment_positive


def _safe_log1p(value: float) -> float:
    if value is None or pd.isna(value):
        return float("nan")
    return math.log1p(max(float(value), 0.0))


def _coerce_price_band(price: float) -> Optional[int]:
    if price is None or pd.isna(price):
        return None
    if price < 20:
        return 0
    if price < 50:
        return 1
    if price < 100:
        return 2
    if price < 200:
        return 3
    if price < 500:
        return 4
    return 5


def _entropy_from_counts(counter: Dict[int, int]) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        p = count / total
        if p > 0:
            entropy -= p * math.log(p)
    return entropy


def _quantile_sorted(values: Sequence[float], q: float) -> float:
    n = len(values)
    if n == 0:
        return float("nan")
    if n == 1:
        return float(values[0])
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(values[lo])
    frac = pos - lo
    return float(values[lo] + (values[hi] - values[lo]) * frac)


def _current_rss_mb() -> float:
    status_path = Path("/proc/self/status")
    if not status_path.exists():
        return float("nan")
    for line in status_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2:
                return float(parts[1]) / 1024.0
    return float("nan")


def _format_rate(numerator: int, denominator: int) -> str:
    if denominator <= 0:
        return "0.0000"
    return f"{numerator / denominator:.4f}"


def _print_build_config(
    input_path: Path,
    output: Path,
    observation_end_ts: pd.Timestamp,
    start: int,
    stop: int,
    total_row_groups: int,
    row_policy: str,
    sample_view_stride: int,
    workers: int,
    batch_row_groups: int,
    drop_censored_purchase_labels: bool,
) -> None:
    print(f"Input: {input_path}")
    print(f"Output: {output}")
    print(f"Observation end: {observation_end_ts}")
    print(f"Row groups: processing {start:,}..{stop - 1:,} of {total_row_groups:,}")
    print(f"Row policy: {row_policy}, sample_view_stride={sample_view_stride}")
    print(f"Workers: {workers:,} (host CPUs: {os.cpu_count() or 1:,})")
    print(f"Batch row groups: {batch_row_groups:,}")
    print(f"Drop censored purchase labels: {drop_censored_purchase_labels}")
    print(f"Initial RSS: {_current_rss_mb():,.0f} MB")


def _print_row_group_result(
    result: RowGroupResult,
    total_row_groups: int,
    totals: BuildTotals,
    started_at: float,
    prefix: str = "Processed",
) -> None:
    elapsed_total = max(time.monotonic() - started_at, 0.001)
    rows_per_sec = result.emitted_rows / max(result.elapsed_sec, 0.001)
    print(
        f"{prefix} row group {result.row_group_idx + 1:,}/{total_row_groups:,}: "
        f"events={result.event_count:,}, users={result.user_count:,}, sessions={result.session_count:,}, "
        f"emitted={result.emitted_rows:,}, "
        f"labels[purchase={result.label_purchase_positive:,}, exit={result.label_exit_positive:,}, "
        f"intent={result.label_intent_positive:,}, frustration={result.label_frustration_positive:,}, "
        f"abandon={result.label_cart_abandonment_positive:,}], "
        f"elapsed={result.elapsed_sec:,.1f}s, rows/s={rows_per_sec:,.0f}, worker_rss={result.rss_mb:,.0f} MB, "
        f"total_written={totals.emitted_rows:,}, total_elapsed={elapsed_total / 60.0:,.1f}m, "
        f"parent_rss={_current_rss_mb():,.0f} MB",
        flush=True,
    )


def _stable_sample_keep(*parts: object, stride: int) -> bool:
    key = "|".join(str(part) for part in parts).encode("utf-8", errors="ignore")
    return zlib.crc32(key) % max(int(stride), 1) == 0


def _timestamp_bounds(parquet_file: pq.ParquetFile, column_name: str = "event_ts") -> Tuple[pd.Timestamp, pd.Timestamp]:
    names = parquet_file.schema.names
    column_idx = names.index(column_name)
    min_ts: Optional[pd.Timestamp] = None
    max_ts: Optional[pd.Timestamp] = None
    for row_group_idx in range(parquet_file.num_row_groups):
        stats = parquet_file.metadata.row_group(row_group_idx).column(column_idx).statistics
        if stats is None:
            continue
        if stats.min is not None:
            current_min = pd.Timestamp(stats.min)
            min_ts = current_min if min_ts is None else min(min_ts, current_min)
        if stats.max is not None:
            current_max = pd.Timestamp(stats.max)
            max_ts = current_max if max_ts is None else max(max_ts, current_max)
    if min_ts is None or max_ts is None:
        table = parquet_file.read(columns=[column_name])
        series = table[column_name].to_pandas()
        min_ts = pd.Timestamp(series.min())
        max_ts = pd.Timestamp(series.max())
    return min_ts, max_ts


def _future_event_maps(user_events: pd.DataFrame) -> Tuple[Dict[int, List[pd.Timestamp]], Dict[int, List[pd.Timestamp]]]:
    purchase_ts_by_product: Dict[int, List[pd.Timestamp]] = defaultdict(list)
    cart_ts_by_product: Dict[int, List[pd.Timestamp]] = defaultdict(list)
    for row in user_events.itertuples(index=False):
        product_id = int(row.product_id)
        if row.event_type == "purchase":
            purchase_ts_by_product[product_id].append(row.event_ts)
        elif row.event_type == "cart":
            cart_ts_by_product[product_id].append(row.event_ts)
    return purchase_ts_by_product, cart_ts_by_product


def _has_future_between(
    timestamps: Sequence[pd.Timestamp],
    after_ts: pd.Timestamp,
    until_ts: pd.Timestamp,
) -> bool:
    pos = bisect_right(timestamps, after_ts)
    return pos < len(timestamps) and timestamps[pos] <= until_ts


def _has_position_after(positions: Sequence[int], position: int) -> bool:
    pos = bisect_right(positions, position)
    return pos < len(positions)


def _build_session_label_context(session_rows: Sequence[object]) -> SessionLabelContext:
    timestamps: List[pd.Timestamp] = []
    product_ids: List[int] = []
    category_ids: List[Optional[int]] = []
    event_types: List[str] = []
    for row in session_rows:
        timestamps.append(row.event_ts)
        product_ids.append(int(row.product_id))
        category_ids.append(None if pd.isna(row.category_id) else int(row.category_id))
        event_types.append(str(row.event_type))
    n = len(session_rows)

    exit_60s: List[int] = []
    for i in range(n):
        if i + 1 >= n:
            exit_60s.append(1)
        else:
            exit_60s.append(int((timestamps[i + 1] - timestamps[i]).total_seconds() > 60.0))

    frustration_proxy: List[int] = []
    for i in range(n):
        label = 0
        horizon = timestamps[i] + pd.Timedelta(seconds=120)
        prev_ts = timestamps[i]
        prev_product = product_ids[i]
        prev_type = event_types[i]
        for j in range(i + 1, n):
            if timestamps[j] > horizon:
                break
            gap = max((timestamps[j] - prev_ts).total_seconds(), 0.0)
            if product_ids[j] == prev_product and gap <= 2.0:
                label = 1
                break
            if product_ids[j] == prev_product and event_types[j] == prev_type and gap <= 5.0:
                label = 1
                break
            prev_ts = timestamps[j]
            prev_product = product_ids[j]
            prev_type = event_types[j]
        frustration_proxy.append(label)

    funnel_positions_by_product: Dict[int, List[int]] = defaultdict(list)
    funnel_positions_by_category: Dict[int, List[int]] = defaultdict(list)
    any_funnel_positions: List[int] = []
    for i, event_type in enumerate(event_types):
        if event_type not in {"cart", "purchase"}:
            continue
        any_funnel_positions.append(i)
        funnel_positions_by_product[product_ids[i]].append(i)
        category_id = category_ids[i]
        if category_id is not None:
            funnel_positions_by_category[category_id].append(i)

    return SessionLabelContext(
        timestamps=timestamps,
        product_ids=product_ids,
        category_ids=category_ids,
        event_types=event_types,
        exit_60s=exit_60s,
        frustration_proxy=frustration_proxy,
        funnel_positions_by_product=funnel_positions_by_product,
        funnel_positions_by_category=funnel_positions_by_category,
        any_funnel_positions=any_funnel_positions,
    )


def _future_session_intent(
    label_context: SessionLabelContext,
    position: int,
    target_product_id: int,
    target_category_id: Optional[int],
) -> bool:
    if _has_position_after(label_context.funnel_positions_by_product.get(target_product_id, []), position):
        return True
    if target_category_id is not None:
        return _has_position_after(label_context.funnel_positions_by_category.get(target_category_id, []), position)
    return _has_position_after(label_context.any_funnel_positions, position)


def _future_cart_abandonment(
    cart_ts_by_product: Dict[int, List[pd.Timestamp]],
    purchase_ts_by_product: Dict[int, List[pd.Timestamp]],
    product_id: int,
    scoring_ts: pd.Timestamp,
    until_ts: pd.Timestamp,
) -> int:
    future_cart = _has_future_between(cart_ts_by_product.get(product_id, []), scoring_ts, until_ts)
    future_purchase = _has_future_between(purchase_ts_by_product.get(product_id, []), scoring_ts, until_ts)
    return int(future_cart and not future_purchase)


def _get_or_start_journey(
    journeys: Dict[int, JourneyState],
    by_category: Dict[Optional[int], Set[int]],
    product_id: int,
    category_id: Optional[int],
    ts: pd.Timestamp,
) -> JourneyState:
    journey = journeys.get(product_id)
    needs_new = (
        journey is None
        or ts > journey.expires_ts
        or (journey.completed_purchase_ts is not None and ts > journey.completed_purchase_ts)
    )
    if not needs_new:
        return journey

    if journey is not None:
        by_category[journey.category_id].discard(product_id)

    start_ts = ts
    expires_ts = start_ts + pd.Timedelta(days=JOURNEY_DAYS)
    journey = JourneyState(
        product_id=product_id,
        category_id=category_id,
        start_ts=start_ts,
        expires_ts=expires_ts,
    )
    journeys[product_id] = journey
    by_category[category_id].add(product_id)
    return journey


def _expire_old_journeys(
    journeys: Dict[int, JourneyState],
    by_category: Dict[Optional[int], Set[int]],
    ts: pd.Timestamp,
) -> None:
    expired = [
        product_id
        for product_id, journey in journeys.items()
        if ts > journey.expires_ts
        or (journey.completed_purchase_ts is not None and ts > journey.completed_purchase_ts)
    ]
    for product_id in expired:
        journey = journeys.pop(product_id)
        by_category[journey.category_id].discard(product_id)


def _attribute_completed_dwell(
    prev_event: Optional[object],
    current_ts: pd.Timestamp,
    journeys_by_category: Dict[Optional[int], Set[int]],
    journeys: Dict[int, JourneyState],
    session_state: SessionState,
) -> None:
    if prev_event is None:
        return
    prev_category = None if pd.isna(prev_event.category_id) else int(prev_event.category_id)
    gap_sec = max((current_ts - prev_event.event_ts).total_seconds(), 0.0)
    if gap_sec <= 0:
        return

    capped_ms = min(gap_sec, DWELL_CAP_SEC) * 1000.0
    if prev_category is not None:
        session_state.category_dwell_ms[prev_category] += capped_ms

    active_products = list(journeys_by_category.get(prev_category, set()))
    for product_id in active_products:
        journey = journeys.get(product_id)
        if journey is None:
            continue
        if journey.start_ts <= prev_event.event_ts <= journey.expires_ts:
            journey.same_category_dwell_ms += capped_ms


def _update_session_state(
    state: SessionState,
    row: object,
    prev_row: Optional[object],
    fast_mode: bool,
) -> None:
    ts = row.event_ts
    event_type = row.event_type
    product_id = int(row.product_id)
    category_id = None if pd.isna(row.category_id) else int(row.category_id)
    price = row.price

    state.event_times.append((ts, event_type))
    while state.event_times and (ts - state.event_times[0][0]).total_seconds() > 30.0:
        state.event_times.popleft()

    if prev_row is not None:
        gap_sec = max((ts - prev_row.event_ts).total_seconds(), 0.0)
        if not fast_mode:
            state.sim_idle_capped_seconds += min(gap_sec, 30.0)
            if gap_sec > 120.0:
                state.sim_pagehide_count += 1
            if int(prev_row.product_id) == product_id and gap_sec <= 2.0:
                state.sim_repeated_click_same_element_count += 1
                if prev_row.event_type == event_type and gap_sec <= 1.0:
                    state.sim_rage_event_count += 1
            prev_category = None if pd.isna(prev_row.category_id) else int(prev_row.category_id)
            if (
                prev_category is not None
                and category_id is not None
                and prev_category == category_id
                and int(prev_row.product_id) != product_id
            ):
                state.similar_clicks[category_id] += 1
            if int(prev_row.product_id) == product_id and 5.0 <= gap_sec <= 180.0:
                state.sim_review_dwell_ms_total += gap_sec * 1000.0

    if event_type == "view":
        state.view_count += 1
        state.target_view_counts[product_id] += 1
        if category_id is not None:
            state.category_view_counts[category_id] += 1
            if (
                prev_row is not None
                and prev_row.event_type == "view"
                and not pd.isna(prev_row.category_id)
                and int(prev_row.category_id) == category_id
                and int(prev_row.product_id) != product_id
            ):
                state.category_switch_counts[category_id] += 1
        if not pd.isna(price):
            price_f = float(price)
            state.view_price_sum += price_f
            state.view_price_count += 1
            if pd.isna(state.view_price_max) or price_f > state.view_price_max:
                state.view_price_max = price_f
            if not fast_mode:
                insort(state.viewed_prices_sorted, price_f)

    elif event_type == "cart":
        state.cart_count += 1
        state.target_cart_counts[product_id] += 1
        if state.first_cart_ts is None:
            state.first_cart_ts = ts
    elif event_type == "purchase":
        state.purchase_count += 1
        if state.first_cart_ts is not None and state.first_purchase_after_cart_ts is None:
            state.first_purchase_after_cart_ts = ts

    if not pd.isna(price):
        state.last_price_log1p = _safe_log1p(float(price))

    state.distinct_items.add(product_id)
    if category_id is not None:
        state.distinct_categories.add(category_id)
        state.category_event_counts[category_id] += 1


def _update_journey_state(
    journey: JourneyState,
    row: object,
    session_id: str,
) -> None:
    event_type = row.event_type
    product_id = int(row.product_id)
    category_id = None if pd.isna(row.category_id) else int(row.category_id)
    ts = row.event_ts

    journey.event_count += 1
    journey.session_ids.add(session_id)
    if event_type == "view":
        journey.view_count += 1
        if product_id == journey.product_id:
            journey.target_sku_view_count += 1
            if journey.last_sku_view_ts is not None:
                journey.target_sku_revisit_count += 1
            journey.last_sku_view_ts = ts
        if category_id is not None and category_id == journey.category_id:
            journey.same_category_view_count += 1
            if journey.last_category_view_ts is not None:
                journey.category_revisit_count += 1
            journey.last_category_view_ts = ts
            if product_id != journey.product_id:
                journey.related_product_view_count += 1
    elif event_type == "cart":
        journey.cart_count += 1
        if product_id == journey.product_id:
            journey.target_sku_cart_count += 1
        if category_id is not None and category_id == journey.category_id:
            journey.same_category_cart_count += 1
    elif event_type == "purchase":
        journey.purchase_count += 1
        if product_id == journey.product_id:
            journey.completed_purchase_ts = ts


def _update_user_history_state(user_history: UserHistoryState, row: object) -> None:
    event_type = row.event_type
    product_id = int(row.product_id)
    category_id = None if pd.isna(row.category_id) else int(row.category_id)

    if event_type == "view":
        user_history.product_view_counts[product_id] += 1
        if category_id is not None:
            user_history.category_view_counts[category_id] += 1
    elif event_type == "purchase":
        user_history.total_purchase_count += 1
        if category_id is not None:
            user_history.category_purchase_counts[category_id] += 1
        if not pd.isna(row.price):
            band = _coerce_price_band(float(row.price))
            if band is not None:
                user_history.price_band_purchase_counts[band] += 1
                user_history.total_price_band_purchase_count += 1


def _history_features(
    user_history: UserHistoryState,
    product_id: int,
    category_id: Optional[int],
    price: float,
) -> Tuple[int, int, int, float, float]:
    sku_revisit_count = int(user_history.product_view_counts.get(product_id, 0))
    sku_session_is_revisit = int(sku_revisit_count > 0)

    if category_id is None or user_history.total_purchase_count == 0:
        category_purchase_rate = 0.0
    else:
        category_purchase_rate = (
            float(user_history.category_purchase_counts.get(category_id, 0))
            / float(user_history.total_purchase_count)
        )

    band = _coerce_price_band(price)
    if band is None or user_history.total_price_band_purchase_count == 0:
        price_band_purchase_rate = 0.0
    else:
        price_band_purchase_rate = (
            float(user_history.price_band_purchase_counts.get(band, 0))
            / float(user_history.total_price_band_purchase_count)
        )
    return (
        sku_revisit_count,
        sku_session_is_revisit,
        int(user_history.total_purchase_count),
        float(category_purchase_rate),
        float(price_band_purchase_rate),
    )


def _snapshot_row(
    row: object,
    position: int,
    label_context: SessionLabelContext,
    session_state: SessionState,
    journey: JourneyState,
    user_history: UserHistoryState,
    purchase_ts_by_product: Dict[int, List[pd.Timestamp]],
    cart_ts_by_product: Dict[int, List[pd.Timestamp]],
    observation_end_ts: pd.Timestamp,
) -> Dict[str, object]:
    ts = row.event_ts
    product_id = int(row.product_id)
    category_id = None if pd.isna(row.category_id) else int(row.category_id)
    price = row.price

    session_age_sec = max((ts - session_state.first_ts).total_seconds(), 0.0)
    recent_events = list(session_state.event_times)
    events_last_30s = len(recent_events)
    views_last_30s = sum(1 for _, event_type in recent_events if event_type == "view")
    carts_last_30s = sum(1 for _, event_type in recent_events if event_type == "cart")

    view_to_cart_rate = (
        float(session_state.cart_count) / float(session_state.view_count)
        if session_state.view_count > 0
        else 0.0
    )
    avg_viewed_price_log1p = (
        _safe_log1p(session_state.view_price_sum / session_state.view_price_count)
        if session_state.view_price_count > 0
        else float("nan")
    )
    max_viewed_price_log1p = (
        _safe_log1p(session_state.view_price_max)
        if session_state.view_price_count > 0
        else float("nan")
    )

    same_category_item_views = (
        int(session_state.category_view_counts.get(category_id, 0))
        if category_id is not None
        else 0
    )
    same_category_switch_count = (
        int(session_state.category_switch_counts.get(category_id, 0))
        if category_id is not None
        else 0
    )
    similar_product_clicks = (
        int(session_state.similar_clicks.get(category_id, 0))
        if category_id is not None
        else 0
    )
    similar_dwell_ms_total = (
        float(session_state.category_dwell_ms.get(category_id, 0.0))
        if category_id is not None
        else 0.0
    )

    (
        sku_revisit_count,
        sku_session_is_revisit,
        user_prior_purchase_count,
        user_history_category_purchase_rate,
        user_history_price_band_purchase_rate,
    ) = _history_features(user_history, product_id, category_id, price)

    if journey.last_sku_view_ts is None:
        days_since_last_sku = 0.0
    else:
        days_since_last_sku = max((ts - journey.last_sku_view_ts).total_seconds(), 0.0) / 86400.0
    if journey.last_category_view_ts is None:
        days_since_last_category = 0.0
    else:
        days_since_last_category = max((ts - journey.last_category_view_ts).total_seconds(), 0.0) / 86400.0

    if session_state.first_cart_ts is None:
        sim_form_hesitation_ms_checkout = 0.0
    elif session_state.first_purchase_after_cart_ts is None:
        sim_form_hesitation_ms_checkout = max((ts - session_state.first_cart_ts).total_seconds(), 0.0) * 1000.0
    else:
        sim_form_hesitation_ms_checkout = (
            max((session_state.first_purchase_after_cart_ts - session_state.first_cart_ts).total_seconds(), 0.0)
            * 1000.0
        )

    if position + 1 >= len(label_context.timestamps):
        sim_dead_end_gap_ms = 0.0
    else:
        next_ts = label_context.timestamps[position + 1]
        next_gap_sec = max((next_ts - ts).total_seconds(), 0.0)
        sim_dead_end_gap_ms = next_gap_sec * 1000.0 if next_gap_sec > 120.0 else 0.0

    future_purchase = _has_future_between(
        purchase_ts_by_product.get(product_id, []),
        ts,
        journey.expires_ts,
    )
    purchase_label_observed = int(future_purchase or journey.expires_ts <= observation_end_ts)
    label_purchase_target_sku = int(future_purchase)
    label_session_intent = int(
        future_purchase or _future_session_intent(label_context, position, product_id, category_id)
    )
    label_cart_abandonment = _future_cart_abandonment(
        cart_ts_by_product,
        purchase_ts_by_product,
        product_id,
        ts,
        journey.expires_ts,
    )

    return {
        "source_dataset": row.source_dataset,
        "user_id": row.user_id,
        "session_id": row.session_id,
        "target_product_id": product_id,
        "target_category_id": category_id,
        "scoring_ts": ts,
        "event_index": int(row.event_index),
        "event_type": row.event_type,
        "journey_id": f"{row.user_id}|{product_id}|{journey.start_ts.isoformat()}",
        "journey_start_ts": journey.start_ts,
        "journey_expires_ts": journey.expires_ts,
        "label_observation_end_ts": observation_end_ts,
        "purchase_label_observed": purchase_label_observed,
        "session_age_sec": float(session_age_sec),
        "sec_since_last_event": float(row.sec_since_last_event) if hasattr(row, "sec_since_last_event") else 0.0,
        "events_last_30s": int(events_last_30s),
        "views_last_30s": int(views_last_30s),
        "carts_last_30s": int(carts_last_30s),
        "view_count": int(session_state.view_count),
        "cart_count": int(session_state.cart_count),
        "purchase_count_so_far": int(session_state.purchase_count),
        "view_to_cart_rate": float(view_to_cart_rate),
        "target_sku_view_count": int(session_state.target_view_counts.get(product_id, 0)),
        "target_sku_cart_count": int(session_state.target_cart_counts.get(product_id, 0)),
        "distinct_item_count": int(len(session_state.distinct_items)),
        "distinct_category_count": int(len(session_state.distinct_categories)),
        "category_entropy": float(_entropy_from_counts(session_state.category_event_counts)),
        "last_price_log1p": float(session_state.last_price_log1p),
        "avg_viewed_price_log1p": float(avg_viewed_price_log1p),
        "max_viewed_price_log1p": float(max_viewed_price_log1p),
        "same_category_item_views": int(same_category_item_views),
        "same_category_switch_count": int(same_category_switch_count),
        "similar_product_clicks": int(similar_product_clicks),
        "similar_dwell_ms_total": float(similar_dwell_ms_total),
        "journey_age_sec": float(max((ts - journey.start_ts).total_seconds(), 0.0)),
        "journey_days_remaining": float(max((journey.expires_ts - ts).total_seconds(), 0.0) / 86400.0),
        "journey_event_count": int(journey.event_count),
        "journey_view_count": int(journey.view_count),
        "journey_cart_count": int(journey.cart_count),
        "journey_purchase_count_so_far": int(journey.purchase_count),
        "journey_target_sku_view_count": int(journey.target_sku_view_count),
        "journey_target_sku_cart_count": int(journey.target_sku_cart_count),
        "journey_session_count": int(len(journey.session_ids)),
        "journey_same_category_view_count": int(journey.same_category_view_count),
        "journey_same_category_cart_count": int(journey.same_category_cart_count),
        "journey_same_category_dwell_ms": float(journey.same_category_dwell_ms),
        "journey_related_product_view_count": int(journey.related_product_view_count),
        "journey_category_revisit_count": int(journey.category_revisit_count),
        "journey_target_sku_revisit_count": int(journey.target_sku_revisit_count),
        "journey_days_since_last_sku_view": float(days_since_last_sku),
        "journey_days_since_last_category_view": float(days_since_last_category),
        "journey_prior_cart_without_purchase": int(journey.cart_count > 0 and journey.purchase_count == 0),
        "sku_revisit_count": int(sku_revisit_count),
        "sku_session_is_revisit": int(sku_session_is_revisit),
        "user_prior_purchase_count": int(user_prior_purchase_count),
        "user_history_category_purchase_rate": float(user_history_category_purchase_rate),
        "user_history_price_band_purchase_rate": float(user_history_price_band_purchase_rate),
        "sim_review_dwell_ms_total": float(session_state.sim_review_dwell_ms_total),
        "sim_opened_new_tab_count": int(session_state.sim_opened_new_tab_count),
        "sim_compare_opens": int(session_state.sim_compare_opens),
        "filter_apply_count": 0,
        "filter_usage_missing": 1,
        "sort_highest_price_count": 0,
        "sort_usage_missing": 1,
        "search_event_count": 0,
        "search_narrowing_score": 0.0,
        "search_narrowing_missing": 1,
        "sim_rage_event_count": int(session_state.sim_rage_event_count),
        "sim_repeated_click_same_element_count": int(session_state.sim_repeated_click_same_element_count),
        "sim_idle_time_ratio": (
            float(session_state.sim_idle_capped_seconds / session_age_sec) if session_age_sec > 0 else 0.0
        ),
        "sim_dead_end_gap_ms": float(sim_dead_end_gap_ms),
        "sim_form_hesitation_ms_checkout": float(sim_form_hesitation_ms_checkout),
        "sim_pagehide_count": int(session_state.sim_pagehide_count),
        "label_purchase_target_sku": int(label_purchase_target_sku),
        "label_exit_60s": int(label_context.exit_60s[position]),
        "label_frustration_proxy": int(label_context.frustration_proxy[position]),
        "label_session_intent": int(label_session_intent),
        "label_cart_abandonment": int(label_cart_abandonment),
    }


def _iter_user_event_groups(events: pd.DataFrame) -> Iterator[Tuple[str, pd.DataFrame]]:
    for user_id, user_events in events.groupby("user_id", sort=False):
        yield str(user_id), user_events.sort_values(["event_ts", "session_id", "event_index", "ingest_order"])


def _prepare_row_group(table: pa.Table) -> pd.DataFrame:
    events = table.to_pandas()
    events["event_ts"] = pd.to_datetime(events["event_ts"], utc=True, errors="coerce")
    events = events.dropna(subset=["source_dataset", "user_id", "session_id", "event_ts", "event_type", "product_id"])
    events["user_id"] = events["user_id"].astype(str)
    events["session_id"] = events["session_id"].astype(str)
    events["product_id"] = pd.to_numeric(events["product_id"], errors="coerce").astype("int64")
    events["category_id"] = pd.to_numeric(events["category_id"], errors="coerce").astype("Int64")
    events["price"] = pd.to_numeric(events["price"], errors="coerce")
    events["event_index"] = pd.to_numeric(events["event_index"], errors="coerce").astype("int64")
    events["ingest_order"] = pd.to_numeric(events["ingest_order"], errors="coerce").astype("int64")
    events["sec_since_last_event"] = events.groupby(["user_id", "session_id"], sort=False)["event_ts"].diff()
    events["sec_since_last_event"] = events["sec_since_last_event"].dt.total_seconds().fillna(0.0)
    return events.sort_values(["user_id", "event_ts", "session_id", "event_index", "ingest_order"]).reset_index(
        drop=True
    )


def _process_user(
    user_events: pd.DataFrame,
    observation_end_ts: pd.Timestamp,
    row_policy: str,
    sample_view_stride: int,
    fast_mode: bool,
    drop_censored_purchase_labels: bool,
) -> List[Dict[str, object]]:
    if user_events.empty:
        return []

    purchase_ts_by_product, cart_ts_by_product = _future_event_maps(user_events)
    user_history = UserHistoryState()
    journeys: Dict[int, JourneyState] = {}
    journeys_by_category: Dict[Optional[int], Set[int]] = defaultdict(set)
    rows: List[Dict[str, object]] = []

    for session_id, session_events in user_events.groupby("session_id", sort=False):
        session_events = session_events.sort_values(["event_ts", "event_index", "ingest_order"]).reset_index(drop=True)
        if session_events.empty:
            continue
        session_rows = list(session_events.itertuples(index=False))
        label_context = _build_session_label_context(session_rows)
        first = session_rows[0]
        session_state = SessionState(
            source_dataset=str(first.source_dataset),
            user_id=str(first.user_id),
            session_id=str(session_id),
            first_ts=first.event_ts,
        )
        prev_row: Optional[object] = None

        for position, row in enumerate(session_rows):
            ts = row.event_ts
            product_id = int(row.product_id)
            category_id = None if pd.isna(row.category_id) else int(row.category_id)

            _expire_old_journeys(journeys, journeys_by_category, ts)
            journey = _get_or_start_journey(journeys, journeys_by_category, product_id, category_id, ts)
            _attribute_completed_dwell(prev_row, ts, journeys_by_category, journeys, session_state)
            _update_session_state(session_state, row, prev_row, fast_mode=fast_mode)
            _update_journey_state(journey, row, str(session_id))

            include_row = row.event_type in {"view", "cart"}
            if include_row and row_policy == "sampled" and row.event_type == "view":
                include_row = _stable_sample_keep(
                    row.source_dataset,
                    row.user_id,
                    row.session_id,
                    row.event_index,
                    stride=sample_view_stride,
                )

            if include_row:
                out = _snapshot_row(
                    row=row,
                    position=position,
                    label_context=label_context,
                    session_state=session_state,
                    journey=journey,
                    user_history=user_history,
                    purchase_ts_by_product=purchase_ts_by_product,
                    cart_ts_by_product=cart_ts_by_product,
                    observation_end_ts=observation_end_ts,
                )
                if not drop_censored_purchase_labels or out["purchase_label_observed"]:
                    rows.append(out)

            _update_user_history_state(user_history, row)
            prev_row = row

    return rows


def _frame_label_counts(frame: pd.DataFrame) -> Tuple[int, int, int, int, int]:
    if frame.empty:
        return (0, 0, 0, 0, 0)
    return (
        int(frame["label_purchase_target_sku"].sum()),
        int(frame["label_exit_60s"].sum()),
        int(frame["label_frustration_proxy"].sum()),
        int(frame["label_session_intent"].sum()),
        int(frame["label_cart_abandonment"].sum()),
    )


def _process_row_group_to_frame(
    input_path: Path,
    row_group_idx: int,
    observation_end_ts: pd.Timestamp,
    row_policy: str,
    sample_view_stride: int,
    fast_mode: bool,
    drop_censored_purchase_labels: bool,
) -> Tuple[pd.DataFrame, RowGroupResult]:
    started_at = time.monotonic()
    parquet_file = pq.ParquetFile(input_path)
    table = parquet_file.read_row_group(row_group_idx, columns=INPUT_COLUMNS)
    events = _prepare_row_group(table)

    user_count = int(events["user_id"].nunique()) if not events.empty else 0
    session_count = int(events.groupby(["user_id", "session_id"], sort=False).ngroups) if not events.empty else 0
    rows: List[Dict[str, object]] = []
    for _, user_events in _iter_user_event_groups(events):
        rows.extend(
            _process_user(
                user_events=user_events,
                observation_end_ts=observation_end_ts,
                row_policy=row_policy,
                sample_view_stride=sample_view_stride,
                fast_mode=fast_mode,
                drop_censored_purchase_labels=drop_censored_purchase_labels,
            )
        )

    frame = pd.DataFrame(rows)
    frame = frame.reindex(columns=SCHEMA_COLUMNS)
    label_counts = _frame_label_counts(frame)
    result = RowGroupResult(
        row_group_idx=row_group_idx,
        event_count=len(events),
        user_count=user_count,
        session_count=session_count,
        emitted_rows=len(frame),
        elapsed_sec=time.monotonic() - started_at,
        rss_mb=_current_rss_mb(),
        label_purchase_positive=label_counts[0],
        label_exit_positive=label_counts[1],
        label_frustration_positive=label_counts[2],
        label_intent_positive=label_counts[3],
        label_cart_abandonment_positive=label_counts[4],
    )
    return frame, result


def _write_frame(
    frame: pd.DataFrame,
    output: Path,
    output_format: str,
    writer: Optional[pq.ParquetWriter],
    append_csv_header: bool,
) -> Tuple[Optional[pq.ParquetWriter], bool, int]:
    if frame.empty:
        return writer, append_csv_header, 0
    frame = frame.reindex(columns=SCHEMA_COLUMNS)
    if output_format == "csv":
        frame.to_csv(output, mode="a", header=append_csv_header, index=False)
        return writer, False, len(frame)

    table = pa.Table.from_pandas(frame, preserve_index=False)
    if writer is None:
        writer = pq.ParquetWriter(output, table.schema, compression="zstd")
    writer.write_table(table)
    return writer, append_csv_header, len(frame)


def _write_batch(
    rows: List[Dict[str, object]],
    output: Path,
    output_format: str,
    writer: Optional[pq.ParquetWriter],
    append_csv_header: bool,
) -> Tuple[Optional[pq.ParquetWriter], bool, int]:
    if not rows:
        return writer, append_csv_header, 0
    return _write_frame(
        frame=pd.DataFrame(rows),
        output=output,
        output_format=output_format,
        writer=writer,
        append_csv_header=append_csv_header,
    )


def _process_row_group_to_part(
    input_path: Path,
    row_group_idx: int,
    observation_end_ts: pd.Timestamp,
    row_policy: str,
    sample_view_stride: int,
    fast_mode: bool,
    drop_censored_purchase_labels: bool,
    output_format: str,
    part_dir: Path,
) -> RowGroupResult:
    pid = os.getpid()
    started_at = time.monotonic()
    print(f"[worker {pid}] start row_group={row_group_idx}", flush=True)
    frame, result = _process_row_group_to_frame(
        input_path=input_path,
        row_group_idx=row_group_idx,
        observation_end_ts=observation_end_ts,
        row_policy=row_policy,
        sample_view_stride=sample_view_stride,
        fast_mode=fast_mode,
        drop_censored_purchase_labels=drop_censored_purchase_labels,
    )
    if not frame.empty:
        suffix = ".csv" if output_format == "csv" else ".parquet"
        part_path = part_dir / f"part_rg_{row_group_idx:05d}{suffix}"
        if output_format == "csv":
            frame.to_csv(part_path, index=False)
        else:
            table = pa.Table.from_pandas(frame, preserve_index=False)
            pq.write_table(table, part_path, compression="zstd")
        result.part_path = str(part_path)
    print(
        f"[worker {pid}] done row_group={row_group_idx} emitted={result.emitted_rows:,} "
        f"elapsed={time.monotonic() - started_at:,.1f}s rss={result.rss_mb:,.0f} MB",
        flush=True,
    )
    return result


def _append_csv_part(src: Path, dst: Path, include_header: bool) -> bool:
    with src.open("r", encoding="utf-8") as reader:
        header = reader.readline()
        if not header:
            return include_header
        mode = "a" if dst.exists() else "w"
        with dst.open(mode, encoding="utf-8") as writer:
            if include_header:
                writer.write(header)
                include_header = False
            for line in reader:
                writer.write(line)
    return include_header


def _write_empty_output(output: Path, output_format: str) -> None:
    empty = pd.DataFrame(columns=SCHEMA_COLUMNS)
    if output_format == "csv":
        empty.to_csv(output, index=False)
        return
    table = pa.Table.from_pandas(empty, preserve_index=False)
    with pq.ParquetWriter(output, table.schema, compression="zstd") as empty_writer:
        empty_writer.write_table(table)


def _merge_part_outputs(
    results: Sequence[RowGroupResult],
    output: Path,
    output_format: str,
) -> int:
    total_rows = 0
    sorted_results = sorted(results, key=lambda result: result.row_group_idx)
    if output_format == "csv":
        include_header = True
        for result in sorted_results:
            if result.part_path is None:
                continue
            include_header = _append_csv_part(Path(result.part_path), output, include_header)
            total_rows += result.emitted_rows
        if total_rows == 0:
            _write_empty_output(output, output_format)
        return total_rows

    writer: Optional[pq.ParquetWriter] = None
    try:
        for result in sorted_results:
            if result.part_path is None:
                continue
            table = pq.read_table(result.part_path)
            if writer is None:
                writer = pq.ParquetWriter(output, table.schema, compression="zstd")
            writer.write_table(table)
            total_rows += result.emitted_rows
    finally:
        if writer is not None:
            writer.close()

    if total_rows == 0:
        _write_empty_output(output, output_format)
    return total_rows


def build_journey_table(
    input_path: Path,
    output: Path,
    row_policy: str,
    sample_view_stride: int,
    max_row_groups: Optional[int],
    row_group_start: int,
    batch_row_groups: int,
    workers: int,
    part_dir: Optional[Path],
    keep_parts: bool,
    fast_mode: bool,
    drop_censored_purchase_labels: bool,
    overwrite: bool,
) -> int:
    if output.exists():
        if not overwrite:
            raise FileExistsError(f"{output} already exists; pass --overwrite to replace it")
        output.unlink()
    output.parent.mkdir(parents=True, exist_ok=True)

    parquet_file = pq.ParquetFile(input_path)
    _, observation_end_ts = _timestamp_bounds(parquet_file)
    total_row_groups = parquet_file.num_row_groups
    start = max(int(row_group_start), 0)
    stop = total_row_groups if max_row_groups is None else min(total_row_groups, start + max(int(max_row_groups), 0))
    if start >= total_row_groups:
        raise ValueError(f"--row-group-start={start} is outside {total_row_groups} row groups")

    output_format = "csv" if output.suffix.lower() == ".csv" else "parquet"
    requested_row_groups = max(stop - start, 0)
    worker_count = max(1, min(int(workers), requested_row_groups))
    writer: Optional[pq.ParquetWriter] = None
    append_csv_header = True
    batch_row_groups = max(int(batch_row_groups), 1)
    started_at = time.monotonic()
    totals = BuildTotals()

    _print_build_config(
        input_path=input_path,
        output=output,
        observation_end_ts=observation_end_ts,
        start=start,
        stop=stop,
        total_row_groups=total_row_groups,
        row_policy=row_policy,
        sample_view_stride=sample_view_stride,
        workers=worker_count,
        batch_row_groups=batch_row_groups,
        drop_censored_purchase_labels=drop_censored_purchase_labels,
    )

    if worker_count > 1:
        part_root_created = False
        if part_dir is None:
            part_root = Path(tempfile.mkdtemp(prefix="cross_category_journey_parts_", dir=str(output.parent)))
            part_root_created = True
        else:
            part_root = part_dir / f"{output.stem}_parts_{int(time.time())}_{os.getpid()}"
            part_root.mkdir(parents=True, exist_ok=False)
        print(f"Parallel part directory: {part_root}")
        print(
            "Parallel mode: each worker writes one row-group part; parent merges parts in row-group order.",
            flush=True,
        )
        results: List[RowGroupResult] = []
        try:
            mp_context = mp.get_context("fork")
            with ProcessPoolExecutor(max_workers=worker_count, mp_context=mp_context) as executor:
                future_map = {
                    executor.submit(
                        _process_row_group_to_part,
                        input_path,
                        row_group_idx,
                        observation_end_ts,
                        row_policy,
                        sample_view_stride,
                        fast_mode,
                        drop_censored_purchase_labels,
                        output_format,
                        part_root,
                    ): row_group_idx
                    for row_group_idx in range(start, stop)
                }
                for future in as_completed(future_map):
                    result = future.result()
                    results.append(result)
                    totals.add(result)
                    _print_row_group_result(
                        result=result,
                        total_row_groups=total_row_groups,
                        totals=totals,
                        started_at=started_at,
                        prefix="Completed",
                    )

            print(f"Merging {sum(1 for result in results if result.part_path):,} part file(s) -> {output}", flush=True)
            merged_rows = _merge_part_outputs(results, output, output_format)
            print(
                "Build totals: "
                f"events={totals.event_count:,}, users={totals.user_count:,}, sessions={totals.session_count:,}, "
                f"rows={merged_rows:,}, "
                f"label_rates[purchase={_format_rate(totals.label_purchase_positive, merged_rows)}, "
                f"exit={_format_rate(totals.label_exit_positive, merged_rows)}, "
                f"intent={_format_rate(totals.label_intent_positive, merged_rows)}, "
                f"frustration={_format_rate(totals.label_frustration_positive, merged_rows)}, "
                f"abandon={_format_rate(totals.label_cart_abandonment_positive, merged_rows)}], "
                f"elapsed={(time.monotonic() - started_at) / 60.0:,.1f}m, rss={_current_rss_mb():,.0f} MB",
                flush=True,
            )
            return merged_rows
        finally:
            if not keep_parts:
                shutil.rmtree(part_root, ignore_errors=True)
            elif part_root_created:
                print(f"Kept generated part directory: {part_root}", flush=True)

    try:
        pending_frames: List[pd.DataFrame] = []
        for row_group_idx in range(start, stop):
            frame, result = _process_row_group_to_frame(
                input_path=input_path,
                row_group_idx=row_group_idx,
                observation_end_ts=observation_end_ts,
                row_policy=row_policy,
                sample_view_stride=sample_view_stride,
                fast_mode=fast_mode,
                drop_censored_purchase_labels=drop_censored_purchase_labels,
            )
            totals.add(result)
            pending_frames.append(frame)

            should_flush = (row_group_idx - start + 1) % batch_row_groups == 0 or row_group_idx + 1 == stop
            if should_flush:
                batch_frame = (
                    pd.concat(pending_frames, ignore_index=True)
                    if pending_frames
                    else pd.DataFrame(columns=SCHEMA_COLUMNS)
                )
                writer, append_csv_header, _ = _write_frame(
                    frame=batch_frame,
                    output=output,
                    output_format=output_format,
                    writer=writer,
                    append_csv_header=append_csv_header,
                )
                pending_frames = []

            _print_row_group_result(
                result=result,
                total_row_groups=total_row_groups,
                totals=totals,
                started_at=started_at,
            )
    finally:
        if writer is not None:
            writer.close()

    if totals.emitted_rows == 0:
        _write_empty_output(output, output_format)

    print(
        "Build totals: "
        f"events={totals.event_count:,}, users={totals.user_count:,}, sessions={totals.session_count:,}, "
        f"rows={totals.emitted_rows:,}, "
        f"label_rates[purchase={_format_rate(totals.label_purchase_positive, totals.emitted_rows)}, "
        f"exit={_format_rate(totals.label_exit_positive, totals.emitted_rows)}, "
        f"intent={_format_rate(totals.label_intent_positive, totals.emitted_rows)}, "
        f"frustration={_format_rate(totals.label_frustration_positive, totals.emitted_rows)}, "
        f"abandon={_format_rate(totals.label_cart_abandonment_positive, totals.emitted_rows)}], "
        f"elapsed={(time.monotonic() - started_at) / 60.0:,.1f}m, rss={_current_rss_mb():,.0f} MB",
        flush=True,
    )

    return totals.emitted_rows


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a cross-category journey-aware training table from sessionized REES46 parquet."
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("training/sessionized_rees46_events.parquet"),
        help="Sessionized REES46 event parquet.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("training/cross_category_journey_training_table.parquet"),
        help="Output table path. Use .csv suffix for CSV output; default writes parquet.",
    )
    parser.add_argument(
        "--row-policy",
        choices=["all", "sampled"],
        default="sampled",
        help="Rows to emit. sampled keeps all cart events and a deterministic sample of views.",
    )
    parser.add_argument(
        "--sample-view-stride",
        type=int,
        default=50,
        help="For sampled rows, keep roughly 1/N view events plus every cart event.",
    )
    parser.add_argument("--max-row-groups", type=int, default=None, help="Optional cap for smoke runs.")
    parser.add_argument("--row-group-start", type=int, default=0, help="First row group index to process.")
    parser.add_argument(
        "--batch-row-groups",
        type=int,
        default=1,
        help="Flush output after this many row groups in single-worker mode (default: 1 for low memory).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help=(
            "Parallel row-group workers. Default is min(8, CPU count), tuned for a 16 vCPU / 20 GB RAM VPS. "
            "Use --workers 1 for single-process debugging."
        ),
    )
    parser.add_argument(
        "--part-dir",
        type=Path,
        default=None,
        help="Optional parent directory for temporary parallel part files.",
    )
    parser.add_argument(
        "--keep-parts",
        action="store_true",
        help="Keep temporary parallel part files after merging for debugging/resume workflows.",
    )
    parser.add_argument(
        "--fast-mode",
        action="store_true",
        help="Skip high-cost simulated friction features where possible.",
    )
    parser.add_argument(
        "--keep-censored-purchase-labels",
        action="store_true",
        help="Keep rows where a negative purchase label cannot observe the full 21-day horizon.",
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace existing output.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    total_rows = build_journey_table(
        input_path=args.input,
        output=args.output,
        row_policy=args.row_policy,
        sample_view_stride=max(args.sample_view_stride, 1),
        max_row_groups=args.max_row_groups,
        row_group_start=args.row_group_start,
        batch_row_groups=args.batch_row_groups,
        workers=args.workers,
        part_dir=args.part_dir,
        keep_parts=args.keep_parts,
        fast_mode=args.fast_mode,
        drop_censored_purchase_labels=not args.keep_censored_purchase_labels,
        overwrite=args.overwrite,
    )
    print(f"Success! Wrote {total_rows:,} rows -> {args.output}")


if __name__ == "__main__":
    main()
