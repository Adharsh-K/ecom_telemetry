#!/usr/bin/env python3
"""Validate a browser edge-model artifact bundle.

Checks:
- required files exist
- feature_cols.json is an ordered JSON list of strings
- feature column order matches an expected SDK contract when provided
- scaler.pkl presence or absence matches the selected mode
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle_dir", help="Path to artifact bundle directory")
    parser.add_argument(
        "--expected-feature-cols",
        help="Path to the authoritative SDK feature_cols.json to compare against",
    )
    parser.add_argument(
        "--scaler",
        choices=("auto", "required", "forbidden"),
        default="auto",
        help="Whether scaler.pkl must be present",
    )
    return parser.parse_args()


def load_json_array(path: Path) -> list[str]:
    try:
        data = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(data, list) or not all(isinstance(item, str) for item in data):
        raise ValueError(f"{path} must be a JSON array of strings")
    if not data:
        raise ValueError(f"{path} must not be empty")
    return data


def main() -> int:
    args = parse_args()
    bundle_dir = Path(args.bundle_dir).resolve()
    if not bundle_dir.is_dir():
        print(f"[ERROR] Bundle directory not found: {bundle_dir}")
        return 1

    model_path = bundle_dir / "model.onnx"
    feature_cols_path = bundle_dir / "feature_cols.json"
    scaler_path = bundle_dir / "scaler.pkl"

    errors: list[str] = []
    if not model_path.is_file():
        errors.append("Missing model.onnx")
    if not feature_cols_path.is_file():
        errors.append("Missing feature_cols.json")

    feature_cols: list[str] | None = None
    if feature_cols_path.is_file():
        try:
            feature_cols = load_json_array(feature_cols_path)
        except ValueError as exc:
            errors.append(str(exc))

    if args.scaler == "required" and not scaler_path.is_file():
        errors.append("Missing scaler.pkl but --scaler=required")
    if args.scaler == "forbidden" and scaler_path.exists():
        errors.append("Found scaler.pkl but --scaler=forbidden")

    if args.expected_feature_cols:
        expected_path = Path(args.expected_feature_cols).resolve()
        if not expected_path.is_file():
            errors.append(f"Expected feature cols file not found: {expected_path}")
        elif feature_cols is not None:
            try:
                expected = load_json_array(expected_path)
            except ValueError as exc:
                errors.append(str(exc))
            else:
                if feature_cols != expected:
                    errors.append("feature_cols.json does not match expected SDK order")

    if errors:
        for error in errors:
            print(f"[ERROR] {error}")
        return 1

    print(f"[OK] Bundle valid: {bundle_dir}")
    print(f"[OK] feature count: {len(feature_cols or [])}")
    if scaler_path.is_file():
        print("[OK] scaler.pkl present")
    else:
        print("[OK] scaler.pkl not present")
    return 0


if __name__ == "__main__":
    sys.exit(main())
