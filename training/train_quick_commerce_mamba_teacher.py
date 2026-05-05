#!/usr/bin/env python3
"""Train an offline quick-commerce Mamba sequence teacher."""

from __future__ import annotations

import argparse
import copy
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
    from build_quick_commerce_session_table import FEATURE_COLUMNS, LABEL_COLUMNS
except ImportError:  # pragma: no cover - supports package-style execution.
    from training.build_quick_commerce_session_table import FEATURE_COLUMNS, LABEL_COLUMNS


DEFAULT_EVENTS_INPUT = Path("training/quick_commerce_sessionized_events.parquet")
DEFAULT_ROWS_INPUT = Path("training/quick_commerce_training_table.parquet")
DEFAULT_OUTPUT_DIR = Path("training/artifacts/quick_commerce/mamba_teacher")
DEFAULT_LIGHTGBM_METRICS = [
    Path("web/quick-commerce/assets/models/metrics.json"),
    Path("web/quick-commerce/assets/models/purchase_propensity/metrics.json"),
]
DEFAULT_LIGHTGBM_ARTIFACT_DIR = Path("web/quick-commerce/assets/models/purchase_propensity")
DEFAULT_SEED = 20260504
EVENT_FLAG_COLUMNS = ["is_search_event", "is_product_view_event", "is_cart_event"]
MODEL_FEATURE_COLUMNS = list(FEATURE_COLUMNS) + EVENT_FLAG_COLUMNS
TARGETS: Dict[str, str] = {
    "purchase_propensity": "label_purchase_next",
    "purchase_25pct_more": "label_purchase_25pct_more",
}
NUMERIC_EVENT_COLUMNS = [
    "item_value",
    "cart_value_after_event",
    "cart_item_count_after_event",
    "seconds_since_prev_event",
    "sim_hesitation_ms",
    "is_search_refinement",
]
EDGE_SIZE_BUDGET_BYTES = 2 * 1024 * 1024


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


@dataclass
class SequenceArrays:
    event_type_ids: Any
    category_ids: Any
    subcategory_ids: Any
    numeric: Any
    mask: Any
    labels: Any
    row_index: Any
    leakage_report: Dict[str, Any]


def _json_default(value: Any) -> Any:
    try:
        import numpy as np
        import pandas as pd
    except Exception:  # pragma: no cover - partial import failures.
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


