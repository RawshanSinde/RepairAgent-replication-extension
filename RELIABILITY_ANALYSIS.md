# RepairAgent Reliability Analysis & Fixes

## Executive Summary
RepairAgent has **zero protection** against duplicate mutations, malformed write_fix output, and bad bug-location hints. This causes infinite loops on failed bugs.

**Finding: 3 critical gaps that need patching.**

---

## 1. DUPLICATE MUTATION DETECTION

### Current Status: ❌ NO PROTECTION

**File:** `autogpt/agents/agent.py` lines 290-330

```python
# CURRENT CODE - NO DEDUPLICATION
for m in mutants_json:
    if m not in existing_mutants:  # ← BROKEN: compares dict objects, not content
        fix_command = construct_fix_command(m, self.project_name, self.bug_index)
        exec_result = execute_command(name, args, self)
        # NO CHECK: Did this exact mutation fail before?
        # NO CHECK: Did this mutation fail to compile?
        # NO THRESHOLD: Keep trying the same failed mutation forever
```

### Problems:

1. **`m not in existing_mutants`** uses Python object identity, not value equality
   - Two identical dicts with same modifications are considered different
   - Causes repeated application of identical mutations

2. **No tracking of FAILED mutations**
   - `existing_mutants` only stores mutations that exist, not failure history
   - If a mutation fails, it gets retried immediately (see experiment_40: same mutation tried 20+ times)

3. **No strategy threshold**
   - No detection that we're cycling through the same mutations
   - Budget exhausts without changing approach

### Evidence from logs:
```
Mutant fix result for {...'modified_line': '...TreeNode.class.isAssignableFrom...'...}: 
  BUILD FAILED
...
Mutant fix result for {...'modified_line': '...TreeNode.class.isAssignableFrom...'...}: 
  BUILD FAILED
[repeated 20 times identically]
```

---

## 2. MALFORMED WRITE_FIX OUTPUT PARSING

### Current Status: ❌ UNSAFE

**File:** `autogpt/agents/agent.py` lines 308-326

```python
# CURRENT CODE - UNSAFE PARSING
for block in matched_blocks:
    parsed = json_repair.loads(block.strip())
    if isinstance(parsed, dict):
        mutants_json.append(parsed)
    elif isinstance(parsed, list):
        mutants_json.extend(parsed)
```

**File:** `autogpt/commands/defects4j.py` lines 557-567

```python
# CURRENT CODE - NO VALIDATION
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    for change_dict in changes_dicts:
        resolved = dict(change_dict)
        filepath = resolved["file_name"]  # ← KeyError if missing
        # ...
        apply_changes(resolved)
```

**File:** `apply_changes.py` lines 2-45

```python
# CURRENT CODE - NO DEFENSIVE CHECKS
def apply_changes(change_dict):
    file_name = change_dict.get("file_name", "")  # ← Returns "" if missing!
    # ...
    with open(file_name, 'r') as file:  # ← Crashes on invalid path
```

### Problems:

1. **Missing `file_name` field crashes apply_changes**
   - `apply_changes()` tries to open empty string or None
   - Exception: `FileNotFoundError` or `TypeError`

2. **`modifications` structure not validated**
   - Model outputs `'modified_line'` sometimes as string, sometimes nested in list
   - apply_changes.py assumes dict structure but gets malformed input

3. **No type validation before processing**
   - `json_repair.loads()` can return any type (str, int, None)
   - Code only checks for dict/list, ignores other types silently

4. **Evidence from experiment_39 (LiquidAI)**:
   ```
   AttributeError: 'str' object has no attribute 'get'
   agent.py line 234: if command_dict.get("name", "") in list(commands_interface.keys()):
   ```
   Model output was unparseable, json_repair.loads returned a string, code assumed dict

---

## 3. BAD BUG-LOCATION HINT HANDLING

### Current Status: ❌ NO ESCAPE HATCH

**File:** `autogpt/commands/states.py` lines 53-75

```python
# CURRENT CODE - RIGID STATE MACHINE
change_possibilities = {
    "collect information to understand the bug": ["collect information to fix the bug"],
    "collect information to fix the bug": ["trying out candidate fixes"],
    "trying out candidate fixes": ["collect information to understand the bug", 
                                   "collect information to fix the bug"]  # ← Can go back, but no strategy change
}
```

**File:** `autogpt/agents/base.py` lines 807-830 (mutation prompt)

```python
# CURRENT CODE - ALWAYS STAYS ON SAME LOCATION
context_prompt += detailed_buggies  # ← Always shows same buggy lines
context_prompt += "Task for assistant: generate 30 mutants of the target buggy lines."
# ← NO INSTRUCTION TO: "If you've tried 15+ mutations on this location and all failed to compile,
#    consider that the bug location hint might be wrong. Try mutating nearby lines instead."
```

