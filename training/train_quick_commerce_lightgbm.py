#!/usr/bin/env python3
"""Train and export quick-commerce LightGBM edge models."""

from __future__ import annotations

import argparse
import gc
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

os.environ.setdefault("MPLCONFIGDIR", str(Path(os.environ.get("TMPDIR", "/tmp")) / "matplotlib-cache"))

try:
    from build_quick_commerce_session_table import FEATURE_COLUMNS, ID_COLUMNS, LABEL_COLUMNS
except ImportError:  # pragma: no cover - supports package-style execution.
    from training.build_quick_commerce_session_table import FEATURE_COLUMNS, ID_COLUMNS, LABEL_COLUMNS


DEFAULT_INPUT = Path("training/quick_commerce_training_table.parquet")
INSTACART_VPS_INPUT = Path("training/quick_commerce_instacart/quick_commerce_instacart_training_table.parquet")
DEFAULT_OUTPUT_DIR = Path("web/quick-commerce/assets/models")
DEFAULT_SEED = 20260504
EVENT_FLAG_COLUMNS = ["is_search_event", "is_product_view_event", "is_cart_event"]
MODEL_FEATURE_COLUMNS = list(FEATURE_COLUMNS) + EVENT_FLAG_COLUMNS
TARGETS: Dict[str, Dict[str, Any]] = {
    "purchase_propensity": {
        "label": "label_purchase_next",
        "aliases": ["label_cart_purchase_propensity"],
        "description": "Probability that this quick-commerce session will still reach purchase.",
    },
    "purchase_25pct_more": {
        "label": "label_purchase_25pct_more",
        "aliases": [],
        "description": "Probability that final purchased cart value is at least 25% above current cart value.",
    },
}
TIMESTAMP_COLUMNS = {"scoring_ts"}
LEAKAGE_COLUMNS = set(ID_COLUMNS) | set(LABEL_COLUMNS) | TIMESTAMP_COLUMNS | {"event_type"}
EDGE_SIZE_PREFERENCE_BYTES = 2 * 1024 * 1024
HARDWARE_PROFILES = ("local4060", "vps4090", "vpscpu25")


@dataclass(frozen=True)
class SplitMasks:
    train: Any
    validation: Any
    test: Any
    train_session_count: int
    validation_session_count: int
    test_session_count: int
    train_end: Any
    validation_end: Any


@dataclass(frozen=True)
class TrainedTarget:
    target: str
    label: str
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
            return float(value) if math.isfinite(float(value)) else None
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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n", encoding="utf-8")


