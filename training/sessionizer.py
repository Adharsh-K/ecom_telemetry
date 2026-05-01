#!/usr/bin/env python3
"""Sessionize REES46 ecommerce events into ordered Parquet event rows.

The session boundary is reconstructed from user inactivity:
start a new session for the first event for a user, or when the gap from the
previous event is greater than 30 minutes.

Ordered session event lists can be reconstructed by grouping on `session_id`
and sorting by `event_index`.
"""

from __future__ import annotations

import argparse
import os
import shutil
import time
import zlib
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq


SOURCE_DATASET = "rees46"
DEFAULT_INPUT_DIR = Path("datasets/rees46")
DEFAULT_OUTPUT_PATH = Path("training/sessionized_rees46_events.parquet")
DEFAULT_BUCKET_DIR = Path("training/.sessionizer_buckets")
DEFAULT_CHUNKSIZE = 100_000
DEFAULT_NUM_BUCKETS = 512
DEFAULT_INACTIVITY_MINUTES = 30
DEFAULT_PROGRESS_EVERY = 10
DEFAULT_MEMORY_BUDGET_GB = 20.0
BUCKET_CSV_TO_MEMORY_MULTIPLIER = 8.0

REES46_USECOLS = [
    "event_time",
    "event_type",
    "product_id",
    "category_id",
    "category_code",
    "brand",
    "price",
    "user_id",
    "user_session",
]

CANONICAL_COLUMNS = [
    "source_dataset",
    "user_id",
    "event_ts",
    "event_type",
    "product_id",
    "category_id",
    "category_code",
    "brand",
    "price",
    "native_session_id",
    "ingest_order",
]

SESSIONIZED_EVENT_COLUMNS = [
    "source_dataset",
    "user_id",
    "session_id",
    "session_number",
    "event_index",
    "event_ts",
    "session_start_ts",
    "session_end_ts",
    "session_duration_sec",
    "session_event_count",
    "sec_since_last_event",
    "event_type",
    "product_id",
    "category_id",
    "category_code",
    "brand",
    "price",
    "native_session_id",
    "ingest_order",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Reconstruct REES46 sessions with a 30-minute inactivity rule."
    )
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    parser.add_argument("--bucket-dir", type=Path, default=DEFAULT_BUCKET_DIR)
    parser.add_argument("--chunksize", type=int, default=DEFAULT_CHUNKSIZE)
    parser.add_argument("--num-buckets", type=int, default=DEFAULT_NUM_BUCKETS)
    parser.add_argument("--inactivity-minutes", type=float, default=DEFAULT_INACTIVITY_MINUTES)
    parser.add_argument(
        "--memory-budget-gb",
        type=float,
        default=DEFAULT_MEMORY_BUDGET_GB,
        help="Approximate RAM budget. A bucket is rejected if its CSV size may exceed this budget.",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=DEFAULT_PROGRESS_EVERY,
        help="Print progress every N CSV chunks and every N buckets. Use 0 to disable.",
    )
    parser.add_argument(
        "--max-rows",
        type=int,
        default=None,
        help="Optional cap across input files for smoke tests.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace existing output and bucket files.",
    )
    return parser.parse_args()


def discover_rees46_files(input_dir: Path) -> list[Path]:
    paths = sorted(input_dir.glob("*.csv"), key=rees46_file_sort_key)
    if not paths:
        raise FileNotFoundError(f"No REES46 CSV files found in {input_dir}")
    return paths


def rees46_file_sort_key(path: Path) -> tuple[datetime, str]:
    try:
        return datetime.strptime(path.stem, "%Y-%b"), path.name
    except ValueError:
        return datetime.max, path.name


def _limit_chunk(chunk: pd.DataFrame, remaining: Optional[int]) -> tuple[pd.DataFrame, Optional[int]]:
    if remaining is None:
        return chunk, None
    if remaining <= 0:
        return chunk.iloc[0:0].copy(), 0
    if len(chunk) > remaining:
        chunk = chunk.iloc[:remaining].copy()
    return chunk, remaining - len(chunk)


