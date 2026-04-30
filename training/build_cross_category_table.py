#!/usr/bin/env python3
"""Build cross-category training table from REES46 + RetailRocket."""

from __future__ import annotations

import argparse
import tempfile
import zlib
import math
import shutil
import subprocess
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, as_completed
from bisect import bisect_left, bisect_right, insort
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Set, Tuple

import pandas as pd


SCHEMA_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "target_product_id",
    "scoring_ts",
    "event_index",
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
    "sku_revisit_count",
    "sku_session_is_revisit",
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
    "review_dwell_ms_total",
    "opened_new_tab_count",
    "compare_opens",
    "sort_highest_price_count",
    "filter_high_price_count",
    "user_history_category_purchase_rate",
    "user_history_price_band_purchase_rate",
    "rage_event_count",
    "repeated_click_same_element_count",
    "idle_time_ratio",
    "form_hesitation_ms_checkout",
    "pagehide_count",
    "label_purchase_target_sku",
    "label_exit_60s",
    "label_cart_abandonment",
]

CANONICAL_EVENT_TYPES = {
    "view": "view",
    "cart": "cart",
    "purchase": "purchase",
    "addtocart": "cart",
    "transaction": "purchase",
}

EVENT_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "event_ts",
    "event_type",
    "product_id",
    "category_id",
    "price",
    "ingest_order",
]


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


def _safe_log1p(value: float) -> float:
    if value is None or pd.isna(value):
        return float("nan")
    return math.log1p(max(float(value), 0.0))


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


def _quantile_sorted(values: List[float], q: float) -> float:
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


def _chunk_limit(chunk: pd.DataFrame, remaining: Optional[int]) -> Tuple[pd.DataFrame, Optional[int]]:
    if remaining is None:
        return chunk, None
    if remaining <= 0:
        return chunk.iloc[0:0].copy(), 0
    if len(chunk) > remaining:
        chunk = chunk.iloc[:remaining].copy()
    remaining -= len(chunk)
    return chunk, remaining


def _gpu_preflight(gpu_device: int) -> None:
    try:
        import cupy as cp
        import cudf  # noqa: F401
    except Exception as exc:  # pragma: no cover - environment specific
        raise RuntimeError(
            "GPU engine requires `cupy` and `cudf` in this Python environment. "
            "Install RAPIDS-compatible packages and retry."
        ) from exc

    try:
        device_count = int(cp.cuda.runtime.getDeviceCount())
    except Exception as exc:  # pragma: no cover - environment specific
        raise RuntimeError(
            "CUDA runtime is not available to CuPy on this host. "
            "Check NVIDIA driver installation and device visibility."
        ) from exc
    if device_count <= 0:
        raise RuntimeError("No CUDA GPU detected by CuPy.")
    if gpu_device < 0 or gpu_device >= device_count:
        raise RuntimeError(f"Requested --gpu-device={gpu_device}, but only {device_count} device(s) are visible.")

    try:
        cp.cuda.Device(gpu_device).use()
    except Exception as exc:  # pragma: no cover - environment specific
        raise RuntimeError(f"Unable to select CUDA device {gpu_device}.") from exc
    props = cp.cuda.runtime.getDeviceProperties(gpu_device)
    name = props["name"].decode("utf-8") if isinstance(props["name"], (bytes, bytearray)) else str(props["name"])
    total_mem = int(props["totalGlobalMem"])
    print(f"GPU preflight OK: device {gpu_device} -> {name}, VRAM = {total_mem / (1024**3):.2f} GiB")

    smi = subprocess.run(["nvidia-smi"], capture_output=True, text=True)
    if smi.returncode != 0:
        raise RuntimeError(
            "nvidia-smi failed; CUDA runtime is likely unhealthy on this host.\n"
            + (smi.stderr.strip() or smi.stdout.strip())
        )


def _iter_user_chunks(events: pd.DataFrame, max_rows: int) -> Iterator[pd.DataFrame]:
    if events.empty:
        return
    if max_rows <= 0:
        yield events
        return

    current_groups: List[pd.DataFrame] = []
    current_rows = 0
    for (_, _), user_events in events.groupby(["source_dataset", "user_id"], sort=False):
        group_rows = len(user_events)
        if current_groups and current_rows + group_rows > max_rows:
            yield pd.concat(current_groups, ignore_index=True)
            current_groups = []
            current_rows = 0
        current_groups.append(user_events)
        current_rows += group_rows

    if current_groups:
        yield pd.concat(current_groups, ignore_index=True)


def _user_bucket(source_dataset: str, user_id: str, num_buckets: int) -> int:
    key = f"{source_dataset}|{user_id}".encode("utf-8", errors="ignore")
    return zlib.crc32(key) % num_buckets


def _append_partition_chunk(
    chunk: pd.DataFrame,
    source_dataset: str,
    partition_dir: Path,
    num_buckets: int,
    written_buckets: Set[int],
) -> None:
    if chunk.empty:
        return
    bucket_ids = chunk["user_id"].map(lambda value: _user_bucket(source_dataset, value, num_buckets))
    chunk = chunk.assign(_bucket=bucket_ids.values)
    for bucket_id, bucket_chunk in chunk.groupby("_bucket", sort=False):
        out_path = partition_dir / f"events_bucket_{int(bucket_id):04d}.csv"
        bucket_chunk[EVENT_COLUMNS].to_csv(
            out_path,
            mode="a",
            index=False,
            header=int(bucket_id) not in written_buckets,
        )
        written_buckets.add(int(bucket_id))


def _append_csv_file(src: Path, dst: Path, include_header: bool) -> bool:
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


