#!/bin/bash

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR" || exit 1
export PATH="$PATH:$SCRIPT_DIR/defects4j/framework/bin"

sanitize_details() {
    printf '%s' "$1" | tr '\t\r\n' '   '
}

sanitize_bug_key() {
    printf '%s' "${1}_${2}" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9._-' '_'
}

write_token_summary_seed() {
    local summary_file="$1"
    local project="$2"
    local bug_index="$3"
    local bug_key="$4"
    local experiment_id="$5"
    local started_at="$6"

    cat > "$summary_file" <<EOF
{
  "bug_index": "$bug_index",
  "bug_key": "$bug_key",
  "experiment_id": "$experiment_id",
  "last_call": null,
  "last_updated": "$started_at",
  "project": "$project",
  "started_at": "$started_at",
  "status": "running",
  "totals": {
    "api_calls": 0,
    "completion_tokens": 0,
    "prompt_tokens": 0,
    "total_cost": 0.0,
    "total_tokens": 0
  }
}
EOF
}

finalize_token_summary() {
    local summary_file="$1"
    local status="$2"
    local finished_at="$3"
    local duration_seconds="$4"

    python3 - "$summary_file" "$status" "$finished_at" "$duration_seconds" <<'PY'
import json
import sys
from pathlib import Path

summary_path = Path(sys.argv[1])
status = sys.argv[2]
finished_at = sys.argv[3]
duration_seconds = int(sys.argv[4]) if sys.argv[4] else 0

data = {}
if summary_path.exists():
    try:
        data = json.loads(summary_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        data = {}

data["status"] = status
data["finished_at"] = finished_at
data["duration_seconds"] = duration_seconds
summary_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
PY
}

read_bug_status() {
    local status_file="$1"
    if [[ -f "$status_file" ]]; then
        awk -F= '$1 == "status" { print substr($0, 8); exit }' "$status_file"
    fi
}

is_terminal_status() {
    case "$1" in
        completed|no_plausible_patch|failed|timed_out|checkout_failed) return 0 ;;
        *) return 1 ;;
    esac
}

write_bug_status() {
    local status_file="$1"
    local project="$2"
    local bug_index="$3"
    local status="$4"
    local started_at="$5"
    local finished_at="$6"
    local duration_seconds="$7"
    local details="$8"

    cat > "$status_file" <<EOF
project=$project
bug_index=$bug_index
status=$status
started_at=$started_at
finished_at=$finished_at
duration_seconds=$duration_seconds
details=$(sanitize_details "$details")
EOF
}

append_checkpoint() {
    local checkpoint_file="$1"
    local project="$2"
    local bug_index="$3"
    local status="$4"
    local duration_seconds="$5"
    local details="$6"
    printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
        "$(date '+%Y-%m-%d %H:%M:%S')" \
        "$project" \
        "$bug_index" \
        "$status" \
        "$duration_seconds" \
        "$(sanitize_details "$details")" >> "$checkpoint_file"
}

get_java_major_version() {
    local java_bin="${1:-java}"
    local version_output
    version_output=$("$java_bin" -version 2>&1 | head -n 1)
    if [[ "$version_output" =~ version\ \"?([0-9]+) ]]; then
        echo "${BASH_REMATCH[1]}"
        return 0
    fi
    return 1
}

activate_java_home() {
    local candidate="$1"
    if [[ -n "$candidate" && -x "$candidate/bin/java" ]]; then
        export JAVA_HOME="$candidate"
        case ":$PATH:" in
            *":$JAVA_HOME/bin:"*) ;;
            *) export PATH="$JAVA_HOME/bin:$PATH" ;;
        esac
        return 0
    fi
    return 1
}

ensure_java_11() {
    local current_major
    current_major=$(get_java_major_version java 2>/dev/null || true)
    if [[ "$current_major" == "11" ]]; then
        return 0
    fi

    local detected_java_home=""
    if command -v /usr/libexec/java_home >/dev/null 2>&1; then
        detected_java_home=$(/usr/libexec/java_home -v 11 2>/dev/null || true)
    fi

    local candidates=(
        "${JAVA_HOME:-}"
        "$detected_java_home"
        "/opt/homebrew/opt/openjdk@11/libexec/openjdk.jdk/Contents/Home"
        "/usr/local/opt/openjdk@11/libexec/openjdk.jdk/Contents/Home"
    )

    local candidate=""
    for candidate in "${candidates[@]}"; do
        if activate_java_home "$candidate"; then
            current_major=$(get_java_major_version "$JAVA_HOME/bin/java" 2>/dev/null || true)
            if [[ "$current_major" == "11" ]]; then
                echo "Using Java 11 from $JAVA_HOME"
                return 0
            fi
        fi
    done

    echo "Defects4J requires Java 11, but the active Java version is not 11." >&2
    if command -v java >/dev/null 2>&1; then
        java -version 2>&1 | head -n 1 >&2
    fi
    echo "Set JAVA_HOME to a JDK 11 installation before running RepairAgent." >&2
    echo 'Example (Apple Silicon Homebrew): export JAVA_HOME=/opt/homebrew/opt/openjdk@11/libexec/openjdk.jdk/Contents/Home' >&2
    echo 'Then: export PATH="$JAVA_HOME/bin:$PATH"' >&2
    exit 1
}

