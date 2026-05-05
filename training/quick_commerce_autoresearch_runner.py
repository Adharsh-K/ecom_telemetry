#!/usr/bin/env python3
"""Run and score bounded quick-commerce training experiments."""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import shlex
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence


DEFAULT_RUNS_DIR = Path("training/quick_commerce_autoresearch/runs")
DEFAULT_HISTORY = Path("training/quick_commerce_autoresearch/history.jsonl")
DEFAULT_BEST = Path("training/quick_commerce_autoresearch/best.json")
DEFAULT_BASE_SEED = 20260504
HARDWARE_PROFILES = ("local4060", "vps4090", "vpscpu25")
INSTACART_VPS_TRAINING_TABLE = Path(
    "training/quick_commerce_instacart/quick_commerce_instacart_training_table.parquet"
)
DEFAULT_LIGHTGBM_COMMAND = (
    "python3 training/train_quick_commerce_lightgbm.py --device cuda --profile {profile} --overwrite "
    "--seed {trial_seed} --learning-rate {learning_rate} --num-leaves {num_leaves} "
    "--max-depth {max_depth} --min-data-in-leaf {min_data_in_leaf} "
    "--feature-fraction {feature_fraction} --bagging-fraction {bagging_fraction} "
    "--lambda-l1 {lambda_l1} --lambda-l2 {lambda_l2} "
    "--min-gain-to-split {min_gain_to_split} --class-weight {class_weight} "
    "--output-dir {output_dir}"
)
DEFAULT_VPSCPU25_LIGHTGBM_COMMAND = (
    "python3 training/train_quick_commerce_lightgbm.py --input "
    f"{INSTACART_VPS_TRAINING_TABLE} --device cpu --allow-cpu-fallback "
    "--profile {profile} --overwrite --memory-limit-gb 25 --num-threads {num_threads} "
    "--seed {trial_seed} --learning-rate {learning_rate} --num-leaves {num_leaves} "
    "--max-depth {max_depth} --min-data-in-leaf {min_data_in_leaf} "
    "--feature-fraction {feature_fraction} --bagging-fraction {bagging_fraction} "
    "--lambda-l1 {lambda_l1} --lambda-l2 {lambda_l2} "
    "--min-gain-to-split {min_gain_to_split} --class-weight {class_weight} "
    "--output-dir {output_dir}"
)
DEFAULT_MAMBA_COMMAND = (
    "python3 training/train_quick_commerce_mamba_teacher.py --device cuda --profile {profile} "
    "--output-dir {output_dir} --max-seq-len {max_seq_len} --embedding-dim {embedding_dim} "
    "--hidden-dim {hidden_dim} --layer-count {layer_count} --dropout {dropout} "
    "--learning-rate {mamba_learning_rate} --batch-size {mamba_batch_size} "
    "--teacher-label-blend {teacher_label_blend} --distill-if-better"
)


def _json_default(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _write_json(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True, default=_json_default) + "\n", encoding="utf-8")


def _append_jsonl(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, sort_keys=True, default=_json_default) + "\n")


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _trial_id(name: Optional[str], family: str) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe_family = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in family.strip())
    if not name:
        return f"{timestamp}-{safe_family}"
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in name.strip())
    safe = "-".join(part for part in safe.split("-") if part)
    return f"{timestamp}-{safe_family}-{safe}" if safe else f"{timestamp}-{safe_family}"


def _sample_regularization(rng: random.Random, high: float) -> float:
    if rng.random() < 0.35:
        return 0.0
    return round(10 ** rng.uniform(math.log10(1e-4), math.log10(high)), 6)


def _default_cpu_threads() -> int:
    return max(1, (os.cpu_count() or 2) - 1)


