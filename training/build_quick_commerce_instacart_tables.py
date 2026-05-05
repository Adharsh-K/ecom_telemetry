#!/usr/bin/env python3
"""Build Instacart-derived quick-commerce dataset prep tables.

Instacart contains completed grocery orders, not live clickstream. This script
turns order history into leakage-safe basket priors, then synthesizes
quick-commerce event-time sessions for cart completion and basket-growth
training.

Leakage rule:
    For a target order, user-history features use only lower order_number
    orders. For a scoring row, session features use only events observed at or
    before scoring_ts. Final target basket facts are used only for labels.
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import math
import os
import platform
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import pandas as pd


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT_DIR = REPO_ROOT / "datasets/instacart"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "training/quick_commerce_instacart"
DEFAULT_WORKERS = 16
DEFAULT_MEMORY_LIMIT_GB = 25.0
DEFAULT_PARQUET_ROW_GROUP_SIZE = 250_000
DEFAULT_PROGRESS_EVERY = 50_000
DEFAULT_STREAM_CHUNK_SESSIONS = 10_000

SOURCE_DATASET = "instacart_quick_commerce"
ABANDON_POLICY_VERSION = "instacart_synth_v1"
VALUE_PROXY_UNIT = 1.0

RAW_FILES = {
    "orders": "orders.csv",
    "prior_items": "order_products__prior.csv",
    "train_items": "order_products__train.csv",
    "products": "products.csv",
    "aisles": "aisles.csv",
    "departments": "departments.csv",
}

CSV_DTYPES = {
    "orders": {
        "order_id": "int32",
        "user_id": "int32",
        "eval_set": "category",
        "order_number": "int16",
        "order_dow": "int8",
        "order_hour_of_day": "int8",
        "days_since_prior_order": "float32",
    },
    "order_items": {
        "order_id": "int32",
        "product_id": "int32",
        "add_to_cart_order": "int16",
        "reordered": "int8",
    },
    "products": {
        "product_id": "int32",
        "product_name": "string",
        "aisle_id": "int16",
        "department_id": "int16",
    },
    "aisles": {
        "aisle_id": "int16",
        "aisle": "string",
    },
    "departments": {
        "department_id": "int16",
        "department": "string",
    },
}

REQUIRED_COLUMNS = {
    "orders": [
        "order_id",
        "user_id",
        "eval_set",
        "order_number",
        "order_dow",
        "order_hour_of_day",
        "days_since_prior_order",
    ],
    "order_items": ["order_id", "product_id", "add_to_cart_order", "reordered"],
    "products": ["product_id", "product_name", "aisle_id", "department_id"],
    "aisles": ["aisle_id", "aisle"],
    "departments": ["department_id", "department"],
}

PREDICTION_EVENT_TYPES = {
    "search",
    "category_view",
    "product_view",
    "cart",
    "begin_checkout",
    "idle",
    "pagehide",
}

PRODUCT_COLUMNS = [
    "product_id",
    "product_name",
    "aisle_id",
    "aisle",
    "department_id",
    "department",
    "global_purchase_count",
    "global_reorder_count",
    "global_reorder_rate",
    "avg_add_to_cart_order",
]

ORDER_ITEM_COLUMNS = [
    "order_id",
    "user_id",
    "eval_set",
    "order_number",
    "order_dow",
    "order_hour_of_day",
    "days_since_prior_order",
    "product_id",
    "product_name",
    "aisle_id",
    "aisle",
    "department_id",
    "department",
    "add_to_cart_order",
    "reordered",
    "item_value_proxy",
]

ORDER_COLUMNS = [
    "user_id",
    "order_id",
    "eval_set",
    "order_number",
    "order_dow",
    "order_hour_of_day",
    "days_since_prior_order",
    "basket_size",
    "reorder_count",
    "reorder_share",
    "product_ids",
    "aisle_ids",
    "department_ids",
    "reordered_flags",
]

USER_HISTORY_COLUMNS = [
    "user_id",
    "order_id",
    "order_number",
    "user_order_count",
    "user_avg_basket_size",
    "user_median_days_between_orders",
    "user_reorder_ratio",
    "user_top_department_id",
    "user_top_department_share",
    "user_top_aisle_id",
    "user_top_aisle_share",
    "days_since_prior_order",
    "same_hour_as_usual",
    "same_dow_as_usual",
    "top_product_ids",
    "top_aisle_ids",
    "top_department_ids",
]

BASKET_PRIOR_COLUMNS = [
    "prior_type",
    "entity_id",
    "related_entity_id",
    "parent_entity_id",
    "purchase_count",
    "reorder_count",
    "reorder_rate",
    "avg_add_to_cart_order",
    "cooccurrence_count",
    "cooccurrence_rate",
    "lift",
]

EVENT_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "order_id",
    "order_number",
    "eval_set",
    "event_index",
    "event_ts",
    "event_type",
    "product_id",
    "aisle_id",
    "department_id",
    "add_to_cart_order",
    "cart_item_count_after_event",
    "cart_value_proxy_after_event",
    "seconds_since_prev_event",
    "sim_hesitation_ms",
    "is_search_refinement",
    "is_synthetic_abandonment",
    "abandon_policy_version",
    "abandon_cutoff_event_count",
]

ID_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "order_id",
    "order_number",
    "eval_set",
    "scoring_ts",
    "event_index",
    "event_type",
    "target_product_id",
    "target_aisle_id",
    "target_department_id",
    "label_source",
]

FEATURE_COLUMNS = [
    "user_order_count",
    "user_avg_basket_size",
    "user_median_days_between_orders",
    "user_reorder_ratio",
    "user_top_department_share",
    "user_top_aisle_share",
    "days_since_prior_order",
    "same_hour_as_usual",
    "same_dow_as_usual",
    "cart_item_count",
    "cart_distinct_aisles",
    "cart_distinct_departments",
    "cart_reorder_item_count",
    "cart_reorder_share",
    "cart_value_proxy",
    "cart_entropy_department",
    "cart_entropy_aisle",
    "cart_contains_frequent_item",
    "cart_contains_new_item",
    "avg_item_reorder_rate",
    "max_item_reorder_rate",
    "avg_pair_cooccurrence_score",
    "department_affinity_score",
    "aisle_affinity_score",
    "missing_usual_department_count",
    "basket_similarity_to_user_history",
    "session_age_sec",
    "events_last_30s",
    "cart_adds_last_60s",
    "seconds_since_last_cart",
    "time_to_first_cart_sec",
    "search_refinement_count",
    "product_view_count",
    "remove_from_cart_count",
    "sim_hesitation_ms",
]

LABEL_COLUMNS = [
    "label_cart_purchase_propensity",
    "label_cart_abandonment",
    "label_purchase_25pct_more",
]

TRAINING_COLUMNS = ID_COLUMNS + FEATURE_COLUMNS + LABEL_COLUMNS


class HistoryState:
    """Rolling user history before a target order."""

    def __init__(self) -> None:
        self.order_count = 0
        self.basket_sizes: List[int] = []
        self.day_gaps: List[float] = []
        self.hour_counts: Counter[int] = Counter()
        self.dow_counts: Counter[int] = Counter()
        self.product_counts: Counter[str] = Counter()
        self.product_reorder_counts: Counter[str] = Counter()
        self.aisle_counts: Counter[str] = Counter()
        self.department_counts: Counter[str] = Counter()
        self.total_items = 0
        self.total_reordered = 0


def _json_default(value: Any) -> Any:
    try:
        import numpy as np
    except Exception:  # pragma: no cover - only used if numpy import fails.
        np = None

    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if np is not None:
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.floating):
            return float(value) if math.isfinite(float(value)) else None
        if isinstance(value, np.bool_):
            return bool(value)
        if isinstance(value, np.ndarray):
            return value.tolist()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _log(message: str) -> None:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[{timestamp}] {message}", flush=True)


def _elapsed(start: float) -> str:
    return f"{time.monotonic() - start:.1f}s"


def _row_text(count: int) -> str:
    return f"{count:,}"


def _write_json(path: Path, payload: Mapping[str, Any] | Sequence[Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n", encoding="utf-8")


def configure_runtime(workers: int, memory_limit_gb: float) -> Dict[str, Any]:
    if workers <= 0:
        raise ValueError("--workers must be positive")
    if memory_limit_gb < 0:
        raise ValueError("--memory-limit-gb must be non-negative")

    workers = int(workers)
    for variable in [
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
    ]:
        os.environ.setdefault(variable, str(workers))

    runtime: Dict[str, Any] = {
        "workers": workers,
        "memory_limit_gb": float(memory_limit_gb),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "memory_limit": {
            "requested_gb": float(memory_limit_gb),
            "applied": False,
            "limit_bytes": None,
            "mechanism": None,
            "error": None,
        },
        "pyarrow_threads": None,
    }

    try:
        import pyarrow as pa

        pa.set_cpu_count(workers)
        pa.set_io_thread_count(workers)
        runtime["pyarrow_threads"] = {
            "cpu_count": pa.cpu_count(),
            "io_thread_count": pa.io_thread_count(),
        }
    except Exception as exc:  # pragma: no cover - depends on optional pyarrow runtime.
        runtime["pyarrow_threads"] = {"error": str(exc)}

    if memory_limit_gb <= 0:
        runtime["memory_limit"]["error"] = "disabled"
        _log(f"Runtime configured: workers={workers}, memory_limit=disabled")
        return runtime

    try:
        import resource
    except ImportError as exc:  # pragma: no cover - non-Unix platforms.
        runtime["memory_limit"]["error"] = f"resource module unavailable: {exc}"
        return runtime

    limit_bytes = int(memory_limit_gb * (1024**3))
    try:
        soft_limit, hard_limit = resource.getrlimit(resource.RLIMIT_AS)
        effective_limit = limit_bytes
        if hard_limit != resource.RLIM_INFINITY:
            effective_limit = min(effective_limit, int(hard_limit))
        resource.setrlimit(resource.RLIMIT_AS, (effective_limit, hard_limit))
    except (OSError, ValueError) as exc:
        runtime["memory_limit"]["error"] = str(exc)
        return runtime

    runtime["memory_limit"].update(
        {
            "applied": True,
            "limit_bytes": effective_limit,
            "mechanism": "resource.RLIMIT_AS",
        }
    )
    _log(
        "Runtime configured: "
        f"workers={workers}, memory_limit_gb={memory_limit_gb:.1f}, "
        f"limit_bytes={effective_limit:,}"
    )
    return runtime


def _write_parquet(frame: pd.DataFrame, output: Path, row_group_size: int = DEFAULT_PARQUET_ROW_GROUP_SIZE) -> None:
    started = time.monotonic()
    _log(f"Writing {output.name}: {_row_text(len(frame))} rows")
    output.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(
        output,
        index=False,
        engine="pyarrow",
        compression="zstd",
        row_group_size=int(row_group_size),
    )
    _log(f"Wrote {output.name} in {_elapsed(started)}")


class ParquetStreamWriter:
    """Append dataframe chunks into one parquet file."""

    def __init__(self, output: Path, columns: Sequence[str], row_group_size: int) -> None:
        self.output = output
        self.columns = list(columns)
        self.row_group_size = int(row_group_size)
        self.rows_written = 0
        self._writer = None
        self._schema = None

    def write_frame(self, frame: pd.DataFrame) -> None:
        if frame.empty:
            return
        import pyarrow as pa
        import pyarrow.parquet as pq

        frame = frame.reindex(columns=self.columns)
        table = pa.Table.from_pandas(frame, preserve_index=False)
        if self._writer is None:
            self.output.parent.mkdir(parents=True, exist_ok=True)
            self._schema = table.schema
            self._writer = pq.ParquetWriter(str(self.output), self._schema, compression="zstd")
        elif not table.schema.equals(self._schema):
            table = table.cast(self._schema, safe=False)
        self._writer.write_table(table, row_group_size=self.row_group_size)
        self.rows_written += int(len(frame))

    def close(self) -> None:
        if self._writer is not None:
            self._writer.close()
            self._writer = None
            return
        _write_parquet(pd.DataFrame(columns=self.columns), self.output, self.row_group_size)


def _events_frame(rows: Sequence[Mapping[str, object]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows).reindex(columns=EVENT_COLUMNS)
    if not frame.empty:
        frame["event_ts"] = pd.to_datetime(frame["event_ts"], utc=True)
    return frame


def _training_frame(rows: Sequence[Mapping[str, object]]) -> pd.DataFrame:
    frame = pd.DataFrame(rows).reindex(columns=TRAINING_COLUMNS)
    if not frame.empty:
        frame["scoring_ts"] = pd.to_datetime(frame["scoring_ts"], utc=True)
        for column in LABEL_COLUMNS:
            frame[column] = pd.array(frame[column], dtype="Int8")
    return frame


def _user_history_frame(rows: Sequence[Mapping[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows).reindex(columns=USER_HISTORY_COLUMNS)


def _new_training_stats() -> Dict[str, Any]:
    return {
        "training_rows": 0,
        "label_positive_sums": {column: 0 for column in LABEL_COLUMNS},
        "label_non_null_counts": {column: 0 for column in LABEL_COLUMNS},
        "segment_row_counts": {
            "all": 0,
            "cart_empty_rows": 0,
            "cart_nonempty_rows": 0,
            "early_session_rows": 0,
            "checkout_rows": 0,
            "high_reorder_share_rows": 0,
            "low_reorder_share_rows": 0,
        },
    }


def _update_training_stats(stats: Dict[str, Any], training: pd.DataFrame) -> None:
    if training.empty:
        return
    stats["training_rows"] += int(len(training))
    segments = stats["segment_row_counts"]
    segments["all"] += int(len(training))
    segments["cart_empty_rows"] += int((training["cart_item_count"] == 0).sum())
    segments["cart_nonempty_rows"] += int((training["cart_item_count"] > 0).sum())
    segments["early_session_rows"] += int((training["event_index"] <= 3).sum())
    segments["checkout_rows"] += int((training["event_type"] == "begin_checkout").sum())
    segments["high_reorder_share_rows"] += int((training["cart_reorder_share"] >= 0.5).sum())
    segments["low_reorder_share_rows"] += int((training["cart_reorder_share"] < 0.25).sum())
    for column in LABEL_COLUMNS:
        series = training[column].dropna()
        stats["label_non_null_counts"][column] += int(len(series))
        stats["label_positive_sums"][column] += int(series.sum()) if len(series) else 0


def _finalize_training_stats(stats: Mapping[str, Any]) -> Dict[str, Any]:
    label_rates = {}
    for column in LABEL_COLUMNS:
        count = int(stats["label_non_null_counts"][column])
        label_rates[column] = (float(stats["label_positive_sums"][column] / count) if count else None)
    return {
        "training_rows": int(stats["training_rows"]),
        "label_positive_rates": label_rates,
        "segment_row_counts": dict(stats["segment_row_counts"]),
    }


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


def _as_id(value: object) -> str:
    if pd.isna(value):
        return ""
    try:
        return str(int(value))
    except (TypeError, ValueError):
        return str(value).strip()


def _as_int(value: object, default: int = 0) -> int:
    if pd.isna(value):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value: object, default: float = 0.0) -> float:
    if pd.isna(value):
        return default
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number):
        return default
    return number


def _safe_mean(values: Sequence[float]) -> float:
    return float(sum(values) / len(values)) if values else 0.0


def _safe_median(values: Sequence[float]) -> float:
    return float(statistics.median(values)) if values else 0.0


def _counter_top(counter: Counter[str]) -> Tuple[str, float]:
    total = sum(counter.values())
    if total <= 0:
        return "", 0.0
    entity, count = counter.most_common(1)[0]
    return str(entity), float(count / total)


def _counter_mode(counter: Counter[int]) -> Optional[int]:
    if not counter:
        return None
    return int(counter.most_common(1)[0][0])


def _entropy(counter: Counter[str]) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    entropy = 0.0
    for count in counter.values():
        if count <= 0:
            continue
        p = count / total
        entropy -= p * math.log(p)
    return float(entropy)


def _listify(values: object) -> List[str]:
    if isinstance(values, list):
        return [str(value) for value in values if str(value)]
    if isinstance(values, tuple):
        return [str(value) for value in values if str(value)]
    if pd.isna(values):
        return []
    return [str(values)]


def _numeric_listify(values: object) -> List[int]:
    if isinstance(values, list):
        return [_as_int(value) for value in values]
    if isinstance(values, tuple):
        return [_as_int(value) for value in values]
    if pd.isna(values):
        return []
    return [_as_int(values)]


def _event_gap_seconds(seed: int, session_key: str, event_index: int, event_type: str, cart_items: int) -> int:
    ranges = {
        "session_start": (0, 0),
        "search": (4, 16),
        "category_view": (5, 18),
        "product_view": (8, 32),
        "cart": (8, 45),
        "remove_cart": (10, 35),
        "begin_checkout": (25, 90),
        "complete_checkout": (20, 120),
        "idle": (65, 180),
        "pagehide": (4, 20),
    }
    low, high = ranges.get(event_type, (6, 24))
    if high <= low:
        return low
    gap = low + _stable_int(seed, session_key, event_index, event_type, "gap", modulus=high - low + 1)
    if event_type in {"begin_checkout", "complete_checkout"} and cart_items <= 2:
        gap += _stable_int(seed, session_key, "small_cart_pause", event_index, modulus=25)
    return int(gap)


def _session_start_ts(seed: int, user_id: str, order_id: str, order_number: int, dow: int, hour: int) -> pd.Timestamp:
    base = pd.Timestamp("2020-01-06T00:00:00Z")
    day_offset = max(order_number - 1, 0) * 7 + max(dow, 0)
    minute_offset = _stable_int(seed, user_id, order_id, "start_minute", modulus=60)
    second_offset = _stable_int(seed, user_id, order_id, "start_second", modulus=60)
    return base + pd.Timedelta(days=day_offset, hours=max(hour, 0), minutes=minute_offset, seconds=second_offset)


def _require_columns(frame: pd.DataFrame, required: Sequence[str], source_name: str) -> None:
    missing = [column for column in required if column not in frame.columns]
    if missing:
        raise ValueError(f"{source_name} is missing required columns: {', '.join(missing)}")


def _read_csv(
    path: Path,
    required: Sequence[str],
    source_name: str,
    dtype: Optional[Mapping[str, str]] = None,
) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(f"Missing required Instacart file: {path}")
    started = time.monotonic()
    _log(f"Reading {source_name}: {path}")
    frame = pd.read_csv(path, usecols=list(required), dtype=dtype, low_memory=False)
    _require_columns(frame, required, source_name)
    _log(f"Read {source_name}: {_row_text(len(frame))} rows in {_elapsed(started)}")
    return frame


def _clean_numeric_id_columns(frame: pd.DataFrame, columns: Sequence[str]) -> pd.DataFrame:
    cleaned = frame.copy(deep=False)
    for column in columns:
        cleaned[column] = pd.to_numeric(cleaned[column], errors="coerce")
    return cleaned.dropna(subset=list(columns)).copy()


def _prepare_output_paths(output_dir: Path, overwrite: bool) -> Dict[str, Path]:
    paths = {
        "products": output_dir / "instacart_products.parquet",
        "orders": output_dir / "instacart_orders.parquet",
        "order_items": output_dir / "instacart_order_items.parquet",
        "user_history": output_dir / "instacart_user_history.parquet",
        "basket_priors": output_dir / "instacart_basket_priors.parquet",
        "events": output_dir / "quick_commerce_instacart_events.parquet",
        "training": output_dir / "quick_commerce_instacart_training_table.parquet",
        "metadata": output_dir / "dataset_metadata.json",
    }
    existing = [path for path in paths.values() if path.exists()]
    if existing and not overwrite:
        joined = ", ".join(str(path) for path in existing)
        raise FileExistsError(f"{joined} already exists; pass --overwrite to replace prepared outputs")
    for path in paths.values():
        path.parent.mkdir(parents=True, exist_ok=True)
    return paths


def load_sources(input_dir: Path, max_users: Optional[int]) -> Tuple[Dict[str, pd.DataFrame], Dict[str, int]]:
    started = time.monotonic()
    _log(f"Stage 1/7 load raw Instacart CSVs from {input_dir}")
    orders = _read_csv(
        input_dir / RAW_FILES["orders"],
        REQUIRED_COLUMNS["orders"],
        "orders.csv",
        CSV_DTYPES["orders"],
    )
    prior_items = _read_csv(
        input_dir / RAW_FILES["prior_items"],
        REQUIRED_COLUMNS["order_items"],
        "order_products__prior.csv",
        CSV_DTYPES["order_items"],
    )
    train_items = _read_csv(
        input_dir / RAW_FILES["train_items"],
        REQUIRED_COLUMNS["order_items"],
        "order_products__train.csv",
        CSV_DTYPES["order_items"],
    )
    products = _read_csv(
        input_dir / RAW_FILES["products"],
        REQUIRED_COLUMNS["products"],
        "products.csv",
        CSV_DTYPES["products"],
    )
    aisles = _read_csv(
        input_dir / RAW_FILES["aisles"],
        REQUIRED_COLUMNS["aisles"],
        "aisles.csv",
        CSV_DTYPES["aisles"],
    )
    departments = _read_csv(
        input_dir / RAW_FILES["departments"],
        REQUIRED_COLUMNS["departments"],
        "departments.csv",
        CSV_DTYPES["departments"],
    )

    source_counts = {
        "orders_raw": len(orders),
        "order_products_prior_raw": len(prior_items),
        "order_products_train_raw": len(train_items),
        "products_raw": len(products),
        "aisles_raw": len(aisles),
        "departments_raw": len(departments),
    }

    orders = _clean_numeric_id_columns(orders, ["order_id", "user_id", "order_number"])
    orders["order_dow"] = pd.to_numeric(orders["order_dow"], errors="coerce").fillna(0).astype("int16")
    orders["order_hour_of_day"] = (
        pd.to_numeric(orders["order_hour_of_day"], errors="coerce").fillna(0).astype("int16")
    )
    orders["days_since_prior_order"] = pd.to_numeric(
        orders["days_since_prior_order"], errors="coerce"
    ).fillna(0.0).astype("float32")
    orders["eval_set"] = orders["eval_set"].astype("category")
    orders[["order_id", "user_id"]] = orders[["order_id", "user_id"]].astype("int32")
    orders["order_number"] = orders["order_number"].astype("int16")

    if max_users is not None:
        if max_users <= 0:
            raise ValueError("--max-users must be positive when provided")
        _log(f"Applying smoke user limit: first {_row_text(max_users)} users")
        selected_users = sorted(orders["user_id"].unique().tolist())[:max_users]
        orders = orders[orders["user_id"].isin(selected_users)].copy()
        _log(f"Orders after user limit: {_row_text(len(orders))} rows")

    prior_items = prior_items.copy()
    train_items = train_items.copy()
    prior_items["eval_set"] = "prior"
    train_items["eval_set"] = "train"
    _log("Concatenating prior/train order item rows")
    order_items = pd.concat([prior_items, train_items], ignore_index=True, copy=False)
    del prior_items, train_items
    gc.collect()
    order_items = _clean_numeric_id_columns(order_items, ["order_id", "product_id", "add_to_cart_order", "reordered"])
    if max_users is not None:
        order_ids = orders["order_id"].to_numpy(copy=False)
        _log("Filtering order item rows to selected smoke users")
        order_items = order_items[order_items["order_id"].isin(order_ids)].copy()
    order_items[["order_id", "product_id", "add_to_cart_order", "reordered"]] = order_items[
        ["order_id", "product_id", "add_to_cart_order", "reordered"]
    ].astype({"order_id": "int32", "product_id": "int32", "add_to_cart_order": "int16", "reordered": "int8"})
    order_items["eval_set"] = order_items["eval_set"].astype("category")

    products = _clean_numeric_id_columns(products, ["product_id", "aisle_id", "department_id"])
    products[["product_id", "aisle_id", "department_id"]] = products[
        ["product_id", "aisle_id", "department_id"]
    ].astype({"product_id": "int32", "aisle_id": "int16", "department_id": "int16"})
    products["product_name"] = products["product_name"].fillna("").astype("string")

    aisles = _clean_numeric_id_columns(aisles, ["aisle_id"])
    aisles["aisle_id"] = aisles["aisle_id"].astype("int16")
    aisles["aisle"] = aisles["aisle"].fillna("").astype("string")

    departments = _clean_numeric_id_columns(departments, ["department_id"])
    departments["department_id"] = departments["department_id"].astype("int16")
    departments["department"] = departments["department"].fillna("").astype("string")

    source_counts.update(
        {
            "orders_after_filter": len(orders),
            "order_items_after_filter": len(order_items),
            "selected_users": int(orders["user_id"].nunique()),
        }
    )
    _log(
        "Finished raw load/normalization: "
        f"orders={_row_text(len(orders))}, order_items={_row_text(len(order_items))}, "
        f"users={_row_text(int(orders['user_id'].nunique()))} in {_elapsed(started)}"
    )
    return (
        {
            "orders": orders,
            "order_items": order_items,
            "products": products,
            "aisles": aisles,
            "departments": departments,
        },
        source_counts,
    )


def build_products_table(sources: Mapping[str, pd.DataFrame]) -> pd.DataFrame:
    started = time.monotonic()
    _log("Stage 2/7 build product metadata and global product priors")
    products = sources["products"].merge(sources["aisles"], on="aisle_id", how="left")
    products = products.merge(sources["departments"], on="department_id", how="left")

    item_stats = sources["order_items"].groupby("product_id").agg(
        global_purchase_count=("product_id", "size"),
        global_reorder_count=("reordered", "sum"),
        avg_add_to_cart_order=("add_to_cart_order", "mean"),
    )
    products = products.merge(item_stats, on="product_id", how="left")
    products["global_purchase_count"] = products["global_purchase_count"].fillna(0).astype("int64")
    products["global_reorder_count"] = products["global_reorder_count"].fillna(0).astype("int64")
    products["avg_add_to_cart_order"] = products["avg_add_to_cart_order"].fillna(0.0).astype("float32")
    products["global_reorder_rate"] = products["global_reorder_count"] / products["global_purchase_count"].where(
        products["global_purchase_count"] > 0, 1
    )

    for column in ["product_name", "aisle", "department"]:
        products[column] = products[column].fillna("").astype("string")
    products[["product_id", "aisle_id", "department_id"]] = products[
        ["product_id", "aisle_id", "department_id"]
    ].astype({"product_id": "int32", "aisle_id": "int16", "department_id": "int16"})
    products[["global_purchase_count", "global_reorder_count"]] = products[
        ["global_purchase_count", "global_reorder_count"]
    ].astype("int32")
    products["global_reorder_rate"] = products["global_reorder_rate"].astype("float32")
    output = products.reindex(columns=PRODUCT_COLUMNS).sort_values("product_id").reset_index(drop=True)
    _log(f"Finished products table: {_row_text(len(output))} products in {_elapsed(started)}")
    return output


def build_order_items_table(sources: Mapping[str, pd.DataFrame], products_table: pd.DataFrame) -> pd.DataFrame:
    started = time.monotonic()
    _log("Stage 3/7 enrich order item rows with order and product context")
    orders = sources["orders"]
    order_items = sources["order_items"]
    product_lookup = products_table[
        ["product_id", "product_name", "aisle_id", "aisle", "department_id", "department"]
    ].copy()

    enriched = order_items.merge(
        orders[
            [
                "order_id",
                "user_id",
                "order_number",
                "order_dow",
                "order_hour_of_day",
                "days_since_prior_order",
            ]
        ],
        on="order_id",
        how="inner",
    )
    enriched = enriched.merge(
        product_lookup,
        on="product_id",
        how="left",
        suffixes=("", "_product"),
    )
    enriched["item_value_proxy"] = VALUE_PROXY_UNIT

    for column in ["product_name", "aisle", "department", "eval_set"]:
        enriched[column] = enriched[column].astype("string").fillna("").astype("category")
    enriched[["order_id", "user_id", "product_id"]] = enriched[["order_id", "user_id", "product_id"]].astype("int32")
    enriched[["aisle_id", "department_id", "order_number", "order_dow", "order_hour_of_day", "add_to_cart_order"]] = (
        enriched[["aisle_id", "department_id", "order_number", "order_dow", "order_hour_of_day", "add_to_cart_order"]]
        .fillna(0)
        .astype(
            {
                "aisle_id": "int16",
                "department_id": "int16",
                "order_number": "int16",
                "order_dow": "int8",
                "order_hour_of_day": "int8",
                "add_to_cart_order": "int16",
            }
        )
    )
    enriched["reordered"] = pd.to_numeric(enriched["reordered"], errors="coerce").fillna(0).astype("int8")
    enriched["days_since_prior_order"] = pd.to_numeric(
        enriched["days_since_prior_order"], errors="coerce"
    ).fillna(0.0).astype("float32")
    enriched["item_value_proxy"] = enriched["item_value_proxy"].astype("float32")

    output = (
        enriched.reindex(columns=ORDER_ITEM_COLUMNS)
        .sort_values(["user_id", "order_number", "add_to_cart_order", "product_id"])
        .reset_index(drop=True)
    )
    _log(f"Finished order item table: {_row_text(len(output))} rows in {_elapsed(started)}")
    return output


def _ordered_list(values: pd.Series) -> List[object]:
    return values.tolist()


def _ordered_int_list(values: pd.Series) -> List[int]:
    return [_as_int(value) for value in values.tolist()]


def build_orders_table(order_items: pd.DataFrame) -> pd.DataFrame:
    started = time.monotonic()
    _log("Stage 4/7 aggregate item rows into order baskets")
    if order_items.empty:
        _log("Order item table is empty; returning empty orders table")
        return pd.DataFrame(columns=ORDER_COLUMNS)

    sorted_items = order_items.sort_values(["user_id", "order_number", "add_to_cart_order", "product_id"])
    grouped = sorted_items.groupby("order_id", sort=False)
    orders = grouped.agg(
        user_id=("user_id", "first"),
        eval_set=("eval_set", "first"),
        order_number=("order_number", "first"),
        order_dow=("order_dow", "first"),
        order_hour_of_day=("order_hour_of_day", "first"),
        days_since_prior_order=("days_since_prior_order", "first"),
        basket_size=("product_id", "size"),
        reorder_count=("reordered", "sum"),
        product_ids=("product_id", _ordered_list),
        aisle_ids=("aisle_id", _ordered_list),
        department_ids=("department_id", _ordered_list),
        reordered_flags=("reordered", _ordered_int_list),
    ).reset_index()
    orders["reorder_share"] = orders["reorder_count"] / orders["basket_size"].where(orders["basket_size"] > 0, 1)
    orders[["user_id", "order_id"]] = orders[["user_id", "order_id"]].astype("int32")
    orders[["order_number", "order_dow", "order_hour_of_day", "basket_size", "reorder_count"]] = orders[
        ["order_number", "order_dow", "order_hour_of_day", "basket_size", "reorder_count"]
    ].astype(
        {
            "order_number": "int16",
            "order_dow": "int8",
            "order_hour_of_day": "int8",
            "basket_size": "int16",
            "reorder_count": "int16",
        }
    )
    orders["days_since_prior_order"] = orders["days_since_prior_order"].astype("float32")
    orders["reorder_share"] = orders["reorder_share"].astype("float32")
    orders["eval_set"] = orders["eval_set"].astype("category")
    output = orders.reindex(columns=ORDER_COLUMNS).sort_values(["user_id", "order_number"]).reset_index(drop=True)
    _log(f"Finished order basket table: {_row_text(len(output))} orders in {_elapsed(started)}")
    return output


def _history_features(state: HistoryState, order: object, include_id_lists: bool) -> Dict[str, object]:
    top_department_id, top_department_share = _counter_top(state.department_counts)
    top_aisle_id, top_aisle_share = _counter_top(state.aisle_counts)
    mode_hour = _counter_mode(state.hour_counts)
    mode_dow = _counter_mode(state.dow_counts)
    current_hour = _as_int(order.order_hour_of_day)
    current_dow = _as_int(order.order_dow)
    if include_id_lists:
        top_product_ids = [str(product_id) for product_id, _ in state.product_counts.most_common(50)]
        top_aisle_ids = [str(aisle_id) for aisle_id, _ in state.aisle_counts.most_common(20)]
        top_department_ids = [str(department_id) for department_id, _ in state.department_counts.most_common(10)]
    else:
        top_product_ids = []
        top_aisle_ids = []
        top_department_ids = []

    return {
        "user_id": str(order.user_id),
        "order_id": str(order.order_id),
        "order_number": int(order.order_number),
        "user_order_count": int(state.order_count),
        "user_avg_basket_size": _safe_mean([float(value) for value in state.basket_sizes]),
        "user_median_days_between_orders": _safe_median(state.day_gaps),
        "user_reorder_ratio": float(state.total_reordered / state.total_items) if state.total_items else 0.0,
        "user_top_department_id": top_department_id,
        "user_top_department_share": top_department_share,
        "user_top_aisle_id": top_aisle_id,
        "user_top_aisle_share": top_aisle_share,
        "days_since_prior_order": _safe_float(order.days_since_prior_order),
        "same_hour_as_usual": int(mode_hour is not None and current_hour == mode_hour),
        "same_dow_as_usual": int(mode_dow is not None and current_dow == mode_dow),
        "top_product_ids": top_product_ids,
        "top_aisle_ids": top_aisle_ids,
        "top_department_ids": top_department_ids,
    }


def _update_history(state: HistoryState, order: object) -> None:
    product_ids = _listify(order.product_ids)
    aisle_ids = _listify(order.aisle_ids)
    department_ids = _listify(order.department_ids)
    reordered_flags = _numeric_listify(order.reordered_flags)

    basket_size = len(product_ids)
    state.order_count += 1
    state.basket_sizes.append(basket_size)
    if _safe_float(order.days_since_prior_order) > 0:
        state.day_gaps.append(_safe_float(order.days_since_prior_order))
    state.hour_counts[_as_int(order.order_hour_of_day)] += 1
    state.dow_counts[_as_int(order.order_dow)] += 1
    state.total_items += basket_size
    state.total_reordered += sum(1 for value in reordered_flags if value)

    for index, product_id in enumerate(product_ids):
        state.product_counts[product_id] += 1
        if index < len(reordered_flags) and reordered_flags[index]:
            state.product_reorder_counts[product_id] += 1
    state.aisle_counts.update(aisle_ids)
    state.department_counts.update(department_ids)


def build_basket_priors(
    products: pd.DataFrame,
    orders: pd.DataFrame,
    progress_every: int,
) -> Tuple[pd.DataFrame, Dict[Tuple[str, str], float]]:
    started = time.monotonic()
    _log("Stage 5/7 build basket priors and aisle/department co-occurrence")
    rows: List[Dict[str, object]] = []

    for product in products.itertuples(index=False):
        rows.append(
            {
                "prior_type": "product",
                "entity_id": str(product.product_id),
                "related_entity_id": "",
                "parent_entity_id": f"aisle:{product.aisle_id}|department:{product.department_id}",
                "purchase_count": int(product.global_purchase_count),
                "reorder_count": int(product.global_reorder_count),
                "reorder_rate": float(product.global_reorder_rate),
                "avg_add_to_cart_order": float(product.avg_add_to_cart_order),
                "cooccurrence_count": 0,
                "cooccurrence_rate": 0.0,
                "lift": 0.0,
            }
        )

    aisle_order_counts: Counter[str] = Counter()
    department_order_counts: Counter[str] = Counter()
    aisle_pair_counts: Counter[Tuple[str, str]] = Counter()
    department_pair_counts: Counter[Tuple[str, str]] = Counter()

    for order_index, order in enumerate(orders.itertuples(index=False), start=1):
        aisle_set = sorted(set(_listify(order.aisle_ids)))
        department_set = sorted(set(_listify(order.department_ids)))
        aisle_order_counts.update(aisle_set)
        department_order_counts.update(department_set)
        aisle_pair_counts.update(combinations(aisle_set, 2))
        department_pair_counts.update(combinations(department_set, 2))
        if progress_every > 0 and order_index % progress_every == 0:
            _log(
                "Basket prior scan progress: "
                f"{_row_text(order_index)} / {_row_text(len(orders))} orders, "
                f"aisle_pairs={_row_text(len(aisle_pair_counts))}"
            )

    total_orders = max(len(orders), 1)
    for aisle_id, count in aisle_order_counts.items():
        rows.append(
            {
                "prior_type": "aisle",
                "entity_id": aisle_id,
                "related_entity_id": "",
                "parent_entity_id": "",
                "purchase_count": int(count),
                "reorder_count": 0,
                "reorder_rate": 0.0,
                "avg_add_to_cart_order": 0.0,
                "cooccurrence_count": 0,
                "cooccurrence_rate": float(count / total_orders),
                "lift": 0.0,
            }
        )
    for department_id, count in department_order_counts.items():
        rows.append(
            {
                "prior_type": "department",
                "entity_id": department_id,
                "related_entity_id": "",
                "parent_entity_id": "",
                "purchase_count": int(count),
                "reorder_count": 0,
                "reorder_rate": 0.0,
                "avg_add_to_cart_order": 0.0,
                "cooccurrence_count": 0,
                "cooccurrence_rate": float(count / total_orders),
                "lift": 0.0,
            }
        )

    aisle_pair_lift: Dict[Tuple[str, str], float] = {}
    for (left, right), count in aisle_pair_counts.items():
        denom = max(aisle_order_counts[left] * aisle_order_counts[right], 1)
        lift = float(count * total_orders / denom)
        aisle_pair_lift[(left, right)] = lift
        rows.append(
            {
                "prior_type": "aisle_pair",
                "entity_id": left,
                "related_entity_id": right,
                "parent_entity_id": "",
                "purchase_count": 0,
                "reorder_count": 0,
                "reorder_rate": 0.0,
                "avg_add_to_cart_order": 0.0,
                "cooccurrence_count": int(count),
                "cooccurrence_rate": float(count / total_orders),
                "lift": lift,
            }
        )
    for (left, right), count in department_pair_counts.items():
        denom = max(department_order_counts[left] * department_order_counts[right], 1)
        rows.append(
            {
                "prior_type": "department_pair",
                "entity_id": left,
                "related_entity_id": right,
                "parent_entity_id": "",
                "purchase_count": 0,
                "reorder_count": 0,
                "reorder_rate": 0.0,
                "avg_add_to_cart_order": 0.0,
                "cooccurrence_count": int(count),
                "cooccurrence_rate": float(count / total_orders),
                "lift": float(count * total_orders / denom),
            }
        )

    priors = pd.DataFrame(rows).reindex(columns=BASKET_PRIOR_COLUMNS)
    _log(
        "Finished basket priors: "
        f"{_row_text(len(priors))} rows, aisle_pairs={_row_text(len(aisle_pair_lift))} "
        f"in {_elapsed(started)}"
    )
    return priors, aisle_pair_lift


def _abandon_probability(
    *,
    base_rate: float,
    basket_size: int,
    target_reorder_share: float,
    target_new_item_share: float,
    target_similarity: float,
    days_since_prior_order: float,
) -> float:
    probability = float(base_rate)
    if basket_size <= 1:
        probability += 0.22
    elif basket_size <= 3:
        probability += 0.11
    elif basket_size >= 8:
        probability -= 0.08

    if target_reorder_share < 0.25:
        probability += 0.12
    elif target_reorder_share >= 0.65:
        probability -= 0.14

    if target_new_item_share >= 0.75:
        probability += 0.08
    if target_similarity < 0.10:
        probability += 0.08
    elif target_similarity >= 0.45:
        probability -= 0.07
    if days_since_prior_order > 21:
        probability += 0.04

    return min(max(probability, 0.05), 0.75)


def _append_event(
    events: List[Dict[str, object]],
    *,
    seed: int,
    session_key: str,
    event_clock: List[pd.Timestamp],
    source_dataset: str,
    user_id: str,
    session_id: str,
    order_id: str,
    order_number: int,
    eval_set: str,
    event_type: str,
    cart_item_count: int,
    cart_value_proxy: float,
    product_id: str = "",
    aisle_id: str = "",
    department_id: str = "",
    add_to_cart_order: int = 0,
    is_search_refinement: int = 0,
) -> None:
    event_index = len(events)
    if event_index == 0:
        seconds_since_prev = 0
    else:
        seconds_since_prev = _event_gap_seconds(seed, session_key, event_index, event_type, cart_item_count)
        event_clock[0] = event_clock[0] + pd.Timedelta(seconds=seconds_since_prev)

    hesitation_ms = max(float(seconds_since_prev - 45) * 1000.0, 0.0)
    events.append(
        {
            "source_dataset": source_dataset,
            "user_id": user_id,
            "session_id": session_id,
            "order_id": order_id,
            "order_number": int(order_number),
            "eval_set": eval_set,
            "event_index": int(event_index),
            "event_ts": event_clock[0],
            "event_type": event_type,
            "product_id": product_id,
            "aisle_id": aisle_id,
            "department_id": department_id,
            "add_to_cart_order": int(add_to_cart_order),
            "cart_item_count_after_event": int(cart_item_count),
            "cart_value_proxy_after_event": float(cart_value_proxy),
            "seconds_since_prev_event": float(seconds_since_prev),
            "sim_hesitation_ms": float(hesitation_ms),
            "is_search_refinement": int(is_search_refinement),
            "is_synthetic_abandonment": False,
            "abandon_policy_version": "",
            "abandon_cutoff_event_count": 0,
        }
    )


def _build_full_session_events(
    *,
    seed: int,
    order: object,
    items: Sequence[Dict[str, object]],
    session_id: str,
) -> List[Dict[str, object]]:
    user_id = str(order.user_id)
    order_id = str(order.order_id)
    order_number = int(order.order_number)
    eval_set = str(order.eval_set)
    session_key = f"{user_id}|{order_id}|{order_number}"
    start_ts = _session_start_ts(
        seed,
        user_id,
        order_id,
        order_number,
        _as_int(order.order_dow),
        _as_int(order.order_hour_of_day),
    )
    event_clock = [start_ts]
    events: List[Dict[str, object]] = []
    cart_item_count = 0
    cart_value_proxy = 0.0

    first = items[0]
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        event_clock=event_clock,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_id=order_id,
        order_number=order_number,
        eval_set=eval_set,
        event_type="session_start",
        cart_item_count=cart_item_count,
        cart_value_proxy=cart_value_proxy,
    )
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        event_clock=event_clock,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_id=order_id,
        order_number=order_number,
        eval_set=eval_set,
        event_type="search",
        cart_item_count=cart_item_count,
        cart_value_proxy=cart_value_proxy,
        aisle_id=str(first["aisle_id"]),
        department_id=str(first["department_id"]),
    )
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        event_clock=event_clock,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_id=order_id,
        order_number=order_number,
        eval_set=eval_set,
        event_type="category_view",
        cart_item_count=cart_item_count,
        cart_value_proxy=cart_value_proxy,
        aisle_id=str(first["aisle_id"]),
        department_id=str(first["department_id"]),
    )

    current_aisle = str(first["aisle_id"])
    current_department = str(first["department_id"])
    for item in items:
        aisle_id = str(item["aisle_id"])
        department_id = str(item["department_id"])
        if aisle_id != current_aisle or department_id != current_department:
            current_aisle = aisle_id
            current_department = department_id
            _append_event(
                events,
                seed=seed,
                session_key=session_key,
                event_clock=event_clock,
                source_dataset=SOURCE_DATASET,
                user_id=user_id,
                session_id=session_id,
                order_id=order_id,
                order_number=order_number,
                eval_set=eval_set,
                event_type="search",
                cart_item_count=cart_item_count,
                cart_value_proxy=cart_value_proxy,
                aisle_id=aisle_id,
                department_id=department_id,
                is_search_refinement=1,
            )
            _append_event(
                events,
                seed=seed,
                session_key=session_key,
                event_clock=event_clock,
                source_dataset=SOURCE_DATASET,
                user_id=user_id,
                session_id=session_id,
                order_id=order_id,
                order_number=order_number,
                eval_set=eval_set,
                event_type="category_view",
                cart_item_count=cart_item_count,
                cart_value_proxy=cart_value_proxy,
                aisle_id=aisle_id,
                department_id=department_id,
            )

        _append_event(
            events,
            seed=seed,
            session_key=session_key,
            event_clock=event_clock,
            source_dataset=SOURCE_DATASET,
            user_id=user_id,
            session_id=session_id,
            order_id=order_id,
            order_number=order_number,
            eval_set=eval_set,
            event_type="product_view",
            cart_item_count=cart_item_count,
            cart_value_proxy=cart_value_proxy,
            product_id=str(item["product_id"]),
            aisle_id=aisle_id,
            department_id=department_id,
            add_to_cart_order=_as_int(item["add_to_cart_order"]),
        )
        cart_item_count += 1
        cart_value_proxy += VALUE_PROXY_UNIT
        _append_event(
            events,
            seed=seed,
            session_key=session_key,
            event_clock=event_clock,
            source_dataset=SOURCE_DATASET,
            user_id=user_id,
            session_id=session_id,
            order_id=order_id,
            order_number=order_number,
            eval_set=eval_set,
            event_type="cart",
            cart_item_count=cart_item_count,
            cart_value_proxy=cart_value_proxy,
            product_id=str(item["product_id"]),
            aisle_id=aisle_id,
            department_id=department_id,
            add_to_cart_order=_as_int(item["add_to_cart_order"]),
        )

    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        event_clock=event_clock,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_id=order_id,
        order_number=order_number,
        eval_set=eval_set,
        event_type="begin_checkout",
        cart_item_count=cart_item_count,
        cart_value_proxy=cart_value_proxy,
        aisle_id="mixed_basket",
        department_id="mixed_basket",
    )
    _append_event(
        events,
        seed=seed,
        session_key=session_key,
        event_clock=event_clock,
        source_dataset=SOURCE_DATASET,
        user_id=user_id,
        session_id=session_id,
        order_id=order_id,
        order_number=order_number,
        eval_set=eval_set,
        event_type="complete_checkout",
        cart_item_count=cart_item_count,
        cart_value_proxy=cart_value_proxy,
        aisle_id="mixed_basket",
        department_id="mixed_basket",
    )
    return events


def _truncate_for_abandonment(
    events: List[Dict[str, object]],
    *,
    seed: int,
    order: object,
    session_key: str,
) -> List[Dict[str, object]]:
    cart_indices = [index for index, event in enumerate(events) if event["event_type"] == "cart"]
    product_view_indices = [index for index, event in enumerate(events) if event["event_type"] == "product_view"]
    checkout_indices = [index for index, event in enumerate(events) if event["event_type"] == "begin_checkout"]

    draw = _stable_float(seed, session_key, "abandon_stage")
    if draw < 0.18 and product_view_indices:
        cutoff_index = product_view_indices[0]
    elif draw < 0.82 and cart_indices:
        cutoff_position = _stable_int(seed, session_key, "cart_cutoff", modulus=len(cart_indices))
        cutoff_index = cart_indices[cutoff_position]
    elif checkout_indices:
        cutoff_index = checkout_indices[0]
    else:
        cutoff_index = max(len(events) - 2, 0)

    kept = [dict(event) for event in events[: cutoff_index + 1]]
    if kept and kept[-1]["event_type"] == "cart" and _stable_float(seed, session_key, "remove_before_abandon") < 0.25:
        last = kept[-1]
        remove_event = dict(last)
        remove_event["event_index"] = len(kept)
        remove_event["event_type"] = "remove_cart"
        remove_event["cart_item_count_after_event"] = max(int(last["cart_item_count_after_event"]) - 1, 0)
        remove_event["cart_value_proxy_after_event"] = max(float(last["cart_value_proxy_after_event"]) - VALUE_PROXY_UNIT, 0.0)
        seconds_since_prev = _event_gap_seconds(
            seed, session_key, int(remove_event["event_index"]), "remove_cart", int(remove_event["cart_item_count_after_event"])
        )
        remove_event["event_ts"] = pd.Timestamp(last["event_ts"]) + pd.Timedelta(seconds=seconds_since_prev)
        remove_event["seconds_since_prev_event"] = float(seconds_since_prev)
        remove_event["sim_hesitation_ms"] = max(float(seconds_since_prev - 45) * 1000.0, 0.0)
        kept.append(remove_event)

    if kept:
        last = kept[-1]
        idle = dict(last)
        idle["event_index"] = len(kept)
        idle["event_type"] = "idle"
        idle["product_id"] = ""
        idle["aisle_id"] = ""
        idle["department_id"] = ""
        idle["add_to_cart_order"] = 0
        seconds_since_prev = _event_gap_seconds(
            seed, session_key, int(idle["event_index"]), "idle", int(idle["cart_item_count_after_event"])
        )
        idle["event_ts"] = pd.Timestamp(last["event_ts"]) + pd.Timedelta(seconds=seconds_since_prev)
        idle["seconds_since_prev_event"] = float(seconds_since_prev)
        idle["sim_hesitation_ms"] = max(float(seconds_since_prev - 45) * 1000.0, 0.0)
        kept.append(idle)

        pagehide = dict(idle)
        pagehide["event_index"] = len(kept)
        pagehide["event_type"] = "pagehide"
        seconds_since_prev = _event_gap_seconds(
            seed, session_key, int(pagehide["event_index"]), "pagehide", int(pagehide["cart_item_count_after_event"])
        )
        pagehide["event_ts"] = pd.Timestamp(idle["event_ts"]) + pd.Timedelta(seconds=seconds_since_prev)
        pagehide["seconds_since_prev_event"] = float(seconds_since_prev)
        pagehide["sim_hesitation_ms"] = max(float(seconds_since_prev - 45) * 1000.0, 0.0)
        kept.append(pagehide)

    for index, event in enumerate(kept):
        event["event_index"] = index
        event["is_synthetic_abandonment"] = True
        event["abandon_policy_version"] = ABANDON_POLICY_VERSION
        event["abandon_cutoff_event_count"] = len(kept)
    return kept


def _average_pair_lift(aisle_ids: Iterable[str], aisle_pair_lift: Mapping[Tuple[str, str], float]) -> float:
    unique = sorted(set(str(aisle_id) for aisle_id in aisle_ids if str(aisle_id)))
    if len(unique) < 2:
        return 0.0
    scores = []
    for left, right in combinations(unique, 2):
        scores.append(float(aisle_pair_lift.get((left, right), aisle_pair_lift.get((right, left), 0.0))))
    return _safe_mean(scores)


def _history_share(counter: Counter[str], ids: Iterable[str]) -> float:
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    values = [counter[str(value)] / total for value in ids if str(value)]
    return _safe_mean(values)


def _basket_similarity(current_products: Iterable[str], history_products: Iterable[str]) -> float:
    current = set(str(value) for value in current_products if str(value))
    history_list = [str(value) for value in history_products if str(value)]
    if not current or not history_list:
        return 0.0
    top_history = set(history_list[:50])
    intersection_size = sum(1 for product_id in current if product_id in top_history)
    union_size = len(current) + len(top_history) - intersection_size
    return float(intersection_size / union_size) if union_size else 0.0


def _build_training_rows_for_session(
    events: Sequence[Dict[str, object]],
    *,
    order: object,
    history_features: Mapping[str, object],
    history_state: HistoryState,
    product_reorder_rate: Mapping[str, float],
    aisle_pair_lift: Mapping[Tuple[str, str], float],
    final_target_basket_size: int,
    completes_checkout: bool,
) -> List[Dict[str, object]]:
    rows: List[Dict[str, object]] = []
    if not events:
        return rows

    first_ts = pd.Timestamp(events[0]["event_ts"])
    observed_events: List[Dict[str, object]] = []
    cart_products: List[str] = []
    cart_aisles: List[str] = []
    cart_departments: List[str] = []
    cart_product_counter: Counter[str] = Counter()
    cart_aisle_counter: Counter[str] = Counter()
    cart_department_counter: Counter[str] = Counter()
    cart_reorder_count = 0
    cart_new_count = 0
    search_refinement_count = 0
    product_view_count = 0
    remove_from_cart_count = 0
    cumulative_hesitation_ms = 0.0
    first_cart_ts: Optional[pd.Timestamp] = None
    last_cart_ts: Optional[pd.Timestamp] = None

    top_departments = [str(value) for value, _ in history_state.department_counts.most_common(3)]
    frequent_product_list = [str(value) for value, _ in history_state.product_counts.most_common(50)]
    frequent_products = set(frequent_product_list)

    for event in events:
        observed_events.append(event)
        event_type = str(event["event_type"])
        event_ts = pd.Timestamp(event["event_ts"])
        product_id = str(event["product_id"])
        aisle_id = str(event["aisle_id"])
        department_id = str(event["department_id"])
        cumulative_hesitation_ms += _safe_float(event["sim_hesitation_ms"])
        search_refinement_count += int(event["is_search_refinement"] or 0)

        if event_type == "product_view":
            product_view_count += 1
        elif event_type == "cart":
            cart_products.append(product_id)
            cart_aisles.append(aisle_id)
            cart_departments.append(department_id)
            cart_product_counter[product_id] += 1
            cart_aisle_counter[aisle_id] += 1
            cart_department_counter[department_id] += 1
            if history_state.product_counts[product_id] > 0:
                cart_reorder_count += 1
            else:
                cart_new_count += 1
            if first_cart_ts is None:
                first_cart_ts = event_ts
            last_cart_ts = event_ts
        elif event_type == "remove_cart":
            remove_from_cart_count += 1
            if product_id and cart_product_counter[product_id] > 0:
                cart_product_counter[product_id] -= 1
                if product_id in cart_products:
                    cart_products.remove(product_id)
            if aisle_id and cart_aisle_counter[aisle_id] > 0:
                cart_aisle_counter[aisle_id] -= 1
                if aisle_id in cart_aisles:
                    cart_aisles.remove(aisle_id)
            if department_id and cart_department_counter[department_id] > 0:
                cart_department_counter[department_id] -= 1
                if department_id in cart_departments:
                    cart_departments.remove(department_id)
            if history_state.product_counts[product_id] > 0 and cart_reorder_count > 0:
                cart_reorder_count -= 1
            elif cart_new_count > 0:
                cart_new_count -= 1

        if event_type not in PREDICTION_EVENT_TYPES:
            continue

        cart_item_count = max(int(event["cart_item_count_after_event"]), len(cart_products))
        current_reorder_rates = [float(product_reorder_rate.get(product_id, 0.0)) for product_id in cart_products]
        cart_reorder_share = float(cart_reorder_count / cart_item_count) if cart_item_count else 0.0
        event_window_30 = [
            prior
            for prior in observed_events
            if (event_ts - pd.Timestamp(prior["event_ts"])).total_seconds() <= 30.0
        ]
        cart_window_60 = [
            prior
            for prior in observed_events
            if prior["event_type"] == "cart" and (event_ts - pd.Timestamp(prior["event_ts"])).total_seconds() <= 60.0
        ]
        if last_cart_ts is None:
            seconds_since_last_cart = 0.0
        else:
            seconds_since_last_cart = max((event_ts - last_cart_ts).total_seconds(), 0.0)
        if first_cart_ts is None:
            time_to_first_cart_sec = 0.0
        else:
            time_to_first_cart_sec = max((first_cart_ts - first_ts).total_seconds(), 0.0)

        current_or_event_aisles = cart_aisles if cart_aisles else ([aisle_id] if aisle_id else [])
        current_or_event_departments = cart_departments if cart_departments else ([department_id] if department_id else [])
        missing_usual_department_count = len(set(top_departments) - set(cart_departments))
        purchase_25pct_more: Optional[int]
        cart_abandonment: Optional[int]
        label_source = "instacart_target_basket"
        if cart_item_count > 0:
            purchase_25pct_more = int(final_target_basket_size >= (cart_item_count * 1.25))
            cart_abandonment = int(not completes_checkout)
            if not completes_checkout:
                label_source = "synthetic_target_basket"
        else:
            purchase_25pct_more = None
            cart_abandonment = None

        rows.append(
            {
                "source_dataset": SOURCE_DATASET,
                "user_id": str(order.user_id),
                "session_id": str(event["session_id"]),
                "order_id": str(order.order_id),
                "order_number": int(order.order_number),
                "eval_set": str(order.eval_set),
                "scoring_ts": event_ts,
                "event_index": int(event["event_index"]),
                "event_type": event_type,
                "target_product_id": product_id,
                "target_aisle_id": aisle_id,
                "target_department_id": department_id,
                "label_source": label_source,
                "user_order_count": int(history_features["user_order_count"]),
                "user_avg_basket_size": float(history_features["user_avg_basket_size"]),
                "user_median_days_between_orders": float(history_features["user_median_days_between_orders"]),
                "user_reorder_ratio": float(history_features["user_reorder_ratio"]),
                "user_top_department_share": float(history_features["user_top_department_share"]),
                "user_top_aisle_share": float(history_features["user_top_aisle_share"]),
                "days_since_prior_order": float(history_features["days_since_prior_order"]),
                "same_hour_as_usual": int(history_features["same_hour_as_usual"]),
                "same_dow_as_usual": int(history_features["same_dow_as_usual"]),
                "cart_item_count": int(cart_item_count),
                "cart_distinct_aisles": int(len(set(cart_aisles))),
                "cart_distinct_departments": int(len(set(cart_departments))),
                "cart_reorder_item_count": int(cart_reorder_count),
                "cart_reorder_share": float(cart_reorder_share),
                "cart_value_proxy": float(event["cart_value_proxy_after_event"]),
                "cart_entropy_department": _entropy(cart_department_counter),
                "cart_entropy_aisle": _entropy(cart_aisle_counter),
                "cart_contains_frequent_item": int(any(product_id in frequent_products for product_id in cart_products)),
                "cart_contains_new_item": int(cart_new_count > 0),
                "avg_item_reorder_rate": _safe_mean(current_reorder_rates),
                "max_item_reorder_rate": max(current_reorder_rates) if current_reorder_rates else 0.0,
                "avg_pair_cooccurrence_score": _average_pair_lift(cart_aisles, aisle_pair_lift),
                "department_affinity_score": _history_share(history_state.department_counts, current_or_event_departments),
                "aisle_affinity_score": _history_share(history_state.aisle_counts, current_or_event_aisles),
                "missing_usual_department_count": int(missing_usual_department_count),
                "basket_similarity_to_user_history": _basket_similarity(cart_products, frequent_product_list),
                "session_age_sec": max((event_ts - first_ts).total_seconds(), 0.0),
                "events_last_30s": int(len(event_window_30)),
                "cart_adds_last_60s": int(len(cart_window_60)),
                "seconds_since_last_cart": float(seconds_since_last_cart),
                "time_to_first_cart_sec": float(time_to_first_cart_sec),
                "search_refinement_count": int(search_refinement_count),
                "product_view_count": int(product_view_count),
                "remove_from_cart_count": int(remove_from_cart_count),
                "sim_hesitation_ms": float(cumulative_hesitation_ms),
                "label_cart_purchase_propensity": int(completes_checkout),
                "label_cart_abandonment": cart_abandonment,
                "label_purchase_25pct_more": purchase_25pct_more,
            }
        )
    return rows


def build_events_and_training(
    orders: pd.DataFrame,
    products: pd.DataFrame,
    aisle_pair_lift: Mapping[Tuple[str, str], float],
    *,
    paths: Mapping[str, Path],
    seed: int,
    base_abandon_rate: float,
    max_sessions: Optional[int],
    include_user_history_lists: bool,
    progress_every: int,
    parquet_row_group_size: int,
    stream_chunk_sessions: int,
) -> Dict[str, Any]:
    started = time.monotonic()
    _log(
        "Stage 6/7 generate synthetic events and event-time training rows "
        f"(stream_chunk_sessions={_row_text(stream_chunk_sessions)})"
    )
    product_reorder_rate = {
        str(row.product_id): float(row.global_reorder_rate) for row in products.itertuples(index=False)
    }
    user_history_writer = ParquetStreamWriter(paths["user_history"], USER_HISTORY_COLUMNS, parquet_row_group_size)
    events_writer = ParquetStreamWriter(paths["events"], EVENT_COLUMNS, parquet_row_group_size)
    training_writer = ParquetStreamWriter(paths["training"], TRAINING_COLUMNS, parquet_row_group_size)
    user_history_rows: List[Dict[str, object]] = []
    event_rows: List[Dict[str, object]] = []
    training_rows: List[Dict[str, object]] = []
    training_stats = _new_training_stats()
    generated_sessions = 0
    skipped_first_orders = 0
    abandoned_sessions = 0
    user_history_written = 0
    event_rows_written = 0
    training_rows_written = 0

    def flush_buffers(reason: str) -> None:
        nonlocal user_history_written, event_rows_written, training_rows_written
        if not user_history_rows and not event_rows and not training_rows:
            return
        flush_started = time.monotonic()
        if user_history_rows:
            frame = _user_history_frame(user_history_rows)
            user_history_writer.write_frame(frame)
            user_history_written += int(len(frame))
            user_history_rows.clear()
        if event_rows:
            frame = _events_frame(event_rows)
            events_writer.write_frame(frame)
            event_rows_written += int(len(frame))
            event_rows.clear()
        if training_rows:
            frame = _training_frame(training_rows)
            _update_training_stats(training_stats, frame)
            training_writer.write_frame(frame)
            training_rows_written += int(len(frame))
            training_rows.clear()
        gc.collect()
        _log(
            "Flushed synthetic buffers "
            f"({reason}) in {_elapsed(flush_started)}: "
            f"user_history_written={_row_text(user_history_written)}, "
            f"events_written={_row_text(event_rows_written)}, "
            f"training_rows_written={_row_text(training_rows_written)}"
        )

    total_users = int(orders["user_id"].nunique()) if not orders.empty else 0
    try:
        for user_index, (_, user_orders) in enumerate(orders.groupby("user_id", sort=False), start=1):
            state = HistoryState()
            user_orders = user_orders.sort_values("order_number")
            for order in user_orders.itertuples(index=False):
                product_ids = _listify(order.product_ids)
                aisle_ids = _listify(order.aisle_ids)
                department_ids = _listify(order.department_ids)
                basket_size = len(product_ids)
                if state.order_count <= 0:
                    skipped_first_orders += 1
                    _update_history(state, order)
                    continue
                if basket_size <= 0:
                    _update_history(state, order)
                    continue

                history_features = _history_features(state, order, include_user_history_lists)
                user_history_rows.append(history_features)

                if max_sessions is not None and generated_sessions >= max_sessions:
                    _update_history(state, order)
                    if len(user_history_rows) >= stream_chunk_sessions:
                        flush_buffers("history-only chunk")
                    continue

                items = [
                    {
                        "product_id": product_ids[index],
                        "aisle_id": aisle_ids[index] if index < len(aisle_ids) else "",
                        "department_id": department_ids[index] if index < len(department_ids) else "",
                        "add_to_cart_order": index + 1,
                    }
                    for index in range(basket_size)
                ]
                target_reorder_count = sum(1 for product_id in product_ids if state.product_counts[product_id] > 0)
                target_reorder_share = float(target_reorder_count / basket_size) if basket_size else 0.0
                target_new_item_share = (
                    float((basket_size - target_reorder_count) / basket_size) if basket_size else 0.0
                )
                target_similarity = _basket_similarity(
                    product_ids,
                    [str(product_id) for product_id, _ in state.product_counts.most_common(50)],
                )
                abandon_probability = _abandon_probability(
                    base_rate=base_abandon_rate,
                    basket_size=basket_size,
                    target_reorder_share=target_reorder_share,
                    target_new_item_share=target_new_item_share,
                    target_similarity=target_similarity,
                    days_since_prior_order=_safe_float(order.days_since_prior_order),
                )
                session_id = (
                    f"ic_session_{_stable_int(seed, order.user_id, order.order_id, 'session', modulus=10**16):016d}"
                )
                session_key = f"{order.user_id}|{order.order_id}|{order.order_number}"
                full_events = _build_full_session_events(seed=seed, order=order, items=items, session_id=session_id)
                is_abandoned = _stable_float(seed, session_key, "abandon") < abandon_probability
                if is_abandoned:
                    session_events = _truncate_for_abandonment(
                        full_events, seed=seed, order=order, session_key=session_key
                    )
                    abandoned_sessions += 1
                else:
                    session_events = full_events

                event_rows.extend(session_events)
                training_rows.extend(
                    _build_training_rows_for_session(
                        session_events,
                        order=order,
                        history_features=history_features,
                        history_state=state,
                        product_reorder_rate=product_reorder_rate,
                        aisle_pair_lift=aisle_pair_lift,
                        final_target_basket_size=basket_size,
                        completes_checkout=not is_abandoned,
                    )
                )
                generated_sessions += 1
                if progress_every > 0 and generated_sessions % progress_every == 0:
                    _log(
                        "Synthetic generation progress: "
                        f"sessions={_row_text(generated_sessions)}, users={_row_text(user_index)} / {_row_text(total_users)}, "
                        f"events_written={_row_text(event_rows_written + len(event_rows))}, "
                        f"training_rows_written={_row_text(training_rows_written + len(training_rows))}, "
                        f"buffer_events={_row_text(len(event_rows))}, "
                        f"buffer_training_rows={_row_text(len(training_rows))}, "
                        f"abandoned={_row_text(abandoned_sessions)}"
                    )
                if stream_chunk_sessions > 0 and generated_sessions % stream_chunk_sessions == 0:
                    flush_buffers("stream chunk")
                _update_history(state, order)
            if progress_every > 0 and generated_sessions == 0 and user_index % progress_every == 0:
                _log(f"History scan progress: users={_row_text(user_index)} / {_row_text(total_users)}")
        flush_buffers("final")
    finally:
        user_history_writer.close()
        events_writer.close()
        training_writer.close()

    summary = {
        "generated_sessions": int(generated_sessions),
        "abandoned_sessions": int(abandoned_sessions),
        "abandoned_session_rate": float(abandoned_sessions / generated_sessions) if generated_sessions else 0.0,
        "skipped_first_orders": int(skipped_first_orders),
        "user_history_rows": int(user_history_writer.rows_written),
        "events": int(events_writer.rows_written),
        **_finalize_training_stats(training_stats),
    }
    _log(
        "Finished synthetic generation: "
        f"sessions={_row_text(generated_sessions)}, events={_row_text(events_writer.rows_written)}, "
        f"training_rows={_row_text(training_writer.rows_written)}, abandoned_rate={summary['abandoned_session_rate']:.4f} "
        f"in {_elapsed(started)}"
    )
    return summary


def _summarize_training(training: pd.DataFrame) -> Dict[str, Any]:
    if training.empty:
        return {
            "training_rows": 0,
            "label_positive_rates": {},
            "segment_row_counts": {},
        }
    segment_row_counts = {
        "all": int(len(training)),
        "cart_empty_rows": int((training["cart_item_count"] == 0).sum()),
        "cart_nonempty_rows": int((training["cart_item_count"] > 0).sum()),
        "early_session_rows": int((training["event_index"] <= 3).sum()),
        "checkout_rows": int((training["event_type"] == "begin_checkout").sum()),
        "high_reorder_share_rows": int((training["cart_reorder_share"] >= 0.5).sum()),
        "low_reorder_share_rows": int((training["cart_reorder_share"] < 0.25).sum()),
    }
    label_rates = {}
    for column in LABEL_COLUMNS:
        series = training[column].dropna()
        label_rates[column] = float(series.mean()) if len(series) else None
    return {
        "training_rows": int(len(training)),
        "label_positive_rates": label_rates,
        "segment_row_counts": segment_row_counts,
    }


def build_tables(
    *,
    input_dir: Path,
    output_dir: Path,
    seed: int,
    base_abandon_rate: float,
    max_users: Optional[int],
    max_sessions: Optional[int],
    workers: int,
    memory_limit_gb: float,
    parquet_row_group_size: int,
    include_user_history_lists: bool,
    progress_every: int,
    stream_chunk_sessions: int,
    overwrite: bool,
) -> None:
    if not 0.0 <= base_abandon_rate <= 1.0:
        raise ValueError("--base-abandon-rate must be between 0 and 1")
    if max_sessions is not None and max_sessions <= 0:
        raise ValueError("--max-sessions must be positive when provided")
    if parquet_row_group_size <= 0:
        raise ValueError("--parquet-row-group-size must be positive")
    if progress_every < 0:
        raise ValueError("--progress-every must be non-negative")
    if stream_chunk_sessions <= 0:
        raise ValueError("--stream-chunk-sessions must be positive")

    overall_started = time.monotonic()
    _log(
        "Starting Instacart quick-commerce dataset prep: "
        f"input_dir={input_dir}, output_dir={output_dir}, workers={workers}, "
        f"memory_limit_gb={memory_limit_gb}, progress_every={progress_every}, "
        f"stream_chunk_sessions={stream_chunk_sessions}"
    )
    runtime = configure_runtime(workers, memory_limit_gb)
    paths = _prepare_output_paths(output_dir, overwrite)
    sources, source_counts = load_sources(input_dir, max_users)
    products = build_products_table(sources)
    order_items = build_order_items_table(sources, products)
    del sources
    gc.collect()
    orders = build_orders_table(order_items)
    basket_priors, aisle_pair_lift = build_basket_priors(products, orders, progress_every)
    session_summary = build_events_and_training(
        orders,
        products,
        aisle_pair_lift,
        paths=paths,
        seed=seed,
        base_abandon_rate=base_abandon_rate,
        max_sessions=max_sessions,
        include_user_history_lists=include_user_history_lists,
        progress_every=progress_every,
        parquet_row_group_size=parquet_row_group_size,
        stream_chunk_sessions=stream_chunk_sessions,
    )

    _log("Stage 7/7 write static parquet outputs and metadata")
    _write_parquet(products, paths["products"], parquet_row_group_size)
    _write_parquet(orders, paths["orders"], parquet_row_group_size)
    _write_parquet(order_items, paths["order_items"], parquet_row_group_size)
    _write_parquet(basket_priors, paths["basket_priors"], parquet_row_group_size)

    metadata = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "source_dataset": SOURCE_DATASET,
        "input_dir": input_dir,
        "output_dir": output_dir,
        "runtime": runtime,
        "raw_files": RAW_FILES,
        "source_counts": source_counts,
        "output_counts": {
            "products": int(len(products)),
            "orders": int(len(orders)),
            "order_items": int(len(order_items)),
            "basket_priors": int(len(basket_priors)),
            **session_summary,
        },
        "simulation": {
            "seed": int(seed),
            "value_proxy_unit": VALUE_PROXY_UNIT,
            "abandonment_labels": "synthetic",
            "abandonment_policy_version": ABANDON_POLICY_VERSION,
            "base_abandon_rate": float(base_abandon_rate),
            "max_users": max_users,
            "max_sessions": max_sessions,
            "include_user_history_lists": bool(include_user_history_lists),
            "progress_every": int(progress_every),
            "stream_chunk_sessions": int(stream_chunk_sessions),
        },
        "schemas": {
            "product_columns": PRODUCT_COLUMNS,
            "order_columns": ORDER_COLUMNS,
            "order_item_columns": ORDER_ITEM_COLUMNS,
            "user_history_columns": USER_HISTORY_COLUMNS,
            "basket_prior_columns": BASKET_PRIOR_COLUMNS,
            "event_columns": EVENT_COLUMNS,
            "id_columns": ID_COLUMNS,
            "feature_columns": FEATURE_COLUMNS,
            "label_columns": LABEL_COLUMNS,
            "training_columns": TRAINING_COLUMNS,
        },
        "leakage_rule": (
            "User-history features use only lower order_number orders. Session features use only events at or "
            "before scoring_ts. Target basket facts are used only for labels."
        ),
    }
    _write_json(paths["metadata"], metadata)

    print("Instacart quick-commerce dataset prep complete")
    print(f"products: {len(products)}")
    print(f"orders: {len(orders)}")
    print(f"order_items: {len(order_items)}")
    print(f"user_history_rows: {session_summary['user_history_rows']}")
    print(f"basket_priors: {len(basket_priors)}")
    print(f"events: {session_summary['events']}")
    print(f"training_rows: {session_summary['training_rows']}")
    print(f"abandoned_session_rate: {session_summary['abandoned_session_rate']:.4f}")
    print(f"output_dir: {output_dir}")
    _log(f"All stages complete in {_elapsed(overall_started)}")


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR, help="Directory containing Instacart CSVs.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Prepared output directory.")
    parser.add_argument("--seed", type=int, default=20260504, help="Deterministic simulation seed.")
    parser.add_argument(
        "--base-abandon-rate",
        type=float,
        default=0.25,
        help="Base synthetic abandonment probability before deterministic adjustments.",
    )
    parser.add_argument("--max-users", type=int, default=None, help="Limit users for smoke builds.")
    parser.add_argument("--max-sessions", type=int, default=None, help="Limit generated sessions for smoke builds.")
    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS,
        help="CPU thread cap for pyarrow and numeric backends. Use 16 for the VPS profile.",
    )
    parser.add_argument(
        "--memory-limit-gb",
        type=float,
        default=DEFAULT_MEMORY_LIMIT_GB,
        help="Best-effort process address-space cap in GiB. Use 25 for the VPS profile; 0 disables.",
    )
    parser.add_argument(
        "--parquet-row-group-size",
        type=int,
        default=DEFAULT_PARQUET_ROW_GROUP_SIZE,
        help="Parquet row group size for prepared outputs.",
    )
    parser.add_argument(
        "--include-user-history-lists",
        action="store_true",
        help="Store top product/aisle/department ID lists in user-history rows. Disabled by default to save memory.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=DEFAULT_PROGRESS_EVERY,
        help="Print long-loop progress every N generated sessions/orders. Use 0 to disable loop progress.",
    )
    parser.add_argument(
        "--stream-chunk-sessions",
        type=int,
        default=DEFAULT_STREAM_CHUNK_SESSIONS,
        help="Flush synthetic events/training rows to parquet every N generated sessions.",
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace existing prepared outputs.")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> None:
    args = parse_args(argv)
    build_tables(
        input_dir=args.input_dir,
        output_dir=args.output_dir,
        seed=args.seed,
        base_abandon_rate=args.base_abandon_rate,
        max_users=args.max_users,
        max_sessions=args.max_sessions,
        workers=args.workers,
        memory_limit_gb=args.memory_limit_gb,
        parquet_row_group_size=args.parquet_row_group_size,
        include_user_history_lists=args.include_user_history_lists,
        progress_every=args.progress_every,
        stream_chunk_sessions=args.stream_chunk_sessions,
        overwrite=args.overwrite,
    )


if __name__ == "__main__":
    main()