def _load_required_modules() -> Dict[str, Any]:
    modules: Dict[str, Any] = {}
    missing: List[str] = []
    for import_name, package_name in [
        ("numpy", "numpy"),
        ("pandas", "pandas"),
        ("pyarrow.parquet", "pyarrow"),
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


def profile_defaults(profile: str) -> Dict[str, Any]:
    if profile == "vps4090":
        return {
            "memory_limit_gb": 32.0,
            "num_boost_round": 1000,
            "early_stopping_rounds": 75,
            "learning_rate": 0.04,
            "num_leaves": 31,
            "max_depth": 6,
            "min_data_in_leaf": 80,
            "feature_fraction": 0.86,
            "bagging_fraction": 0.86,
            "lambda_l1": 0.0,
            "lambda_l2": 1.0,
            "min_gain_to_split": 0.0,
        }
    if profile == "local4060":
        return {
            "memory_limit_gb": 8.0,
            "num_boost_round": 450,
            "early_stopping_rounds": 40,
            "learning_rate": 0.05,
            "num_leaves": 15,
            "max_depth": 4,
            "min_data_in_leaf": 80,
            "feature_fraction": 0.82,
            "bagging_fraction": 0.82,
            "lambda_l1": 0.0,
            "lambda_l2": 1.0,
            "min_gain_to_split": 0.0,
        }
    if profile == "vpscpu25":
        return {
            "memory_limit_gb": 25.0,
            "num_boost_round": 1600,
            "early_stopping_rounds": 100,
            "learning_rate": 0.035,
            "num_leaves": 31,
            "max_depth": 6,
            "min_data_in_leaf": 120,
            "feature_fraction": 0.82,
            "bagging_fraction": 0.82,
            "lambda_l1": 0.0,
            "lambda_l2": 1.5,
            "min_gain_to_split": 0.0,
            "num_threads": max(1, (os.cpu_count() or 2) - 1),
        }
    raise ValueError(f"Unknown profile: {profile}")


def profile_default_input(profile: str) -> Path:
    if profile == "vpscpu25":
        return INSTACART_VPS_INPUT
    return DEFAULT_INPUT


def apply_process_memory_limit(memory_limit_gb: float, actual_device: str) -> Dict[str, Any]:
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
    except ImportError as exc:  # pragma: no cover - non-Unix only.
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
    limit_info.update({"applied": True, "limit_bytes": limit_bytes, "mechanism": limit_name})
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


def validate_feature_contract(input_columns: Sequence[str]) -> List[str]:
    missing = [column for column in MODEL_FEATURE_COLUMNS if column not in input_columns and column not in EVENT_FLAG_COLUMNS]
    required_non_features = ["session_id", "scoring_ts", "event_type", *LABEL_COLUMNS]
    missing.extend(column for column in required_non_features if column not in input_columns)
    if missing:
        raise RuntimeError(f"Input table is missing required columns: {sorted(set(missing))}")
    leaked = sorted(set(MODEL_FEATURE_COLUMNS) & LEAKAGE_COLUMNS)
    if leaked:
        raise RuntimeError(f"Feature contract includes leakage/ID columns: {leaked}")
    return list(MODEL_FEATURE_COLUMNS)


def _prepare_loaded_frame(df: Any) -> Any:
    import pandas as pd

    event_type = df["event_type"].astype("string").str.lower()
    df["is_search_event"] = (event_type == "search").astype("float32")
    df["is_product_view_event"] = (event_type == "product_view").astype("float32")
    df["is_cart_event"] = (event_type == "cart").astype("float32")
    df["scoring_ts"] = pd.to_datetime(df["scoring_ts"], utc=True)
    return df


def load_training_frame(input_path: Path, max_rows: int) -> Tuple[Any, List[str], Dict[str, Any]]:
    import pandas as pd
    import pyarrow.parquet as pq

    parquet_file = pq.ParquetFile(input_path)
    input_columns = parquet_file.schema.names
    feature_cols = validate_feature_contract(input_columns)
    read_columns = sorted((set(FEATURE_COLUMNS) | {"session_id", "scoring_ts", "event_type"} | set(LABEL_COLUMNS)))
    df = pd.read_parquet(input_path, columns=read_columns)
    load_policy = "full"
    if max_rows > 0 and len(df) > max_rows:
        df = df.iloc[:max_rows, :].copy()
        load_policy = "head_max_rows"
    df = _prepare_loaded_frame(df)
    parquet_info = {
        "num_rows": int(parquet_file.metadata.num_rows),
        "num_columns": len(input_columns),
        "loaded_rows": int(len(df)),
        "load_policy": load_policy,
        "max_rows": int(max_rows) if max_rows > 0 else None,
    }
    return df, feature_cols, parquet_info


def build_session_chronological_splits(df: Any) -> SplitMasks:
    import numpy as np
    import pandas as pd

    session_start = (
        df.loc[:, ["session_id", "scoring_ts"]]
        .groupby("session_id", sort=False)["scoring_ts"]
        .min()
        .sort_values(kind="mergesort")
    )
    session_count = int(len(session_start))
    if session_count < 3:
        raise RuntimeError(f"Need at least 3 sessions for train/validation/test splits; got {session_count}.")

    train_count = max(int(np.floor(session_count * 0.70)), 1)
    validation_count = max(int(np.floor(session_count * 0.15)), 1)
    if train_count + validation_count >= session_count:
        validation_count = 1
        train_count = max(session_count - 2, 1)
    test_count = session_count - train_count - validation_count
    if test_count <= 0:
        raise RuntimeError("Chronological session split produced an empty test partition.")

    train_sessions = set(session_start.index[:train_count])
    validation_sessions = set(session_start.index[train_count : train_count + validation_count])
    test_sessions = set(session_start.index[train_count + validation_count :])
    train_mask = df["session_id"].isin(train_sessions)
    validation_mask = df["session_id"].isin(validation_sessions)
    test_mask = df["session_id"].isin(test_sessions)
    if int(train_mask.sum()) == 0 or int(validation_mask.sum()) == 0 or int(test_mask.sum()) == 0:
        raise RuntimeError("Chronological session split produced an empty row partition.")

    train_end = pd.Timestamp(session_start.iloc[train_count - 1])
    validation_end = pd.Timestamp(session_start.iloc[train_count + validation_count - 1])
    return SplitMasks(
        train=train_mask,
        validation=validation_mask,
        test=test_mask,
        train_session_count=len(train_sessions),
        validation_session_count=len(validation_sessions),
        test_session_count=len(test_sessions),
        train_end=train_end,
        validation_end=validation_end,
    )


def build_feature_matrix(df: Any, feature_cols: Sequence[str], train_mask: Any) -> Tuple[Any, Dict[str, float]]:
    import numpy as np
    import pandas as pd

    features = df.loc[:, feature_cols].apply(pd.to_numeric, errors="coerce")
    features = features.replace([np.inf, -np.inf], np.nan)
    defaults_series = features.loc[train_mask, :].median(axis=0, skipna=True)
    defaults_series = defaults_series.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    features = features.fillna(defaults_series).astype("float32")
    if not np.isfinite(features.to_numpy(dtype=np.float32, copy=False)).all():
        raise RuntimeError("Feature matrix contains non-finite values after default filling.")
    defaults = {column: float(defaults_series[column]) for column in feature_cols}
    return features, defaults


def _safe_metric(callable_obj: Any, *args: Any, **kwargs: Any) -> Optional[float]:
    try:
        value = float(callable_obj(*args, **kwargs))
    except Exception:
        return None
    if not math.isfinite(value):
        return None
    return value


def _positive_rate(y_true: Any) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    if y.size == 0:
        return None
    return float(np.mean(y))


def _lift_at_fraction(y_true: Any, y_score: Any, fraction: float) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    score = np.asarray(y_score, dtype=np.float64)
    if y.size == 0:
        return None
    baseline = _positive_rate(y)
    if baseline is None or baseline <= 0:
        return None
    order = np.argsort(-score, kind="mergesort")
    top_n = max(int(math.ceil(y.size * fraction)), 1)
    return float(np.mean(y[order[:top_n]]) / baseline)


def _expected_calibration_error(y_true: Any, y_score: Any, bins: int = 10) -> Optional[float]:
    import numpy as np

    y = np.asarray(y_true, dtype=np.float64)
    score = np.asarray(y_score, dtype=np.float64)
    if y.size == 0:
        return None
    edges = np.linspace(0.0, 1.0, bins + 1)
    ece = 0.0
    for idx in range(bins):
        lo = edges[idx]
        hi = edges[idx + 1]
        mask = (score >= lo) & (score <= hi) if idx == bins - 1 else (score >= lo) & (score < hi)
        if not np.any(mask):
            continue
        ece += (float(np.sum(mask)) / y.size) * abs(float(np.mean(score[mask])) - float(np.mean(y[mask])))
    return float(ece)


def evaluate_predictions(y_true: Any, y_score: Any) -> Dict[str, Optional[float]]:
    import numpy as np
    from sklearn import metrics

    y = np.asarray(y_true, dtype=np.int32)
    score = np.clip(np.asarray(y_score, dtype=np.float64), 1e-7, 1.0 - 1e-7)
    has_both_classes = np.unique(y).size == 2
    return {
        "row_count": int(y.size),
        "positive_count": int(np.sum(y)),
        "positive_rate": _positive_rate(y),
        "pr_auc": _safe_metric(metrics.average_precision_score, y, score),
        "roc_auc": _safe_metric(metrics.roc_auc_score, y, score) if has_both_classes else None,
        "log_loss": _safe_metric(metrics.log_loss, y, score, labels=[0, 1]),
        "brier_score": _safe_metric(metrics.brier_score_loss, y, score),
        "lift_at_1pct": _lift_at_fraction(y, score, 0.01),
        "lift_at_5pct": _lift_at_fraction(y, score, 0.05),
        "lift_at_10pct": _lift_at_fraction(y, score, 0.10),
        "expected_calibration_error_10_bin": _expected_calibration_error(y, score),
    }


def evaluate_segments(df: Any, y_true: Any, y_score: Any, partition_mask: Any) -> Dict[str, Dict[str, Optional[float]]]:
    import numpy as np

    index_mask = partition_mask.to_numpy()
    y = np.asarray(y_true)
    score = np.asarray(y_score)
    segments: Dict[str, Any] = {
        "all": index_mask,
        "search_rows": index_mask & (df["is_search_event"].to_numpy(dtype=np.float32) == 1.0),
        "product_view_rows": index_mask & (df["is_product_view_event"].to_numpy(dtype=np.float32) == 1.0),
        "cart_rows": index_mask & (df["is_cart_event"].to_numpy(dtype=np.float32) == 1.0),
        "early_session_rows": index_mask & (df["events_count"].to_numpy(dtype=np.float32) <= 2.0),
        "cart_nonempty_rows": index_mask & (df["cart_item_count"].to_numpy(dtype=np.float32) > 0.0),
    }
    output: Dict[str, Dict[str, Optional[float]]] = {}
    for name, mask in segments.items():
        if int(np.sum(mask)) == 0:
            output[name] = {"row_count": 0}
            continue
        output[name] = evaluate_predictions(y[mask], score[mask])
    return output


def lightgbm_params(args: argparse.Namespace, actual_device: str, target: str) -> Tuple[Dict[str, Any], int]:
    defaults = profile_defaults(args.profile)
    params: Dict[str, Any] = {
        "objective": "binary",
        "metric": ["binary_logloss", "auc", "average_precision"],
        "boosting_type": "gbdt",
        "learning_rate": args.learning_rate if args.learning_rate is not None else defaults["learning_rate"],
        "num_leaves": args.num_leaves if args.num_leaves is not None else defaults["num_leaves"],
        "max_depth": args.max_depth if args.max_depth is not None else defaults["max_depth"],
        "min_data_in_leaf": args.min_data_in_leaf
        if args.min_data_in_leaf is not None
        else defaults["min_data_in_leaf"],
        "feature_fraction": args.feature_fraction if args.feature_fraction is not None else defaults["feature_fraction"],
        "bagging_fraction": args.bagging_fraction if args.bagging_fraction is not None else defaults["bagging_fraction"],
        "bagging_freq": 1,
        "lambda_l1": args.lambda_l1 if args.lambda_l1 is not None else defaults["lambda_l1"],
        "lambda_l2": args.lambda_l2 if args.lambda_l2 is not None else defaults["lambda_l2"],
        "min_gain_to_split": args.min_gain_to_split
        if args.min_gain_to_split is not None
        else defaults["min_gain_to_split"],
        "verbosity": -1,
        "seed": args.seed + (0 if target == "purchase_propensity" else 101),
        "feature_pre_filter": False,
        "device_type": actual_device,
    }
    default_num_threads = int(defaults.get("num_threads", 0))
    if args.num_threads is not None and args.num_threads > 0:
        params["num_threads"] = args.num_threads
    elif args.num_threads is None and default_num_threads > 0:
        params["num_threads"] = default_num_threads
    rounds = int(args.num_boost_round if args.num_boost_round is not None else defaults["num_boost_round"])
    return params, rounds


def apply_class_weight(params: Dict[str, Any], y_train: Any, class_weight: str) -> Dict[str, Any]:
    if class_weight == "none":
        return params
    import numpy as np

    y = np.asarray(y_train, dtype=np.int32)
    positives = int(np.sum(y == 1))
    negatives = int(np.sum(y == 0))
    if positives <= 0 or negatives <= 0:
        return params
    updated = dict(params)
    updated["scale_pos_weight"] = float(negatives / positives)
    return updated


def train_target(
    target: str,
    label: str,
    features: Any,
    labels: Any,
    splits: SplitMasks,
    args: argparse.Namespace,
    actual_device: str,
) -> TrainedTarget:
    import lightgbm as lgb
    import numpy as np

    train_index = splits.train.to_numpy()
    validation_index = splits.validation.to_numpy()
    x_train = features.loc[splits.train, :]
    x_validation = features.loc[splits.validation, :]
    y_train = labels[train_index]
    y_validation = labels[validation_index]
    if np.unique(y_train).size < 2:
        raise RuntimeError(f"{target} train split has one class; cannot train a binary classifier.")
    if np.unique(y_validation).size < 2:
        raise RuntimeError(f"{target} validation split has one class; cannot early-stop reliably.")

    params, rounds = lightgbm_params(args, actual_device, target)
    params = apply_class_weight(params, y_train, args.class_weight)
    train_set = lgb.Dataset(x_train, label=y_train, free_raw_data=True)
    validation_set = lgb.Dataset(x_validation, label=y_validation, reference=train_set, free_raw_data=True)
    callbacks = [
        lgb.early_stopping(args.early_stopping_rounds, verbose=True),
        lgb.log_evaluation(period=max(int(args.log_period), 1)),
    ]
    started_at = time.monotonic()
    booster = lgb.train(
        params,
        train_set,
        num_boost_round=rounds,
        valid_sets=[validation_set],
        valid_names=["validation"],
        callbacks=callbacks,
    )
    return TrainedTarget(
        target=target,
        label=label,
        booster=booster,
        params=params,
        num_boost_round=rounds,
        elapsed_sec=time.monotonic() - started_at,
    )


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
        output_path.parent.mkdir(parents=True, exist_ok=True)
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


def prepare_output_base(output_dir: Path, targets: Sequence[str], overwrite: bool) -> None:
    root_files = [output_dir / "metrics.json", output_dir / "model_metadata.json"]
    target_files = [
        output_dir / target / filename
        for target in targets
        for filename in [
            "model.onnx",
            "model.lightgbm.txt",
            "feature_cols.json",
            "feature_defaults.json",
            "metrics.json",
            "model_metadata.json",
        ]
    ]
    existing = [path for path in [*root_files, *target_files] if path.exists()]
    if existing and not overwrite:
        paths = ", ".join(str(path) for path in existing[:8])
        suffix = "" if len(existing) <= 8 else f", and {len(existing) - 8} more"
        raise FileExistsError(f"{paths}{suffix} already exist; pass --overwrite to replace generated artifacts")
    if overwrite:
        for path in existing:
            path.unlink()
    output_dir.mkdir(parents=True, exist_ok=True)


def copy_bundle_to_alias(output_dir: Path, source_target: str, alias_target: str, overwrite: bool) -> Dict[str, Any]:
    source_dir = output_dir / source_target
    alias_dir = output_dir / alias_target
    if alias_dir.exists() and any(alias_dir.iterdir()) and not overwrite:
        raise FileExistsError(f"{alias_dir} already exists; pass --overwrite to replace alias bundle")
    if alias_dir.exists() and overwrite:
        shutil.rmtree(alias_dir)
    shutil.copytree(source_dir, alias_dir)
    metadata_path = alias_dir / "model_metadata.json"
    if metadata_path.exists():
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        metadata["target_name"] = alias_target
        metadata["alias_of"] = source_target
        metadata["label_name"] = "label_cart_purchase_propensity"
        _write_json(metadata_path, metadata)
    return {"alias_target": alias_target, "source_target": source_target, "path": str(alias_dir)}


def target_metrics_payload(
    *,
    trained: TrainedTarget,
    target_config: Mapping[str, Any],
    feature_cols: Sequence[str],
    feature_defaults: Mapping[str, float],
    df_eval: Any,
    labels: Any,
    scores: Any,
    splits: SplitMasks,
    args: argparse.Namespace,
    actual_device: str,
    lightgbm_path: Path,
    onnx_path: Path,
    onnx_export: Mapping[str, Any],
    onnx_validation: Mapping[str, Any],
) -> Dict[str, Any]:
    artifact_sizes = {
        "model.lightgbm.txt": lightgbm_path.stat().st_size if lightgbm_path.exists() else None,
        "model.onnx": onnx_path.stat().st_size if onnx_path.exists() else None,
    }
    partition_metrics: Dict[str, Any] = {}
    for partition_name, mask in [
        ("train", splits.train),
        ("validation", splits.validation),
        ("test", splits.test),
    ]:
        partition_metrics[partition_name] = evaluate_segments(df_eval, labels, scores, mask)
    return {
        "target": trained.target,
        "label": trained.label,
        "aliases": list(target_config.get("aliases", [])),
        "description": target_config.get("description"),
        "best_iteration": trained.booster.best_iteration,
        "current_iteration": trained.booster.current_iteration(),
        "elapsed_sec": trained.elapsed_sec,
        "params": trained.params,
        "num_boost_round_limit": trained.num_boost_round,
        "metrics": partition_metrics,
        "onnx_export": dict(onnx_export),
        "onnx_runtime_validation": dict(onnx_validation),
        "artifact_sizes": artifact_sizes,
        "edge_size_preference_bytes": EDGE_SIZE_PREFERENCE_BYTES,
        "edge_size_preference_met": (
            artifact_sizes["model.onnx"] is not None and artifact_sizes["model.onnx"] <= EDGE_SIZE_PREFERENCE_BYTES
        ),
        "feature_contract": {
            "source": "training/build_quick_commerce_session_table.py::FEATURE_COLUMNS + event flags",
            "feature_count": len(feature_cols),
        },
        "profile": args.profile,
        "actual_training_device": actual_device,
        "shippable": bool(onnx_export.get("ok") and onnx_validation.get("ok")),
    }


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=None,
        help="Input quick-commerce training parquet; omitted value defaults by profile.",
    )
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output bundle base directory.")
    parser.add_argument("--targets", nargs="+", choices=sorted(TARGETS), default=sorted(TARGETS), help="Targets to train.")
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda", help="Requested LightGBM training device.")
    parser.add_argument("--profile", choices=HARDWARE_PROFILES, default="vps4090", help="Hardware budget profile.")
    parser.add_argument(
        "--allow-cpu-fallback",
        action="store_true",
        help="Permit an explicit CPU training run if CUDA is unavailable or --device cpu is used.",
    )
    parser.add_argument("--overwrite", action="store_true", help="Replace existing generated artifacts.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="LightGBM random seed.")
    parser.add_argument(
        "--num-threads",
        type=int,
        default=None,
        help="LightGBM thread count; omit for profile default, 0 lets LightGBM decide.",
    )
    parser.add_argument("--max-rows", type=int, default=0, help="Limit loaded rows for smoke training; 0 means all rows.")
    parser.add_argument("--memory-limit-gb", type=float, default=None, help="Best-effort process RAM cap in GiB.")
    parser.add_argument("--num-boost-round", type=int, default=None, help="Override boosting round limit.")
    parser.add_argument("--early-stopping-rounds", type=int, default=None, help="Override early stopping rounds.")
    parser.add_argument("--learning-rate", type=float, default=None, help="Override LightGBM learning_rate.")
    parser.add_argument("--num-leaves", type=int, default=None, help="Override LightGBM num_leaves.")
    parser.add_argument("--max-depth", type=int, default=None, help="Override LightGBM max_depth.")
    parser.add_argument("--min-data-in-leaf", type=int, default=None, help="Override LightGBM min_data_in_leaf.")
    parser.add_argument("--feature-fraction", type=float, default=None, help="Override LightGBM feature_fraction.")
    parser.add_argument("--bagging-fraction", type=float, default=None, help="Override LightGBM bagging_fraction.")
    parser.add_argument("--lambda-l1", type=float, default=None, help="Override LightGBM lambda_l1.")
    parser.add_argument("--lambda-l2", type=float, default=None, help="Override LightGBM lambda_l2.")
    parser.add_argument("--min-gain-to-split", type=float, default=None, help="Override LightGBM min_gain_to_split.")
    parser.add_argument("--class-weight", choices=["none", "balanced"], default="none", help="Class weighting policy.")
    parser.add_argument("--log-period", type=int, default=50, help="LightGBM evaluation log period.")
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    defaults = profile_defaults(args.profile)
    if args.input is None:
        args.input = profile_default_input(args.profile)
    if args.profile == "vpscpu25" and args.device != "cpu":
        raise RuntimeError("The vpscpu25 profile is CPU-only; pass `--device cpu --allow-cpu-fallback`.")
    if args.device == "cpu" and not args.allow_cpu_fallback:
        raise RuntimeError("CPU training requires `--allow-cpu-fallback` so device changes are explicit.")
    if args.max_rows < 0:
        raise RuntimeError("--max-rows must be non-negative.")
    if args.num_threads is not None and args.num_threads < 0:
        raise RuntimeError("--num-threads must be non-negative.")
    if args.memory_limit_gb is None:
        args.memory_limit_gb = defaults["memory_limit_gb"]
    if args.memory_limit_gb < 0:
        raise RuntimeError("--memory-limit-gb must be non-negative.")
    if args.num_boost_round is not None and args.num_boost_round <= 0:
        raise RuntimeError("--num-boost-round must be positive.")
    if args.early_stopping_rounds is None:
        args.early_stopping_rounds = int(defaults["early_stopping_rounds"])
    if args.early_stopping_rounds <= 0:
        raise RuntimeError("--early-stopping-rounds must be positive.")
    if args.learning_rate is not None and args.learning_rate <= 0:
        raise RuntimeError("--learning-rate must be positive.")
    for fraction_name in ["feature_fraction", "bagging_fraction"]:
        value = getattr(args, fraction_name)
        if value is not None and not (0.0 < value <= 1.0):
            raise RuntimeError(f"--{fraction_name.replace('_', '-')} must be in (0, 1].")
    for int_name in ["num_leaves", "min_data_in_leaf"]:
        value = getattr(args, int_name)
        if value is not None and value <= 1:
            raise RuntimeError(f"--{int_name.replace('_', '-')} must be greater than 1.")
    if args.max_depth is not None and args.max_depth <= 0:
        raise RuntimeError("--max-depth must be positive.")
    for non_negative_name in ["lambda_l1", "lambda_l2", "min_gain_to_split"]:
        value = getattr(args, non_negative_name)
        if value is not None and value < 0:
            raise RuntimeError(f"--{non_negative_name.replace('_', '-')} must be non-negative.")
    if not args.input.exists():
        raise RuntimeError(f"Input parquet does not exist: {args.input}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    validate_args(args)
    _load_required_modules()
    actual_device = assert_lightgbm_device(args.device, args.allow_cpu_fallback)
    memory_limit_info = apply_process_memory_limit(float(args.memory_limit_gb), actual_device)
    if memory_limit_info["applied"]:
        print(
            "Process memory limit: "
            f"{memory_limit_info['limit_bytes'] / (1024**3):.2f} GiB via {memory_limit_info['mechanism']}"
        )
    elif args.memory_limit_gb and args.memory_limit_gb > 0:
        print(f"WARNING: could not apply process memory limit: {memory_limit_info['error']}", file=sys.stderr)

    prepare_output_base(args.output_dir, args.targets, args.overwrite)
    print(f"Loading quick-commerce training rows: {args.input}")
    df, feature_cols, parquet_info = load_training_frame(args.input, args.max_rows)
    splits = build_session_chronological_splits(df)
    print(
        "Session chronological split: "
        f"train_sessions={splits.train_session_count:,}, "
        f"validation_sessions={splits.validation_session_count:,}, "
        f"test_sessions={splits.test_session_count:,}; "
        f"train <= {splits.train_end.isoformat()}, validation <= {splits.validation_end.isoformat()}"
    )

    features, feature_defaults = build_feature_matrix(df, feature_cols, splits.train)
    df_eval = df.loc[
        :,
        [
            "session_id",
            "scoring_ts",
            "event_type",
            "events_count",
            "cart_item_count",
            "is_search_event",
            "is_product_view_event",
            "is_cart_event",
        ],
    ].copy()
    alias_status = {}
    if "label_cart_purchase_propensity" in df.columns and "label_purchase_next" in df.columns:
        alias_status["label_cart_purchase_propensity_matches_label_purchase_next"] = bool(
            (df["label_cart_purchase_propensity"].astype("int8") == df["label_purchase_next"].astype("int8")).all()
        )

    metrics_payload: Dict[str, Any] = {
        "store": "quick_commerce",
        "training_table_path": str(args.input),
        "output_dir": str(args.output_dir),
        "profile": args.profile,
        "requested_device": args.device,
        "actual_training_device": actual_device,
        "memory_limit": memory_limit_info,
        "parquet_info": parquet_info,
        "targets_requested": list(args.targets),
        "feature_cols": list(feature_cols),
        "feature_count": len(feature_cols),
        "label_aliases": {
            "cart_purchase_propensity": {
                "label": "label_cart_purchase_propensity",
                "alias_of_target": "purchase_propensity",
                "alias_of_label": "label_purchase_next",
                **alias_status,
            }
        },
        "splits": {
            "policy": "chronological_by_whole_session",
            "train_end": splits.train_end,
            "validation_end": splits.validation_end,
            "session_counts": {
                "train": splits.train_session_count,
                "validation": splits.validation_session_count,
                "test": splits.test_session_count,
            },
            "row_counts": {
                "train": int(splits.train.sum()),
                "validation": int(splits.validation.sum()),
                "test": int(splits.test.sum()),
            },
        },
        "models": {},
        "targets": {},
    }

    default_row = [feature_defaults[column] for column in feature_cols]
    representative_row = features.loc[splits.test, :].iloc[0].to_numpy(dtype="float32")
    for target in args.targets:
        target_config = TARGETS[target]
        label = str(target_config["label"])
        labels = df[label].astype("int8").to_numpy()
        print(f"Training {target} from {label}: positive_rate={float(labels.mean()):.6f}")
        trained = train_target(target, label, features, labels, splits, args, actual_device)
        target_dir = args.output_dir / target
        target_dir.mkdir(parents=True, exist_ok=True)
        lightgbm_path = target_dir / "model.lightgbm.txt"
        trained.booster.save_model(lightgbm_path)
        _write_json(target_dir / "feature_cols.json", list(feature_cols))
        _write_json(target_dir / "feature_defaults.json", feature_defaults)

        onnx_path = target_dir / "model.onnx"
        onnx_export = export_onnx_model(trained.booster, len(feature_cols), onnx_path)
        onnx_validation = (
            validate_onnx_runtime(onnx_path, representative_row, default_row)
            if onnx_export["ok"]
            else {"ok": False, "error": "ONNX export failed; runtime validation skipped."}
        )
        scores = _probabilities_from_booster(trained.booster, features)
        target_payload = target_metrics_payload(
            trained=trained,
            target_config=target_config,
            feature_cols=feature_cols,
            feature_defaults=feature_defaults,
            df_eval=df_eval,
            labels=labels,
            scores=scores,
            splits=splits,
            args=args,
            actual_device=actual_device,
            lightgbm_path=lightgbm_path,
            onnx_path=onnx_path,
            onnx_export=onnx_export,
            onnx_validation=onnx_validation,
        )
        metadata = {
            "store": "quick_commerce",
            "target_name": target,
            "label_name": label,
            "aliases": list(target_config.get("aliases", [])),
            "training_table_path": str(args.input),
            "model_family": "LightGBM binary classifier",
            "profile": args.profile,
            "actual_training_device": actual_device,
            "feature_contract": target_payload["feature_contract"],
            "split_boundaries": {
                "train_end": splits.train_end,
                "validation_end": splits.validation_end,
            },
            "lightgbm_params": trained.params,
            "metrics": target_payload["metrics"],
            "artifact_size_bytes": target_payload["artifact_sizes"],
            "edge_size_preference_bytes": EDGE_SIZE_PREFERENCE_BYTES,
            "edge_size_preference_met": target_payload["edge_size_preference_met"],
            "calibration_status": "raw LightGBM probabilities checked with 10-bin ECE; no post-hoc calibration exported",
            "onnx_export": onnx_export,
            "onnx_runtime_validation": onnx_validation,
            "shippable": target_payload["shippable"],
            "environment": collect_environment_info(actual_device),
        }
        _write_json(target_dir / "metrics.json", target_payload)
        _write_json(target_dir / "model_metadata.json", metadata)
        metrics_payload["targets"][target] = target_payload
        metrics_payload["models"][target] = target_payload
        print(
            f"{target}: validation_pr_auc="
            f"{target_payload['metrics']['validation']['all'].get('pr_auc')}; "
            f"onnx_ok={onnx_export['ok']}; runtime_ok={onnx_validation['ok']}"
        )
        del labels, scores
        gc.collect()

    alias_bundles = []
    if (
        "purchase_propensity" in args.targets
        and alias_status.get("label_cart_purchase_propensity_matches_label_purchase_next") is True
    ):
        alias_bundles.append(copy_bundle_to_alias(args.output_dir, "purchase_propensity", "cart_purchase_propensity", args.overwrite))
    metrics_payload["alias_bundles"] = alias_bundles
    metrics_payload["environment"] = collect_environment_info(actual_device)
    metrics_payload["shippable"] = all(target["shippable"] for target in metrics_payload["targets"].values())
    _write_json(args.output_dir / "metrics.json", metrics_payload)
    _write_json(
        args.output_dir / "model_metadata.json",
        {
            "store": "quick_commerce",
            "training_table_path": str(args.input),
            "profile": args.profile,
            "actual_training_device": actual_device,
            "targets": list(metrics_payload["targets"].keys()),
            "target_dirs": {target: str(args.output_dir / target) for target in metrics_payload["targets"]},
            "alias_bundles": alias_bundles,
            "feature_count": len(feature_cols),
            "shippable": metrics_payload["shippable"],
            "environment": metrics_payload["environment"],
        },
    )
    print(f"Wrote quick-commerce LightGBM bundles to {args.output_dir}")
    print(f"Shippable={metrics_payload['shippable']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