def _sample_lightgbm_hyperparameters(trial_index: int, base_seed: int, profile: str) -> dict[str, Any]:
    rng = random.Random((int(base_seed) * 1_000_003) + int(trial_index))
    if profile == "local4060":
        depth_choices = [3, 4, 5]
        min_leaf_choices = [20, 40, 60, 80, 120, 180, 260, 360]
        fraction_bounds = (0.65, 0.98)
        learning_rate_bounds = (0.015, 0.12)
    elif profile == "vpscpu25":
        depth_choices = [4, 5, 6]
        min_leaf_choices = [80, 120, 180, 260, 360, 520, 760]
        fraction_bounds = (0.70, 0.92)
        learning_rate_bounds = (0.012, 0.08)
    else:
        depth_choices = [3, 4, 5, 6, 7]
        min_leaf_choices = [20, 40, 60, 80, 120, 180, 260, 360]
        fraction_bounds = (0.65, 0.98)
        learning_rate_bounds = (0.015, 0.12)
    max_depth = rng.choice(depth_choices)
    leaf_cap = min(2**max_depth - 1, 127)
    leaf_choices = [value for value in [7, 11, 15, 23, 31, 47, 63, 95, 127] if value <= leaf_cap]
    learning_rate = round(
        10 ** rng.uniform(math.log10(learning_rate_bounds[0]), math.log10(learning_rate_bounds[1])),
        5,
    )
    return {
        "learning_rate": learning_rate,
        "num_leaves": rng.choice(leaf_choices),
        "max_depth": max_depth,
        "min_data_in_leaf": rng.choice(min_leaf_choices),
        "feature_fraction": round(rng.uniform(fraction_bounds[0], fraction_bounds[1]), 3),
        "bagging_fraction": round(rng.uniform(fraction_bounds[0], fraction_bounds[1]), 3),
        "lambda_l1": _sample_regularization(rng, 5.0),
        "lambda_l2": _sample_regularization(rng, 12.0),
        "min_gain_to_split": round(rng.choice([0.0, 0.0, 0.001, 0.005, 0.01, 0.025, 0.05]), 5),
        "class_weight": rng.choice(["none", "balanced"]),
        "num_threads": _default_cpu_threads(),
    }


def _sample_mamba_hyperparameters(trial_index: int, base_seed: int, profile: str) -> dict[str, Any]:
    rng = random.Random((int(base_seed) * 9_176_221) + int(trial_index))
    if profile == "local4060":
        batch_choices = [128, 256, 512]
        hidden_choices = [64, 96, 128]
        embedding_choices = [8, 12, 16]
        layer_choices = [1, 2]
    else:
        batch_choices = [512, 1024, 1536, 2048]
        hidden_choices = [96, 128, 160, 192, 256]
        embedding_choices = [12, 16, 24, 32]
        layer_choices = [2, 3, 4]
    return {
        "max_seq_len": rng.choice([16, 32, 48]),
        "embedding_dim": rng.choice(embedding_choices),
        "hidden_dim": rng.choice(hidden_choices),
        "layer_count": rng.choice(layer_choices),
        "dropout": round(rng.choice([0.05, 0.08, 0.10, 0.15, 0.20]), 3),
        "mamba_learning_rate": round(10 ** rng.uniform(math.log10(3e-4), math.log10(3e-3)), 6),
        "mamba_batch_size": rng.choice(batch_choices),
        "teacher_label_blend": round(rng.uniform(0.35, 0.75), 3),
    }


def _sample_hyperparameters(family: str, trial_index: int, base_seed: int, profile: str) -> dict[str, Any]:
    if family == "lightgbm":
        return _sample_lightgbm_hyperparameters(trial_index, base_seed, profile)
    if family == "mamba":
        return _sample_mamba_hyperparameters(trial_index, base_seed, profile)
    raise ValueError(f"Unknown family: {family}")


def _default_command(family: str, profile: str) -> str:
    if family == "lightgbm":
        if profile == "vpscpu25":
            return DEFAULT_VPSCPU25_LIGHTGBM_COMMAND
        return DEFAULT_LIGHTGBM_COMMAND
    if family == "mamba":
        return DEFAULT_MAMBA_COMMAND
    raise ValueError(f"Unknown family: {family}")


def _format_command(
    command_template: str,
    output_dir: Path,
    trial_index: int,
    trial_id: str,
    trial_seed: int,
    profile: str,
    hyperparameters: Mapping[str, Any],
) -> list[str]:
    command = command_template.format(
        output_dir=str(output_dir),
        trial_index=trial_index,
        trial_id=trial_id,
        trial_seed=trial_seed,
        profile=profile,
        **hyperparameters,
    )
    return shlex.split(command)


def _dig_metric(payload: Mapping[str, Any], path: Sequence[str]) -> Optional[float]:
    current: Any = payload
    for key in path:
        if not isinstance(current, Mapping) or key not in current:
            return None
        current = current[key]
    if current is None:
        return None
    value = float(current)
    return value if math.isfinite(value) else None


