# APR Judge Exports

This directory contains RepairAgent plausible-patch exports converted into the
CSV format expected by the APR judge workflow.

Files:

- `convert_repairagent_to_apr_judge.py`: local copy of the converter script
  provided by your partner workflow.
- `build_exports.py`: regenerates CSV exports from
  `experimental_setups/experiment_*/plausible_patches` for any experiment you
  request on the command line, or for all experiments containing plausible
  patch JSON files if you omit arguments.
- `experiment_*/*.csv`: converted outputs grouped by experiment directory.

Regenerate the exports with:

```bash
cd /Users/rawshansinde/RepairAgent/repair_agent
./.venv-py310/bin/python apr_judge_exports/build_exports.py
```

Generate only experiment 52 with:

```bash
cd /Users/rawshansinde/RepairAgent/repair_agent
./.venv-py310/bin/python apr_judge_exports/build_exports.py experiment_52
```
