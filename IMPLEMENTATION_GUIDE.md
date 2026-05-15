# Patch Implementation Priority Guide

## Files to Modify (in order)

### 1. **`autogpt/agents/agent.py`** - Duplicate mutation tracking
   - **Lines to add:** New functions before line 290
   - **Time estimate:** 15 minutes
   - **Risk:** Low (additive, no logic changes)
   - **Benefit:** Stops 30+ repeated mutations

**Add these functions above the mutation loop:**

```python
import hashlib
import json
from datetime import datetime

def _compute_mutation_hash(mutation_dict: dict) -> str:
    """Create SHA256 hash of mutation for deduplication."""
    canonical = json.dumps(mutation_dict, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode()).hexdigest()

def _load_mutation_history(project_name: str, bug_index: int, exps: list) -> dict:
    """Load {hash: {count, errors, first_tried}}"""
    history_file = os.path.join(
        "experimental_setups", exps[-1], "mutations_history",
        f"mutation_failures_{project_name}_{bug_index}.json"
    )
    try:
        if os.path.exists(history_file):
            with open(history_file) as f:
                return json.load(f)
    except Exception as e:
        logger.warn(f"Failed to load mutation history: {e}")
    return {}

def _save_mutation_history(project_name: str, bug_index: int, exps: list, history: dict):
    """Save mutation failure history."""
    history_dir = os.path.join(
        "experimental_setups", exps[-1], "mutations_history"
    )
    os.makedirs(history_dir, exist_ok=True)
    try:
        with open(os.path.join(history_dir, f"mutation_failures_{project_name}_{bug_index}.json"), 'w') as f:
            json.dump(history, f, indent=2)
    except Exception as e:
        logger.warn(f"Failed to save mutation history: {e}")

def _should_skip_mutation(mutation_dict: dict, history: dict, max_attempts: int = 3) -> bool:
    """True if mutation has been tried >= max_attempts times."""
    m_hash = _compute_mutation_hash(mutation_dict)
    if m_hash in history and history[m_hash].get('count', 0) >= max_attempts:
        logger.debug(f"Skipping duplicate mutation (attempt #{history[m_hash]['count'] + 1})")
        return True
    return False

def _record_mutation_failure(mutation_dict: dict, history: dict, error_msg: str):
    """Record mutation failure."""
    m_hash = _compute_mutation_hash(mutation_dict)
    if m_hash not in history:
        history[m_hash] = {'count': 0, 'errors': [], 'first_tried': str(datetime.now())}
    history[m_hash]['count'] += 1
    history[m_hash]['errors'].append(error_msg[-200:])  # Store last 200 chars
```

**Then replace the mutation loop (around line 315-330) with:**

```python
mutation_history = _load_mutation_history(self.project_name, self.bug_index, exps)
skipped_count = 0
processed_count = 0

for m in mutants_json:
    if _should_skip_mutation(m, mutation_history, max_attempts=3):
        skipped_count += 1
        continue
    
    try:
        fix_command = construct_fix_command(m, self.project_name, self.bug_index)
        name, args = extract_command(fix_command, None, self.config)
        exec_result = execute_command(name, args, self)
        
        if " 0 failing test" in exec_result:
            logger.info("✓ Plausible mutant found: 0 failing tests")
            self._save_plausible_patch(m, source="mutant")
        else:
            # Record the failure
            error_short = exec_result[:200] if isinstance(exec_result, str) else str(type(exec_result))
            _record_mutation_failure(m, mutation_history, error_short)
        
        processed_count += 1
    except Exception as e:
        logger.warn(f"Error processing mutation: {e}")
        _record_mutation_failure(m, mutation_history, str(e))

# Save updated history
_save_mutation_history(self.project_name, self.bug_index, exps, mutation_history)
logger.info(f"Mutation cycle: {processed_count} processed, {skipped_count} skipped (duplicates)")
```

---