def _metric_value(
    metrics: Mapping[str, Any],
    model: str,
    partition: str,
    segment: str,
    metric: str,
) -> Optional[float]:
    candidate_paths = [
        ["models", model, "metrics", partition, segment, metric],
        ["targets", model, "metrics", partition, segment, metric],
        ["metrics", partition, segment, metric],
        ["metrics", partition, model, metric],
        ["targets", model, "metrics", partition, metric],
    ]
    for path in candidate_paths:
        value = _dig_metric(metrics, path)
        if value is not None:
            return value
    return None


def _is_better(candidate: float, best: Optional[float], direction: str, min_delta: float) -> bool:
    if best is None:
        return True
    if direction == "maximize":
        return candidate > best + min_delta
    return candidate < best - min_delta


def _read_best(path: Path) -> Optional[dict[str, Any]]:
    if not path.exists():
        return None
    return _load_json(path)


def _history_count(path: Path, family: Optional[str] = None) -> int:
    if not path.exists():
        return 0
    count = 0
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            if family is None:
                count += 1
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if payload.get("family") == family:
                count += 1
    return count


def _history_scores(path: Path, family: Optional[str] = None) -> list[float]:
    scores: list[float] = []
    if not path.exists():
        return scores
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if family is not None and payload.get("family") != family:
                continue
            score = payload.get("score")
            if score is None:
                continue
            score = float(score)
            if math.isfinite(score):
                scores.append(score)
    return scores


def _best_score(scores: Sequence[float], direction: str) -> Optional[float]:
    if not scores:
        return None
    return max(scores) if direction == "maximize" else min(scores)


def _profile_stage_defaults(profile: str) -> dict[str, Any]:
    if profile == "vps4090":
        return {"first_stage": 100, "target_stage": 300, "stage_min_delta": 0.002, "mamba_trials": 12}
    if profile == "local4060":
        return {"first_stage": 10, "target_stage": 30, "stage_min_delta": 0.001, "mamba_trials": 2}
    if profile == "vpscpu25":
        return {"first_stage": 50, "target_stage": 200, "stage_min_delta": 0.001, "mamba_trials": 0}
    raise ValueError(f"Unknown profile: {profile}")


def _metrics_path_for_output(output_dir: Path) -> Path:
    metrics_path = output_dir / "metrics.json"
    if metrics_path.exists():
        return metrics_path
    teacher_metrics_path = output_dir / "teacher_metrics.json"
    if teacher_metrics_path.exists():
        return teacher_metrics_path
    return metrics_path


