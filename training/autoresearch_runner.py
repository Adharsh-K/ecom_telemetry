#!/usr/bin/env python3
"""Run and score bounded cross-category training experiments.

This is a small ratchet harness for agent-driven ML experiments. It runs a
training command into an isolated output directory, reads metrics.json, appends
the result to JSONL history, and marks whether the trial beat the current best.
The code-changing agent remains outside this script.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence


DEFAULT_RUNS_DIR = Path("training/autoresearch/runs")
DEFAULT_HISTORY = Path("training/autoresearch/history.jsonl")
DEFAULT_BEST = Path("training/autoresearch/best.json")
DEFAULT_OUTPUT_DIR = Path("training/artifacts/cross_category/purchase_propensity")
DEFAULT_BASE_SEED = 20260502
DEFAULT_TRAINING_COMMAND = (
    "python training/train_cross_category_lightgbm.py --device cuda "
    "--training-mode batched --memory-limit-gb 8 --eval-rows 500000 "
    "--batch-rows {batch_rows} --batch-rounds {batch_rounds} --seed {trial_seed} "
    "--learning-rate {learning_rate} --feature-fraction {feature_fraction} "
    "--bagging-fraction {bagging_fraction} --min-data-in-leaf {min_data_in_leaf} "
    "--constrained-num-leaves {constrained_num_leaves} "
    "--constrained-max-depth {constrained_max_depth} "
    "--reference-num-leaves {reference_num_leaves} --reference-max-depth {reference_max_depth} "
    "--output-dir {output_dir}"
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


def _trial_id(name: Optional[str]) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if not name:
        return timestamp
    safe = "".join(ch if ch.isalnum() or ch in {"-", "_"} else "-" for ch in name.strip())
    safe = "-".join(part for part in safe.split("-") if part)
    return f"{timestamp}-{safe}" if safe else timestamp


def _sample_hyperparameters(trial_index: int, base_seed: int) -> dict[str, Any]:
    rng = random.Random((int(base_seed) * 1_000_003) + int(trial_index))
    constrained_depth = rng.choice([3, 4, 5])
    constrained_leaf_cap = min(2**constrained_depth - 1, 31)
    constrained_num_leaves = rng.choice([value for value in [7, 11, 15, 23, 31] if value <= constrained_leaf_cap])
    reference_depth = rng.choice([5, 6, 7])
    reference_leaf_cap = min(2**reference_depth - 1, 63)
    reference_num_leaves = rng.choice([value for value in [15, 23, 31, 47, 63] if value <= reference_leaf_cap])
    return {
        "learning_rate": round(10 ** rng.uniform(math.log10(0.025), math.log10(0.09)), 5),
        "feature_fraction": round(rng.uniform(0.65, 0.95), 3),
        "bagging_fraction": round(rng.uniform(0.65, 0.95), 3),
        "min_data_in_leaf": rng.choice([100, 150, 200, 300, 450, 650]),
        "constrained_num_leaves": constrained_num_leaves,
        "constrained_max_depth": constrained_depth,
        "reference_num_leaves": reference_num_leaves,
        "reference_max_depth": reference_depth,
        "batch_rows": rng.choice([150_000, 200_000, 250_000, 300_000]),
        "batch_rounds": rng.choice([8, 10, 12, 15, 18, 20]),
    }


def _format_command(
    command_template: str,
    output_dir: Path,
    trial_index: int,
    trial_id: str,
    trial_seed: int,
    hyperparameters: Mapping[str, Any],
) -> list[str]:
    command = command_template.format(
        output_dir=str(output_dir),
        trial_index=trial_index,
        trial_id=trial_id,
        trial_seed=trial_seed,
        **hyperparameters,
    )
    return shlex.split(command)


def _metric_value(
    metrics: Mapping[str, Any],
    model: str,
    partition: str,
    segment: str,
    metric: str,
) -> Optional[float]:
    try:
        value = metrics["models"][model]["metrics"][partition][segment][metric]
    except KeyError:
        return None
    if value is None:
        return None
    value = float(value)
    if not math.isfinite(value):
        return None
    return value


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


def _history_count(path: Path) -> int:
    if not path.exists():
        return 0
    with path.open("r", encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def _history_scores(path: Path) -> list[float]:
    scores: list[float] = []
    if not path.exists():
        return scores
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            try:
                score = json.loads(line).get("score")
            except json.JSONDecodeError:
                continue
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


def run_trial(args: argparse.Namespace) -> int:
    trial_id = _trial_id(args.name)
    output_dir = args.runs_dir / trial_id
    trial_index = int(getattr(args, "trial_index", 0))
    trial_seed = int(getattr(args, "base_seed", DEFAULT_BASE_SEED)) + trial_index
    hyperparameters = _sample_hyperparameters(trial_index, int(getattr(args, "base_seed", DEFAULT_BASE_SEED)))
    command = _format_command(args.command, output_dir, trial_index, trial_id, trial_seed, hyperparameters)
    started_at = time.monotonic()
    print("Running trial:")
    print(" ".join(shlex.quote(part) for part in command))
    result = subprocess.run(command, cwd=args.repo_root, text=True, capture_output=True, check=False)
    elapsed_sec = time.monotonic() - started_at

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "stdout.log").write_text(result.stdout, encoding="utf-8")
    (output_dir / "stderr.log").write_text(result.stderr, encoding="utf-8")

    metrics_path = output_dir / "metrics.json"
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
    completed_before = _history_count(args.history_path) if args.resume else 0
    base_start = int(args.start_index if start_index is None else start_index)
    total_iterations = int(args.iterations if iterations is None else iterations)
    start = base_start + completed_before
    stop = base_start + total_iterations
    failures = 0
    print(
        f"Starting autoresearch loop: iterations={args.iterations:,}, "
        f"start_index={start:,}, stop_before={stop:,}, resume={args.resume}"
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
    initial_scores = _history_scores(args.history_path)
    initial_best = _best_score(initial_scores, args.direction)
    print(
        f"Starting staged search: first={args.first_stage:,}, target={args.target_stage:,}, "
        f"gate_min_delta={args.stage_min_delta}"
    )
    first_args = argparse.Namespace(**vars(args))
    first_args.iterations = args.first_stage
    status = run_loop(first_args, start_index=args.start_index, iterations=args.first_stage)
    if status != 0:
        return status

    stage_scores = _history_scores(args.history_path)
    stage_best = _best_score(stage_scores, args.direction)
    if stage_best is None:
        print("Stage gate failed: no valid scores were produced.")
        return 1
    passed = _is_better(stage_best, initial_best, args.direction, args.stage_min_delta)
    print(
        "Stage gate: "
        f"initial_best={initial_best}, stage_best={stage_best}, "
        f"passed={passed}"
    )
    if not passed:
        print("Stopping after first stage because improvement gate did not pass.")
        return 0
    remaining = max(int(args.target_stage) - int(args.first_stage), 0)
    if remaining <= 0:
        return 0
    next_args = argparse.Namespace(**vars(args))
    next_args.resume = False
    next_args.iterations = remaining
    return run_loop(next_args, start_index=args.start_index + args.first_stage, iterations=remaining)


def show_best(args: argparse.Namespace) -> int:
    best = _read_best(args.best_path)
    if best is None:
        print(f"No best trial recorded yet: {args.best_path}")
        return 1
    print(json.dumps(best, indent=2, sort_keys=True))
    return 0


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command_name", required=True)

    run_parser = subparsers.add_parser("run", help="Run and score one experiment.")
    run_parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root.")
    run_parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR, help="Directory for trial outputs.")
    run_parser.add_argument("--history-path", type=Path, default=DEFAULT_HISTORY, help="JSONL trial history.")
    run_parser.add_argument("--best-path", type=Path, default=DEFAULT_BEST, help="Best-trial JSON path.")
    run_parser.add_argument("--name", default=None, help="Human-readable trial suffix.")
    run_parser.add_argument(
        "--command",
        default=DEFAULT_TRAINING_COMMAND,
        help=(
            "Training command template. Available fields: {output_dir}, {trial_index}, "
            "{trial_id}, {trial_seed}, plus sampled hyperparameter names."
        ),
    )
    run_parser.add_argument("--base-seed", type=int, default=DEFAULT_BASE_SEED)
    run_parser.add_argument("--model", default="constrained_edge_candidate")
    run_parser.add_argument("--partition", default="validation", choices=["train", "validation", "test"])
    run_parser.add_argument("--segment", default="all")
    run_parser.add_argument("--metric", default="pr_auc")
    run_parser.add_argument("--direction", default="maximize", choices=["maximize", "minimize"])
    run_parser.add_argument("--min-delta", type=float, default=0.0005)
    run_parser.set_defaults(func=run_trial)

    loop_parser = subparsers.add_parser("loop", help="Run many indexed experiments.")
    loop_parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root.")
    loop_parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR, help="Directory for trial outputs.")
    loop_parser.add_argument("--history-path", type=Path, default=DEFAULT_HISTORY, help="JSONL trial history.")
    loop_parser.add_argument("--best-path", type=Path, default=DEFAULT_BEST, help="Best-trial JSON path.")
    loop_parser.add_argument("--iterations", type=int, default=5000, help="Number of trials to run.")
    loop_parser.add_argument("--start-index", type=int, default=0, help="First trial index before resume offset.")
    loop_parser.add_argument("--resume", action="store_true", help="Skip existing history length and continue.")
    loop_parser.add_argument("--name-prefix", default="auto", help="Prefix for generated trial names.")
    loop_parser.add_argument("--sleep-sec", type=float, default=0.0, help="Optional sleep between trials.")
    loop_parser.add_argument("--max-failures", type=int, default=5, help="Stop after this many consecutive failures.")
    loop_parser.add_argument(
        "--command",
        default=DEFAULT_TRAINING_COMMAND,
        help=(
            "Training command template. Available fields: {output_dir}, {trial_index}, "
            "{trial_id}, {trial_seed}, plus sampled hyperparameter names."
        ),
    )
    loop_parser.add_argument("--base-seed", type=int, default=DEFAULT_BASE_SEED)
    loop_parser.add_argument("--model", default="constrained_edge_candidate")
    loop_parser.add_argument("--partition", default="validation", choices=["train", "validation", "test"])
    loop_parser.add_argument("--segment", default="all")
    loop_parser.add_argument("--metric", default="pr_auc")
    loop_parser.add_argument("--direction", default="maximize", choices=["maximize", "minimize"])
    loop_parser.add_argument("--min-delta", type=float, default=0.0005)
    loop_parser.set_defaults(func=run_loop)

    staged_parser = subparsers.add_parser(
        "staged",
        help="Run 100 trials first, then continue to 300 only if improvement passes a gate.",
    )
    staged_parser.add_argument("--repo-root", type=Path, default=Path.cwd(), help="Repository root.")
    staged_parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS_DIR, help="Directory for trial outputs.")
    staged_parser.add_argument("--history-path", type=Path, default=DEFAULT_HISTORY, help="JSONL trial history.")
    staged_parser.add_argument("--best-path", type=Path, default=DEFAULT_BEST, help="Best-trial JSON path.")
    staged_parser.add_argument("--first-stage", type=int, default=100, help="Trials to run before gate check.")
    staged_parser.add_argument("--target-stage", type=int, default=300, help="Total trials if gate passes.")
    staged_parser.add_argument("--stage-min-delta", type=float, default=0.001, help="Required best-score gain to continue.")
    staged_parser.add_argument("--start-index", type=int, default=0, help="First trial index.")
    staged_parser.add_argument("--resume", action="store_true", help="Skip existing history length during first stage.")
    staged_parser.add_argument("--name-prefix", default="staged", help="Prefix for generated trial names.")
    staged_parser.add_argument("--sleep-sec", type=float, default=0.0, help="Optional sleep between trials.")
    staged_parser.add_argument("--max-failures", type=int, default=5, help="Stop after this many consecutive failures.")
    staged_parser.add_argument(
        "--command",
        default=DEFAULT_TRAINING_COMMAND,
        help=(
            "Training command template. Available fields: {output_dir}, {trial_index}, "
            "{trial_id}, {trial_seed}, plus sampled hyperparameter names."
        ),
    )
    staged_parser.add_argument("--base-seed", type=int, default=DEFAULT_BASE_SEED)
    staged_parser.add_argument("--model", default="constrained_edge_candidate")
    staged_parser.add_argument("--partition", default="validation", choices=["train", "validation", "test"])
    staged_parser.add_argument("--segment", default="all")
    staged_parser.add_argument("--metric", default="pr_auc")
    staged_parser.add_argument("--direction", default="maximize", choices=["maximize", "minimize"])
    staged_parser.add_argument("--min-delta", type=float, default=0.0005)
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
