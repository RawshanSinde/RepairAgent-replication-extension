import argparse
from pathlib import Path
from typing import Dict, List, Tuple

from convert_repairagent_to_apr_judge import (
    convert_repairagent_json_to_apr_llm_judge_csv,
)


EXPORT_ROOT = Path(__file__).resolve().parent
REPAIR_AGENT_ROOT = EXPORT_ROOT.parent


def discover_experiments() -> List[str]:
    experiments_root = REPAIR_AGENT_ROOT / "experimental_setups"
    discovered = []

    for experiment_dir in sorted(experiments_root.glob("experiment_*")):
        if not experiment_dir.is_dir():
            continue
        plausible_patches_dir = experiment_dir / "plausible_patches"
        if any(plausible_patches_dir.glob("*.json")):
            discovered.append(experiment_dir.name)

    return discovered


def build_bug_prefix(experiment_name: str, json_file: Path) -> str:
    bug_name = json_file.stem.removeprefix("plausible_patches_")
    return f"{experiment_name.replace('_', '-')}-{bug_name.replace('_', '-').lower()}-repairagent"


def parse_bug_name(json_file: Path) -> Tuple[str, str]:
    bug_name = json_file.stem.removeprefix("plausible_patches_")
    project_name, bug_id = bug_name.rsplit("_", 1)
    return project_name, bug_id


def load_trigger_summary(project_name: str, bug_id: str) -> str:
    trigger_file = (
        REPAIR_AGENT_ROOT
        / "defects4j"
        / "framework"
        / "projects"
        / project_name
        / "trigger_tests"
        / bug_id
    )
    if not trigger_file.exists():
        return "Trigger tests unavailable."

    lines = [line.strip() for line in trigger_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        return "Trigger tests unavailable."

    test_line = lines[0].removeprefix("--- ").strip()
    failure_line = lines[1] if len(lines) > 1 else "Failure details unavailable."
    return f"Trigger test: {test_line}. Failure: {failure_line}"


def load_buggy_lines(project_name: str, bug_id: str) -> Dict[str, List[Tuple[str, str]]]:
    buggy_lines_file = (
        REPAIR_AGENT_ROOT
        / "defects4j"
        / "buggy-lines"
        / f"{project_name}-{bug_id}.buggy.lines"
    )
    if not buggy_lines_file.exists():
        return {}

    grouped_lines: Dict[str, List[Tuple[str, str]]] = {}
    for raw_line in buggy_lines_file.read_text(encoding="utf-8").splitlines():
        if not raw_line.strip():
            continue
        parts = raw_line.split("#", 2)
        if len(parts) != 3:
            continue
        file_name, line_no, line_text = parts
        grouped_lines.setdefault(file_name, []).append((line_no, line_text))

    return grouped_lines


def build_bug_description(experiment_name: str, project_name: str, bug_id: str) -> str:
    trigger_summary = load_trigger_summary(project_name, bug_id)
    return (
        f"RepairAgent plausible patch for {project_name}-{bug_id} from {experiment_name}. "
        f"{trigger_summary}"
    )


def export_experiment(experiment_name: str) -> None:
    source_dir = (
        REPAIR_AGENT_ROOT / "experimental_setups" / experiment_name / "plausible_patches"
    )
    if not source_dir.exists():
        print(f"Skipping {experiment_name}: {source_dir} does not exist")
        return

    json_files = sorted(source_dir.glob("*.json"))
    if not json_files:
        print(f"Skipping {experiment_name}: no plausible patch files found in {source_dir}")
        return

    output_dir = EXPORT_ROOT / experiment_name
    output_dir.mkdir(parents=True, exist_ok=True)

    for old_csv in output_dir.glob("*.csv"):
        old_csv.unlink()

    print(f"Exporting {len(json_files)} plausible patch file(s) for {experiment_name}")

    for json_file in json_files:
        output_csv = output_dir / f"{json_file.stem}.csv"
        bug_prefix = build_bug_prefix(experiment_name, json_file)
        project_name, bug_id = parse_bug_name(json_file)
        bug_description = build_bug_description(experiment_name, project_name, bug_id)
        fallback_buggy_lines = load_buggy_lines(project_name, bug_id)
        convert_repairagent_json_to_apr_llm_judge_csv(
            str(json_file),
            str(output_csv),
            bug_prefix=bug_prefix,
            bug_description=bug_description,
            tests_pass="TRUE",
            fallback_buggy_lines=fallback_buggy_lines,
        )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert RepairAgent plausible patch JSON files into APR Judge CSV exports."
    )
    parser.add_argument(
        "experiments",
        nargs="*",
        help=(
            "Experiment directories under experimental_setups to export, "
            "for example: experiment_52. Defaults to all experiments that contain plausible patches."
        ),
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    experiments = args.experiments or discover_experiments()

    if not experiments:
        print("No experiments with plausible patch JSON files were found.")
        return

    for experiment_name in experiments:
        export_experiment(experiment_name)


if __name__ == "__main__":
    main()
