#!/usr/bin/env python3
"""Train and export the cross-category purchase LightGBM edge candidate."""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import platform
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

os.environ.setdefault("MPLCONFIGDIR", str(Path(os.environ.get("TMPDIR", "/tmp")) / "matplotlib-cache"))

try:
    from build_cross_category_journey_table import FEATURE_COLUMNS, ID_COLUMNS, LABEL_COLUMNS
except ImportError:  # pragma: no cover - supports package-style execution.
    from training.build_cross_category_journey_table import FEATURE_COLUMNS, ID_COLUMNS, LABEL_COLUMNS


DEFAULT_INPUT = Path("training/cross_category_journey_training_table.parquet")
DEFAULT_OUTPUT_DIR = Path("training/artifacts/cross_category/purchase_propensity")
DEFAULT_LABEL = "label_purchase_target_sku"
EVENT_FLAG_COLUMNS = ["is_view_event", "is_cart_event"]
MODEL_FEATURE_COLUMNS = list(FEATURE_COLUMNS) + EVENT_FLAG_COLUMNS
DEFAULT_MEMORY_LIMIT_GB = 8.0
DEFAULT_MAX_TRAINING_ROWS = 0
DEFAULT_EVAL_ROWS = 1_000_000
DEFAULT_BATCH_ROWS = 250_000
DEFAULT_BATCH_ROUNDS = 15
TIMESTAMP_COLUMNS = {
    "scoring_ts",
    "journey_start_ts",
    "journey_expires_ts",
    "label_observation_end_ts",
}
LEAKAGE_COLUMNS = set(ID_COLUMNS) | set(LABEL_COLUMNS) | TIMESTAMP_COLUMNS | {"event_type"}
EDGE_SIZE_PREFERENCE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class SplitMasks:
    train: Any
    validation: Any
    test: Any
    train_end: Any
    validation_end: Any


@dataclass(frozen=True)
class TrainedModel:
    name: str
    booster: Any
    params: Dict[str, Any]
    num_boost_round: int
    elapsed_sec: float