def _partition_rees46_events(
    rees_dir: Path,
    chunksize: int,
    max_rows: Optional[int],
    partition_dir: Path,
    num_buckets: int,
    written_buckets: Set[int],
) -> int:
    usecols = [
        "event_time",
        "event_type",
        "product_id",
        "category_id",
        "price",
        "user_id",
        "user_session",
    ]
    total_rows = 0
    remaining = max_rows
    ingest_order = 0
    for csv_path in sorted(rees_dir.glob("*.csv")):
        for chunk in pd.read_csv(csv_path, usecols=usecols, chunksize=chunksize):
            chunk, remaining = _chunk_limit(chunk, remaining)
            if chunk.empty:
                continue
            chunk = chunk.rename(columns={"user_session": "session_id"})
            chunk["source_dataset"] = "rees46"
            chunk["event_type"] = chunk["event_type"].map(CANONICAL_EVENT_TYPES)
            chunk = chunk[chunk["event_type"].isin(["view", "cart", "purchase"])].copy()
            chunk["event_ts"] = pd.to_datetime(chunk["event_time"], utc=True, errors="coerce")
            chunk["product_id"] = pd.to_numeric(chunk["product_id"], errors="coerce").astype("Int64")
            chunk["category_id"] = pd.to_numeric(chunk["category_id"], errors="coerce").astype("Int64")
            chunk["price"] = pd.to_numeric(chunk["price"], errors="coerce")
            chunk["ingest_order"] = range(ingest_order, ingest_order + len(chunk))
            ingest_order += len(chunk)
            chunk = chunk.dropna(subset=["event_ts", "user_id", "session_id", "product_id"])
            chunk["user_id"] = chunk["user_id"].astype(str)
            chunk["session_id"] = chunk["session_id"].astype(str)
            chunk = chunk[EVENT_COLUMNS].copy()
            _append_partition_chunk(
                chunk=chunk,
                source_dataset="rees46",
                partition_dir=partition_dir,
                num_buckets=num_buckets,
                written_buckets=written_buckets,
            )
            total_rows += len(chunk)
            if remaining == 0:
                break
        if remaining == 0:
            break
    return total_rows


def _load_retailrocket_category_map(retailrocket_dir: Path, chunksize: int) -> Dict[int, int]:
    latest_category: Dict[int, int] = {}
    latest_timestamp: Dict[int, int] = {}
    for file_name in ["item_properties_part1.csv", "item_properties_part2.csv"]:
        path = retailrocket_dir / file_name
        if not path.exists():
            continue
        for chunk in pd.read_csv(path, usecols=["timestamp", "itemid", "property", "value"], chunksize=chunksize):
            cat_chunk = chunk[chunk["property"] == "categoryid"][["timestamp", "itemid", "value"]].copy()
            if cat_chunk.empty:
                continue
            cat_chunk["timestamp"] = pd.to_numeric(cat_chunk["timestamp"], errors="coerce")
            cat_chunk["category_id"] = pd.to_numeric(cat_chunk["value"], errors="coerce")
            cat_chunk["itemid"] = pd.to_numeric(cat_chunk["itemid"], errors="coerce")
            cat_chunk = cat_chunk.dropna(subset=["itemid", "category_id", "timestamp"])
            if cat_chunk.empty:
                continue
            cat_chunk["itemid"] = cat_chunk["itemid"].astype("int64")
            cat_chunk["category_id"] = cat_chunk["category_id"].astype("int64")
            cat_chunk["timestamp"] = cat_chunk["timestamp"].astype("int64")
            cat_chunk = cat_chunk.sort_values(["itemid", "timestamp"])
            cat_chunk = cat_chunk.drop_duplicates(subset=["itemid"], keep="last")

            for item_id, ts, category_id in zip(
                cat_chunk["itemid"].to_numpy(),
                cat_chunk["timestamp"].to_numpy(),
                cat_chunk["category_id"].to_numpy(),
            ):
                prev_ts = latest_timestamp.get(int(item_id))
                if prev_ts is None or int(ts) >= prev_ts:
                    latest_timestamp[int(item_id)] = int(ts)
                    latest_category[int(item_id)] = int(category_id)

    return latest_category


def _partition_retailrocket_events(
    retailrocket_dir: Path,
    chunksize: int,
    max_rows: Optional[int],
    partition_dir: Path,
    num_buckets: int,
    written_buckets: Set[int],
) -> int:
    if max_rows is not None and max_rows <= 0:
        return 0

    events_path = retailrocket_dir / "events.csv"
    if not events_path.exists():
        return 0
    category_map = _load_retailrocket_category_map(retailrocket_dir, chunksize)

    total_rows = 0
    remaining = max_rows
    ingest_order = 0
    for chunk in pd.read_csv(events_path, usecols=["timestamp", "visitorid", "event", "itemid"], chunksize=chunksize):
        chunk, remaining = _chunk_limit(chunk, remaining)
        if chunk.empty:
            continue
        chunk = chunk.rename(columns={"visitorid": "user_id", "event": "event_type", "itemid": "product_id"})
        chunk["event_type"] = chunk["event_type"].map(CANONICAL_EVENT_TYPES)
        chunk = chunk[chunk["event_type"].isin(["view", "cart", "purchase"])].copy()
        chunk["event_ts"] = pd.to_datetime(chunk["timestamp"], unit="ms", utc=True, errors="coerce")
        chunk["user_id"] = chunk["user_id"].astype(str)
        chunk["product_id"] = pd.to_numeric(chunk["product_id"], errors="coerce").astype("Int64")
        chunk["category_id"] = chunk["product_id"].map(category_map)
        chunk["price"] = float("nan")
        chunk["source_dataset"] = "retailrocket"
        chunk["ingest_order"] = range(ingest_order, ingest_order + len(chunk))
        ingest_order += len(chunk)
        chunk = chunk.dropna(subset=["event_ts", "user_id", "product_id"])
        chunk["session_id"] = pd.NA
        chunk = chunk[EVENT_COLUMNS].copy()
        _append_partition_chunk(
            chunk=chunk,
            source_dataset="retailrocket",
            partition_dir=partition_dir,
            num_buckets=num_buckets,
            written_buckets=written_buckets,
        )
        total_rows += len(chunk)
        if remaining == 0:
            break
    return total_rows