def _load_required_modules(require_mamba: bool = True) -> Dict[str, Any]:
    modules: Dict[str, Any] = {}
    missing: List[str] = []
    for import_name, package_name in [
        ("numpy", "numpy"),
        ("pandas", "pandas"),
        ("torch", "torch"),
        ("sklearn.metrics", "scikit-learn"),
    ]:
        try:
            modules[import_name] = __import__(import_name, fromlist=["*"])
        except ImportError:
            missing.append(package_name)
    if require_mamba:
        try:
            modules["mamba_ssm"] = __import__("mamba_ssm", fromlist=["*"])
        except ImportError:
            missing.append("mamba-ssm")
    if missing:
        packages = ", ".join(sorted(set(missing)))
        raise RuntimeError(
            "Missing Mamba teacher dependencies: "
            f"{packages}. Install them in the CUDA training environment before running this script."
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


def collect_environment_info(actual_device: Optional[str] = None) -> Dict[str, Any]:
    try:
        import torch
    except Exception:
        torch = None
    return {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "package_versions": _package_versions(
            [
                "numpy",
                "pandas",
                "pyarrow",
                "scikit-learn",
                "torch",
                "mamba-ssm",
                "onnx",
                "onnxruntime",
            ]
        ),
        "actual_training_device": actual_device,
        "torch_cuda_available": bool(torch is not None and torch.cuda.is_available()),
        "torch_cuda_device_count": int(torch.cuda.device_count()) if torch is not None and torch.cuda.is_available() else 0,
        "nvidia_smi": _run_command(["nvidia-smi"]),
        "nvcc": _run_command(["nvcc", "--version"]),
    }


def profile_defaults(profile: str) -> Dict[str, Any]:
    if profile == "vps4090":
        return {
            "max_seq_len": 32,
            "embedding_dim": 24,
            "hidden_dim": 160,
            "layer_count": 3,
            "dropout": 0.10,
            "learning_rate": 1e-3,
            "batch_size": 1024,
            "epochs": 10,
            "patience": 3,
        }
    if profile == "local4060":
        return {
            "max_seq_len": 32,
            "embedding_dim": 12,
            "hidden_dim": 96,
            "layer_count": 2,
            "dropout": 0.10,
            "learning_rate": 1e-3,
            "batch_size": 256,
            "epochs": 4,
            "patience": 2,
        }
    raise ValueError(f"Unknown profile: {profile}")


def resolve_torch_device(device: str, allow_cpu_fallback: bool) -> str:
    import torch

    if device == "cpu":
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    if allow_cpu_fallback:
        print("CUDA is unavailable; falling back to CPU because --allow-cpu-fallback was set.")
        return "cpu"
    raise RuntimeError(
        "CUDA is unavailable for the Mamba teacher. Use a CUDA PyTorch build on the GPU host, "
        "or pass `--device cpu --allow-cpu-fallback` for a slow smoke run."
    )


def prepare_output_dir(output_dir: Path, overwrite: bool) -> None:
    generated = [
        "teacher.pt",
        "teacher_metrics.json",
        "teacher_predictions.parquet",
        "metrics.json",
        "distillation_metrics.json",
        "distilled_student.onnx",
        "distilled_student_feature_cols.json",
        "distilled_student_feature_defaults.json",
    ]
    existing = [output_dir / name for name in generated if (output_dir / name).exists()]
    if existing and not overwrite:
        paths = ", ".join(str(path) for path in existing[:8])
        raise FileExistsError(f"{paths} already exist; pass --overwrite to replace generated artifacts")
    if overwrite:
        for path in existing:
            path.unlink()
    output_dir.mkdir(parents=True, exist_ok=True)


def _event_flags(df: Any) -> Any:
    event_type = df["event_type"].astype("string").str.lower()
    df["is_search_event"] = (event_type == "search").astype("float32")
    df["is_product_view_event"] = (event_type == "product_view").astype("float32")
    df["is_cart_event"] = (event_type == "cart").astype("float32")
    return df


def load_frames(args: argparse.Namespace) -> Tuple[Any, Any, Dict[str, Any]]:
    import pandas as pd

    rows = pd.read_parquet(args.input)
    events = pd.read_parquet(args.events_input)
    missing_row_columns = [column for column in [*MODEL_FEATURE_COLUMNS, *TARGETS.values(), "session_id", "scoring_ts", "event_type"] if column not in rows.columns and column not in EVENT_FLAG_COLUMNS]
    missing_event_columns = [
        column
        for column in [
            "session_id",
            "event_index",
            "event_ts",
            "event_type",
            "category_id",
            "subcategory_id",
            *NUMERIC_EVENT_COLUMNS,
        ]
        if column not in events.columns
    ]
    if missing_row_columns:
        raise RuntimeError(f"Training rows are missing required columns: {sorted(set(missing_row_columns))}")
    if missing_event_columns:
        raise RuntimeError(f"Event stream is missing required columns: {sorted(set(missing_event_columns))}")

    rows["scoring_ts"] = pd.to_datetime(rows["scoring_ts"], utc=True)
    events["event_ts"] = pd.to_datetime(events["event_ts"], utc=True)
    rows = _event_flags(rows)

    if args.max_sessions and args.max_sessions > 0:
        session_start = rows.groupby("session_id", sort=False)["scoring_ts"].min().sort_values(kind="mergesort")
        selected_sessions = set(session_start.index[: int(args.max_sessions)])
        rows = rows.loc[rows["session_id"].isin(selected_sessions), :].copy()
        events = events.loc[events["session_id"].isin(selected_sessions), :].copy()
    if args.max_rows and args.max_rows > 0 and len(rows) > args.max_rows:
        rows = rows.iloc[: int(args.max_rows), :].copy()
        selected_sessions = set(rows["session_id"].unique())
        events = events.loc[events["session_id"].isin(selected_sessions), :].copy()

    rows = rows.sort_values(["scoring_ts", "session_id", "event_index"], kind="mergesort").reset_index(drop=True)
    rows["row_index"] = rows.index.astype("int64")
    events = events.sort_values(["session_id", "event_ts", "event_index"], kind="mergesort").reset_index(drop=True)
    load_info = {
        "events_rows": int(len(events)),
        "prediction_rows": int(len(rows)),
        "sessions": int(rows["session_id"].nunique()),
        "max_sessions": int(args.max_sessions) if args.max_sessions and args.max_sessions > 0 else None,
        "max_rows": int(args.max_rows) if args.max_rows and args.max_rows > 0 else None,
    }
    if rows.empty or events.empty:
        raise RuntimeError("Loaded quick-commerce frames are empty after limits.")
    return events, rows, load_info


def build_session_chronological_splits(rows: Any) -> SplitMasks:
    import numpy as np
    import pandas as pd

    session_start = rows.groupby("session_id", sort=False)["scoring_ts"].min().sort_values(kind="mergesort")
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
    train_mask = rows["session_id"].isin(train_sessions)
    validation_mask = rows["session_id"].isin(validation_sessions)
    test_mask = rows["session_id"].isin(test_sessions)
    if int(train_mask.sum()) == 0 or int(validation_mask.sum()) == 0 or int(test_mask.sum()) == 0:
        raise RuntimeError("Chronological session split produced an empty row partition.")
    return SplitMasks(
        train=train_mask,
        validation=validation_mask,
        test=test_mask,
        train_session_count=len(train_sessions),
        validation_session_count=len(validation_sessions),
        test_session_count=len(test_sessions),
        train_end=pd.Timestamp(session_start.iloc[train_count - 1]),
        validation_end=pd.Timestamp(session_start.iloc[train_count + validation_count - 1]),
    )


def build_vocab(values: Iterable[Any], max_size: int = 100_000) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for value in values:
        token = "" if value is None else str(value)
        if not token:
            continue
        counts[token] = counts.get(token, 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[: max(max_size - 2, 0)]
    vocab = {"<PAD>": 0, "<UNK>": 1}
    for token, _ in ordered:
        if token not in vocab:
            vocab[token] = len(vocab)
    return vocab


def encode_values(values: Sequence[Any], vocab: Mapping[str, int]) -> Any:
    import numpy as np

    unknown = int(vocab.get("<UNK>", 1))
    return np.asarray([vocab.get("" if value is None else str(value), unknown) for value in values], dtype=np.int64)


def build_vocabs(events: Any, splits: SplitMasks, rows: Any) -> Dict[str, Dict[str, int]]:
    train_sessions = set(rows.loc[splits.train, "session_id"].unique())
    train_events = events.loc[events["session_id"].isin(train_sessions), :]
    return {
        "event_type": build_vocab(train_events["event_type"].astype("string").fillna("").tolist()),
        "category": build_vocab(train_events["category_id"].astype("string").fillna("").tolist()),
        "subcategory": build_vocab(train_events["subcategory_id"].astype("string").fillna("").tolist()),
    }


def _numeric_event_matrix(events: Any) -> Any:
    import numpy as np
    import pandas as pd

    numeric = events.loc[:, NUMERIC_EVENT_COLUMNS].apply(pd.to_numeric, errors="coerce")
    numeric = numeric.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return numeric.to_numpy(dtype=np.float32, copy=True)


def build_sequences(events: Any, rows: Any, splits: SplitMasks, max_seq_len: int, vocabs: Mapping[str, Mapping[str, int]]) -> SequenceArrays:
    import numpy as np

    n_rows = int(len(rows))
    event_type_ids = np.zeros((n_rows, max_seq_len), dtype=np.int64)
    category_ids = np.zeros((n_rows, max_seq_len), dtype=np.int64)
    subcategory_ids = np.zeros((n_rows, max_seq_len), dtype=np.int64)
    numeric = np.zeros((n_rows, max_seq_len, len(NUMERIC_EVENT_COLUMNS)), dtype=np.float32)
    mask = np.zeros((n_rows, max_seq_len), dtype=np.float32)
    labels = rows[[TARGETS["purchase_propensity"], TARGETS["purchase_25pct_more"]]].to_numpy(dtype=np.float32)
    leakage_violations = 0
    empty_sequences = 0
    truncated_sequences = 0
    max_observed_len = 0

    events_by_session: Dict[str, Dict[str, Any]] = {}
    for session_id, session_events in events.groupby("session_id", sort=False):
        session_events = session_events.sort_values(["event_ts", "event_index"], kind="mergesort")
        events_by_session[str(session_id)] = {
            "event_ts": session_events["event_ts"].to_numpy(dtype="datetime64[ns]"),
            "event_type_ids": encode_values(session_events["event_type"].astype("string").fillna("").tolist(), vocabs["event_type"]),
            "category_ids": encode_values(session_events["category_id"].astype("string").fillna("").tolist(), vocabs["category"]),
            "subcategory_ids": encode_values(session_events["subcategory_id"].astype("string").fillna("").tolist(), vocabs["subcategory"]),
            "numeric": _numeric_event_matrix(session_events),
        }

    scoring_ts = rows["scoring_ts"].to_numpy(dtype="datetime64[ns]")
    for row in rows.itertuples(index=False):
        row_idx = int(row.row_index)
        session_payload = events_by_session.get(str(row.session_id))
        if session_payload is None:
            empty_sequences += 1
            continue
        event_ts = session_payload["event_ts"]
        end = int(np.searchsorted(event_ts, scoring_ts[row_idx], side="right"))
        if end <= 0:
            empty_sequences += 1
            continue
        start = max(0, end - max_seq_len)
        chosen_len = end - start
        max_observed_len = max(max_observed_len, end)
        if end > max_seq_len:
            truncated_sequences += 1
        offset = max_seq_len - chosen_len
        chosen_ts = event_ts[start:end]
        if bool(np.any(chosen_ts > scoring_ts[row_idx])):
            leakage_violations += 1
        event_type_ids[row_idx, offset:] = session_payload["event_type_ids"][start:end]
        category_ids[row_idx, offset:] = session_payload["category_ids"][start:end]
        subcategory_ids[row_idx, offset:] = session_payload["subcategory_ids"][start:end]
        numeric[row_idx, offset:, :] = session_payload["numeric"][start:end, :]
        mask[row_idx, offset:] = 1.0

    train_mask = splits.train.to_numpy()
    train_positions = mask[train_mask] > 0
    if not bool(np.any(train_positions)):
        raise RuntimeError("No non-padding train events were available for numeric normalization.")
    train_numeric = numeric[train_mask][train_positions]
    mean = train_numeric.mean(axis=0)
    std = train_numeric.std(axis=0)
    std = np.where(std < 1e-6, 1.0, std).astype(np.float32)
    numeric = ((numeric - mean.reshape(1, 1, -1)) / std.reshape(1, 1, -1)).astype(np.float32)
    numeric *= mask[:, :, None]
    if not np.isfinite(numeric).all():
        raise RuntimeError("Sequence numeric tensor contains non-finite values after normalization.")

    report = {
        "policy": "same-session events with event_ts <= scoring_ts, tail-cropped and left-padded",
        "max_seq_len": int(max_seq_len),
        "numeric_event_columns": list(NUMERIC_EVENT_COLUMNS),
        "numeric_mean": mean.astype(float).tolist(),
        "numeric_std": std.astype(float).tolist(),
        "leakage_violations": int(leakage_violations),
        "empty_sequences": int(empty_sequences),
        "truncated_sequences": int(truncated_sequences),
        "max_observed_sequence_len_before_truncation": int(max_observed_len),
    }
    if leakage_violations:
        raise RuntimeError(f"Leakage check failed: {leakage_violations} rows included future events.")
    return SequenceArrays(
        event_type_ids=event_type_ids,
        category_ids=category_ids,
        subcategory_ids=subcategory_ids,
        numeric=numeric,
        mask=mask,
        labels=labels,
        row_index=rows["row_index"].to_numpy(dtype=np.int64),
        leakage_report=report,
    )


def _safe_metric(callable_obj: Any, *args: Any, **kwargs: Any) -> Optional[float]:
    try:
        value = float(callable_obj(*args, **kwargs))
    except Exception:
        return None
    return value if math.isfinite(value) else None


def evaluate_binary(y_true: Any, y_score: Any) -> Dict[str, Optional[float]]:
    import numpy as np
    from sklearn import metrics

    y = np.asarray(y_true, dtype=np.int32)
    score = np.clip(np.asarray(y_score, dtype=np.float64), 1e-7, 1.0 - 1e-7)
    has_both_classes = np.unique(y).size == 2
    return {
        "row_count": int(y.size),
        "positive_count": int(np.sum(y)),
        "positive_rate": float(np.mean(y)) if y.size else None,
        "pr_auc": _safe_metric(metrics.average_precision_score, y, score),
        "roc_auc": _safe_metric(metrics.roc_auc_score, y, score) if has_both_classes else None,
        "log_loss": _safe_metric(metrics.log_loss, y, score, labels=[0, 1]),
        "brier_score": _safe_metric(metrics.brier_score_loss, y, score),
    }


def evaluate_targets(labels: Any, probabilities: Any, mask: Any) -> Dict[str, Any]:
    import numpy as np

    index = mask.to_numpy() if hasattr(mask, "to_numpy") else np.asarray(mask)
    return {
        "purchase_propensity": {
            "label": TARGETS["purchase_propensity"],
            "all": evaluate_binary(labels[index, 0], probabilities[index, 0]),
        },
        "purchase_25pct_more": {
            "label": TARGETS["purchase_25pct_more"],
            "all": evaluate_binary(labels[index, 1], probabilities[index, 1]),
        },
    }


class SequenceDataset:
    def __init__(self, arrays: SequenceArrays, indices: Any):
        import numpy as np
        import torch

        self.indices = np.asarray(indices, dtype=np.int64)
        self.event_type_ids = torch.as_tensor(arrays.event_type_ids[self.indices], dtype=torch.long)
        self.category_ids = torch.as_tensor(arrays.category_ids[self.indices], dtype=torch.long)
        self.subcategory_ids = torch.as_tensor(arrays.subcategory_ids[self.indices], dtype=torch.long)
        self.numeric = torch.as_tensor(arrays.numeric[self.indices], dtype=torch.float32)
        self.mask = torch.as_tensor(arrays.mask[self.indices], dtype=torch.float32)
        self.labels = torch.as_tensor(arrays.labels[self.indices], dtype=torch.float32)

    def __len__(self) -> int:
        return int(len(self.indices))

    def __getitem__(self, idx: int) -> Tuple[Any, Any, Any, Any, Any, Any]:
        return (
            self.event_type_ids[idx],
            self.category_ids[idx],
            self.subcategory_ids[idx],
            self.numeric[idx],
            self.mask[idx],
            self.labels[idx],
        )


def build_teacher_model(vocab_sizes: Mapping[str, int], args: argparse.Namespace):
    import torch
    import torch.nn as nn
    from mamba_ssm import Mamba

    class MambaTeacher(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            embedding_dim = int(args.embedding_dim)
            hidden_dim = int(args.hidden_dim)
            self.event_type_embedding = nn.Embedding(vocab_sizes["event_type"], embedding_dim, padding_idx=0)
            self.category_embedding = nn.Embedding(vocab_sizes["category"], embedding_dim, padding_idx=0)
            self.subcategory_embedding = nn.Embedding(vocab_sizes["subcategory"], embedding_dim, padding_idx=0)
            self.numeric_projection = nn.Linear(len(NUMERIC_EVENT_COLUMNS), embedding_dim)
            self.input_projection = nn.Linear(embedding_dim * 4, hidden_dim)
            self.layers = nn.ModuleList(
                [Mamba(d_model=hidden_dim, d_state=16, d_conv=4, expand=2) for _ in range(int(args.layer_count))]
            )
            self.norms = nn.ModuleList([nn.LayerNorm(hidden_dim) for _ in range(int(args.layer_count))])
            self.dropout = nn.Dropout(float(args.dropout))
            self.output_norm = nn.LayerNorm(hidden_dim)
            self.head = nn.Linear(hidden_dim, 2)

        def forward(self, event_type_ids, category_ids, subcategory_ids, numeric, mask):
            x = torch.cat(
                [
                    self.event_type_embedding(event_type_ids),
                    self.category_embedding(category_ids),
                    self.subcategory_embedding(subcategory_ids),
                    self.numeric_projection(numeric),
                ],
                dim=-1,
            )
            x = self.input_projection(x)
            x = x * mask.unsqueeze(-1)
            for layer, norm in zip(self.layers, self.norms):
                residual = x
                x = layer(norm(x))
                x = self.dropout(x) + residual
                x = x * mask.unsqueeze(-1)
            pooled = self.output_norm(x[:, -1, :])
            return self.head(pooled)

    return MambaTeacher()


def _pos_weight(labels: Any, train_index: Any) -> Any:
    import numpy as np
    import torch

    y = np.asarray(labels[train_index], dtype=np.float32)
    positives = y.sum(axis=0)
    negatives = y.shape[0] - positives
    weight = np.where(positives > 0, negatives / np.maximum(positives, 1.0), 1.0)
    return torch.as_tensor(weight, dtype=torch.float32)


def _predict_teacher(model: Any, arrays: SequenceArrays, batch_size: int, device: str) -> Any:
    import numpy as np
    import torch
    from torch.utils.data import DataLoader

    all_indices = np.arange(arrays.labels.shape[0], dtype=np.int64)
    dataset = SequenceDataset(arrays, all_indices)
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False)
    probabilities: List[Any] = []
    model.eval()
    with torch.no_grad():
        for batch in loader:
            event_type_ids, category_ids, subcategory_ids, numeric, mask, _ = [item.to(device) for item in batch]
            logits = model(event_type_ids, category_ids, subcategory_ids, numeric, mask)
            probabilities.append(torch.sigmoid(logits).detach().cpu().numpy())
    return np.concatenate(probabilities, axis=0)


def train_teacher(arrays: SequenceArrays, splits: SplitMasks, vocabs: Mapping[str, Mapping[str, int]], args: argparse.Namespace, device: str) -> Tuple[Any, Dict[str, Any], Any]:
    import numpy as np
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader

    torch.manual_seed(int(args.seed))
    if device == "cuda":
        torch.cuda.manual_seed_all(int(args.seed))
    train_index = np.flatnonzero(splits.train.to_numpy())
    validation_index = np.flatnonzero(splits.validation.to_numpy())
    vocab_sizes = {name: len(vocab) for name, vocab in vocabs.items()}
    model = build_teacher_model(vocab_sizes, args).to(device)
    train_dataset = SequenceDataset(arrays, train_index)
    validation_dataset = SequenceDataset(arrays, validation_index)
    generator = torch.Generator()
    generator.manual_seed(int(args.seed))
    train_loader = DataLoader(
        train_dataset,
        batch_size=int(args.batch_size),
        shuffle=True,
        generator=generator,
        num_workers=0,
    )
    validation_loader = DataLoader(validation_dataset, batch_size=int(args.batch_size), shuffle=False, num_workers=0)
    criterion = nn.BCEWithLogitsLoss(pos_weight=_pos_weight(arrays.labels, train_index).to(device))
    optimizer = torch.optim.AdamW(model.parameters(), lr=float(args.learning_rate), weight_decay=float(args.weight_decay))

    best_state = copy.deepcopy(model.state_dict())
    best_score: Optional[float] = None
    best_epoch = 0
    epochs_without_improvement = 0
    history: List[Dict[str, Any]] = []
    started_at = time.monotonic()
    for epoch in range(1, int(args.epochs) + 1):
        model.train()
        total_loss = 0.0
        total_rows = 0
        for batch in train_loader:
            event_type_ids, category_ids, subcategory_ids, numeric, mask, labels = [item.to(device) for item in batch]
            optimizer.zero_grad(set_to_none=True)
            logits = model(event_type_ids, category_ids, subcategory_ids, numeric, mask)
            loss = criterion(logits, labels)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), float(args.grad_clip))
            optimizer.step()
            total_loss += float(loss.detach().cpu()) * int(labels.shape[0])
            total_rows += int(labels.shape[0])

        model.eval()
        validation_probs: List[Any] = []
        validation_labels: List[Any] = []
        with torch.no_grad():
            for batch in validation_loader:
                event_type_ids, category_ids, subcategory_ids, numeric, mask, labels = [item.to(device) for item in batch]
                logits = model(event_type_ids, category_ids, subcategory_ids, numeric, mask)
                validation_probs.append(torch.sigmoid(logits).detach().cpu().numpy())
                validation_labels.append(labels.detach().cpu().numpy())
        val_probs = np.concatenate(validation_probs, axis=0)
        val_labels = np.concatenate(validation_labels, axis=0)
        purchase_metrics = evaluate_binary(val_labels[:, 0], val_probs[:, 0])
        score = purchase_metrics["pr_auc"]
        row = {
            "epoch": epoch,
            "train_loss": total_loss / max(total_rows, 1),
            "validation_purchase_pr_auc": score,
            "validation_purchase_25pct_more_pr_auc": evaluate_binary(val_labels[:, 1], val_probs[:, 1])["pr_auc"],
        }
        history.append(row)
        print(json.dumps(row, sort_keys=True, default=_json_default))
        if score is not None and (best_score is None or score > best_score + float(args.min_delta)):
            best_score = float(score)
            best_epoch = epoch
            best_state = copy.deepcopy(model.state_dict())
            epochs_without_improvement = 0
        else:
            epochs_without_improvement += 1
            if epochs_without_improvement >= int(args.patience):
                break

    model.load_state_dict(best_state)
    probabilities = _predict_teacher(model, arrays, int(args.batch_size), device)
    details = {
        "elapsed_sec": time.monotonic() - started_at,
        "best_epoch": best_epoch,
        "best_validation_purchase_pr_auc": best_score,
        "history": history,
        "vocab_sizes": vocab_sizes,
    }
    return model, details, probabilities


