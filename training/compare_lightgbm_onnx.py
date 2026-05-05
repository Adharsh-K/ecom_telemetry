#!/usr/bin/env python3
"""Compare promoted LightGBM and ONNX artifact predictions on sampled rows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Optional, Sequence


DEFAULT_ARTIFACT_DIR = Path("training/artifacts/cross_category/purchase_propensity")
DEFAULT_INPUT = Path("training/cross_category_journey_training_table.parquet")
DEFAULT_LABEL = "label_purchase_target_sku"


def _load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _onnx_positive_scores(outputs):
    import numpy as np

    if len(outputs) == 1:
        raw = outputs[0]
    else:
        raw = outputs[-1]
    if isinstance(raw, list):
        return np.asarray([row.get(1, row.get("1")) for row in raw], dtype="float64")
    arr = np.asarray(raw)
    if arr.ndim == 2 and arr.shape[1] >= 2:
        return arr[:, 1].astype("float64", copy=False)
    return arr.reshape(-1).astype("float64", copy=False)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact-dir", type=Path, default=DEFAULT_ARTIFACT_DIR)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--rows", type=int, default=100_000)
    parser.add_argument("--label", default=DEFAULT_LABEL)
    args = parser.parse_args(argv)

    import lightgbm as lgb
    import numpy as np
    import onnxruntime as ort
    import pandas as pd
    from sklearn import metrics

    feature_cols = _load_json(args.artifact_dir / "feature_cols.json")
    defaults = _load_json(args.artifact_dir / "feature_defaults.json")
    derived_event_flags = {"is_view_event", "is_cart_event"}
    read_columns = sorted((set(feature_cols) - derived_event_flags) | {"event_type", args.label})
    df = pd.read_parquet(args.input, columns=read_columns)
    if args.rows > 0 and len(df) > args.rows:
        df = df.sample(n=args.rows, random_state=20260502).reset_index(drop=True)

    event_type = df["event_type"].astype("string").str.lower()
    df["is_view_event"] = (event_type == "view").astype("float32")
    df["is_cart_event"] = (event_type == "cart").astype("float32")
    features = df.loc[:, feature_cols].apply(pd.to_numeric, errors="coerce")
    defaults_series = pd.Series({column: float(defaults.get(column, 0.0)) for column in feature_cols})
    features = features.replace([np.inf, -np.inf], np.nan).fillna(defaults_series).astype("float32")
    labels = df[args.label].astype("int8").to_numpy()

    booster = lgb.Booster(model_file=str(args.artifact_dir / "model.lightgbm.txt"))
    lightgbm_scores = np.asarray(
        booster.predict(features, num_iteration=booster.best_iteration or booster.current_iteration()),
        dtype="float64",
    )

    session = ort.InferenceSession(str(args.artifact_dir / "model.onnx"), providers=["CPUExecutionProvider"])
    input_name = session.get_inputs()[0].name
    outputs = session.run(None, {input_name: features.to_numpy(dtype="float32", copy=False)})
    onnx_scores = _onnx_positive_scores(outputs)

    diff = np.abs(lightgbm_scores - onnx_scores)
    payload = {
        "rows": int(len(features)),
        "max_abs_diff": float(np.max(diff)),
        "mean_abs_diff": float(np.mean(diff)),
        "p99_abs_diff": float(np.quantile(diff, 0.99)),
        "lightgbm": {
            "pr_auc": float(metrics.average_precision_score(labels, lightgbm_scores)),
            "roc_auc": float(metrics.roc_auc_score(labels, lightgbm_scores)) if np.unique(labels).size == 2 else None,
            "log_loss": float(metrics.log_loss(labels, np.clip(lightgbm_scores, 1e-7, 1.0 - 1e-7), labels=[0, 1])),
        },
        "onnx": {
            "pr_auc": float(metrics.average_precision_score(labels, onnx_scores)),
            "roc_auc": float(metrics.roc_auc_score(labels, onnx_scores)) if np.unique(labels).size == 2 else None,
            "log_loss": float(metrics.log_loss(labels, np.clip(onnx_scores, 1e-7, 1.0 - 1e-7), labels=[0, 1])),
        },
    }
    payload["metric_delta_onnx_minus_lightgbm"] = {
        metric_name: (
            None
            if payload["onnx"][metric_name] is None or payload["lightgbm"][metric_name] is None
            else payload["onnx"][metric_name] - payload["lightgbm"][metric_name]
        )
        for metric_name in payload["lightgbm"]
    }
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