def sessionize(
    rees_dir: Path,
    retailrocket_dir: Path,
    partition_dir: Path,
    num_buckets: int,
    chunksize: int = 250_000,
    max_rees_rows: Optional[int] = None,
    max_retailrocket_rows: Optional[int] = None,
) -> Tuple[int, int]:
    partition_dir.mkdir(parents=True, exist_ok=True)
    written_buckets: Set[int] = set()

    print(f"Loading REES46 events from {rees_dir}...")
    rees_rows = _partition_rees46_events(
        rees_dir=rees_dir,
        chunksize=chunksize,
        max_rows=max_rees_rows,
        partition_dir=partition_dir,
        num_buckets=num_buckets,
        written_buckets=written_buckets,
    )
    print(f"Partitioned {rees_rows:,} REES46 events into {num_buckets} buckets.")

    print(f"Loading RetailRocket events from {retailrocket_dir}...")
    rr_rows = _partition_retailrocket_events(
        retailrocket_dir=retailrocket_dir,
        chunksize=chunksize,
        max_rows=max_retailrocket_rows,
        partition_dir=partition_dir,
        num_buckets=num_buckets,
        written_buckets=written_buckets,
    )
    print(f"Partitioned {rr_rows:,} RetailRocket events into {num_buckets} buckets.")

    return rees_rows, rr_rows


def _sessionize_and_index_bucket(events: pd.DataFrame) -> pd.DataFrame:
    if events.empty:
        return events.assign(event_index=pd.Series(dtype="int64"))

    events["event_ts"] = pd.to_datetime(events["event_ts"], utc=True, errors="coerce")
    events = events.dropna(subset=["event_ts", "user_id"])
    events = events.sort_values(["source_dataset", "user_id", "event_ts", "ingest_order"]).reset_index(drop=True)
    rr_mask = events["source_dataset"] == "retailrocket"
    if rr_mask.any():
        rr_events = events.loc[rr_mask, ["user_id", "event_ts"]].copy()
        gaps = rr_events.groupby("user_id")["event_ts"].diff().dt.total_seconds()
        is_new_session = gaps.isna() | (gaps > 1800.0)
        session_num = is_new_session.groupby(rr_events["user_id"]).cumsum().astype(int)
        rr_session_id = rr_events["user_id"] + "_rr_" + session_num.astype(str)
        events.loc[rr_mask, "session_id"] = rr_session_id.values

    events = events.dropna(subset=["session_id"])
    events["session_id"] = events["session_id"].astype(str)
    # First assign event_index within session, then reorder rows by user timeline for
    # chronological session traversal without another global sort later.
    events = events.sort_values(["source_dataset", "user_id", "session_id", "event_ts", "ingest_order"]).reset_index(
        drop=True
    )
    events["event_index"] = events.groupby(["source_dataset", "user_id", "session_id"]).cumcount()
    events = events.sort_values(["source_dataset", "user_id", "event_ts", "session_id", "event_index"]).reset_index(
        drop=True
    )
    return events


def _sessionize_and_index_bucket_gpu(events: pd.DataFrame, gpu_device: int) -> pd.DataFrame:
    import cupy as cp
    import cudf

    if events.empty:
        return events.assign(event_index=pd.Series(dtype="int64"))

    cp.cuda.Device(gpu_device).use()

    cpu_events = events.copy()
    cpu_events["event_ts"] = pd.to_datetime(cpu_events["event_ts"], utc=True, errors="coerce").dt.tz_localize(None)
    cpu_events = cpu_events.dropna(subset=["event_ts", "user_id"])
    if cpu_events.empty:
        return cpu_events.assign(event_index=pd.Series(dtype="int64"))

    if hasattr(cudf.DataFrame, "from_pandas"):
        gdf = cudf.DataFrame.from_pandas(cpu_events)
    else:
        gdf = cudf.from_pandas(cpu_events)
    gdf = gdf.sort_values(["source_dataset", "user_id", "event_ts", "ingest_order"]).reset_index(drop=True)

    rr_mask = gdf["source_dataset"] == "retailrocket"
    if int(rr_mask.astype("int32").sum()) > 0:
        rr = gdf.loc[rr_mask, ["user_id", "event_ts"]].copy(deep=True)
        gaps = rr.groupby("user_id")["event_ts"].diff().dt.total_seconds()
        is_new_session = gaps.isna() | (gaps > 1800.0)
        rr["session_num"] = is_new_session.astype("int32").groupby(rr["user_id"]).cumsum()
        rr["session_id"] = rr["user_id"].astype("str") + "_rr_" + rr["session_num"].astype("str")
        gdf.loc[rr_mask, "session_id"] = rr["session_id"]

    gdf = gdf.dropna(subset=["session_id"])
    gdf["session_id"] = gdf["session_id"].astype("str")
    gdf = gdf.sort_values(["source_dataset", "user_id", "session_id", "event_ts", "ingest_order"]).reset_index(drop=True)
    gdf["event_index"] = gdf.groupby(["source_dataset", "user_id", "session_id"]).cumcount()
    gdf = gdf.sort_values(["source_dataset", "user_id", "event_ts", "session_id", "event_index"]).reset_index(drop=True)

    out = gdf.to_pandas()
    out["event_ts"] = pd.to_datetime(out["event_ts"], utc=False, errors="coerce")
    return out