def run_trial(args: argparse.Namespace) -> int:
    family = args.family
    trial_id = _trial_id(args.name, family)
    output_dir = args.runs_dir / trial_id
    trial_index = int(getattr(args, "trial_index", 0))
    trial_seed = int(getattr(args, "base_seed", DEFAULT_BASE_SEED)) + trial_index
    hyperparameters = _sample_hyperparameters(family, trial_index, int(args.base_seed), args.profile)
    command_template = args.command or _default_command(family, args.profile)
    command = _format_command(command_template, output_dir, trial_index, trial_id, trial_seed, args.profile, hyperparameters)
    started_at = time.monotonic()
    print("Running quick-commerce trial:")
    print(" ".join(shlex.quote(part) for part in command))
    result = subprocess.run(command, cwd=args.repo_root, text=True, capture_output=True, check=False)
    elapsed_sec = time.monotonic() - started_at

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "stdout.log").write_text(result.stdout, encoding="utf-8")
    (output_dir / "stderr.log").write_text(result.stderr, encoding="utf-8")

    metrics_path = _metrics_path_for_output(output_dir)
    metric_score = None
    metrics_error = None
    if result.returncode == 0 and metrics_path.exists():
        metrics = _load_json(metrics_path)
        metric_score = _metric_value(metrics, args.model, args.partition, args.segment, args.metric)
        if metric_score is None:
            metrics_error = "metric missing or non-finite"
    elif result.returncode != 0:
        metrics_error = f"command failed with return code {result.returncode}"
    else:
        metrics_error = f"metrics file missing: {metrics_path}"

    best = _read_best(args.best_path)
    best_score = None if best is None else best.get("score")
    improved = metric_score is not None and _is_better(metric_score, best_score, args.direction, args.min_delta)
    payload = {
        "trial_id": trial_id,
        "family": family,
        "profile": args.profile,
        "ok": result.returncode == 0 and metric_score is not None,
        "improved": improved,
        "score": metric_score,
        "best_before": best_score,
        "direction": args.direction,
        "metric_path": {
            "model": args.model,
            "partition": args.partition,
            "segment": args.segment,
            "metric": args.metric,
        },
        "min_delta": args.min_delta,
        "elapsed_sec": elapsed_sec,
        "output_dir": str(output_dir),
        "command": command,
        "trial_index": trial_index,
        "trial_seed": trial_seed,
        "hyperparameters": hyperparameters,
        "error": metrics_error,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    args.last_payload = payload
    _append_jsonl(args.history_path, payload)
    if improved:
        _write_json(args.best_path, payload)
    print(json.dumps(payload, indent=2, sort_keys=True, default=_json_default))
    return 0 if payload["ok"] else 1


def run_loop(args: argparse.Namespace, start_index: Optional[int] = None, iterations: Optional[int] = None) -> int:
    completed_before = _history_count(args.history_path, family=args.family) if args.resume else 0
    base_start = int(args.start_index if start_index is None else start_index)
    total_iterations = int(args.iterations if iterations is None else iterations)
    start = base_start + completed_before
    stop = base_start + total_iterations
    failures = 0
    print(
        f"Starting quick-commerce {args.family} loop: iterations={total_iterations:,}, "
        f"start_index={start:,}, stop_before={stop:,}, resume={args.resume}, profile={args.profile}"
    )
    print("Use Ctrl+C to stop; rerun with --resume to continue based on history length.")
    try:
        for trial_index in range(start, stop):
            trial_args = argparse.Namespace(**vars(args))
            trial_args.name = f"{args.name_prefix}-{trial_index:05d}"
            trial_args.trial_index = trial_index
            status = run_trial(trial_args)
            payload = getattr(trial_args, "last_payload", {})
            if status != 0:
                failures += 1
                print(f"Trial failed ({failures}/{args.max_failures}): {payload.get('error')}")
                if failures >= args.max_failures:
                    return 1
            else:
                failures = 0
            if args.sleep_sec > 0:
                time.sleep(args.sleep_sec)
    except KeyboardInterrupt:
        print("Loop interrupted by user.")
        return 130
    return 0


def run_staged(args: argparse.Namespace) -> int:
    defaults = _profile_stage_defaults(args.profile)
    first_stage = int(args.first_stage if args.first_stage is not None else defaults["first_stage"])
    target_stage = int(args.target_stage if args.target_stage is not None else defaults["target_stage"])
    stage_min_delta = float(args.stage_min_delta if args.stage_min_delta is not None else defaults["stage_min_delta"])
    mamba_trials = int(args.mamba_trials if args.mamba_trials is not None else defaults["mamba_trials"])

    initial_scores = _history_scores(args.history_path, family="lightgbm")
    initial_best = _best_score(initial_scores, args.direction)
    print(
        f"Starting quick-commerce staged search: profile={args.profile}, first={first_stage:,}, "
        f"target={target_stage:,}, gate_min_delta={stage_min_delta}, mamba_trials_on_plateau={mamba_trials}"
    )
    first_args = argparse.Namespace(**vars(args))
    first_args.family = "lightgbm"
    first_args.command = args.command
    first_args.iterations = first_stage
    status = run_loop(first_args, start_index=args.start_index, iterations=first_stage)
    if status != 0:
        return status

    stage_scores = _history_scores(args.history_path, family="lightgbm")
    stage_best = _best_score(stage_scores, args.direction)
    if stage_best is None:
        print("Stage gate failed: no valid LightGBM scores were produced.")
        return 1
    passed = _is_better(stage_best, initial_best, args.direction, stage_min_delta)
    print(
        "LightGBM stage gate: "
        f"initial_best={initial_best}, stage_best={stage_best}, "
        f"passed={passed}"
    )
    if not passed:
        if args.skip_mamba_stage or mamba_trials <= 0:
            print("Stopping after first stage because improvement gate did not pass.")
            return 0
        print("LightGBM plateaued; starting Mamba teacher stage.")
        mamba_args = argparse.Namespace(**vars(args))
        mamba_args.family = "mamba"
        mamba_args.command = args.mamba_command
        mamba_args.iterations = mamba_trials
        mamba_args.resume = False
        mamba_args.name_prefix = f"{args.name_prefix}-mamba"
        return run_loop(mamba_args, start_index=0, iterations=mamba_trials)

    remaining = max(target_stage - first_stage, 0)
    if remaining <= 0:
        return 0
    next_args = argparse.Namespace(**vars(args))
    next_args.family = "lightgbm"
    next_args.command = args.command
    next_args.resume = False
    next_args.iterations = remaining
    return run_loop(next_args, start_index=args.start_index + first_stage, iterations=remaining)


def show_best(args: argparse.Namespace) -> int:
    best = _read_best(args.best_path)
    if best is None:
        print(f"No best trial recorded yet: {args.best_path}")
        return 1
    print(json.dumps(best, indent=2, sort_keys=True))
    return 0


def _add_metric_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--model", default="purchase_propensity")
    parser.add_argument("--partition", default="validation", choices=["train", "validation", "test"])
    parser.add_argument("--segment", default="all")
    parser.add_argument("--metric", default="pr_auc")
    parser.add_argument("--direction", default="maximize", choices=["maximize", "minimize"])
    parser.add_argument("--min-delta", type=float, default=0.0005)


def _add_common_run_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root.")
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR, help="Directory for trial outputs.")
    parser.add_argument("--history-path", type=Path, default=DEFAULT_HISTORY, help="JSONL trial history.")
    parser.add_argument("--best-path", type=Path, default=DEFAULT_BEST, help="Best-trial JSON path.")
    parser.add_argument("--profile", choices=HARDWARE_PROFILES, default="vps4090")
    parser.add_argument("--base-seed", type=int, default=DEFAULT_BASE_SEED)
    parser.add_argument(
        "--command",
        default=None,
        help=(
            "Training command template. Available fields: {output_dir}, {trial_index}, "
            "{trial_id}, {trial_seed}, {profile}, plus sampled hyperparameter names."
        ),
    )
    _add_metric_args(parser)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command_name", required=True)

    run_parser = subparsers.add_parser("run", help="Run and score one experiment.")
    _add_common_run_args(run_parser)
    run_parser.add_argument("--family", choices=["lightgbm", "mamba"], default="lightgbm")
    run_parser.add_argument("--name", default=None, help="Human-readable trial suffix.")
    run_parser.set_defaults(func=run_trial)

    loop_parser = subparsers.add_parser("loop", help="Run many indexed experiments.")
    _add_common_run_args(loop_parser)
    loop_parser.add_argument("--family", choices=["lightgbm", "mamba"], default="lightgbm")
    loop_parser.add_argument("--iterations", type=int, default=5000, help="Number of trials to run.")
    loop_parser.add_argument("--start-index", type=int, default=0, help="First trial index before resume offset.")
    loop_parser.add_argument("--resume", action="store_true", help="Skip existing family history length and continue.")
    loop_parser.add_argument("--name-prefix", default="qc-auto", help="Prefix for generated trial names.")
    loop_parser.add_argument("--sleep-sec", type=float, default=0.0, help="Optional sleep between trials.")
    loop_parser.add_argument("--max-failures", type=int, default=5, help="Stop after this many consecutive failures.")
    loop_parser.set_defaults(func=run_loop)

    staged_parser = subparsers.add_parser(
        "staged",
        help="Run LightGBM first, continue if it improves, and try Mamba teacher trials on plateau.",
    )
    _add_common_run_args(staged_parser)
    staged_parser.add_argument("--first-stage", type=int, default=None, help="Trials to run before gate check.")
    staged_parser.add_argument("--target-stage", type=int, default=None, help="Total LightGBM trials if gate passes.")
    staged_parser.add_argument("--stage-min-delta", type=float, default=None, help="Required best-score gain to continue.")
    staged_parser.add_argument("--mamba-trials", type=int, default=None, help="Mamba teacher trials when LightGBM plateaus.")
    staged_parser.add_argument("--mamba-command", default=None, help="Override Mamba command template for plateau stage.")
    staged_parser.add_argument("--skip-mamba-stage", action="store_true", help="Disable plateau Mamba stage.")
    staged_parser.add_argument("--start-index", type=int, default=0, help="First LightGBM trial index.")
    staged_parser.add_argument("--resume", action="store_true", help="Skip existing LightGBM history during first stage.")
    staged_parser.add_argument("--name-prefix", default="qc-staged", help="Prefix for generated trial names.")
    staged_parser.add_argument("--sleep-sec", type=float, default=0.0, help="Optional sleep between trials.")
    staged_parser.add_argument("--max-failures", type=int, default=5, help="Stop after this many consecutive failures.")
    staged_parser.set_defaults(func=run_staged)

    best_parser = subparsers.add_parser("best", help="Print the current best trial.")
    best_parser.add_argument("--best-path", type=Path, default=DEFAULT_BEST)
    best_parser.set_defaults(func=show_best)
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