def current_rss_mb() -> float:
    status_path = Path("/proc/self/status")
    if not status_path.exists():
        return float("nan")
    for line in status_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            parts = line.split()
            if len(parts) >= 2:
                return float(parts[1]) / 1024.0
    return float("nan")


def max_bucket_csv_bytes(memory_budget_gb: float) -> int:
    budget_bytes = max(float(memory_budget_gb), 0.1) * (1024**3)
    return int(budget_bytes / BUCKET_CSV_TO_MEMORY_MULTIPLIER)


def check_bucket_memory_budget(bucket_path: Path, memory_budget_gb: float) -> None:
    allowed_bytes = max_bucket_csv_bytes(memory_budget_gb)
    size_bytes = bucket_path.stat().st_size
    if size_bytes <= allowed_bytes:
        return

    raise RuntimeError(
        f"{bucket_path} is {size_bytes / (1024**3):.2f} GiB, which may exceed "
        f"the {memory_budget_gb:.1f} GiB RAM budget while sorting/sessionizing. "
        "Rerun with a larger --num-buckets value, for example --num-buckets 1024."
    )


def iter_canonical_rees46_events(
    paths: Iterable[Path],
    chunksize: int,
    max_rows: Optional[int],
) -> Iterable[pd.DataFrame]:
    remaining = max_rows
    ingest_order = 0

    for path in paths:
        for chunk in pd.read_csv(path, usecols=REES46_USECOLS, chunksize=chunksize):
            chunk, remaining = _limit_chunk(chunk, remaining)
            if chunk.empty:
                continue

            out = pd.DataFrame(
                {
                    "source_dataset": SOURCE_DATASET,
                    "user_id": pd.to_numeric(chunk["user_id"], errors="coerce").astype("Int64"),
                    "event_ts": pd.to_datetime(chunk["event_time"], utc=True, errors="coerce"),
                    "event_type": chunk["event_type"].astype("string").str.lower(),
                    "product_id": pd.to_numeric(chunk["product_id"], errors="coerce").astype("Int64"),
                    "category_id": pd.to_numeric(chunk["category_id"], errors="coerce").astype("Int64"),
                    "category_code": chunk["category_code"].astype("string"),
                    "brand": chunk["brand"].astype("string"),
                    "price": pd.to_numeric(chunk["price"], errors="coerce"),
                    "native_session_id": chunk["user_session"].astype("string"),
                    "ingest_order": range(ingest_order, ingest_order + len(chunk)),
                }
            )
            ingest_order += len(chunk)

            out = out[out["event_type"].isin(["view", "cart", "purchase"])].copy()
            out = out.dropna(subset=["user_id", "event_ts", "product_id"])
            out["user_id"] = out["user_id"].astype("int64")
            out["product_id"] = out["product_id"].astype("int64")
            yield out[CANONICAL_COLUMNS]

            if remaining == 0:
                return


def user_bucket(user_id: object, num_buckets: int) -> int:
    encoded = str(user_id).encode("utf-8", errors="ignore")
    return zlib.crc32(encoded) % num_buckets