def _new_user_state() -> Dict[str, object]:
    return {
        "product_view_counts": defaultdict(int),
        "category_purchase_counts": defaultdict(int),
        "total_purchase_count": 0,
        "price_band_purchase_counts": defaultdict(int),
        "total_price_band_purchase_count": 0,
    }


def compute_user_history(
    user_state: Dict[str, object],
    source_dataset: str,
    target_product_id: int,
    target_category_id: Optional[int],
    target_price: float,
) -> Tuple[int, int, float, float]:
    product_views = user_state["product_view_counts"]
    category_purchases = user_state["category_purchase_counts"]
    total_purchases = user_state["total_purchase_count"]
    price_band_purchases = user_state["price_band_purchase_counts"]
    total_band_purchases = user_state["total_price_band_purchase_count"]

    sku_revisit_count = int(product_views.get(target_product_id, 0))
    sku_session_is_revisit = int(sku_revisit_count > 0)

    if pd.isna(target_category_id) or total_purchases == 0:
        history_category_purchase_rate = 0.0
    else:
        history_category_purchase_rate = float(category_purchases.get(int(target_category_id), 0)) / float(total_purchases)

    if source_dataset != "rees46":
        history_price_band_purchase_rate = float("nan")
    else:
        band = _coerce_price_band(target_price)
        if band is None or total_band_purchases == 0:
            history_price_band_purchase_rate = 0.0
        else:
            history_price_band_purchase_rate = float(price_band_purchases.get(band, 0)) / float(total_band_purchases)

    return (
        sku_revisit_count,
        sku_session_is_revisit,
        history_category_purchase_rate,
        history_price_band_purchase_rate,
    )


def _update_user_state(user_state: Dict[str, object], session_events: pd.DataFrame) -> None:
    view_events = session_events[session_events["event_type"] == "view"]
    if not view_events.empty:
        view_counts = view_events["product_id"].value_counts(dropna=True)
        for product_id, count in view_counts.items():
            user_state["product_view_counts"][int(product_id)] += int(count)

    purchase_events = session_events[session_events["event_type"] == "purchase"]
    if purchase_events.empty:
        return

    cat_counts = purchase_events["category_id"].dropna().astype("Int64").value_counts()
    for category_id, count in cat_counts.items():
        user_state["category_purchase_counts"][int(category_id)] += int(count)
        user_state["total_purchase_count"] += int(count)

    rees_purchases = purchase_events[purchase_events["source_dataset"] == "rees46"]
    if rees_purchases.empty:
        return
    for price in rees_purchases["price"]:
        if pd.isna(price):
            continue
        band = _coerce_price_band(float(price))
        if band is None:
            continue
        user_state["price_band_purchase_counts"][band] += 1
        user_state["total_price_band_purchase_count"] += 1


def make_labels(session_snapshots: pd.DataFrame, session_events: pd.DataFrame) -> pd.DataFrame:
    purchase_positions: Dict[int, List[int]] = defaultdict(list)
    cart_positions: Dict[int, List[int]] = defaultdict(list)

    event_index_to_ts = {}
    for row in session_events.itertuples(index=False):
        idx = int(row.event_index)
        product_id = int(row.product_id)
        event_type = row.event_type
        event_index_to_ts[idx] = row.event_ts
        if event_type == "purchase":
            purchase_positions[product_id].append(idx)
        if event_type == "cart":
            cart_positions[product_id].append(idx)

    max_index = int(session_events["event_index"].max()) if not session_events.empty else -1
    labels_purchase: List[int] = []
    labels_exit_60s: List[int] = []
    labels_abandonment: List[int] = []

    for row in session_snapshots.itertuples(index=False):
        idx = int(row.event_index)
        product_id = int(row.target_product_id)

        future_purchase_exists = bisect_right(purchase_positions.get(product_id, []), idx) < len(
            purchase_positions.get(product_id, [])
        )
        any_cart_from_now = bisect_left(cart_positions.get(product_id, []), idx) < len(cart_positions.get(product_id, []))
        any_purchase_from_now = bisect_left(purchase_positions.get(product_id, []), idx) < len(
            purchase_positions.get(product_id, [])
        )

        if idx + 1 > max_index:
            exit_60s = 1
        else:
            current_ts = event_index_to_ts[idx]
            next_ts = event_index_to_ts[idx + 1]
            gap_sec = (next_ts - current_ts).total_seconds()
            exit_60s = int(gap_sec > 60.0)

        labels_purchase.append(int(future_purchase_exists))
        labels_exit_60s.append(int(exit_60s))
        labels_abandonment.append(int(any_cart_from_now and not any_purchase_from_now))

    session_snapshots["label_purchase_target_sku"] = labels_purchase
    session_snapshots["label_exit_60s"] = labels_exit_60s
    session_snapshots["label_cart_abandonment"] = labels_abandonment
    return session_snapshots


