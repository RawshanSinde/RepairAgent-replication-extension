import csv
import json
import sys
import textwrap
from pathlib import Path
from typing import Dict, List, Tuple


def normalize_patch_obj(patch_obj):
    if isinstance(patch_obj, list):
        return patch_obj
    return [patch_obj]


def _normalize_line_text(line_text: str) -> str:
    stripped = (line_text or "").strip()
    if stripped == "FAULT_OF_OMISSION":
        return "FAULT_OF_OMISSION (missing code at this location)"
    return line_text


def _format_buggy_code(
    target_lines, fallback_buggy_lines: Dict[str, List[Tuple[str, str]]] | None, file_name: str
):
    lines_to_render = target_lines or []
    has_real_target_text = any(
        (line_text or "").strip() != "FAULT_OF_OMISSION" for _, line_text in lines_to_render
    )

    if (not lines_to_render or not has_real_target_text) and fallback_buggy_lines:
        fallback_lines = fallback_buggy_lines.get(file_name) or []
        if fallback_lines:
            lines_to_render = fallback_lines

    if not lines_to_render:
        return "UNKNOWN"

    return "\n".join(
        f"L{line_no}: {_normalize_line_text(line_text)}"
        for line_no, line_text in lines_to_render
    )


def _format_patched_code(patch) -> str:
    sections = []

    modifications = patch.get("modifications") or []
    if modifications:
        sections.append(
            "Modifications:\n"
            + "\n".join(
                f"~ L{m.get('line_number', '?')}: {m.get('modified_line', '')}"
                for m in modifications
            )
        )

    insertions = patch.get("insertions") or []
    if insertions:
        rendered_insertions = []
        for insertion in insertions:
            line_number = insertion.get("line_number", "?")
            for new_line in insertion.get("new_lines") or []:
                rendered_insertions.append(f"+ L{line_number}: {new_line.rstrip()}")
        if rendered_insertions:
            sections.append("Insertions:\n" + "\n".join(rendered_insertions))

    deletions = patch.get("deletions") or []
    if deletions:
        sections.append(
            "Deletions:\n"
            + "\n".join(f"- L{line_number}: <deleted>" for line_number in deletions)
        )

    return "\n\n".join(sections) or "UNKNOWN"


def convert_repairagent_json_to_apr_llm_judge_csv(
    input_json: str,
    output_csv: str,
    bug_prefix: str = "codec-4-repairagent",
    bug_description: str = "UNKNOWN",
    tests_pass: str = "UNKNOWN",
    fallback_buggy_lines: Dict[str, List[Tuple[str, str]]] | None = None,
):
    input_path = Path(input_json)
    output_path = Path(output_csv)

    with input_path.open("r", encoding="utf-8") as f:
        data = json.load(f)

    rows = []
    patch_counter = 0

    for item in data:
        item_source = item.get("source", "UNKNOWN")
        for patch in normalize_patch_obj(item.get("patch", {})):
            file_name = patch.get("file_name", "UNKNOWN")
            target_lines = patch.get("target_lines") or []
            buggy_code = _format_buggy_code(
                target_lines,
                fallback_buggy_lines,
                file_name,
            )
            modified_code = _format_patched_code(patch)

            patch_diff = textwrap.dedent(
                f"""\
                File: {file_name}
                Patch source: {item_source}

                Original:
                {buggy_code}

                Patched:
                {modified_code}
                """
            ).strip()

            rows.append(
                {
                    "bug_id": f"{bug_prefix}-{patch_counter}",
                    "bug_description": bug_description,
                    "buggy_code": buggy_code,
                    "patch_diff": patch_diff,
                    "tests_pass": tests_pass,
                }
            )
            patch_counter += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "bug_id",
                "bug_description",
                "buggy_code",
                "patch_diff",
                "tests_pass",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {output_path}")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(
            "Usage: python convert_repairagent_to_apr_judge.py input.json output.csv [bug_prefix]"
        )
        sys.exit(1)

    bug_prefix = sys.argv[3] if len(sys.argv) > 3 else "codec-4-repairagent"
    convert_repairagent_json_to_apr_llm_judge_csv(sys.argv[1], sys.argv[2], bug_prefix)