def write_user_buckets(
    chunks: Iterable[pd.DataFrame],
    bucket_dir: Path,
    num_buckets: int,
    progress_every: int,
) -> int:
    bucket_dir.mkdir(parents=True, exist_ok=True)
    wrote_header: set[int] = set()
    total_rows = 0
    started_at = time.monotonic()

    for chunk_index, chunk in enumerate(chunks, start=1):
        if chunk.empty:
            continue

        chunk = chunk.copy()
        chunk["_bucket"] = chunk["user_id"].map(lambda value: user_bucket(value, num_buckets))
        for bucket_id, bucket_chunk in chunk.groupby("_bucket", sort=False):
            bucket_int = int(bucket_id)
            path = bucket_dir / f"rees46_events_bucket_{bucket_int:04d}.csv"
            bucket_chunk[CANONICAL_COLUMNS].to_csv(
                path,
                mode="a",
                index=False,
                header=bucket_int not in wrote_header,
            )
            wrote_header.add(bucket_int)
            total_rows += len(bucket_chunk)

        if progress_every > 0 and chunk_index % progress_every == 0:
            elapsed = time.monotonic() - started_at
            print(
                "Bucket progress: "
                f"chunks={chunk_index:,}, events={total_rows:,}, "
                f"active_buckets={len(wrote_header):,}/{num_buckets:,}, "
                f"rss={current_rss_mb():,.0f} MB, elapsed={elapsed:,.1f}s",
                flush=True,
            )

    elapsed = time.monotonic() - started_at
    print(
        "Bucket progress: "
        f"done chunks={chunk_index if 'chunk_index' in locals() else 0:,}, "
        f"events={total_rows:,}, active_buckets={len(wrote_header):,}/{num_buckets:,}, "
        f"rss={current_rss_mb():,.0f} MB, elapsed={elapsed:,.1f}s",
        flush=True,
    )
    return total_rows


def sessionize_bucket(
    bucket_path: Path,
    inactivity_seconds: float,
    memory_budget_gb: float,
) -> tuple[pd.DataFrame, int, int]:
    check_bucket_memory_budget(bucket_path, memory_budget_gb)
    events = pd.read_csv(
        bucket_path,
        dtype={
            "source_dataset": "string",
            "user_id": "int64",
            "event_type": "string",
            "product_id": "int64",
            "category_id": "Int64",
            "category_code": "string",
            "brand": "string",
            "price": "float64",
            "native_session_id": "string",
            "ingest_order": "int64",
        },
    )
    if events.empty:
        return pd.DataFrame(columns=SESSIONIZED_EVENT_COLUMNS), 0, 0

    events["event_ts"] = pd.to_datetime(events["event_ts"], utc=True, errors="coerce")
    events = events.dropna(subset=["user_id", "event_ts", "product_id"])
    events = events.sort_values(["user_id", "event_ts", "ingest_order"], kind="mergesort").reset_index(drop=True)

    gaps = events.groupby("user_id", sort=False)["event_ts"].diff().dt.total_seconds()
    is_new_session = gaps.isna() | (gaps > inactivity_seconds)
    events["session_number"] = is_new_session.groupby(events["user_id"], sort=False).cumsum().astype("int64")
    events["session_id"] = (
        SOURCE_DATASET
        + "_"
        + events["user_id"].astype("string")
        + "_s"
        + events["session_number"].astype("string")
    )
    events["event_index"] = events.groupby(["user_id", "session_number"], sort=False).cumcount()
    session_group = events.groupby(["user_id", "session_number"], sort=False)["event_ts"]
    events["session_start_ts"] = session_group.transform("min")
    events["session_end_ts"] = session_group.transform("max")
    events["session_duration_sec"] = (
        events["session_end_ts"] - events["session_start_ts"]
    ).dt.total_seconds()
    events["session_event_count"] = events.groupby(["user_id", "session_number"], sort=False)["event_ts"].transform(
        "size"
    )
    events["sec_since_last_event"] = (
        events.groupby(["user_id", "session_number"], sort=False)["event_ts"].diff().dt.total_seconds().fillna(0.0)
    )

    events = events.sort_values(["user_id", "session_number", "event_index"], kind="mergesort").reset_index(drop=True)
    session_count = events.groupby(["user_id", "session_number"], sort=False).ngroups
    return events[SESSIONIZED_EVENT_COLUMNS], len(events), int(session_count)