configure_perl_local_lib() {
    if ! command -v cpanm >/dev/null 2>&1; then
        echo "cpanm is required to install Defects4J Perl dependencies." >&2
        echo "Install it first, e.g. 'brew install cpanminus'." >&2
        exit 1
    fi

    if ! perl -Mlocal::lib -e1 >/dev/null 2>&1 && ! perl -I "$HOME/perl5/lib/perl5" -Mlocal::lib -e1 >/dev/null 2>&1; then
        cpanm --local-lib="$HOME/perl5" local::lib || exit 1
    fi

    eval "$(perl -I "$HOME/perl5/lib/perl5" -Mlocal::lib="$HOME/perl5")"
}

ensure_defects4j_perl_deps() {
    if perl -MString::Interpolate -e1 >/dev/null 2>&1; then
        return 0
    fi

    echo "Installing Defects4J Perl dependencies from defects4j/cpanfile ..."
    (
        cd defects4j && cpanm --installdeps .
    ) || {
        echo "Failed to install Defects4J Perl dependencies." >&2
        echo "Try running: cd defects4j && cpanm --installdeps ." >&2
        exit 1
    }

    if ! perl -MString::Interpolate -e1 >/dev/null 2>&1; then
        echo "Defects4J Perl dependencies are still unavailable after installation." >&2
        exit 1
    fi
}

normalize_input_file() {
    local input_file="$1"
    if command -v dos2unix >/dev/null 2>&1; then
        dos2unix "$input_file"
    else
        perl -pi -e 's/\r$//' "$input_file"
    fi
}

configure_perl_local_lib
ensure_java_11
ensure_defects4j_perl_deps

for LANG in en_AU.UTF-8 en_GB.UTF-8 C.UTF-8 C; do
  if locale -a 2>/dev/null | grep -q "$LANG"; then
    export LANG
    break
  fi
done
export LC_COLLATE=C

input="$1"
experiment_file="$2"
model="${3:-gpt-4o-mini}"  # Use $3 if given, otherwise default to gpt-4o-mini
requested_experiment_id="${4:-${REPAIR_AGENT_EXPERIMENT_ID:-}}"
bug_timeout_seconds="${REPAIR_AGENT_BUG_TIMEOUT_SECONDS:-3600}"

if [[ -z "$input" || -z "$experiment_file" ]]; then
    echo "Usage: $0 <bugs_file> <experiment_file> [model] [experiment_id]" >&2
    exit 1
fi

normalize_input_file "$input"

if [[ -n "$requested_experiment_id" ]]; then
    REPAIR_AGENT_EXPERIMENT_ID="$requested_experiment_id"
    if [[ ! -d "experimental_setups/$REPAIR_AGENT_EXPERIMENT_ID" ]]; then
        echo "Requested experiment folder experimental_setups/$REPAIR_AGENT_EXPERIMENT_ID does not exist." >&2
        exit 1
    fi
else
    REPAIR_AGENT_EXPERIMENT_ID=$(python3 experimental_setups/increment_experiment.py)
fi
export REPAIR_AGENT_EXPERIMENT_ID
echo "Using experiment folder: $REPAIR_AGENT_EXPERIMENT_ID"

experiment_dir="experimental_setups/$REPAIR_AGENT_EXPERIMENT_ID"
status_dir="$experiment_dir/run_status"
checkpoint_file="$experiment_dir/checkpoint.tsv"
plausible_patches_dir="$experiment_dir/plausible_patches"
token_usage_dir="$experiment_dir/token_usage"
token_summary_dir="$token_usage_dir/summaries"
token_events_dir="$token_usage_dir/events"
mkdir -p "$status_dir"
mkdir -p "$plausible_patches_dir"
mkdir -p "$token_summary_dir"
mkdir -p "$token_events_dir"
if [[ ! -f "$checkpoint_file" ]]; then
    printf 'timestamp\tproject\tbug_index\tstatus\tduration_seconds\tdetails\n' > "$checkpoint_file"
fi

cat > "$experiment_dir/run_metadata.txt" <<EOF
input_file=$input
experiment_file=$experiment_file
model=$model
bug_timeout_seconds=$bug_timeout_seconds
started_at=$(date '+%Y-%m-%d %H:%M:%S')
EOF

python3 construct_commands_descriptions.py