def compute_features_batched(
    events: pd.DataFrame,
    batch_size: int = 5000,
    verbose: bool = True,
    row_policy: str = "all",
    sample_view_stride: int = 20,
    fast_mode: bool = False,
) -> Iterable[pd.DataFrame]:
    """Yield SCHEMA_COLUMNS DataFrames in batches of `batch_size` sessions."""
    if events.empty:
        yield pd.DataFrame(columns=SCHEMA_COLUMNS)
        return

    if verbose:
        print("Grouping events into sessions...")
    grouped = events.groupby(["source_dataset", "user_id", "session_id"], sort=False)
    user_states: Dict[Tuple[str, str], Dict[str, object]] = defaultdict(_new_user_state)
    batch_snapshots: List[pd.DataFrame] = []
    sample_view_stride = max(int(sample_view_stride), 1)

    total_sessions = grouped.ngroups
    if verbose:
        print(f"Computing features for {total_sessions:,} sessions (batch size = {batch_size:,})...")

    for idx, ((source_dataset, user_id, session_id), session_events) in enumerate(grouped, start=1):
        timestamps = session_events["event_ts"].tolist()
        ts_sec = [ts.timestamp() for ts in timestamps]
        product_ids = [int(x) for x in session_events["product_id"].tolist()]
        category_ids = [None if pd.isna(x) else int(x) for x in session_events["category_id"].tolist()]
        event_types = session_events["event_type"].tolist()
        prices = session_events["price"].tolist()

        user_state = user_states[(source_dataset, user_id)]
        first_ts = timestamps[0]
        left_30 = 0

        view_prefix: List[int] = []
        cart_prefix: List[int] = []

        view_count = 0
        cart_count = 0
        purchase_count = 0

        target_view_counts = defaultdict(int)
        target_cart_counts = defaultdict(int)
        category_event_counts = defaultdict(int)
        category_event_total = 0
        category_count_log_sum = 0.0
        category_view_counts = defaultdict(int)
        category_switch_counts = defaultdict(int)
        similar_clicks = defaultdict(int)
        similar_dwell_ms = defaultdict(float)

        distinct_items = set()
        distinct_categories = set()

        last_price_log1p = float("nan")
        view_price_sum = 0.0
        view_price_count = 0
        view_price_max = float("nan")
        viewed_prices_sorted: List[float] = []

        review_dwell_ms_total = 0.0
        opened_new_tab_count = 0
        compare_opens = 0
        sort_highest_price_count = 0
        filter_high_price_count = 0
        rage_event_count = 0
        repeated_click_same_element_count = 0
        idle_capped_seconds = 0.0
        pagehide_count = 0

        first_cart_ts = None
        first_purchase_after_cart_ts = None

        snapshot_rows: List[Dict[str, object]] = []

        for i in range(len(session_events)):
            ts = timestamps[i]
            event_type = event_types[i]
            product_id = product_ids[i]
            category_id = category_ids[i]
            price = prices[i]

            session_age_sec = max((ts - first_ts).total_seconds(), 0.0)
            if i == 0:
                sec_since_last_event = 0.0
            else:
                sec_since_last_event = max((ts - timestamps[i - 1]).total_seconds(), 0.0)
                if not fast_mode:
                    idle_capped_seconds += min(sec_since_last_event, 30.0)
                    if sec_since_last_event > 120.0:
                        pagehide_count += 1
                    if product_id == product_ids[i - 1] and sec_since_last_event <= 2.0:
                        repeated_click_same_element_count += 1
                        if event_type == event_types[i - 1] and sec_since_last_event <= 1.0:
                            rage_event_count += 1
                    prev_category = category_ids[i - 1]
                    if (
                        prev_category is not None
                        and category_id is not None
                        and prev_category == category_id
                        and product_ids[i - 1] != product_id
                    ):
                        similar_clicks[category_id] += 1
                        similar_dwell_ms[category_id] += min(sec_since_last_event * 1000.0, 120000.0)
                    if product_id == product_ids[i - 1] and 5.0 <= sec_since_last_event <= 180.0:
                        review_dwell_ms_total += sec_since_last_event * 1000.0
                    if i >= 2:
                        prev2_category = category_ids[i - 2]
                        sec_two_hop = max((ts - timestamps[i - 2]).total_seconds(), 0.0)
                        if (
                            prev2_category is not None
                            and category_id is not None
                            and category_id == prev_category == prev2_category
                            and product_id == product_ids[i - 2]
                            and product_ids[i - 1] != product_id
                            and sec_since_last_event <= 20.0
                            and sec_two_hop <= 30.0
                        ):
                            compare_opens += 1
                            opened_new_tab_count += 1
                        elif (
                            prev_category is not None
                            and category_id is not None
                            and category_id == prev_category
                            and product_id != product_ids[i - 1]
                            and sec_since_last_event <= 2.0
                        ):
                            opened_new_tab_count += 1

            while ts_sec[i] - ts_sec[left_30] > 30.0:
                left_30 += 1
            events_last_30s = i - left_30 + 1

            if event_type == "view":
                view_count += 1
                target_view_counts[product_id] += 1
                if category_id is not None:
                    category_view_counts[category_id] += 1
                    if (
                        i > 0
                        and event_types[i - 1] == "view"
                        and category_ids[i - 1] is not None
                        and category_ids[i - 1] == category_id
                        and product_ids[i - 1] != product_id
                    ):
                        category_switch_counts[category_id] += 1
                if source_dataset == "rees46" and not pd.isna(price):
                    price_f = float(price)
                    view_price_sum += price_f
                    view_price_count += 1
                    if pd.isna(view_price_max) or price_f > view_price_max:
                        view_price_max = price_f
                    if not fast_mode:
                        insort(viewed_prices_sorted, price_f)
                    if not fast_mode and view_price_count >= 4:
                        q75 = _quantile_sorted(viewed_prices_sorted, 0.75)
                        avg_price_now = view_price_sum / max(view_price_count, 1)
                        if price_f >= q75:
                            sort_highest_price_count += 1
                            if avg_price_now > 0 and price_f >= (1.2 * avg_price_now):
                                filter_high_price_count += 1

            elif event_type == "cart":
                cart_count += 1
                target_cart_counts[product_id] += 1
                if first_cart_ts is None:
                    first_cart_ts = ts
            elif event_type == "purchase":
                purchase_count += 1
                if first_cart_ts is not None and first_purchase_after_cart_ts is None:
                    first_purchase_after_cart_ts = ts

            if not pd.isna(price) and source_dataset == "rees46":
                last_price_log1p = _safe_log1p(float(price))

            distinct_items.add(product_id)
            if category_id is not None:
                distinct_categories.add(category_id)
                previous_count = category_event_counts[category_id]
                if previous_count > 0:
                    category_count_log_sum -= previous_count * math.log(previous_count)
                next_count = previous_count + 1
                category_event_counts[category_id] = next_count
                category_count_log_sum += next_count * math.log(next_count)
                category_event_total += 1

            view_prefix.append(view_count if i == 0 else view_prefix[-1] + (1 if event_type == "view" else 0))
            cart_prefix.append(cart_count if i == 0 else cart_prefix[-1] + (1 if event_type == "cart" else 0))
            views_last_30s = view_prefix[i] - (view_prefix[left_30 - 1] if left_30 > 0 else 0)
            carts_last_30s = cart_prefix[i] - (cart_prefix[left_30 - 1] if left_30 > 0 else 0)

            include_snapshot = True
            if row_policy == "sampled":
                sample_key = f"{source_dataset}|{user_id}|{session_id}|{i}".encode("utf-8", errors="ignore")
                include_snapshot = event_type in {"cart", "purchase"} or (
                    event_type == "view" and zlib.crc32(sample_key) % sample_view_stride == 0
                )
            if not include_snapshot:
                continue

            (
                sku_revisit_count,
                sku_session_is_revisit,
                user_history_category_purchase_rate,
                user_history_price_band_purchase_rate,
            ) = compute_user_history(
                user_state=user_state,
                source_dataset=source_dataset,
                target_product_id=product_id,
                target_category_id=category_id,
                target_price=price,
            )

            if first_cart_ts is None:
                form_hesitation_ms_checkout = 0.0
            elif first_purchase_after_cart_ts is None:
                form_hesitation_ms_checkout = max((ts - first_cart_ts).total_seconds() * 1000.0, 0.0)
            else:
                form_hesitation_ms_checkout = max(
                    (first_purchase_after_cart_ts - first_cart_ts).total_seconds() * 1000.0, 0.0
                )

            if source_dataset == "rees46" and view_price_count > 0:
                avg_viewed_price_log1p = _safe_log1p(view_price_sum / view_price_count)
                max_viewed_price_log1p = _safe_log1p(view_price_max)
            else:
                avg_viewed_price_log1p = float("nan")
                max_viewed_price_log1p = float("nan")
                if source_dataset != "rees46":
                    last_price_log1p = float("nan")

            if category_event_total > 0:
                category_entropy = math.log(category_event_total) - (category_count_log_sum / category_event_total)
            else:
                category_entropy = 0.0
            same_category_item_views = 0 if category_id is None else int(category_view_counts[category_id])
            same_category_switch_count = 0 if category_id is None else int(category_switch_counts[category_id])
            similar_product_clicks = 0 if category_id is None else int(similar_clicks[category_id])
            similar_dwell_ms_total = 0.0 if category_id is None else float(similar_dwell_ms[category_id])

            snapshot_rows.append(
                {
                    "source_dataset": source_dataset,
                    "user_id": user_id,
                    "session_id": session_id,
                    "target_product_id": product_id,
                    "scoring_ts": ts,
                    "event_index": i,
                    "session_age_sec": float(session_age_sec),
                    "sec_since_last_event": float(sec_since_last_event),
                    "events_last_30s": int(events_last_30s),
                    "views_last_30s": int(views_last_30s),
                    "carts_last_30s": int(carts_last_30s),
                    "view_count": int(view_count),
                    "cart_count": int(cart_count),
                    "purchase_count_so_far": int(purchase_count),
                    "view_to_cart_rate": float(cart_count / view_count) if view_count > 0 else 0.0,
                    "target_sku_view_count": int(target_view_counts[product_id]),
                    "target_sku_cart_count": int(target_cart_counts[product_id]),
                    "sku_revisit_count": int(sku_revisit_count),
                    "sku_session_is_revisit": int(sku_session_is_revisit),
                    "distinct_item_count": int(len(distinct_items)),
                    "distinct_category_count": int(len(distinct_categories)),
                    "category_entropy": float(category_entropy),
                    "last_price_log1p": float(last_price_log1p),
                    "avg_viewed_price_log1p": float(avg_viewed_price_log1p),
                    "max_viewed_price_log1p": float(max_viewed_price_log1p),
                    "same_category_item_views": int(same_category_item_views),
                    "same_category_switch_count": int(same_category_switch_count),
                    "similar_product_clicks": int(similar_product_clicks),
                    "similar_dwell_ms_total": float(similar_dwell_ms_total),
                    "review_dwell_ms_total": float(review_dwell_ms_total),
                    "opened_new_tab_count": int(opened_new_tab_count),
                    "compare_opens": int(compare_opens),
                    "sort_highest_price_count": int(sort_highest_price_count),
                    "filter_high_price_count": int(filter_high_price_count),
                    "user_history_category_purchase_rate": float(user_history_category_purchase_rate),
                    "user_history_price_band_purchase_rate": float(user_history_price_band_purchase_rate),
                    "rage_event_count": int(rage_event_count),
                    "repeated_click_same_element_count": int(repeated_click_same_element_count),
                    "idle_time_ratio": float(idle_capped_seconds / session_age_sec) if session_age_sec > 0 else 0.0,
                    "form_hesitation_ms_checkout": float(form_hesitation_ms_checkout),
                    "pagehide_count": int(pagehide_count),
                    "label_purchase_target_sku": 0,
                    "label_exit_60s": 0,
                    "label_cart_abandonment": 0,
                }
            )

        if snapshot_rows:
            session_snapshots = pd.DataFrame(snapshot_rows)
            session_snapshots = make_labels(session_snapshots, session_events)
            batch_snapshots.append(session_snapshots[SCHEMA_COLUMNS])
        _update_user_state(user_state, session_events)

        # Yield and flush the batch when full
        if len(batch_snapshots) >= batch_size:
            sessions_done = idx
            if verbose:
                print(f"  ...processed {sessions_done:,} / {total_sessions:,} sessions — writing batch to disk...")
            yield pd.concat(batch_snapshots, ignore_index=True)[SCHEMA_COLUMNS]
            batch_snapshots = []

    # Yield any remaining sessions
    if batch_snapshots:
        if verbose:
            print(f"  ...processed {total_sessions:,} / {total_sessions:,} sessions — writing final batch to disk...")
        yield pd.concat(batch_snapshots, ignore_index=True)[SCHEMA_COLUMNS]