def build_metrics_payload(
    rows: Any,
    arrays: SequenceArrays,
    probabilities: Any,
    splits: SplitMasks,
    training_details: Mapping[str, Any],
    args: argparse.Namespace,
    device: str,
    load_info: Mapping[str, Any],
) -> Dict[str, Any]:
    partition_metrics = {
        "train": evaluate_targets(arrays.labels, probabilities, splits.train),
        "validation": evaluate_targets(arrays.labels, probabilities, splits.validation),
        "test": evaluate_targets(arrays.labels, probabilities, splits.test),
    }
    targets: Dict[str, Any] = {}
    for target_name, label_col in TARGETS.items():
        targets[target_name] = {
            "label": label_col,
            "metrics": {
                partition: {"all": partition_metrics[partition][target_name]["all"]}
                for partition in ["train", "validation", "test"]
            },
        }
    return {
        "store": "quick_commerce",
        "model_family": "Mamba sequence teacher",
        "deployable_to_browser": False,
        "input": {
            "events": str(args.events_input),
            "training_rows": str(args.input),
            **dict(load_info),
        },
        "profile": args.profile,
        "requested_device": args.device,
        "actual_training_device": device,
        "sequence_contract": arrays.leakage_report,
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
        "training_details": dict(training_details),
        "targets": targets,
        "models": {
            "mamba_teacher": {
                "metrics": {
                    partition: {
                        target_name: partition_metrics[partition][target_name]["all"]
                        for target_name in TARGETS
                    }
                    for partition in ["train", "validation", "test"]
                },
                "training_details": dict(training_details),
            },
            "purchase_propensity": targets["purchase_propensity"],
            "purchase_25pct_more": targets["purchase_25pct_more"],
        },
        "environment": collect_environment_info(device),
    }