### Problems:

1. **Mutations always target the same lines**
   - Agent can transition back to "collect info" state, but doesn't know WHY
   - No explicit feedback: "Your mutations keep failing—try different lines"

2. **No failure threshold triggers hint reconsideration**
   - No counter: "tried 10 mutations on line 346, all failed with EOFException"
   - No prompting: "The hint might be wrong. Try..."

3. **No breadth-first expansion of search**
   - Could try nearby lines (344, 345, 346, 347, 348)
   - Instead repeats 346 endlessly

### Evidence from logs:
```
Compress-1: 15+ mutations all fail with identical EOFException
JacksonDatabind-17: 20+ mutations all fail with identical BUILD_FAILED
```

---

## PATCH 1: Duplicate Mutation & Failure Detection

**File:** `autogpt/agents/agent.py`

Create new mutation tracking functions:

```python
import hashlib
import json

def _compute_mutation_hash(mutation_dict: dict) -> str:
    """Create a stable hash of a mutation for comparison."""
    # Serialize to canonical JSON for consistent hashing
    canonical = json.dumps(mutation_dict, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode()).hexdigest()

def _load_mutation_history(project_name: str, bug_index: int, exps: list) -> dict:
    """Load mutation attempts: {hash: {count, last_error, tried_locations}}"""
    history_file = os.path.join(
        "experimental_setups", exps[-1], "mutations_history",
        f"mutation_failures_{project_name}_{bug_index}.json"
    )
    if os.path.exists(history_file):
        with open(history_file) as f:
            return json.load(f)
    return {}

def _save_mutation_history(project_name: str, bug_index: int, exps: list, history: dict):
    """Persist mutation failure history."""
    history_dir = os.path.join(
        "experimental_setups", exps[-1], "mutations_history"
    )
    os.makedirs(history_dir, exist_ok=True)
    history_file = os.path.join(
        history_dir, f"mutation_failures_{project_name}_{bug_index}.json"
    )
    with open(history_file, 'w') as f:
        json.dump(history, f, indent=2)

def _should_skip_mutation(mutation_dict: dict, history: dict, max_attempts: int = 3) -> bool:
    """Check if mutation has been tried too many times."""
    m_hash = _compute_mutation_hash(mutation_dict)
    if m_hash in history:
        attempts = history[m_hash].get('count', 0)
        if attempts >= max_attempts:
            logger.info(f"Skipping mutation (tried {attempts} times): {m_hash}")
            return True
    return False

def _record_mutation_failure(mutation_dict: dict, history: dict, error_msg: str):
    """Record that a mutation failed."""
    m_hash = _compute_mutation_hash(mutation_dict)
    if m_hash not in history:
        history[m_hash] = {'count': 0, 'errors': [], 'first_tried': None}
    
    history[m_hash]['count'] += 1
    history[m_hash]['errors'].append(error_msg)
    history[m_hash]['last_error'] = error_msg
    if history[m_hash]['first_tried'] is None:
        history[m_hash]['first_tried'] = str(datetime.now())
```

**Replace the mutation application loop (agent.py lines 315-330) with:**

```python
mutation_history = _load_mutation_history(self.project_name, self.bug_index, exps)
failed_locations = {}  # Track which lines keep failing

for m in mutants_json:
    # Skip already-tried mutations
    if _should_skip_mutation(m, mutation_history, max_attempts=3):
        continue
    
    fix_command = construct_fix_command(m, self.project_name, self.bug_index)
    if isinstance(fix_command, str):
        logger.warn(f"construct_fix_command returned string: {fix_command}")
        _record_mutation_failure(m, mutation_history, f"construct_fix_command returned str")
        continue
    
    name, args = extract_command(fix_command, None, self.config)
    exec_result = execute_command(name, args, self)
    logger.info(f"Mutant fix result: {exec_result[:100]}...")
    
    # Check for success
    if " 0 failing test" in exec_result:
        logger.info("Plausible mutant patch found: 0 failing tests")
        self._save_plausible_patch(m, source="mutant")
    else:
        # Record failure
        error_msg = exec_result[:200] if exec_result else "Unknown error"
        _record_mutation_failure(m, mutation_history, error_msg)
        
        # Track problematic locations
        target_line = m.get('target_lines', [['unknown']])[0][0]
        if target_line not in failed_locations:
            failed_locations[target_line] = {'count': 0, 'errors': []}
        failed_locations[target_line]['count'] += 1
        failed_locations[target_line]['errors'].append(error_msg)

# Save history for next cycle
_save_mutation_history(self.project_name, self.bug_index, exps, mutation_history)

# Warn if same location failing repeatedly
for line, info in failed_locations.items():
    if info['count'] >= 5:
        logger.warn(f"Location {line} failed {info['count']} times. Bug hint may be wrong.")
```