def _process_bucket_to_csv(
    bucket_path: Path,
    output_path: Path,
    batch_size: int,
    engine: str = "cpu",
    gpu_batch_rows: int = 1_000_000,
    gpu_device: int = 0,
    write_mode: str = "w",
    write_header: bool = True,
    row_policy: str = "all",
    sample_view_stride: int = 20,
    fast_mode: bool = False,
) -> int:
    events = pd.read_csv(
        bucket_path,
        dtype={
            "source_dataset": "string",
            "user_id": "string",
            "session_id": "string",
            "event_type": "string",
            "product_id": "Int64",
            "category_id": "Int64",
            "price": "float64",
            "ingest_order": "int64",
        },
    )
    if events.empty:
        if write_header and write_mode == "w":
            pd.DataFrame(columns=SCHEMA_COLUMNS).to_csv(output_path, index=False)
        return 0

    total_rows = 0
    first_batch = True

    if engine == "gpu":
        chunk_iter = _iter_user_chunks(events, max_rows=max(gpu_batch_rows, 1))
        for events_chunk in chunk_iter:
            prepared = _sessionize_and_index_bucket_gpu(events_chunk, gpu_device=gpu_device)
            if prepared.empty:
                continue
            for batch_df in compute_features_batched(
                prepared,
                batch_size=batch_size,
                verbose=False,
                row_policy=row_policy,
                sample_view_stride=sample_view_stride,
                fast_mode=fast_mode,
            ):
                if batch_df.empty:
                    continue
                batch_df.to_csv(
                    output_path,
                    mode=write_mode if first_batch else "a",
                    header=write_header if first_batch else False,
                    index=False,
                )
                total_rows += len(batch_df)
                first_batch = False
    else:
        prepared = _sessionize_and_index_bucket(events)
        for batch_df in compute_features_batched(
            prepared,
            batch_size=batch_size,
            verbose=False,
            row_policy=row_policy,
            sample_view_stride=sample_view_stride,
            fast_mode=fast_mode,
        ):
            if batch_df.empty:
                continue
            batch_df.to_csv(
                output_path,
                mode=write_mode if first_batch else "a",
                header=write_header if first_batch else False,
                index=False,
            )
            total_rows += len(batch_df)
            first_batch = False

    if first_batch and write_header and write_mode == "w":
        pd.DataFrame(columns=SCHEMA_COLUMNS).to_csv(output_path, index=False)
    return total_rows