### 2. **`autogpt/commands/defects4j.py`** - Validate write_fix output
   - **Lines to add:** New validation function before `execute_write_range` (~line 500)
   - **Time estimate:** 20 minutes
   - **Risk:** Low (checks before converting, won't break existing flow)
   - **Benefit:** Prevents crashes on malformed JSON, provides clear error messages

**Add this validation function (~line 500):**

```python
def validate_changes_dict(change_dict) -> tuple:
    """Validate change dict before applying.
    
    Returns: (is_valid: bool, error_msg: str or "")
    """
    if not isinstance(change_dict, dict):
        return False, f"Expected dict, got {type(change_dict).__name__}: {str(change_dict)[:100]}"
    
    # Check file_name
    file_name = change_dict.get("file_name")
    if not file_name:
        return False, f"Missing or empty 'file_name' field"
    if not isinstance(file_name, str):
        return False, f"'file_name' must be string, got {type(file_name).__name__}"
    
    # Check modifications
    modifications = change_dict.get("modifications", [])
    if not isinstance(modifications, list):
        return False, f"'modifications' must be list, got {type(modifications).__name__}"
    
    for i, mod in enumerate(modifications):
        if not isinstance(mod, dict):
            return False, f"modifications[{i}] must be dict, got {type(mod).__name__}"
        
        if 'line_number' not in mod:
            return False, f"modifications[{i}] missing 'line_number'"
        
        try:
            int(mod['line_number'])
        except (ValueError, TypeError):
            return False, f"modifications[{i}]['line_number'] not integer: {mod['line_number']}"
        
        if 'modified_line' not in mod:
            return False, f"modifications[{i}] missing 'modified_line'"
        if not isinstance(mod.get('modified_line', ''), str):
            return False, f"modifications[{i}]['modified_line'] must be string"
    
    # Check deletions
    deletions = change_dict.get("deletions", [])
    if not isinstance(deletions, list):
        return False, f"'deletions' must be list, got {type(deletions).__name__}"
    
    # Check insertions
    insertions = change_dict.get("insertions", [])
    if not isinstance(insertions, list):
        return False, f"'insertions' must be list, got {type(insertions).__name__}"
    
    return True, ""
```

**Then update `execute_write_range` (around line 557-567) to validate:**

```python
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    """Apply changes safely with validation."""
    logger.debug("execute_write_range: Starting")
    
    # Normalize to list
    if isinstance(changes_dicts, dict):
        changes_dicts = [changes_dicts]
    elif not isinstance(changes_dicts, list):
        raise TypeError(f"Expected dict or list, got {type(changes_dicts).__name__}")
    
    if len(changes_dicts) == 0:
        raise ValueError("changes_dicts is empty")
    
    project_dir = os.path.join(agent.config.workspace_path, f"{project_name.lower()}_{bug_index}_buggy")
    
    # Validate ALL changes before applying any
    for i, change_dict in enumerate(changes_dicts):
        is_valid, error_msg = validate_changes_dict(change_dict)
        if not is_valid:
            logger.error(f"Invalid change at index {i}: {error_msg}")
            raise ValueError(
                f"Change {i} validation failed: {error_msg}\n"
                f"Content preview: {str(change_dict)[:200]}"
            )
    
    # Now apply validated changes
    for change_dict in changes_dicts:
        resolved = dict(change_dict)
        filepath = resolved["file_name"]
        filepath = preprocess_paths(agent, project_name, bug_index, filepath)
        resolved["file_name"] = os.path.join(project_dir, filepath)
        
        try:
            apply_changes(resolved)
            logger.info(f"Successfully applied changes to {resolved['file_name']}")
        except FileNotFoundError as e:
            raise FileNotFoundError(
                f"File not found: {resolved['file_name']}\n"
                f"Original path was: {change_dict['file_name']}"
            )
        except Exception as e:
            raise ValueError(f"Failed to apply changes: {e}")
    
    logger.debug("execute_write_range: Running tests")
    run_ret = run_defects4j_tests(project_name, bug_index, agent)
    
    return "Lines written successfully, the result of running test cases on the modified code is the following:\n" + run_ret
```

---

### 3. **`apply_changes.py`** - Better error handling
   - **Lines to modify:** Full function replacement (lines 2-47)
   - **Time estimate:** 25 minutes
   - **Risk:** Medium (affects file writing, but with MORE safety checks)
   - **Benefit:** Clear error messages, won't crash on edge cases

**Replace the entire `apply_changes` function with:**

```python
def apply_changes(change_dict):
    """Apply code changes safely with comprehensive error handling."""
    import logging as builtin_logging
    
    logger = builtin_logging.getLogger(__name__)
    
    # VALIDATION PASS 1: Basic structure
    file_name = change_dict.get("file_name", "")
    if not file_name or not isinstance(file_name, str):
        raise ValueError(f"Invalid file_name: {repr(file_name)}")
    
    if not os.path.exists(file_name):
        raise FileNotFoundError(f"File does not exist: {file_name}")
    
    insertions = change_dict.get("insertions", [])
    deletions = change_dict.get("deletions", [])
    modifications = change_dict.get("modifications", [])
    
    # Read original file
    try:
        with open(file_name, 'r') as file:
            lines = file.readlines()
    except Exception as e:
        raise IOError(f"Failed to read {file_name}: {e}")
    
    original_lines = lines.copy()
    affected_lines = set()
    
    try:
        # PASS 2: Apply deletions
        for deletion_item in deletions:
            try:
                line_num = int(deletion_item)
                if 1 <= line_num <= len(lines):
                    lines[line_num - 1] = "\n"  # Replace with blank
                    affected_lines.add(line_num)
                else:
                    logger.warn(f"Deletion line {line_num} out of range (file has {len(lines)} lines)")
            except (ValueError, TypeError) as e:
                logger.warn(f"Skipping invalid deletion line_number: {deletion_item} ({e})")
        
        # PASS 3: Apply modifications
        for mod_idx, modification in enumerate(modifications):
            if not isinstance(modification, dict):
                logger.warn(f"Skipping modification[{mod_idx}]: not a dict ({type(modification).__name__})")
                continue
            
            try:
                line_num = int(modification.get("line_number", 0))
                modified_line = modification.get("modified_line", "")
                
                if not isinstance(modified_line, str):
                    raise TypeError(f"modified_line must be string, got {type(modified_line).__name__}")
                
                if 1 <= line_num <= len(lines):
                    if not modified_line.endswith("\n"):
                        modified_line += "\n"
                    lines[line_num - 1] = modified_line
                    affected_lines.add(line_num)
                else:
                    logger.warn(f"Modification line {line_num} out of range")
            except (ValueError, TypeError, KeyError) as e:
                logger.warn(f"Skipping modification[{mod_idx}]: {e}")
        
        # PASS 4: Apply insertions (sorted by line number)
        line_offset = 0
        sorted_insertions = []
        for ins_idx, insertion in enumerate(insertions):
            if not isinstance(insertion, dict):
                logger.warn(f"Skipping insertion[{ins_idx}]: not a dict")
                continue
            
            try:
                line_num = int(insertion.get("line_number", 0))
                sorted_insertions.append((line_num, ins_idx, insertion))
            except (ValueError, TypeError):
                logger.warn(f"Skipping insertion[{ins_idx}]: invalid line_number")
        
        sorted_insertions.sort(key=lambda x: x[0])
        
        for line_num, ins_idx, insertion in sorted_insertions:
            try:
                new_lines_list = insertion.get("new_lines", [])
                if not isinstance(new_lines_list, list):
                    logger.warn(f"Insertion[{ins_idx}] new_lines not a list")
                    continue
                
                for new_line in new_lines_list:
                    if not isinstance(new_line, str):
                        logger.warn(f"Insertion[{ins_idx}] line not string: {type(new_line).__name__}")
                        continue
                    
                    if not new_line.endswith("\n"):
                        new_line += "\n"
                    
                    insert_pos = min(line_num - 1 + line_offset, len(lines))
                    lines.insert(insert_pos, new_line)
                    line_offset += 1
                    affected_lines.add(insert_pos)
            except Exception as e:
                logger.warn(f"Skipping insertion[{ins_idx}]: {e}")
        
    except Exception as e:
        # Restore original if something went wrong
        logger.error(f"Error during modifications, restoring original: {e}")
        lines = original_lines
        raise
    
    # WRITE BACK: Verify we have content before writing
    if not lines:
        logger.error("All lines were deleted! Restoring original.")
        lines = original_lines
    
    try:
        with open(file_name, 'w') as file:
            file.writelines(lines)
        logger.info(f"Successfully wrote {len(lines)} lines to {file_name}")
    except Exception as e:
        raise IOError(f"Failed to write {file_name}: {e}")
    
    return affected_lines
```

---

### 4. **`autogpt/agents/base.py`** - Add stuck-location detection
   - **Lines to add:** New method (~line 800)
   - **Time estimate:** 20 minutes
   - **Risk:** Low (only adds detection, doesn't change strategy yet)
   - **Benefit:** Enables agent to recognize it's stuck and change approach

**Add this method to the Agent class:**

```python
def detect_stuck_at_location(self, max_attempts: int = 5) -> tuple:
    """Detect if we're stuck mutating the same lines repeatedly.
    
    Returns: (is_stuck: bool, attempts_count: int, location_info: str)
    """
    from .defects4j import extract_targeted_lines
    
    # Look at last 10 commands
    write_commands = []
    for msg in reversed(self.history[-10:]):
        if msg.role == "assistant":
            try:
                text = msg.content
                command_dict = extract_dict_from_response(text)
                if command_dict and command_dict.get("command", {}).get("name") in ["write_fix", "write_range"]:
                    changes = command_dict.get("command", {}).get("args", {}).get("changes_dicts", [])
                    lines = extract_targeted_lines(changes)
                    write_commands.append((set(lines), command_dict))
            except:
                pass
    
    if len(write_commands) < max_attempts:
        return False, 0, ""
    
    # Check if all recent commands targeted the same lines
    first_location = write_commands[0][0]
    same_location_count = 0
    
    for lines_set, cmd in write_commands:
        # Check if overlap > 80%
        if lines_set and first_location:
            overlap = len(lines_set & first_location) / max(len(lines_set), len(first_location))
            if overlap > 0.8:
                same_location_count += 1
    
    if same_location_count >= max_attempts:
        location_str = ",".join(map(str, sorted(first_location)[:5]))
        return True, same_location_count, f"Lines: {location_str}"
    
    return False, 0, ""
```

**Then in the mutation prompt generation (around line 810-830), check this and warn:**

```python
is_stuck, attempts, location = self.detect_stuck_at_location(max_attempts=5)

if is_stuck:
    logger.warn(f"STUCK DETECTION: {attempts} consecutive writes to same location")
    
    stuck_warning = (
        f"\n\n⚠️ **IMPORTANT WARNING**: You have attempted to fix the SAME lines ({location}) "
        f"{attempts} times, and all attempts have FAILED. This suggests:\n"
        f"1. The bug location hint may be INCORRECT\n"
        f"2. The actual bug may be in a DIFFERENT location (callers, different method, etc.)\n"
        f"3. Simple mutations at this location cannot fix the bug\n\n"
        f"**ACTION REQUIRED**: Call 'change_state' to return to 'collect information to fix the bug' "
        f"and reconsider the root cause. Do NOT generate more mutants at the same location."
    )
    
    context_prompt = stuck_warning + context_prompt
    
    # Also suggest which state to go back to
    self._suggest_state = "collect information to fix the bug"
```

---

## Testing Checklist

After implementing all patches:

```
[ ] Patch 1: Run experiment_40 again
   - Check: mutation_failures_*.json file created
   - Verify: Skipped messages appear in logs after mutation 3
   
[ ] Patch 2: Run with intentionally malformed JSON output
   - Check: Validation catches missing file_name
   - Check: Error message is clear and helpful
   
[ ] Patch 3: Run Compress-1 (known compilation failures)
   - Check: apply_changes handles gracefully
   - Check: No FileNotFoundError crashes
   
[ ] Patch 4: Run experiment_39 (JacksonDatabind-17)
   - Check: Stuck detection triggers after 5 attempts
   - Check: Warning message appears in prompt
   - Check: Agent optionally changes state
```

---

## Rollback Plan

If patches cause issues:

1. **Patch 1:** Remove mutation_history checks - falls back to original behavior
2. **Patch 2:** Comment out validation - skips checking, assumes well-formed
3. **Patch 3:** Keep original apply_changes - just loses error detail
4. **Patch 4:** Remove stuck detection - agent keeps mutating (original behavior)

All patches are **additive and gracefully degrade** to original behavior if disabled.