---

## PATCH 2: Safe Write_Fix Output Parsing

**Create validation function in `autogpt/commands/defects4j.py`:**

```python
def validate_changes_dict(change_dict: any) -> tuple[bool, str]:
    """Validate a change dictionary before applying.
    
    Returns: (is_valid, error_message)
    """
    if not isinstance(change_dict, dict):
        return False, f"Expected dict, got {type(change_dict).__name__}"
    
    # Validate file_name
    file_name = change_dict.get("file_name")
    if not file_name or not isinstance(file_name, str):
        return False, f"Missing or invalid 'file_name': {file_name}"
    
    if not file_name.strip():
        return False, "file_name is empty string"
    
    # Validate structure
    insertions = change_dict.get("insertions", [])
    if not isinstance(insertions, list):
        return False, f"'insertions' must be list, got {type(insertions).__name__}"
    
    deletions = change_dict.get("deletions", [])
    if not isinstance(deletions, list):
        return False, f"'deletions' must be list, got {type(deletions).__name__}"
    
    modifications = change_dict.get("modifications", [])
    if not isinstance(modifications, list):
        return False, f"'modifications' must be list, got {type(modifications).__name__}"
    
    # Validate modifications structure
    for i, mod in enumerate(modifications):
        if not isinstance(mod, dict):
            return False, f"modifications[{i}] must be dict, got {type(mod).__name__}"
        
        if 'line_number' not in mod:
            return False, f"modifications[{i}] missing 'line_number'"
        
        try:
            int(mod['line_number'])
        except (ValueError, TypeError):
            return False, f"modifications[{i}]['line_number'] not an integer: {mod['line_number']}"
        
        if 'modified_line' not in mod:
            return False, f"modifications[{i}] missing 'modified_line'"
        
        if not isinstance(mod['modified_line'], str):
            return False, f"modifications[{i}]['modified_line'] must be string"
    
    return True, ""

def execute_write_range(project_name, bug_index, changes_dicts, agent):
    """Apply changes safely with validation."""
    # Handle single dict or list of dicts
    if isinstance(changes_dicts, dict):
        changes_dicts = [changes_dicts]
    elif not isinstance(changes_dicts, list):
        raise TypeError(f"changes_dicts must be dict or list, got {type(changes_dicts).__name__}")
    
    project_dir = os.path.join(agent.config.workspace_path, project_name.lower()+"_"+str(bug_index)+"_buggy")
    
    for i, change_dict in enumerate(changes_dicts):
        # Validate before processing
        is_valid, error_msg = validate_changes_dict(change_dict)
        if not is_valid:
            raise ValueError(f"Invalid change_dict at index {i}: {error_msg}\nContent: {change_dict}")
        
        resolved = dict(change_dict)
        filepath = resolved["file_name"]  # Now guaranteed to be valid string
        filepath = preprocess_paths(agent, project_name, bug_index, filepath)
        resolved["file_name"] = os.path.join(project_dir, filepath)
        
        try:
            apply_changes(resolved)
        except FileNotFoundError as e:
            raise FileNotFoundError(
                f"Cannot apply changes to {resolved['file_name']}: {e}\n"
                f"Original file_name was: {change_dict['file_name']}"
            )
    
    run_ret = run_defects4j_tests(project_name, bug_index, agent)
    return "Lines written successfully, the result of running test cases on the modified code is the following:\n" + run_ret
```

**Also update mutation parsing in `autogpt/agents/agent.py` lines 308-315:**

```python
try:
    matched_blocks = re.findall(r'```(?:json)?(.*?)```', mutants, flags=re.DOTALL)
    if not matched_blocks:
        matched_blocks = [mutants]

    mutants_json = []
    for block in matched_blocks:
        try:
            parsed = json_repair.loads(block.strip())
        except Exception as e:
            logger.warn(f"Failed to parse mutation block: {e}")
            continue
        
        # Validate parsed output
        if parsed is None:
            logger.warn("Parsed mutation is None, skipping")
            continue
        
        if isinstance(parsed, dict):
            # Validate it looks like a mutation
            if 'file_name' in parsed or 'modifications' in parsed or 'deletions' in parsed:
                mutants_json.append(parsed)
            else:
                logger.warn(f"Dict missing expected keys: {list(parsed.keys())}")
        elif isinstance(parsed, list):
            mutants_json.extend(parsed)
        else:
            logger.warn(f"Unexpected parsed type: {type(parsed).__name__}, skipping")
    
    self.save_to_json(mutants_save_path, mutants_json)
    logger.info(f"Generated {len(mutants_json)} valid mutants")
except Exception as e:
    logger.error(f"Error loading/processing mutants response: {e}")
    return  # Fail gracefully instead of crashing
```