def write_predictions(rows: Any, arrays: SequenceArrays, probabilities: Any, splits: SplitMasks, output_path: Path) -> None:
    import pandas as pd

    partition = pd.Series("test", index=rows.index, dtype="string")
    partition.loc[splits.train] = "train"
    partition.loc[splits.validation] = "validation"
    output = pd.DataFrame(
        {
            "row_index": arrays.row_index,
            "session_id": rows["session_id"].to_numpy(),
            "scoring_ts": rows["scoring_ts"].to_numpy(),
            "partition": partition.to_numpy(),
            "label_purchase_next": arrays.labels[:, 0],
            "label_purchase_25pct_more": arrays.labels[:, 1],
            "teacher_purchase_propensity": probabilities[:, 0],
            "teacher_purchase_25pct_more": probabilities[:, 1],
        }
    )
    output.to_parquet(output_path, index=False, engine="pyarrow", compression="zstd")


def _metric_from_payload(metrics: Mapping[str, Any], target: str, partition: str, metric: str) -> Optional[float]:
    paths = [
        ["targets", target, "metrics", partition, "all", metric],
        ["models", target, "metrics", partition, "all", metric],
        ["models", "mamba_teacher", "metrics", partition, target, metric],
    ]
    current: Any
    for path in paths:
        current = metrics
        for key in path:
            if not isinstance(current, Mapping) or key not in current:
                current = None
                break
            current = current[key]
        if current is None:
            continue
        value = float(current)
        if math.isfinite(value):
            return value
    return None