while IFS= read -r line || [ -n "$line" ]
do
    if [[ -z "${line//[[:space:]]/}" ]] || [[ "$line" =~ ^[[:space:]]*# ]]; then
        continue
    fi

    read -r project bug_index _ <<< "$line"
    if [[ -z "$project" || -z "$bug_index" ]]; then
        echo "Skipping malformed bug entry: '$line'" >&2
        continue
    fi

    echo "$project, $bug_index"
    bug_key=$(sanitize_bug_key "$project" "$bug_index")
    status_file="$status_dir/${bug_key}.status"
    plausible_patch_file="$plausible_patches_dir/plausible_patches_${project}_${bug_index}.json"
    existing_status=$(read_bug_status "$status_file")
    if is_terminal_status "$existing_status"; then
        echo "Skipping $project $bug_index because checkpoint status is '$existing_status'."
        continue
    fi

    bug_started_at=$(date '+%Y-%m-%d %H:%M:%S')
    token_summary_file="$token_summary_dir/${bug_key}.json"
    token_events_file="$token_events_dir/${bug_key}.jsonl"
    write_token_summary_seed \
        "$token_summary_file" \
        "$project" \
        "$bug_index" \
        "$bug_key" \
        "$REPAIR_AGENT_EXPERIMENT_ID" \
        "$bug_started_at"
    write_bug_status "$status_file" "$project" "$bug_index" "running" "$bug_started_at" "" "" "Repair run started"
    append_checkpoint "$checkpoint_file" "$project" "$bug_index" "running" "" "Repair run started"

    python3 prepare_ai_settings.py "$project" "$bug_index"
    if ! python3 checkout_py.py "$project" "$bug_index"; then
        echo "Skipping $project $bug_index because checkout failed." >&2
        bug_finished_at=$(date '+%Y-%m-%d %H:%M:%S')
        write_bug_status "$status_file" "$project" "$bug_index" "checkout_failed" "$bug_started_at" "$bug_finished_at" "0" "Checkout failed"
        append_checkpoint "$checkpoint_file" "$project" "$bug_index" "checkout_failed" "0" "Checkout failed"
        continue
    fi

    run_started_epoch=$(date +%s)
    if [[ "$bug_timeout_seconds" =~ ^[0-9]+$ ]] && [[ "$bug_timeout_seconds" -gt 0 ]]; then
        REPAIR_AGENT_TOKEN_SUMMARY_FILE="$token_summary_file" \
        REPAIR_AGENT_TOKEN_EVENTS_FILE="$token_events_file" \
        REPAIR_AGENT_PROJECT_NAME="$project" \
        REPAIR_AGENT_BUG_INDEX="$bug_index" \
        REPAIR_AGENT_BUG_KEY="$bug_key" \
        REPAIR_AGENT_BUG_STARTED_AT="$bug_started_at" \
        python3 scripts/run_with_timeout.py \
            "$bug_timeout_seconds" \
            ./run.sh \
            --ai-settings ai_settings.yaml \
            --model "$model" \
            -c \
            -l 40 \
            -m json_file \
            --experiment-file "$experiment_file"
        run_exit=$?
    else
        REPAIR_AGENT_TOKEN_SUMMARY_FILE="$token_summary_file" \
        REPAIR_AGENT_TOKEN_EVENTS_FILE="$token_events_file" \
        REPAIR_AGENT_PROJECT_NAME="$project" \
        REPAIR_AGENT_BUG_INDEX="$bug_index" \
        REPAIR_AGENT_BUG_KEY="$bug_key" \
        REPAIR_AGENT_BUG_STARTED_AT="$bug_started_at" \
        ./run.sh --ai-settings ai_settings.yaml --model "$model" -c -l 40 -m json_file --experiment-file "$experiment_file" < /dev/null
        run_exit=$?
    fi

    run_finished_epoch=$(date +%s)
    run_duration_seconds=$((run_finished_epoch - run_started_epoch))
    bug_finished_at=$(date '+%Y-%m-%d %H:%M:%S')

    if [[ "$run_exit" -eq 0 ]]; then
        if [[ -s "$plausible_patch_file" ]]; then
            bug_status="completed"
            bug_details="Repair run completed successfully and generated plausible patch file"
        else
            bug_status="no_plausible_patch"
            bug_details="Repair run completed without generating a plausible patch file"
            echo "No plausible patch file generated for $project $bug_index; continuing to next bug." >&2
        fi
    elif [[ "$run_exit" -eq 124 ]]; then
        bug_status="timed_out"
        bug_details="Repair run timed out after ${bug_timeout_seconds} seconds"
        echo "Repair run timed out for $project $bug_index after ${bug_timeout_seconds} seconds; continuing to next bug." >&2
    else
        bug_status="failed"
        bug_details="Repair run exited with status $run_exit"
        echo "Repair run failed for $project $bug_index with exit code $run_exit" >&2
    fi

    finalize_token_summary "$token_summary_file" "$bug_status" "$bug_finished_at" "$run_duration_seconds"
    write_bug_status "$status_file" "$project" "$bug_index" "$bug_status" "$bug_started_at" "$bug_finished_at" "$run_duration_seconds" "$bug_details"
    append_checkpoint "$checkpoint_file" "$project" "$bug_index" "$bug_status" "$run_duration_seconds" "$bug_details"
done < "$input"