def build_training_table_streaming(
    rees_dir: Path,
    retailrocket_dir: Path,
    output: Path,
    chunksize: int,
    max_rees_rows: Optional[int],
    max_retailrocket_rows: Optional[int],
    batch_size: int,
    num_buckets: int,
    workers: int,
    engine: str,
    gpu_batch_rows: int,
    gpu_device: int,
    row_policy: str,
    sample_view_stride: int,
    fast_mode: bool,
) -> int:
    output.parent.mkdir(parents=True, exist_ok=True)
    partition_dir = Path(
        tempfile.mkdtemp(prefix="cross_category_partitions_", dir=str(output.parent))
    )
    total_rows = 0
    first_batch = True

    try:
        if engine == "gpu":
            _gpu_preflight(gpu_device=gpu_device)

        rees_rows, rr_rows = sessionize(
            rees_dir=rees_dir,
            retailrocket_dir=retailrocket_dir,
            partition_dir=partition_dir,
            num_buckets=num_buckets,
            chunksize=chunksize,
            max_rees_rows=max_rees_rows,
            max_retailrocket_rows=max_retailrocket_rows,
        )
        total_events = rees_rows + rr_rows
        if total_events == 0:
            pd.DataFrame(columns=SCHEMA_COLUMNS).to_csv(output, index=False)
            return 0

        bucket_paths = sorted(partition_dir.glob("events_bucket_*.csv"))
        total_buckets = len(bucket_paths)
        worker_count = max(1, workers)
        if engine == "gpu" and worker_count != 1:
            print("GPU engine currently runs with single process to avoid CUDA multiprocessing instability; forcing --workers=1.")
            worker_count = 1

        if worker_count == 1:
            for idx, bucket_path in enumerate(bucket_paths, start=1):
                print(f"Processing bucket {idx:,}/{total_buckets:,}: {bucket_path.name}")
                bucket_rows = _process_bucket_to_csv(
                    bucket_path=bucket_path,
                    output_path=output,
                    batch_size=batch_size,
                    engine=engine,
                    gpu_batch_rows=gpu_batch_rows,
                    gpu_device=gpu_device,
                    write_mode="w" if first_batch else "a",
                    write_header=first_batch,
                    row_policy=row_policy,
                    sample_view_stride=sample_view_stride,
                    fast_mode=fast_mode,
                )
                if bucket_rows == 0:
                    continue
                if first_batch:
                    first_batch = False
                total_rows += bucket_rows
                print(f"  ...{total_rows:,} rows written to {output} so far.")
        else:
            print(f"Processing {total_buckets:,} buckets with {worker_count} workers...")
            partial_outputs = [
                partition_dir / f"features_bucket_{idx:04d}.csv" for idx in range(total_buckets)
            ]
            total_rows = 0
            try:
                mp_ctx = mp.get_context("fork")
                with ProcessPoolExecutor(max_workers=worker_count, mp_context=mp_ctx) as executor:
                    future_map = {
                        executor.submit(
                            _process_bucket_to_csv,
                            bucket_path,
                            partial_outputs[idx - 1],
                            batch_size,
                            "cpu",
                            gpu_batch_rows,
                            gpu_device,
                            "w",
                            True,
                            row_policy,
                            sample_view_stride,
                            fast_mode,
                        ): (idx, bucket_path)
                        for idx, bucket_path in enumerate(bucket_paths, start=1)
                    }
                    for future in as_completed(future_map):
                        idx, bucket_path = future_map[future]
                        bucket_rows = future.result()
                        total_rows += bucket_rows
                        print(
                            f"  ...completed bucket {idx:,}/{total_buckets:,} ({bucket_path.name}) -> {bucket_rows:,} rows"
                        )
            except Exception as exc:
                print(f"Parallel processing failed ({exc}); falling back to single-worker mode.")
                total_rows = 0
                for idx, bucket_path in enumerate(bucket_paths, start=1):
                    partial_path = partial_outputs[idx - 1]
                    bucket_rows = _process_bucket_to_csv(
                        bucket_path,
                        partial_path,
                        batch_size,
                        row_policy=row_policy,
                        sample_view_stride=sample_view_stride,
                        fast_mode=fast_mode,
                    )
                    total_rows += bucket_rows
                    print(
                        f"  ...completed bucket {idx:,}/{total_buckets:,} ({bucket_path.name}) -> {bucket_rows:,} rows"
                    )

            include_header = True
            for idx, partial_path in enumerate(partial_outputs, start=1):
                include_header = _append_csv_file(partial_path, output, include_header)
                if partial_path.exists():
                    partial_path.unlink(missing_ok=True)
                print(f"  ...merged bucket {idx:,}/{total_buckets:,} into {output}")
            first_batch = include_header

        if first_batch:
            pd.DataFrame(columns=SCHEMA_COLUMNS).to_csv(output, index=False)
        return total_rows
    finally:
        shutil.rmtree(partition_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build cross-category training table from REES46 and RetailRocket.")
    parser.add_argument(
        "--rees-dir",
        type=Path,
        default=Path("datasets/rees46"),
        help="Path containing REES46 CSV files.",
    )
    parser.add_argument(
        "--retailrocket-dir",
        type=Path,
        default=Path("datasets/retailRocket"),
        help="Path containing RetailRocket CSV files.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("training/cross_category_training_table.csv"),
        help="Output training table path.",
    )
    parser.add_argument("--chunksize", type=int, default=250_000, help="Chunk size for CSV loading.")
    parser.add_argument("--max-rees-rows", type=int, default=None, help="Optional row cap for REES46.")
    parser.add_argument(
        "--max-retailrocket-rows",
        type=int,
        default=None,
        help="Optional row cap for RetailRocket events.",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=5000,
        help="Number of sessions to process before flushing to disk (default: 5000).",
    )
    parser.add_argument(
        "--num-buckets",
        type=int,
        default=128,
        help="Number of on-disk user buckets for memory-bounded processing (default: 128).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Parallel bucket workers for feature computation (default: 1).",
    )
    parser.add_argument(
        "--engine",
        type=str,
        choices=["cpu", "gpu"],
        default="cpu",
        help="Execution engine for bucket processing (default: cpu).",
    )
    parser.add_argument(
        "--gpu-batch-rows",
        type=int,
        default=1_000_000,
        help="Approximate max rows per GPU user-chunk (default: 1,000,000).",
    )
    parser.add_argument(
        "--gpu-device",
        type=int,
        default=0,
        help="CUDA device index for GPU engine (default: 0).",
    )
    parser.add_argument(
        "--row-policy",
        choices=["all", "sampled"],
        default="all",
        help=(
            "Rows to emit: all keeps every event snapshot; sampled keeps every cart/purchase "
            "and a deterministic 1/N sample of view snapshots (default: all)."
        ),
    )
    parser.add_argument(
        "--sample-view-stride",
        type=int,
        default=20,
        help="For --row-policy sampled, keep every Nth view event in addition to key events (default: 20).",
    )
    parser.add_argument(
        "--fast-mode",
        action="store_true",
        help="Skip high-cost simulated friction/price-search proxy features for faster preprocessing.",
    )
    args = parser.parse_args()

    print("Starting data processing...")
    total_rows = build_training_table_streaming(
        rees_dir=args.rees_dir,
        retailrocket_dir=args.retailrocket_dir,
        output=args.output,
        num_buckets=max(args.num_buckets, 1),
        chunksize=args.chunksize,
        max_rees_rows=args.max_rees_rows,
        max_retailrocket_rows=args.max_retailrocket_rows,
        batch_size=args.batch_size,
        workers=max(args.workers, 1),
        engine=args.engine,
        gpu_batch_rows=max(args.gpu_batch_rows, 1),
        gpu_device=args.gpu_device,
        row_policy=args.row_policy,
        sample_view_stride=max(args.sample_view_stride, 1),
        fast_mode=args.fast_mode,
    )

    print(f"Success! Wrote {total_rows:,} rows -> {args.output}")


if __name__ == "__main__":
    main()