def read_lightgbm_baseline(args: argparse.Namespace) -> Dict[str, Any]:
    candidates = [args.lightgbm_metrics] if args.lightgbm_metrics is not None else list(DEFAULT_LIGHTGBM_METRICS)
    for path in candidates:
        if path is None or not path.exists():
            continue
        try:
            metrics = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        value = _metric_from_payload(metrics, "purchase_propensity", "validation", "pr_auc")
        if value is not None:
            return {"ok": True, "path": str(path), "validation_purchase_pr_auc": value}
    if args.baseline_pr_auc is not None:
        return {"ok": True, "path": None, "validation_purchase_pr_auc": float(args.baseline_pr_auc)}
    return {"ok": False, "path": None, "validation_purchase_pr_auc": None, "error": "LightGBM baseline metrics not found"}


def build_tabular_features(rows: Any, feature_defaults: Optional[Mapping[str, float]] = None, train_mask: Any = None) -> Tuple[Any, Dict[str, float]]:
    import numpy as np
    import pandas as pd

    features = rows.loc[:, MODEL_FEATURE_COLUMNS].apply(pd.to_numeric, errors="coerce")
    features = features.replace([np.inf, -np.inf], np.nan)
    if feature_defaults is None:
        if train_mask is None:
            raise ValueError("train_mask is required when computing feature defaults")
        defaults_series = features.loc[train_mask, :].median(axis=0, skipna=True)
        defaults_series = defaults_series.replace([np.inf, -np.inf], np.nan).fillna(0.0)
        defaults = {column: float(defaults_series[column]) for column in MODEL_FEATURE_COLUMNS}
    else:
        defaults = {column: float(feature_defaults.get(column, 0.0)) for column in MODEL_FEATURE_COLUMNS}
        defaults_series = pd.Series(defaults)
    features = features.fillna(defaults_series).astype("float32")
    if not np.isfinite(features.to_numpy(dtype=np.float32, copy=False)).all():
        raise RuntimeError("Tabular feature matrix contains non-finite values after default filling.")
    return features, defaults