---

## PATCH 3: Bad Bug-Location Hint Escaping

**Update the mutation prompt in `autogpt/agents/base.py` lines 807-830:**

```python
def construct_detailed_mutations_prompt(self, detailed_buggies: str):
    """Construct mutation generation prompt with failure-aware instructions."""
    # ... existing code ...
    
    # Check if we've had many failures on this location
    mutation_failures = _load_mutation_history(self.project_name, self.bug_index, self.exps)
    failure_counts = {}
    for m_hash, info in mutation_failures.items():
        # Count unique error types
        for error in info.get('errors', []):
            if 'BUILD FAILED' in error or 'Compile failed' in error:
                key = "compile_failures"
            elif 'EOFException' in error:
                key = "eofexception"
            else:
                key = "test_failures"
            failure_counts[key] = failure_counts.get(key, 0) + 1
    
    # Add adaptive instructions based on failure history
    adaptive_hint = ""
    if failure_counts.get('compile_failures', 0) >= 10:
        adaptive_hint += (
            "\n\n⚠️  WARNING: Recent mutations on the suggested lines have caused COMPILE FAILURES.\n"
            "This may indicate the bug hint is INACCURATE. Consider:\n"
            "1. Mutating NEARBY LINES (±2-3 lines from the hint)\n"
            "2. Looking for similar patterns in NEIGHBORING METHODS\n"
            "3. Checking if the actual bug is in CALLERS of this function, not this line\n"
        )
    elif failure_counts.get('eofexception', 0) >= 5 or failure_counts.get('test_failures', 0) >= 10:
        adaptive_hint += (
            "\n\n⚠️  NOTICE: Many mutations have failed with the same error.\n"
            "The bug may not be at the suggested line location. Try:\n"
            "1. Expanding search to NEARBY METHOD BOUNDARIES\n"
            "2. RETURNING to 'collect information' state to re-examine the root cause\n"
        )
    
    context_prompt += adaptive_hint
    context_prompt += "Task for assistant: generate 30 mutants of the target buggy lines. Respect the fix format..."
    
    # If we're on high failure count, also include instruction to change strategy
    if failure_counts.get('compile_failures', 0) + failure_counts.get('test_failures', 0) >= 15:
        context_prompt += (
            "\n\nIMPORTANT: If ALL your mutations fail with the SAME ERROR, "
            "do NOT generate more mutants. Instead, call 'change_state' to return to "
            "'collect information to understand the bug' and reconsider the root cause."
        )
    
    return context_prompt
```

**Add state transition guidance in `states_description.json`:**

```json
{
    "trying out candidate fixes": "## Current state\n trying out candidate fixes: ...\n\n⚠️ IMPORTANT: If you generate 30 mutants and ALL fail with IDENTICAL errors (e.g., all 'BUILD FAILED' or all the same EOFException), this indicates the suggested bug location may be WRONG. In this case:\n1. Do NOT generate more mutants at the same location\n2. Call 'change_state' to transition back to 'collect information to understand the bug'\n3. Re-examine the test failure more carefully to find the ACTUAL bug location",
    
    "collect information to fix the bug": "...",
    "collect information to understand the bug": "..."
}
```

---

## Summary of Patch Impact

| Gap | Patch | Impact | Prevents |
|-----|-------|--------|----------|
| Duplicate mutations | Mutation hash tracking + skip logic | 10+ repeated identical mutations | Compress-1, JacksonDatabind-17 loops |
| Malformed output | Dict validation + exception handling | Crashes on missing `file_name` | LiquidAI-style crash on malformed JSON |
| Bad hints | Failure counting + adaptive prompt | Blind mutating of wrong location | 20+ mutations on same failing line |

---

## Testing Recommendations

1. **Run batch 0 with patches applied:**
   - Should skip repeated mutations after 3 attempts
   - Should validate all write_fix output before applying
   - Should detect when 10+ compile failures suggest wrong bug location

2. **Monitor new logs:**
   - Check `mutation_failures_*.json` for deduplication working
   - Verify validation errors are logged and skipped gracefully
   - Confirm adaptive hints appear when failure count ≥ 5

3. **Expected outcome:**
   - JacksonDatabind-17: Should detect compile failures after 10 attempts, change state
   - LiquidAI operations: Should reject malformed JSON with clear error, not crash