def sessionize_buckets(
    bucket_dir: Path,
    output_path: Path,
    inactivity_seconds: float,
    progress_every: int,
    memory_budget_gb: float,
) -> tuple[int, int]:
    total_events = 0
    total_sessions = 0
    bucket_paths = sorted(bucket_dir.glob("rees46_events_bucket_*.csv"))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer: Optional[pq.ParquetWriter] = None
    started_at = time.monotonic()

    try:
        for bucket_index, bucket_path in enumerate(bucket_paths, start=1):
            sessionized_events, event_count, session_count = sessionize_bucket(
                bucket_path=bucket_path,
                inactivity_seconds=inactivity_seconds,
                memory_budget_gb=memory_budget_gb,
            )
            if not sessionized_events.empty:
                table = pa.Table.from_pandas(sessionized_events, preserve_index=False)
                if writer is None:
                    writer = pq.ParquetWriter(output_path, table.schema, compression="zstd")
                writer.write_table(table)
            total_events += event_count
            total_sessions += session_count
            if progress_every > 0 and bucket_index % progress_every == 0:
                elapsed = time.monotonic() - started_at
                print(
                    "Sessionize progress: "
                    f"buckets={bucket_index:,}/{len(bucket_paths):,}, "
                    f"events={total_events:,}, sessions={total_sessions:,}, "
                    f"last_bucket={bucket_path.name}, rss={current_rss_mb():,.0f} MB, "
                    f"elapsed={elapsed:,.1f}s",
                    flush=True,
                )
    finally:
        if writer is not None:
            writer.close()

    elapsed = time.monotonic() - started_at
    print(
        "Sessionize progress: "
        f"done buckets={len(bucket_paths):,}/{len(bucket_paths):,}, "
        f"events={total_events:,}, sessions={total_sessions:,}, "
        f"rss={current_rss_mb():,.0f} MB, elapsed={elapsed:,.1f}s",
        flush=True,
    )
    return total_events, total_sessions


def prepare_outputs(output_path: Path, bucket_dir: Path, overwrite: bool) -> None:
    if output_path.exists():
        if not overwrite:
            raise FileExistsError(f"{output_path} already exists; pass --overwrite to replace it")
        output_path.unlink()

    if bucket_dir.exists():
        if not overwrite:
            raise FileExistsError(f"{bucket_dir} already exists; pass --overwrite to replace it")
        shutil.rmtree(bucket_dir)


def main() -> None:
    args = parse_args()
    inactivity_seconds = float(args.inactivity_minutes) * 60.0
    progress_every = max(int(args.progress_every), 0)
    memory_budget_gb = max(float(args.memory_budget_gb), 0.1)
    num_buckets = max(int(args.num_buckets), 1)
    paths = discover_rees46_files(args.input_dir)
    prepare_outputs(args.output, args.bucket_dir, args.overwrite)

    print("Sessionization rule: new session after > %.0f seconds of user inactivity." % inactivity_seconds)
    print(
        "Memory guard: "
        f"budget={memory_budget_gb:.1f} GiB, num_buckets={num_buckets:,}, "
        f"chunksize={max(int(args.chunksize), 1):,}, "
        f"max_bucket_csv={max_bucket_csv_bytes(memory_budget_gb) / (1024**3):.2f} GiB, "
        f"pid={os.getpid()}",
        flush=True,
    )
    print("Input files:")
    for path in paths:
        print(f"  - {path}")

    chunks = iter_canonical_rees46_events(
        paths=paths,
        chunksize=max(int(args.chunksize), 1),
        max_rows=args.max_rows,
    )
    loaded_events = write_user_buckets(
        chunks=chunks,
        bucket_dir=args.bucket_dir,
        num_buckets=num_buckets,
        progress_every=progress_every,
    )
    print(f"Canonical events bucketed: {loaded_events:,}")

    sessionized_events, sessions = sessionize_buckets(
        bucket_dir=args.bucket_dir,
        output_path=args.output,
        inactivity_seconds=inactivity_seconds,
        progress_every=progress_every,
        memory_budget_gb=memory_budget_gb,
    )
    print(f"Sessionized events written: {sessionized_events:,}")
    print(f"Sessions written: {sessions:,}")
    print(f"Output: {args.output}")


if __name__ == "__main__":
    main()