class TabularStudentDataset:
    def __init__(self, x: Any, hard_labels: Any, soft_labels: Any, indices: Any, blend: float):
        import numpy as np
        import torch

        idx = np.asarray(indices, dtype=np.int64)
        hard = hard_labels[idx].astype("float32", copy=False)
        soft = soft_labels[idx].astype("float32", copy=False)
        target = ((1.0 - blend) * hard) + (blend * soft)
        self.x = torch.as_tensor(x[idx], dtype=torch.float32)
        self.target = torch.as_tensor(target, dtype=torch.float32)
        self.hard = torch.as_tensor(hard, dtype=torch.float32)

    def __len__(self) -> int:
        return int(self.x.shape[0])

    def __getitem__(self, idx: int) -> Tuple[Any, Any, Any]:
        return self.x[idx], self.target[idx], self.hard[idx]


def train_distilled_student(
    rows: Any,
    arrays: SequenceArrays,
    teacher_probabilities: Any,
    splits: SplitMasks,
    args: argparse.Namespace,
    device: str,
) -> Tuple[Any, Dict[str, Any], Dict[str, float]]:
    import numpy as np
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader

    features, feature_defaults = build_tabular_features(rows, train_mask=splits.train)
    x = features.to_numpy(dtype=np.float32, copy=False)
    train_index = np.flatnonzero(splits.train.to_numpy())
    validation_index = np.flatnonzero(splits.validation.to_numpy())
    test_index = np.flatnonzero(splits.test.to_numpy())
    mean = x[train_index].mean(axis=0).astype(np.float32)
    std = x[train_index].std(axis=0).astype(np.float32)
    std = np.where(std < 1e-6, 1.0, std).astype(np.float32)

    class Student(nn.Module):
        def __init__(self) -> None:
            super().__init__()
            self.register_buffer("mean", torch.as_tensor(mean, dtype=torch.float32))
            self.register_buffer("std", torch.as_tensor(std, dtype=torch.float32))
            self.net = nn.Sequential(
                nn.Linear(x.shape[1], int(args.student_hidden_dim)),
                nn.ReLU(),
                nn.Dropout(float(args.student_dropout)),
                nn.Linear(int(args.student_hidden_dim), max(int(args.student_hidden_dim) // 2, 8)),
                nn.ReLU(),
                nn.Linear(max(int(args.student_hidden_dim) // 2, 8), 2),
            )

        def forward(self, value):
            z = (value - self.mean) / self.std
            return self.net(z)

    torch.manual_seed(int(args.seed) + 303)
    student = Student().to(device)
    train_dataset = TabularStudentDataset(x, arrays.labels, teacher_probabilities, train_index, float(args.teacher_label_blend))
    train_loader = DataLoader(train_dataset, batch_size=int(args.student_batch_size), shuffle=True, num_workers=0)
    criterion = nn.BCEWithLogitsLoss()
    optimizer = torch.optim.AdamW(student.parameters(), lr=float(args.student_learning_rate), weight_decay=1e-4)
    best_state = copy.deepcopy(student.state_dict())
    best_score: Optional[float] = None
    history: List[Dict[str, Any]] = []
    patience_left = int(args.student_patience)

    for epoch in range(1, int(args.student_epochs) + 1):
        student.train()
        total_loss = 0.0
        total_rows = 0
        for batch_x, batch_target, _ in train_loader:
            batch_x = batch_x.to(device)
            batch_target = batch_target.to(device)
            optimizer.zero_grad(set_to_none=True)
            logits = student(batch_x)
            loss = criterion(logits, batch_target)
            loss.backward()
            optimizer.step()
            total_loss += float(loss.detach().cpu()) * int(batch_x.shape[0])
            total_rows += int(batch_x.shape[0])
        probabilities = predict_student(student, x, int(args.student_batch_size), device)
        validation_metrics = evaluate_binary(arrays.labels[validation_index, 0], probabilities[validation_index, 0])
        score = validation_metrics["pr_auc"]
        row = {
            "epoch": epoch,
            "train_loss": total_loss / max(total_rows, 1),
            "validation_purchase_pr_auc": score,
        }
        history.append(row)
        if score is not None and (best_score is None or score > best_score + float(args.min_delta)):
            best_score = float(score)
            best_state = copy.deepcopy(student.state_dict())
            patience_left = int(args.student_patience)
        else:
            patience_left -= 1
            if patience_left <= 0:
                break

    student.load_state_dict(best_state)
    probabilities = predict_student(student, x, int(args.student_batch_size), device)
    metrics_payload = {
        "feature_cols": list(MODEL_FEATURE_COLUMNS),
        "teacher_label_blend": float(args.teacher_label_blend),
        "history": history,
        "metrics": {
            "train": {
                "purchase_propensity": evaluate_binary(arrays.labels[train_index, 0], probabilities[train_index, 0]),
                "purchase_25pct_more": evaluate_binary(arrays.labels[train_index, 1], probabilities[train_index, 1]),
            },
            "validation": {
                "purchase_propensity": evaluate_binary(arrays.labels[validation_index, 0], probabilities[validation_index, 0]),
                "purchase_25pct_more": evaluate_binary(arrays.labels[validation_index, 1], probabilities[validation_index, 1]),
            },
            "test": {
                "purchase_propensity": evaluate_binary(arrays.labels[test_index, 0], probabilities[test_index, 0]),
                "purchase_25pct_more": evaluate_binary(arrays.labels[test_index, 1], probabilities[test_index, 1]),
            },
        },
        "normalization": {
            "mean": mean.astype(float).tolist(),
            "std": std.astype(float).tolist(),
        },
    }
    return student, metrics_payload, feature_defaults


def predict_student(student: Any, x: Any, batch_size: int, device: str) -> Any:
    import numpy as np
    import torch

    probs: List[Any] = []
    student.eval()
    with torch.no_grad():
        for start in range(0, x.shape[0], batch_size):
            batch = torch.as_tensor(x[start : start + batch_size], dtype=torch.float32, device=device)
            probs.append(torch.sigmoid(student(batch)).detach().cpu().numpy())
    return np.concatenate(probs, axis=0)


def validate_student_onnx(onnx_path: Path, feature_count: int, default_row: Sequence[float]) -> Dict[str, Any]:
    try:
        import numpy as np
        import onnxruntime as ort
    except ImportError as exc:
        return {"ok": False, "error": f"missing ONNX Runtime dependency: {exc}"}
    try:
        session = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
        input_name = session.get_inputs()[0].name
        representative = np.zeros((1, feature_count), dtype=np.float32)
        defaults = np.asarray(default_row, dtype=np.float32).reshape(1, -1)
        outputs = session.run(None, {input_name: representative})
        default_outputs = session.run(None, {input_name: defaults})
        finite = all(np.isfinite(np.asarray(output, dtype=np.float64)).all() for output in [*outputs, *default_outputs])
    except Exception as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": bool(finite),
        "input_name": input_name,
        "providers": session.get_providers(),
        "output_names": [output.name for output in session.get_outputs()],
        "output_shapes": [list(output.shape) if hasattr(output, "shape") else None for output in outputs],
    }


def export_student_onnx(student: Any, output_dir: Path, feature_defaults: Mapping[str, float], args: argparse.Namespace, device: str) -> Dict[str, Any]:
    try:
        import torch
        import torch.nn as nn
    except ImportError as exc:
        return {"ok": False, "error": f"missing torch export dependency: {exc}"}

    class ProbabilityWrapper(nn.Module):
        def __init__(self, model):
            super().__init__()
            self.model = model

        def forward(self, float_input):
            return torch.sigmoid(self.model(float_input))

    candidate_path = output_dir / "distilled_student.candidate.onnx"
    final_path = output_dir / "distilled_student.onnx"
    if candidate_path.exists():
        candidate_path.unlink()
    wrapper = ProbabilityWrapper(student).to(device)
    wrapper.eval()
    example = torch.zeros((1, len(MODEL_FEATURE_COLUMNS)), dtype=torch.float32, device=device)
    try:
        torch.onnx.export(
            wrapper,
            example,
            candidate_path,
            input_names=["float_input"],
            output_names=["probabilities"],
            dynamic_axes={"float_input": {0: "batch"}, "probabilities": {0: "batch"}},
            opset_version=17,
        )
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    size_bytes = candidate_path.stat().st_size
    default_row = [float(feature_defaults.get(column, 0.0)) for column in MODEL_FEATURE_COLUMNS]
    runtime_validation = validate_student_onnx(candidate_path, len(MODEL_FEATURE_COLUMNS), default_row)
    size_ok = size_bytes <= int(args.edge_size_budget_bytes)
    if runtime_validation.get("ok") and size_ok:
        candidate_path.replace(final_path)
        return {
            "ok": True,
            "path": str(final_path),
            "size_bytes": size_bytes,
            "edge_size_budget_bytes": int(args.edge_size_budget_bytes),
            "runtime_validation": runtime_validation,
        }
    candidate_path.unlink(missing_ok=True)
    return {
        "ok": False,
        "path": str(final_path),
        "candidate_size_bytes": size_bytes,
        "edge_size_budget_bytes": int(args.edge_size_budget_bytes),
        "size_ok": size_ok,
        "runtime_validation": runtime_validation,
        "error": "ONNX candidate failed runtime validation or size budget",
    }


def maybe_distill_student(
    rows: Any,
    arrays: SequenceArrays,
    teacher_probabilities: Any,
    teacher_metrics: Mapping[str, Any],
    splits: SplitMasks,
    args: argparse.Namespace,
    device: str,
) -> Dict[str, Any]:
    baseline = read_lightgbm_baseline(args)
    teacher_pr_auc = _metric_from_payload(teacher_metrics, "purchase_propensity", "validation", "pr_auc")
    payload: Dict[str, Any] = {
        "requested": bool(args.distill_if_better),
        "baseline": baseline,
        "teacher_validation_purchase_pr_auc": teacher_pr_auc,
        "distill_min_delta": float(args.distill_min_delta),
        "trained": False,
        "export": {"ok": False, "error": "distillation not attempted"},
    }
    if not args.distill_if_better:
        payload["reason"] = "--distill-if-better was not set"
        return payload
    if not baseline.get("ok") or baseline.get("validation_purchase_pr_auc") is None:
        payload["reason"] = "LightGBM baseline validation PR-AUC was unavailable"
        return payload
    if teacher_pr_auc is None or teacher_pr_auc < float(baseline["validation_purchase_pr_auc"]) + float(args.distill_min_delta):
        payload["reason"] = "Mamba teacher did not clear the LightGBM improvement gate"
        return payload

    student, student_metrics, feature_defaults = train_distilled_student(
        rows,
        arrays,
        teacher_probabilities,
        splits,
        args,
        device,
    )
    payload["trained"] = True
    payload["student_metrics"] = student_metrics
    student_pr_auc = student_metrics["metrics"]["validation"]["purchase_propensity"]["pr_auc"]
    if student_pr_auc is None or student_pr_auc < float(baseline["validation_purchase_pr_auc"]) + float(args.distill_min_delta):
        payload["reason"] = "Distilled student did not clear the LightGBM improvement gate"
        return payload
    export = export_student_onnx(student, args.output_dir, feature_defaults, args, device)
    payload["export"] = export
    payload["reason"] = None if export.get("ok") else "Distilled student failed ONNX edge checks"
    if export.get("ok"):
        _write_json(args.output_dir / "distilled_student_feature_cols.json", list(MODEL_FEATURE_COLUMNS))
        _write_json(args.output_dir / "distilled_student_feature_defaults.json", feature_defaults)
    return payload


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events-input", type=Path, default=DEFAULT_EVENTS_INPUT, help="Sessionized event stream parquet.")
    parser.add_argument("--input", type=Path, default=DEFAULT_ROWS_INPUT, help="Prediction-row training parquet.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="Output artifact directory.")
    parser.add_argument("--device", choices=["cuda", "cpu"], default="cuda", help="Requested torch training device.")
    parser.add_argument("--profile", choices=["local4060", "vps4090"], default="vps4090", help="Hardware budget profile.")
    parser.add_argument("--allow-cpu-fallback", action="store_true", help="Permit explicit CPU fallback.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing generated artifacts.")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--max-sessions", type=int, default=0, help="Limit sessions for smoke runs; 0 means all.")
    parser.add_argument("--max-rows", type=int, default=0, help="Limit prediction rows for smoke runs; 0 means all.")
    parser.add_argument("--max-seq-len", type=int, default=None)
    parser.add_argument("--embedding-dim", type=int, default=None)
    parser.add_argument("--hidden-dim", type=int, default=None)
    parser.add_argument("--layer-count", type=int, default=None)
    parser.add_argument("--dropout", type=float, default=None)
    parser.add_argument("--learning-rate", type=float, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--patience", type=int, default=None)
    parser.add_argument("--weight-decay", type=float, default=1e-4)
    parser.add_argument("--grad-clip", type=float, default=1.0)
    parser.add_argument("--min-delta", type=float, default=0.0005)
    parser.add_argument("--distill-if-better", action="store_true", help="Train/export a compact student if teacher wins.")
    parser.add_argument("--distill-min-delta", type=float, default=0.005)
    parser.add_argument("--teacher-label-blend", type=float, default=0.60)
    parser.add_argument("--baseline-pr-auc", type=float, default=None, help="Manual LightGBM validation PR-AUC.")
    parser.add_argument("--lightgbm-metrics", type=Path, default=None, help="LightGBM metrics JSON for comparison.")
    parser.add_argument("--lightgbm-artifact-dir", type=Path, default=DEFAULT_LIGHTGBM_ARTIFACT_DIR)
    parser.add_argument("--edge-size-budget-bytes", type=int, default=EDGE_SIZE_BUDGET_BYTES)
    parser.add_argument("--student-hidden-dim", type=int, default=32)
    parser.add_argument("--student-dropout", type=float, default=0.05)
    parser.add_argument("--student-learning-rate", type=float, default=1e-3)
    parser.add_argument("--student-batch-size", type=int, default=2048)
    parser.add_argument("--student-epochs", type=int, default=20)
    parser.add_argument("--student-patience", type=int, default=4)
    return parser.parse_args(argv)


def validate_args(args: argparse.Namespace) -> None:
    defaults = profile_defaults(args.profile)
    for key, value in defaults.items():
        if getattr(args, key) is None:
            setattr(args, key, value)
    if args.device == "cpu" and not args.allow_cpu_fallback:
        raise RuntimeError("CPU Mamba runs require `--allow-cpu-fallback` so device changes are explicit.")
    if args.max_sessions < 0 or args.max_rows < 0:
        raise RuntimeError("--max-sessions and --max-rows must be non-negative.")
    if args.max_seq_len <= 0:
        raise RuntimeError("--max-seq-len must be positive.")
    for name in ["embedding_dim", "hidden_dim", "layer_count", "batch_size", "epochs", "patience"]:
        if int(getattr(args, name)) <= 0:
            raise RuntimeError(f"--{name.replace('_', '-')} must be positive.")
    if not (0.0 <= args.dropout < 1.0):
        raise RuntimeError("--dropout must be in [0, 1).")
    if args.learning_rate <= 0 or args.weight_decay < 0:
        raise RuntimeError("--learning-rate must be positive and --weight-decay must be non-negative.")
    if not (0.0 <= args.teacher_label_blend <= 1.0):
        raise RuntimeError("--teacher-label-blend must be in [0, 1].")
    if args.distill_min_delta < 0 or args.min_delta < 0:
        raise RuntimeError("delta arguments must be non-negative.")
    if not args.events_input.exists():
        raise RuntimeError(f"Event parquet does not exist: {args.events_input}")
    if not args.input.exists():
        raise RuntimeError(f"Training parquet does not exist: {args.input}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    validate_args(args)
    _load_required_modules(require_mamba=True)
    device = resolve_torch_device(args.device, args.allow_cpu_fallback)
    prepare_output_dir(args.output_dir, args.overwrite)

    events, rows, load_info = load_frames(args)
    splits = build_session_chronological_splits(rows)
    print(
        "Quick-commerce Mamba split: "
        f"train_sessions={splits.train_session_count:,}, "
        f"validation_sessions={splits.validation_session_count:,}, "
        f"test_sessions={splits.test_session_count:,}"
    )
    vocabs = build_vocabs(events, splits, rows)
    arrays = build_sequences(events, rows, splits, int(args.max_seq_len), vocabs)
    print(f"Sequence leakage report: {json.dumps(arrays.leakage_report, sort_keys=True)}")
    model, training_details, probabilities = train_teacher(arrays, splits, vocabs, args, device)
    metrics_payload = build_metrics_payload(rows, arrays, probabilities, splits, training_details, args, device, load_info)

    import torch

    checkpoint = {
        "state_dict": model.state_dict(),
        "model_config": {
            "max_seq_len": int(args.max_seq_len),
            "embedding_dim": int(args.embedding_dim),
            "hidden_dim": int(args.hidden_dim),
            "layer_count": int(args.layer_count),
            "dropout": float(args.dropout),
            "numeric_event_columns": list(NUMERIC_EVENT_COLUMNS),
            "targets": dict(TARGETS),
        },
        "vocabs": vocabs,
        "sequence_contract": arrays.leakage_report,
        "training_details": training_details,
        "metrics": metrics_payload,
    }
    torch.save(checkpoint, args.output_dir / "teacher.pt")
    write_predictions(rows, arrays, probabilities, splits, args.output_dir / "teacher_predictions.parquet")

    distillation = maybe_distill_student(rows, arrays, probabilities, metrics_payload, splits, args, device)
    metrics_payload["distillation"] = distillation
    _write_json(args.output_dir / "teacher_metrics.json", metrics_payload)
    _write_json(args.output_dir / "metrics.json", metrics_payload)
    _write_json(args.output_dir / "distillation_metrics.json", distillation)
    print(f"Wrote Mamba teacher artifacts to {args.output_dir}")
    print(
        "Validation purchase PR-AUC: "
        f"{metrics_payload['targets']['purchase_propensity']['metrics']['validation']['all'].get('pr_auc')}"
    )
    print(f"Distillation export ok={distillation.get('export', {}).get('ok')}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