def _json_default(value: Any) -> Any:
    try:
        import numpy as np
        import pandas as pd
    except Exception:  # pragma: no cover - only used during partial import failures.
        np = None
        pd = None

    if pd is not None and isinstance(value, pd.Timestamp):
        return value.isoformat()
    if np is not None:
        if isinstance(value, np.integer):
            return int(value)
        if isinstance(value, np.floating):
            if math.isfinite(float(value)):
                return float(value)
            return None
        if isinstance(value, np.ndarray):
            return value.tolist()
        if isinstance(value, np.bool_):
            return bool(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _write_json(path: Path, payload: Mapping[str, Any] | Sequence[Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n", encoding="utf-8")


def _load_required_modules() -> Dict[str, Any]:
    modules: Dict[str, Any] = {}
    missing: List[str] = []
    for import_name, package_name in [
        ("numpy", "numpy"),
        ("pandas", "pandas"),
        ("lightgbm", "lightgbm"),
        ("sklearn.metrics", "scikit-learn"),
    ]:
        try:
            modules[import_name] = __import__(import_name, fromlist=["*"])
        except ImportError:
            missing.append(package_name)
    if missing:
        packages = ", ".join(sorted(set(missing)))
        raise RuntimeError(
            "Missing training dependencies: "
            f"{packages}. Create the env with `conda env create -f training/environment.telemetry-train-cu.yml` "
            "or install the packages into the active Python environment."
        )
    return modules


def _package_versions(packages: Iterable[str]) -> Dict[str, Optional[str]]:
    versions: Dict[str, Optional[str]] = {}
    for package in packages:
        try:
            versions[package] = metadata.version(package)
        except metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def _run_command(command: Sequence[str]) -> Dict[str, Any]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)
    except FileNotFoundError:
        return {"ok": False, "command": list(command), "returncode": None, "stdout": "", "stderr": "not found"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "command": list(command), "returncode": None, "stdout": "", "stderr": "timed out"}
    return {
        "ok": result.returncode == 0,
        "command": list(command),
        "returncode": result.returncode,
        "stdout": result.stdout.strip(),
        "stderr": result.stderr.strip(),
    }


def apply_process_memory_limit(memory_limit_gb: float, actual_device: str) -> Dict[str, Any]:
    """Apply a best-effort process RAM ceiling before large training allocations."""

    requested_gb = float(memory_limit_gb)
    limit_info: Dict[str, Any] = {
        "requested_gb": requested_gb,
        "actual_device": actual_device,
        "applied": False,
        "limit_bytes": None,
        "mechanism": None,
        "error": None,
    }
    if requested_gb <= 0:
        limit_info["error"] = "disabled"
        return limit_info

    try:
        import resource
    except ImportError as exc:  # pragma: no cover - only relevant on non-Unix platforms.
        limit_info["error"] = f"resource module unavailable: {exc}"
        return limit_info

    limit_bytes = int(requested_gb * (1024**3))
    limit_resource = resource.RLIMIT_DATA if actual_device == "cuda" else resource.RLIMIT_AS
    limit_name = "resource.RLIMIT_DATA" if actual_device == "cuda" else "resource.RLIMIT_AS"
    try:
        soft_limit, hard_limit = resource.getrlimit(limit_resource)
        if hard_limit != resource.RLIM_INFINITY:
            limit_bytes = min(limit_bytes, int(hard_limit))
        if soft_limit != resource.RLIM_INFINITY:
            limit_bytes = min(limit_bytes, int(soft_limit))
        resource.setrlimit(limit_resource, (limit_bytes, hard_limit))
    except (OSError, ValueError) as exc:
        limit_info["error"] = str(exc)
        return limit_info

    limit_info.update(
        {
            "applied": True,
            "limit_bytes": limit_bytes,
            "mechanism": limit_name,
        }
    )
    return limit_info


def collect_environment_info(actual_device: Optional[str] = None) -> Dict[str, Any]:
    try:
        import lightgbm as lgb
    except Exception:
        lgb = None

    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "package_versions": _package_versions(
            [
                "numpy",
                "pandas",
                "pyarrow",
                "scikit-learn",
                "lightgbm",
                "onnx",
                "onnxmltools",
                "onnxruntime",
            ]
        ),
        "lightgbm_runtime_version": getattr(lgb, "__version__", None),
        "actual_training_device": actual_device,
        "nvidia_smi": _run_command(["nvidia-smi"]),
        "nvcc": _run_command(["nvcc", "--version"]),
    }


def assert_lightgbm_device(device: str, allow_cpu_fallback: bool) -> str:
    if device == "cpu":
        return "cpu"

    modules = _load_required_modules()
    np = modules["numpy"]
    lgb = modules["lightgbm"]

    x_probe = np.array([[0.0, 0.0], [0.2, 1.0], [1.0, 0.0], [1.2, 1.0]], dtype=np.float32)
    y_probe = np.array([0, 0, 1, 1], dtype=np.int32)
    train_set = lgb.Dataset(x_probe, label=y_probe, free_raw_data=False)
    params = {
        "objective": "binary",
        "metric": "binary_logloss",
        "device_type": "cuda",
        "learning_rate": 0.1,
        "num_leaves": 3,
        "min_data_in_leaf": 1,
        "verbosity": -1,
        "seed": 17,
    }
    try:
        lgb.train(params, train_set, num_boost_round=2)
    except Exception as exc:
        if allow_cpu_fallback:
            print(f"LightGBM CUDA probe failed; falling back to CPU because --allow-cpu-fallback was set: {exc}")
            return "cpu"
        raise RuntimeError(
            "LightGBM CUDA probe failed. Repair the NVIDIA driver/CUDA toolkit and use a CUDA-enabled "
            "LightGBM build, or rerun with `--device cpu --allow-cpu-fallback` for an explicit CPU run."
        ) from exc
    return "cuda"


def validate_feature_contract(input_columns: Sequence[str], label: str) -> List[str]:
    missing = [column for column in FEATURE_COLUMNS if column not in input_columns]
    required_non_features = ["scoring_ts", "event_type", label]
    missing.extend(column for column in required_non_features if column not in input_columns)
    if label == DEFAULT_LABEL and "purchase_label_observed" not in input_columns:
        missing.append("purchase_label_observed")
    if missing:
        raise RuntimeError(f"Input table is missing required columns: {sorted(set(missing))}")

    leaked = sorted(set(MODEL_FEATURE_COLUMNS) & LEAKAGE_COLUMNS)
    if leaked:
        raise RuntimeError(f"Feature contract includes leakage/ID columns: {leaked}")
    return list(MODEL_FEATURE_COLUMNS)


def _training_read_columns(input_columns: Sequence[str], label: str) -> Tuple[List[str], List[str]]:
    feature_cols = validate_feature_contract(input_columns, label)
    read_column_set = set(FEATURE_COLUMNS) | {"event_type", "scoring_ts", label}
    if "purchase_label_observed" in input_columns:
        read_column_set.add("purchase_label_observed")
    return feature_cols, sorted(read_column_set)


def _prepare_loaded_frame(df: Any) -> Any:
    import pandas as pd

    event_type = df["event_type"].astype("string").str.lower()
    df["is_view_event"] = (event_type == "view").astype("float32")
    df["is_cart_event"] = (event_type == "cart").astype("float32")
    df = df.drop(columns=["event_type"])
    df["scoring_ts"] = pd.to_datetime(df["scoring_ts"], utc=True)
    return df


def _read_bounded_parquet_frame(input_path: Path, parquet_file: Any, read_columns: Sequence[str], max_rows: int):
    import pandas as pd

    target_rows = int(max_rows)
    if target_rows <= 0 or parquet_file.metadata.num_rows <= target_rows:
        return pd.read_parquet(input_path, columns=list(read_columns)), {
            "load_policy": "full",
            "loaded_rows": int(parquet_file.metadata.num_rows),
            "max_training_rows": None,
            "row_group_quota": None,
        }

    row_group_count = max(int(parquet_file.num_row_groups), 1)
    row_group_quota = max(int(math.ceil(target_rows / row_group_count)), 1)
    frames = []
    loaded_rows = 0
    for row_group_idx in range(row_group_count):
        remaining = target_rows - loaded_rows
        if remaining <= 0:
            break
        row_group = parquet_file.read_row_group(row_group_idx, columns=list(read_columns)).to_pandas()
        if len(row_group) > row_group_quota:
            row_group = row_group.iloc[: min(row_group_quota, remaining), :].copy()
        elif len(row_group) > remaining:
            row_group = row_group.iloc[:remaining, :].copy()
        loaded_rows += int(len(row_group))
        frames.append(row_group)
    if not frames:
        raise RuntimeError("No rows were loaded from the training parquet.")
    return pd.concat(frames, ignore_index=True), {
        "load_policy": "bounded_row_group_sample",
        "loaded_rows": loaded_rows,
        "max_training_rows": target_rows,
        "row_group_quota": row_group_quota,
    }


def load_training_frame(input_path: Path, label: str, max_training_rows: int):
    import pyarrow.parquet as pq

    parquet_file = pq.ParquetFile(input_path)
    input_columns = parquet_file.schema.names
    feature_cols, read_columns = _training_read_columns(input_columns, label)
    df, load_info = _read_bounded_parquet_frame(input_path, parquet_file, read_columns, max_training_rows)
    df = _prepare_loaded_frame(df)
    parquet_info = {"num_rows": parquet_file.metadata.num_rows, "num_columns": len(input_columns)}
    parquet_info.update(load_info)
    return df, feature_cols, parquet_info


def load_full_split_boundaries(input_path: Path, label: str) -> Tuple[Any, Any, Dict[str, Any]]:
    import pandas as pd
    import pyarrow.parquet as pq

    parquet_file = pq.ParquetFile(input_path)
    input_columns = parquet_file.schema.names
    validate_feature_contract(input_columns, label)
    columns = ["scoring_ts"]
    if label == DEFAULT_LABEL and "purchase_label_observed" in input_columns:
        columns.append("purchase_label_observed")
    df = pd.read_parquet(input_path, columns=columns)
    before_rows = int(len(df))
    if label == DEFAULT_LABEL and "purchase_label_observed" in df.columns:
        df = df.loc[df["purchase_label_observed"].astype("int8") == 1, ["scoring_ts"]].copy()
    df["scoring_ts"] = pd.to_datetime(df["scoring_ts"], utc=True)
    train_end, validation_end = _chronological_boundaries(df["scoring_ts"])
    return train_end, validation_end, {
        "boundary_policy": "full_timestamp_scan",
        "boundary_rows_before_filter": before_rows,
        "boundary_rows_after_filter": int(len(df)),
    }


def iter_training_batches(
    input_path: Path,
    label: str,
    read_columns: Sequence[str],
    train_end: Any,
    batch_rows: int,
    max_training_rows: int,
):
    import pandas as pd
    import pyarrow.parquet as pq

    parquet_file = pq.ParquetFile(input_path)
    frames = []
    buffered_rows = 0
    emitted_rows = 0
    batch_idx = 0
    target_rows = int(max_training_rows)
    for row_group_idx in range(parquet_file.num_row_groups):
        if target_rows > 0 and emitted_rows >= target_rows:
            break
        row_group = parquet_file.read_row_group(row_group_idx, columns=list(read_columns)).to_pandas()
        row_group = _prepare_loaded_frame(row_group)
        if label == DEFAULT_LABEL and "purchase_label_observed" in row_group.columns:
            row_group = row_group.loc[row_group["purchase_label_observed"].astype("int8") == 1, :].copy()
        if row_group.empty:
            continue
        row_group = row_group.loc[row_group["scoring_ts"] <= train_end, :].copy()
        if row_group.empty:
            continue
        if target_rows > 0:
            remaining = target_rows - emitted_rows - buffered_rows
            if remaining <= 0:
                break
            if len(row_group) > remaining:
                row_group = row_group.iloc[:remaining, :].copy()
        buffered_rows += int(len(row_group))
        frames.append(row_group)
        if buffered_rows < batch_rows:
            continue
        batch_idx += 1
        batch = pd.concat(frames, ignore_index=True)
        emitted_rows += int(len(batch))
        yield batch_idx, batch
        frames = []
        buffered_rows = 0
    if frames:
        batch_idx += 1
        batch = pd.concat(frames, ignore_index=True)
        yield batch_idx, batch


def filter_label_rows(df: Any, label: str) -> Tuple[Any, Dict[str, Any]]:
    before_rows = int(len(df))
    filtered = df
    filter_info: Dict[str, Any] = {
        "before_rows": before_rows,
        "after_rows": before_rows,
        "filter": "none",
    }
    if label == DEFAULT_LABEL and "purchase_label_observed" in df.columns:
        filtered = df.loc[df["purchase_label_observed"].astype("int8") == 1].copy()
        filter_info = {
            "before_rows": before_rows,
            "after_rows": int(len(filtered)),
            "filter": "purchase_label_observed == 1",
            "dropped_rows": before_rows - int(len(filtered)),
        }
    if filtered.empty:
        raise RuntimeError("No rows remain after applying label observability filters.")
    return filtered, filter_info


def _chronological_boundaries(scoring_ts: Any) -> Tuple[Any, Any]:
    import numpy as np

    n_rows = int(len(scoring_ts))
    if n_rows < 10:
        raise RuntimeError(f"Need at least 10 rows for chronological train/validation/test splits; got {n_rows}.")
    sorted_ts = scoring_ts.sort_values(kind="mergesort").reset_index(drop=True)
    train_idx = max(int(np.floor(n_rows * 0.70)) - 1, 0)
    validation_idx = max(int(np.floor(n_rows * 0.85)) - 1, train_idx + 1)
    validation_idx = min(validation_idx, n_rows - 2)
    train_end = sorted_ts.iloc[train_idx]
    validation_end = sorted_ts.iloc[validation_idx]
    return train_end, validation_end


def build_split_masks(df: Any, train_end: Any, validation_end: Any) -> SplitMasks:
    train_mask = df["scoring_ts"] <= train_end
    validation_mask = (df["scoring_ts"] > train_end) & (df["scoring_ts"] <= validation_end)
    test_mask = df["scoring_ts"] > validation_end
    if int(train_mask.sum()) == 0 or int(validation_mask.sum()) == 0 or int(test_mask.sum()) == 0:
        raise RuntimeError(
            "Chronological split produced an empty partition. Check scoring_ts coverage and duplicate boundaries."
        )
    return SplitMasks(
        train=train_mask,
        validation=validation_mask,
        test=test_mask,
        train_end=train_end,
        validation_end=validation_end,
    )


def build_chronological_splits(df: Any) -> SplitMasks:
    train_end, validation_end = _chronological_boundaries(df["scoring_ts"])
    return build_split_masks(df, train_end, validation_end)


def build_feature_matrix(df: Any, feature_cols: Sequence[str], train_mask: Any) -> Tuple[Any, Dict[str, float]]:
    import numpy as np
    import pandas as pd

    features = df.loc[:, feature_cols].apply(pd.to_numeric, errors="coerce")
    features = features.replace([np.inf, -np.inf], np.nan)
    defaults_series = features.loc[train_mask, :].median(axis=0, skipna=True)
    defaults_series = defaults_series.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    features = features.fillna(defaults_series).astype("float32")
    defaults = {column: float(defaults_series[column]) for column in feature_cols}
    if not np.isfinite(features.to_numpy(dtype=np.float32, copy=False)).all():
        raise RuntimeError("Feature matrix contains non-finite values after default filling.")
    return features, defaults


def build_feature_matrix_with_defaults(df: Any, feature_cols: Sequence[str], defaults: Mapping[str, float]) -> Any:
    import numpy as np
    import pandas as pd

    features = df.loc[:, feature_cols].apply(pd.to_numeric, errors="coerce")
    features = features.replace([np.inf, -np.inf], np.nan)
    defaults_series = pd.Series({column: float(defaults.get(column, 0.0)) for column in feature_cols})
    features = features.fillna(defaults_series).astype("float32")
    if not np.isfinite(features.to_numpy(dtype=np.float32, copy=False)).all():
        raise RuntimeError("Feature matrix contains non-finite values after default filling.")
    return features


def build_sample_weights(df: Any, row_policy: str, sample_view_stride: int):
    import numpy as np

    weights = np.ones(len(df), dtype=np.float32)
    if row_policy == "sampled":
        view_mask = df["is_view_event"].to_numpy(dtype=np.float32) == 1.0
        cart_mask = df["is_cart_event"].to_numpy(dtype=np.float32) == 1.0
        weights[view_mask] = float(sample_view_stride)
        weights[cart_mask] = 1.0
    return weights


def _safe_metric(callable_obj: Any, *args: Any, **kwargs: Any) -> Optional[float]:
    try:
        value = float(callable_obj(*args, **kwargs))
    except Exception:
        return None
    if not math.isfinite(value):
        return None
    return value


def _weighted_positive_rate(y_true: Any, weights: Optional[Any] = None) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    if y.size == 0:
        return None
    if weights is None:
        return float(np.mean(y))
    w = np.asarray(weights, dtype=np.float64)
    total = float(np.sum(w))
    if total <= 0:
        return None
    return float(np.sum(y * w) / total)


def _lift_at_fraction(y_true: Any, y_score: Any, fraction: float, weights: Optional[Any] = None) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    score = np.asarray(y_score, dtype=np.float64)
    if y.size == 0:
        return None
    order = np.argsort(-score, kind="mergesort")
    top_n = max(int(math.ceil(y.size * fraction)), 1)
    baseline = _weighted_positive_rate(y, weights)
    if baseline is None or baseline <= 0:
        return None
    if weights is None:
        top_rate = float(np.mean(y[order[:top_n]]))
    else:
        w = np.asarray(weights, dtype=np.float64)
        top_idx = order[:top_n]
        top_weight = float(np.sum(w[top_idx]))
        if top_weight <= 0:
            return None
        top_rate = float(np.sum(y[top_idx] * w[top_idx]) / top_weight)
    return top_rate / baseline


def _expected_calibration_error(
    y_true: Any,
    y_score: Any,
    weights: Optional[Any] = None,
    bins: int = 10,
) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    score = np.asarray(y_score, dtype=np.float64)
    if y.size == 0:
        return None
    if weights is None:
        w = np.ones_like(y, dtype=np.float64)
    else:
        w = np.asarray(weights, dtype=np.float64)
    total_weight = float(np.sum(w))
    if total_weight <= 0:
        return None
    ece = 0.0
    edges = np.linspace(0.0, 1.0, bins + 1)
    for idx in range(bins):
        lo = edges[idx]
        hi = edges[idx + 1]
        if idx == bins - 1:
            mask = (score >= lo) & (score <= hi)
        else:
            mask = (score >= lo) & (score < hi)
        if not np.any(mask):
            continue
        bin_weight = float(np.sum(w[mask]))
        if bin_weight <= 0:
            continue
        confidence = float(np.sum(score[mask] * w[mask]) / bin_weight)
        accuracy = float(np.sum(y[mask] * w[mask]) / bin_weight)
        ece += (bin_weight / total_weight) * abs(accuracy - confidence)
    return float(ece)


def evaluate_predictions(y_true: Any, y_score: Any, weights: Optional[Any] = None) -> Dict[str, Optional[float]]:
    import numpy as np
    from sklearn import metrics

    y = np.asarray(y_true, dtype=np.int32)
    score = np.clip(np.asarray(y_score, dtype=np.float64), 1e-7, 1.0 - 1e-7)
    sample_weight = None if weights is None else np.asarray(weights, dtype=np.float64)
    has_both_classes = np.unique(y).size == 2
    return {
        "row_count": int(y.size),
        "positive_count": int(np.sum(y)),
        "positive_rate": _weighted_positive_rate(y, sample_weight),
        "pr_auc": _safe_metric(metrics.average_precision_score, y, score, sample_weight=sample_weight),
        "roc_auc": _safe_metric(metrics.roc_auc_score, y, score, sample_weight=sample_weight)
        if has_both_classes
        else None,
        "log_loss": _safe_metric(metrics.log_loss, y, score, sample_weight=sample_weight, labels=[0, 1]),
        "brier_score": _safe_metric(metrics.brier_score_loss, y, score, sample_weight=sample_weight),
        "lift_at_1pct": _lift_at_fraction(y, score, 0.01, sample_weight),
        "lift_at_5pct": _lift_at_fraction(y, score, 0.05, sample_weight),
        "lift_at_10pct": _lift_at_fraction(y, score, 0.10, sample_weight),
        "expected_calibration_error_10_bin": _expected_calibration_error(y, score, sample_weight),
    }


def evaluate_segments(
    df: Any,
    y_true: Any,
    y_score: Any,
    weights: Any,
    partition_mask: Any,
) -> Dict[str, Dict[str, Optional[float]]]:
    import numpy as np

    index_mask = partition_mask.to_numpy()
    y = np.asarray(y_true)
    score = np.asarray(y_score)
    w = np.asarray(weights)
    segments: Dict[str, Any] = {
        "all": index_mask,
        "view_rows": index_mask & (df["is_view_event"].to_numpy(dtype=np.float32) == 1.0),
        "cart_rows": index_mask & (df["is_cart_event"].to_numpy(dtype=np.float32) == 1.0),
        "cold_journey_rows": index_mask & (df["journey_age_sec"].to_numpy(dtype=np.float32) == 0.0),
        "revisit_rows": index_mask & (df["sku_revisit_count"].to_numpy(dtype=np.float32) > 0.0),
    }
    output: Dict[str, Dict[str, Optional[float]]] = {}
    for name, mask in segments.items():
        if int(np.sum(mask)) == 0:
            output[name] = {"row_count": 0}
            continue
        output[name] = evaluate_predictions(y[mask], score[mask], w[mask])
    return output


def lightgbm_params(model_name: str, actual_device: str, seed: int, num_threads: int) -> Tuple[Dict[str, Any], int]:
    base: Dict[str, Any] = {
        "objective": "binary",
        "metric": ["binary_logloss", "auc", "average_precision"],
        "boosting_type": "gbdt",
        "learning_rate": 0.05,
        "min_data_in_leaf": 200,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 1,
        "verbosity": -1,
        "seed": seed,
        "feature_pre_filter": False,
        "device_type": actual_device,
    }
    if num_threads > 0:
        base["num_threads"] = num_threads
    if model_name == "unconstrained_reference":
        base.update({"num_leaves": 31, "max_depth": 6})
        return base, 1000
    if model_name == "constrained_edge_candidate":
        base.update({"num_leaves": 15, "max_depth": 4})
        return base, 200
    raise ValueError(f"Unknown model name: {model_name}")


def apply_lightgbm_overrides(params: Dict[str, Any], overrides: Mapping[str, Any]) -> Dict[str, Any]:
    updated = dict(params)
    for key, value in overrides.items():
        if value is not None:
            updated[key] = value
    return updated


def train_lightgbm_model(
    name: str,
    x_train: Any,
    y_train: Any,
    w_train: Any,
    x_validation: Any,
    y_validation: Any,
    w_validation: Any,
    actual_device: str,
    seed: int,
    num_threads: int,
    early_stopping_rounds: int,
    param_overrides: Optional[Mapping[str, Any]] = None,
) -> TrainedModel:
    import lightgbm as lgb

    params, rounds = lightgbm_params(name, actual_device, seed, num_threads)
    params = apply_lightgbm_overrides(params, param_overrides or {})
    train_set = lgb.Dataset(x_train, label=y_train, weight=w_train, free_raw_data=True)
    validation_set = lgb.Dataset(x_validation, label=y_validation, weight=w_validation, reference=train_set, free_raw_data=True)
    callbacks = [lgb.early_stopping(early_stopping_rounds, verbose=True), lgb.log_evaluation(period=50)]
    started_at = time.monotonic()
    booster = lgb.train(
        params,
        train_set,
        num_boost_round=rounds,
        valid_sets=[validation_set],
        valid_names=["validation"],
        callbacks=callbacks,
    )
    return TrainedModel(
        name=name,
        booster=booster,
        params=params,
        num_boost_round=rounds,
        elapsed_sec=time.monotonic() - started_at,
    )


def train_lightgbm_model_batched(
    name: str,
    input_path: Path,
    label: str,
    read_columns: Sequence[str],
    feature_cols: Sequence[str],
    feature_defaults: Mapping[str, float],
    train_end: Any,
    x_validation: Any,
    y_validation: Any,
    w_validation: Any,
    actual_device: str,
    seed: int,
    num_threads: int,
    param_overrides: Optional[Mapping[str, Any]],
    row_policy: str,
    sample_view_stride: int,
    batch_rows: int,
    max_training_rows: int,
    batch_rounds: int,
) -> Tuple[TrainedModel, Dict[str, Any]]:
    import lightgbm as lgb

    params, max_rounds = lightgbm_params(name, actual_device, seed, num_threads)
    params = apply_lightgbm_overrides(params, param_overrides or {})
    validation_set = lgb.Dataset(x_validation, label=y_validation, weight=w_validation, free_raw_data=False)
    booster = None
    total_rows = 0
    batches = 0
    rounds_trained = 0
    started_at = time.monotonic()
    for batch_idx, batch_df in iter_training_batches(
        input_path=input_path,
        label=label,
        read_columns=read_columns,
        train_end=train_end,
        batch_rows=batch_rows,
        max_training_rows=max_training_rows,
    ):
        remaining_rounds = max_rounds - rounds_trained
        if remaining_rounds <= 0:
            break
        x_batch = build_feature_matrix_with_defaults(batch_df, feature_cols, feature_defaults)
        y_batch = batch_df[label].astype("int8").to_numpy()
        w_batch = build_sample_weights(batch_df, row_policy, sample_view_stride)
        rounds_this_batch = max(1, min(int(batch_rounds), remaining_rounds))
        train_set = lgb.Dataset(x_batch, label=y_batch, weight=w_batch, free_raw_data=True)
        print(
            f"[{name}] batch {batch_idx}: rows={len(x_batch):,}, "
            f"rounds={rounds_this_batch}, total_rounds_after={rounds_trained + rounds_this_batch:,}"
        )
        booster = lgb.train(
            params,
            train_set,
            num_boost_round=rounds_this_batch,
            valid_sets=[validation_set],
            valid_names=["validation"],
            init_model=booster,
            keep_training_booster=True,
            callbacks=[lgb.log_evaluation(period=max(1, rounds_this_batch))],
        )
        total_rows += int(len(x_batch))
        batches += 1
        rounds_trained += rounds_this_batch
        del batch_df, x_batch, y_batch, w_batch, train_set
        gc.collect()
    if booster is None:
        raise RuntimeError(f"No training batches were available for {name}.")
    trained = TrainedModel(
        name=name,
        booster=booster,
        params=params,
        num_boost_round=max_rounds,
        elapsed_sec=time.monotonic() - started_at,
    )
    return trained, {
        "training_mode": "batched",
        "batch_rows": int(batch_rows),
        "batch_rounds": int(batch_rounds),
        "batches": batches,
        "rows_seen": total_rows,
        "rounds_trained": rounds_trained,
        "max_rounds": max_rounds,
        "note": "Batched LightGBM uses init_model continuation; it is memory-bounded but not identical to full-data training.",
    }


def _probabilities_from_booster(booster: Any, features: Any) -> Any:
    import numpy as np

    raw = booster.predict(features, num_iteration=booster.best_iteration or booster.current_iteration())
    return np.asarray(raw, dtype=np.float64)


def export_onnx_model(booster: Any, feature_count: int, output_path: Path) -> Dict[str, Any]:
    try:
        import onnx
        import onnxmltools
        from onnxmltools.convert.common.data_types import FloatTensorType
    except ImportError as exc:
        return {"ok": False, "path": str(output_path), "error": f"missing ONNX export dependency: {exc}"}

    initial_types = [("float_input", FloatTensorType([None, feature_count]))]
    try:
        try:
            onnx_model = onnxmltools.convert_lightgbm(
                booster,
                initial_types=initial_types,
                target_opset=15,
                zipmap=False,
            )
        except TypeError:
            onnx_model = onnxmltools.convert_lightgbm(
                booster,
                initial_types=initial_types,
                target_opset=15,
            )
        onnx.save_model(onnx_model, output_path)
    except Exception as exc:
        return {"ok": False, "path": str(output_path), "error": str(exc)}
    return {"ok": True, "path": str(output_path), "size_bytes": output_path.stat().st_size}


def _outputs_are_finite(outputs: Sequence[Any]) -> bool:
    import numpy as np

    def finite(value: Any) -> bool:
        if isinstance(value, np.ndarray):
            return bool(np.isfinite(value.astype(np.float64, copy=False)).all())
        if isinstance(value, Mapping):
            return finite(np.asarray(list(value.values()), dtype=np.float64))
        if isinstance(value, list):
            return all(finite(item) for item in value)
        try:
            return bool(np.isfinite(float(value)))
        except Exception:
            return True

    return all(finite(output) for output in outputs)


def validate_onnx_runtime(onnx_path: Path, representative_row: Any, default_row: Any) -> Dict[str, Any]:
    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError as exc:
        return {"ok": False, "error": f"missing ONNX Runtime dependency: {exc}"}

    if not onnx_path.exists():
        return {"ok": False, "error": "model.onnx was not created"}
    try:
        session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        input_name = session.get_inputs()[0].name
        representative_input = np.asarray(representative_row, dtype=np.float32).reshape(1, -1)
        default_input = np.asarray(default_row, dtype=np.float32).reshape(1, -1)
        representative_outputs = session.run(None, {input_name: representative_input})
        default_outputs = session.run(None, {input_name: default_input})
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": _outputs_are_finite(representative_outputs) and _outputs_are_finite(default_outputs),
        "input_name": input_name,
        "providers": session.get_providers(),
        "output_names": [output.name for output in session.get_outputs()],
        "representative_output_shapes": [
            list(output.shape) if hasattr(output, "shape") else None for output in representative_outputs
        ],
        "default_output_shapes": [list(output.shape) if hasattr(output, "shape") else None for output in default_outputs],
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT, help="Input journey training parquet.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output artifact directory.")
    parser.add_argument("--label", default=DEFAULT_LABEL, help="Label column to train.")
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda", help="Requested LightGBM training device.")
    parser.add_argument(
        "--allow-cpu-fallback",
        action="store_true",
        help="Permit an explicit CPU training run if CUDA is unavailable or --device cpu is used.",
    )
    parser.add_argument("--row-policy", choices=["sampled", "all"], default="sampled", help="Input row sampling policy.")
    parser.add_argument("--sample-view-stride", type=int, default=50, help="View-row sampling stride used upstream.")
    parser.add_argument("--seed", type=int, default=20260502, help="LightGBM random seed.")
    parser.add_argument("--num-threads", type=int, default=0, help="LightGBM thread count; 0 lets LightGBM decide.")
    parser.add_argument("--early-stopping-rounds", type=int, default=50, help="Early stopping rounds.")
    parser.add_argument("--learning-rate", type=float, default=None, help="Override LightGBM learning_rate.")
    parser.add_argument("--feature-fraction", type=float, default=None, help="Override LightGBM feature_fraction.")
    parser.add_argument("--bagging-fraction", type=float, default=None, help="Override LightGBM bagging_fraction.")
    parser.add_argument("--min-data-in-leaf", type=int, default=None, help="Override LightGBM min_data_in_leaf.")
    parser.add_argument(
        "--constrained-num-leaves",
        type=int,
        default=None,
        help="Override num_leaves for constrained_edge_candidate.",
    )
    parser.add_argument(
        "--constrained-max-depth",
        type=int,
        default=None,
        help="Override max_depth for constrained_edge_candidate.",
    )
    parser.add_argument(
        "--reference-num-leaves",
        type=int,
        default=None,
        help="Override num_leaves for unconstrained_reference.",
    )
    parser.add_argument(
        "--reference-max-depth",
        type=int,
        default=None,
        help="Override max_depth for unconstrained_reference.",
    )
    parser.add_argument(
        "--training-mode",
        choices=["batched", "sample"],
        default="batched",
        help="Training strategy. batched streams train rows; sample trains on one bounded in-memory sample.",
    )
    parser.add_argument(
        "--max-training-rows",
        type=int,
        default=DEFAULT_MAX_TRAINING_ROWS,
        help=(
            "Maximum train rows for batched mode, or sample rows for sample mode. "
            "Default 0 means all train rows in batched mode."
        ),
    )
    parser.add_argument(
        "--eval-rows",
        type=int,
        default=DEFAULT_EVAL_ROWS,
        help=(
            "Rows to load for split defaults, validation, test metrics, and ONNX smoke rows. "
            "Default is 1,000,000 for 8 GiB RAM runs."
        ),
    )
    parser.add_argument(
        "--batch-rows",
        type=int,
        default=DEFAULT_BATCH_ROWS,
        help="Target train rows per streamed LightGBM batch in batched mode.",
    )
    parser.add_argument(
        "--batch-rounds",
        type=int,
        default=DEFAULT_BATCH_ROUNDS,
        help=(
            "Boosting rounds to add per streamed batch, capped by each model's total round limit. "
            "Batched continuation is memory-bounded but not identical to full-data training."
        ),
    )
    parser.add_argument(
        "--memory-limit-gb",
        type=float,
        default=DEFAULT_MEMORY_LIMIT_GB,
        help=(
            "Best-effort max process memory for training in GiB. Default is 8 GiB for 16 GB hosts; "
            "use 0 to disable the OS-level limit."
        ),
    )
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.device == "cpu" and not args.allow_cpu_fallback:
        raise RuntimeError("CPU training requires `--allow-cpu-fallback` so device changes are explicit.")
    if args.sample_view_stride <= 0:
        raise RuntimeError("--sample-view-stride must be positive.")
    if args.max_training_rows < 0:
        raise RuntimeError("--max-training-rows must be non-negative.")
    if args.eval_rows <= 0:
        raise RuntimeError("--eval-rows must be positive.")
    if args.batch_rows <= 0:
        raise RuntimeError("--batch-rows must be positive.")
    if args.batch_rounds <= 0:
        raise RuntimeError("--batch-rounds must be positive.")
    if args.learning_rate is not None and args.learning_rate <= 0:
        raise RuntimeError("--learning-rate must be positive.")
    for fraction_name in ["feature_fraction", "bagging_fraction"]:
        value = getattr(args, fraction_name)
        if value is not None and not (0.0 < value <= 1.0):
            raise RuntimeError(f"--{fraction_name.replace('_', '-')} must be in (0, 1].")
    if args.min_data_in_leaf is not None and args.min_data_in_leaf <= 0:
        raise RuntimeError("--min-data-in-leaf must be positive.")
    for name in ["constrained_num_leaves", "reference_num_leaves"]:
        value = getattr(args, name)
        if value is not None and value <= 1:
            raise RuntimeError(f"--{name.replace('_', '-')} must be greater than 1.")
    for name in ["constrained_max_depth", "reference_max_depth"]:
        value = getattr(args, name)
        if value is not None and value <= 0:
            raise RuntimeError(f"--{name.replace('_', '-')} must be positive.")
    if not args.input.exists():
        raise RuntimeError(f"Input parquet does not exist: {args.input}")

    _load_required_modules()
    actual_device = assert_lightgbm_device(args.device, args.allow_cpu_fallback)
    memory_limit = max(float(args.memory_limit_gb), 0.0)
    memory_limit_info = apply_process_memory_limit(memory_limit, actual_device)
    if memory_limit_info["applied"]:
        print(
            "Process memory limit: "
            f"{memory_limit_info['limit_bytes'] / (1024**3):.2f} GiB via {memory_limit_info['mechanism']}"
        )
    elif memory_limit > 0:
        print(f"WARNING: could not apply process memory limit: {memory_limit_info['error']}", file=sys.stderr)
    args.output_dir.mkdir(parents=True, exist_ok=True)

    print(f"Loading evaluation/default sample: {args.input}")
    sample_rows = args.eval_rows if args.training_mode == "batched" else (args.max_training_rows or args.eval_rows)
    df, feature_cols, parquet_info = load_training_frame(args.input, args.label, sample_rows)
    print(
        "Evaluation/default rows loaded: "
        f"{parquet_info['loaded_rows']:,}/{parquet_info['num_rows']:,} "
        f"({parquet_info['load_policy']})"
    )
    if args.training_mode == "batched":
        train_end, validation_end, boundary_info = load_full_split_boundaries(args.input, args.label)
        parquet_info.update(boundary_info)
        print("Split boundaries computed from full timestamp scan.")
    else:
        train_end = None
        validation_end = None
    df, filter_info = filter_label_rows(df, args.label)
    splits = build_split_masks(df, train_end, validation_end) if train_end is not None else build_chronological_splits(df)
    print(
        "Chronological split boundaries: "
        f"train <= {splits.train_end.isoformat()}, validation <= {splits.validation_end.isoformat()}"
    )

    features, feature_defaults = build_feature_matrix(df, feature_cols, splits.train)
    labels = df[args.label].astype("int8").to_numpy()
    weights = build_sample_weights(df, args.row_policy, args.sample_view_stride)
    x_train = features.loc[splits.train, :]
    y_train = labels[splits.train.to_numpy()]
    w_train = weights[splits.train.to_numpy()]
    x_validation = features.loc[splits.validation, :]
    y_validation = labels[splits.validation.to_numpy()]
    w_validation = weights[splits.validation.to_numpy()]
    eval_columns = ["is_view_event", "is_cart_event", "journey_age_sec", "sku_revisit_count"]
    df_eval = df.loc[:, eval_columns].copy()
    del df
    gc.collect()

    print(
        "Rows after filters: "
        f"train={len(x_train):,}, validation={len(x_validation):,}, test={int(splits.test.sum()):,}; "
        f"weighted train positive rate={_weighted_positive_rate(y_train, w_train):.6f}"
    )

    training_details: Dict[str, Any] = {}
    shared_overrides = {
        "learning_rate": args.learning_rate,
        "feature_fraction": args.feature_fraction,
        "bagging_fraction": args.bagging_fraction,
        "min_data_in_leaf": args.min_data_in_leaf,
    }
    model_overrides = {
        "unconstrained_reference": {
            **shared_overrides,
            "num_leaves": args.reference_num_leaves,
            "max_depth": args.reference_max_depth,
        },
        "constrained_edge_candidate": {
            **shared_overrides,
            "num_leaves": args.constrained_num_leaves,
            "max_depth": args.constrained_max_depth,
        },
    }
    if args.training_mode == "batched":
        del x_train, y_train, w_train
        gc.collect()
        import pyarrow.parquet as pq

        parquet_file = pq.ParquetFile(args.input)
        _, read_columns = _training_read_columns(parquet_file.schema.names, args.label)
        trained_models = []
        for model_name in ["unconstrained_reference", "constrained_edge_candidate"]:
            model, detail = train_lightgbm_model_batched(
                model_name,
                args.input,
                args.label,
                read_columns,
                feature_cols,
                feature_defaults,
                splits.train_end,
                x_validation,
                y_validation,
                w_validation,
                actual_device,
                args.seed,
                args.num_threads,
                model_overrides[model_name],
                args.row_policy,
                args.sample_view_stride,
                args.batch_rows,
                args.max_training_rows,
                args.batch_rounds,
            )
            trained_models.append(model)
            training_details[model_name] = detail
    else:
        trained_models = [
            train_lightgbm_model(
                "unconstrained_reference",
                x_train,
                y_train,
                w_train,
                x_validation,
                y_validation,
                w_validation,
                actual_device,
                args.seed,
                args.num_threads,
                args.early_stopping_rounds,
                model_overrides["unconstrained_reference"],
            ),
            train_lightgbm_model(
                "constrained_edge_candidate",
                x_train,
                y_train,
                w_train,
                x_validation,
                y_validation,
                w_validation,
                actual_device,
                args.seed,
                args.num_threads,
                args.early_stopping_rounds,
                model_overrides["constrained_edge_candidate"],
            ),
        ]
        training_details = {
            model.name: {
                "training_mode": "sample",
                "rows_seen": int(len(x_train)),
                "note": "Sample mode trains on one bounded in-memory training matrix.",
            }
            for model in trained_models
        }

    metrics_payload: Dict[str, Any] = {
        "label": args.label,
        "training_mode": args.training_mode,
        "row_policy": args.row_policy,
        "sample_view_stride": args.sample_view_stride,
        "memory_limit": memory_limit_info,
        "training_details": training_details,
        "lightgbm_overrides": model_overrides,
        "label_filter": filter_info,
        "splits": {
            "train_end": splits.train_end,
            "validation_end": splits.validation_end,
            "row_counts": {
                "train": int(splits.train.sum()),
                "validation": int(splits.validation.sum()),
                "test": int(splits.test.sum()),
            },
        },
        "models": {},
    }
    for model in trained_models:
        model_scores = _probabilities_from_booster(model.booster, features)
        partition_metrics: Dict[str, Any] = {}
        for partition_name, mask in [
            ("train", splits.train),
            ("validation", splits.validation),
            ("test", splits.test),
        ]:
            partition_metrics[partition_name] = evaluate_segments(
                df_eval,
                labels,
                model_scores,
                weights,
                mask,
            )
        metrics_payload["models"][model.name] = {
            "best_iteration": model.booster.best_iteration,
            "current_iteration": model.booster.current_iteration(),
            "elapsed_sec": model.elapsed_sec,
            "params": model.params,
            "num_boost_round_limit": model.num_boost_round,
            "metrics": partition_metrics,
        }

    constrained = next(model for model in trained_models if model.name == "constrained_edge_candidate")
    lightgbm_path = args.output_dir / "model.lightgbm.txt"
    constrained.booster.save_model(lightgbm_path)

    _write_json(args.output_dir / "feature_cols.json", list(feature_cols))
    _write_json(args.output_dir / "feature_defaults.json", feature_defaults)

    onnx_path = args.output_dir / "model.onnx"
    onnx_export = export_onnx_model(constrained.booster, len(feature_cols), onnx_path)
    representative_row = features.loc[splits.test, :].iloc[0].to_numpy(dtype="float32")
    default_row = [feature_defaults[column] for column in feature_cols]
    onnx_validation = validate_onnx_runtime(onnx_path, representative_row, default_row) if onnx_export["ok"] else {
        "ok": False,
        "error": "ONNX export failed; runtime validation skipped.",
    }

    artifact_sizes = {
        "model.lightgbm.txt": lightgbm_path.stat().st_size,
        "model.onnx": onnx_path.stat().st_size if onnx_path.exists() else None,
    }
    metrics_payload["onnx_export"] = onnx_export
    metrics_payload["onnx_runtime_validation"] = onnx_validation
    metrics_payload["artifact_sizes"] = artifact_sizes
    _write_json(args.output_dir / "metrics.json", metrics_payload)

    metadata = {
        "training_table_path": str(args.input),
        "parquet_info": parquet_info,
        "label_name": args.label,
        "training_mode": args.training_mode,
        "row_policy": args.row_policy,
        "sample_view_stride": args.sample_view_stride,
        "memory_limit": memory_limit_info,
        "training_details": training_details,
        "lightgbm_overrides": model_overrides,
        "split_boundaries": {
            "train_end": splits.train_end,
            "validation_end": splits.validation_end,
        },
        "feature_contract": {
            "source": "training/build_cross_category_journey_table.py::FEATURE_COLUMNS + event flags",
            "feature_count": len(feature_cols),
        },
        "model_family": "LightGBM binary classifier",
        "lightgbm_params": {model.name: model.params for model in trained_models},
        "actual_training_device": actual_device,
        "metrics": metrics_payload["models"],
        "artifact_size_bytes": artifact_sizes,
        "edge_size_preference_bytes": EDGE_SIZE_PREFERENCE_BYTES,
        "edge_size_preference_met": (
            artifact_sizes["model.onnx"] is not None and artifact_sizes["model.onnx"] <= EDGE_SIZE_PREFERENCE_BYTES
        ),
        "calibration_status": "raw LightGBM probabilities checked with 10-bin ECE; no post-hoc calibration exported",
        "onnx_export": onnx_export,
        "onnx_runtime_validation": onnx_validation,
        "shippable": bool(onnx_export["ok"] and onnx_validation["ok"]),
        "environment": collect_environment_info(actual_device),
    }
    _write_json(args.output_dir / "model_metadata.json", metadata)

    print(f"Wrote artifact bundle to {args.output_dir}")
    print(f"ONNX export ok={onnx_export['ok']}; runtime validation ok={onnx_validation['ok']}")
    print(f"Shippable={metadata['shippable']}; model.onnx bytes={artifact_sizes['model.onnx']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
