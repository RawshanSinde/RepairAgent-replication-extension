import argparse
import json
import os
import time
from pathlib import Path


def parse_args():
    parser = argparse.ArgumentParser(
        description="Show live RepairAgent token usage summaries for an experiment."
    )
    parser.add_argument(
        "experiment_dir",
        help="Path to the experiment directory, e.g. experimental_setups/experiment_49",
    )
    parser.add_argument(
        "--watch",
        type=float,
        default=0.0,
        help="Refresh interval in seconds. Omit for a single snapshot.",
    )
    return parser.parse_args()


def load_summaries(experiment_dir: Path):
    summary_dir = experiment_dir / "token_usage" / "summaries"
    if not summary_dir.exists():
        return []

    summaries = []
    for path in sorted(summary_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        totals = data.get("totals", {})
        summaries.append(
            {
                "bug_key": data.get("bug_key", path.stem),
                "status": data.get("status", "unknown"),
                "api_calls": totals.get("api_calls", 0),
                "prompt_tokens": totals.get("prompt_tokens", 0),
                "completion_tokens": totals.get("completion_tokens", 0),
                "total_tokens": totals.get("total_tokens", 0),
                "total_cost": totals.get("total_cost", 0.0),
                "last_updated": data.get("last_updated", ""),
            }
        )
    summaries.sort(key=lambda row: (row["status"] != "running", row["bug_key"]))
    return summaries


def print_snapshot(experiment_dir: Path):
    summaries = load_summaries(experiment_dir)
    print(f"Experiment: {experiment_dir}")
    if not summaries:
        print("No token summaries found yet.")
        return

    header = (
        f"{'bug_key':<24} {'status':<12} {'calls':>7} {'prompt':>10} "
        f"{'completion':>12} {'total':>10} {'cost($)':>10}  last_updated"
    )
    print(header)
    print("-" * len(header))

    total_prompt = total_completion = total_tokens = total_calls = 0
    total_cost = 0.0
    for row in summaries:
        total_calls += int(row["api_calls"])
        total_prompt += int(row["prompt_tokens"])
        total_completion += int(row["completion_tokens"])
        total_tokens += int(row["total_tokens"])
        total_cost += float(row["total_cost"])
        print(
            f"{row['bug_key']:<24} {row['status']:<12} {row['api_calls']:>7} "
            f"{row['prompt_tokens']:>10} {row['completion_tokens']:>12} "
            f"{row['total_tokens']:>10} {row['total_cost']:>10.6f}  {row['last_updated']}"
        )

    print("-" * len(header))
    print(
        f"{'TOTAL':<24} {'':<12} {total_calls:>7} {total_prompt:>10} "
        f"{total_completion:>12} {total_tokens:>10} {total_cost:>10.6f}"
    )


def main():
    args = parse_args()
    experiment_dir = Path(args.experiment_dir).resolve()

    if args.watch and args.watch > 0:
        while True:
            os.system("clear")
            print_snapshot(experiment_dir)
            time.sleep(args.watch)
    else:
        print_snapshot(experiment_dir)


if __name__ == "__main__":
    main()
