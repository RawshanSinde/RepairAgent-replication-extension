import argparse
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEFAULT_BATCHES_DIR = ROOT / "experimental_setups" / "batches"
DEFAULT_LOGS_DIR = ROOT / "experimental_setups" / "batch_logs"


def parse_args():
    parser = argparse.ArgumentParser(
        description="Run RepairAgent on one or more batch files."
    )
    parser.add_argument(
        "batches",
        nargs="*",
        help="Batch file names or paths. If omitted, all files in experimental_setups/batches are used.",
    )
    parser.add_argument(
        "--experiment-file",
        default="hyperparams.json",
        help="Experiment configuration file passed through to run_on_defects4j.sh.",
    )
    parser.add_argument(
        "--model",
        default="gpt-4o-mini",
        help="Model name passed through to run_on_defects4j.sh.",
    )
    parser.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="How many batch files to run concurrently. Default: 1.",
    )
    parser.add_argument(
        "--bug-timeout-seconds",
        type=int,
        default=None,
        help="Per-bug timeout forwarded via REPAIR_AGENT_BUG_TIMEOUT_SECONDS.",
    )
    parser.add_argument(
        "--logs-dir",
        default=str(DEFAULT_LOGS_DIR),
        help="Directory for batch stdout/stderr logs.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the resolved commands without executing them.",
    )
    return parser.parse_args()


def resolve_batch_files(batches_dir: Path, selected_batches: list[str]) -> list[Path]:
    if not selected_batches:
        batch_files = sorted(
            (path for path in batches_dir.iterdir() if path.is_file()),
            key=lambda path: int(path.name) if path.name.isdigit() else path.name,
        )
        if not batch_files:
            raise FileNotFoundError(f"No batch files found in {batches_dir}")
        return batch_files

    resolved = []
    for batch in selected_batches:
        candidate = Path(batch)
        if not candidate.is_file():
            candidate = batches_dir / batch
        if not candidate.is_file():
            raise FileNotFoundError(
                f"Batch '{batch}' does not exist as a file or under {batches_dir}"
            )
        resolved.append(candidate.resolve())
    return resolved


def build_log_paths(logs_dir: Path, batch_file: Path) -> tuple[Path, Path]:
    log_stem = f"batch_{batch_file.name}"
    return logs_dir / f"{log_stem}.stdout.log", logs_dir / f"{log_stem}.stderr.log"


def run_batch(
    batch_file: Path,
    experiment_file: str,
    model: str,
    logs_dir: Path,
    bug_timeout_seconds: int | None,
    dry_run: bool,
):
    stdout_path, stderr_path = build_log_paths(logs_dir, batch_file)
    command = [
        "bash",
        "./run_on_defects4j.sh",
        str(batch_file),
        experiment_file,
        model,
    ]

    if dry_run:
        return {
            "batch": batch_file.name,
            "returncode": 0,
            "stdout": stdout_path,
            "stderr": stderr_path,
            "command": command,
            "dry_run": True,
        }

    env = os.environ.copy()
    if bug_timeout_seconds is not None:
        env["REPAIR_AGENT_BUG_TIMEOUT_SECONDS"] = str(bug_timeout_seconds)

    logs_dir.mkdir(parents=True, exist_ok=True)
    with open(stdout_path, "a", encoding="utf-8") as save_file, open(
        stderr_path, "a", encoding="utf-8"
    ) as err_file:
        result = subprocess.run(
            command,
            check=False,
            cwd=ROOT,
            env=env,
            stdout=save_file,
            stderr=err_file,
        )

    return {
        "batch": batch_file.name,
        "returncode": result.returncode,
        "stdout": stdout_path,
        "stderr": stderr_path,
        "command": command,
        "dry_run": False,
    }


def main():
    args = parse_args()
    batches_dir = DEFAULT_BATCHES_DIR.resolve()
    logs_dir = Path(args.logs_dir).resolve()
    batch_files = resolve_batch_files(batches_dir, args.batches)

    if args.jobs < 1:
        raise ValueError("--jobs must be at least 1")

    if args.dry_run:
        for batch_file in batch_files:
            result = run_batch(
                batch_file,
                args.experiment_file,
                args.model,
                logs_dir,
                args.bug_timeout_seconds,
                True,
            )
            print(f"[dry-run] {result['batch']}: {' '.join(result['command'])}")
            print(f"           stdout -> {result['stdout']}")
            print(f"           stderr -> {result['stderr']}")
        return 0

    print(f"Running {len(batch_files)} batch file(s) with jobs={args.jobs}")
    print(f"Logs directory: {logs_dir}")
    if args.bug_timeout_seconds is not None:
        print(f"Per-bug timeout: {args.bug_timeout_seconds} seconds")

    results = []
    with ThreadPoolExecutor(max_workers=args.jobs) as executor:
        future_to_batch = {
            executor.submit(
                run_batch,
                batch_file,
                args.experiment_file,
                args.model,
                logs_dir,
                args.bug_timeout_seconds,
                False,
            ): batch_file
            for batch_file in batch_files
        }

        for future in as_completed(future_to_batch):
            batch_file = future_to_batch[future]
            result = future.result()
            results.append(result)
            status = "ok" if result["returncode"] == 0 else f"failed({result['returncode']})"
            print(
                f"{batch_file.name}: {status} "
                f"[stdout: {result['stdout'].name}, stderr: {result['stderr'].name}]"
            )

    failed = [result for result in results if result["returncode"] != 0]
    if failed:
        print("Failed batches:")
        for result in failed:
            print(
                f"  {result['batch']} -> exit {result['returncode']} "
                f"(stderr: {result['stderr']})"
            )
        return 1

    print("All requested batch runs finished successfully.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
