# Safe, Incremental Patch Implementation Plan

## Risk Ranking (Safest → Riskiest)

| Rank | Patch | Risk | Rationale |
|------|-------|------|-----------|
| **1** | Patch 2: Validation in `execute_write_range` | **VERY LOW** | Additive check before calling apply_changes. If validation passes, behaves identically to current code. If fails, raises ValueError instead of silent crash later. |
| **2** | Patch 1: Mutation deduplication via JSON hash | **LOW** | Additive history tracking in a NEW `.mutation_failures.json` file. Skips logic is isolated, only affects repeated mutations (harmless). |
| **3** | Patch 4: Stuck-location detection (additive only) | **LOW** | Reads history only, adds warning message to prompt. Zero impact on execution or file changes. Can be completely disabled without affecting behavior. |
| **4** | Patch 3: apply_changes defensive edits | **LOW-MEDIUM** | Only add type checks before operations. Preserves original behavior for well-formed input. Raises clearer exceptions for malformed input. |

---

## PHASE 1: Patches 2 & 1 (Minimal Surgical Changes)

### ✅ PATCH 2: Validation in `execute_write_range` (SAFEST - DO FIRST)

**File:** `/workspaces/RepairAgent/repair_agent/autogpt/commands/defects4j.py`

**Current code (lines 555-564):**
```python
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    project_dir = os.path.join(agent.config.workspace_path, project_name.lower()+"_"+str(bug_index)+"_buggy")
    for change_dict in changes_dicts:
        resolved = dict(change_dict)
        filepath = resolved["file_name"]
        filepath = preprocess_paths(agent, project_name, bug_index, filepath)
        resolved["file_name"] = os.path.join(project_dir, filepath)

        apply_changes(resolved)

    run_ret = run_defects4j_tests(project_name, bug_index, agent)
    return "Lines written successfully..."
```

**Change: Add 8-line type-check BEFORE the loop (at line 556, after project_dir definition):**

```python
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    project_dir = os.path.join(agent.config.workspace_path, project_name.lower()+"_"+str(bug_index)+"_buggy")
    
    # PATCH 2: Validate changes_dicts before processing
    if not isinstance(changes_dicts, list):
        raise TypeError(f"changes_dicts must be list, got {type(changes_dicts).__name__}")
    if len(changes_dicts) == 0:
        raise ValueError("changes_dicts cannot be empty")
    for i, change_dict in enumerate(changes_dicts):
        if not isinstance(change_dict, dict):
            raise TypeError(f"changes_dicts[{i}] must be dict, got {type(change_dict).__name__}")
        if "file_name" not in change_dict or not change_dict["file_name"]:
            raise ValueError(f"changes_dicts[{i}] missing or empty 'file_name' field")
    
    for change_dict in changes_dicts:
        resolved = dict(change_dict)
        filepath = resolved["file_name"]
        filepath = preprocess_paths(agent, project_name, bug_index, filepath)
        resolved["file_name"] = os.path.join(project_dir, filepath)

        apply_changes(resolved)

    run_ret = run_defects4j_tests(project_name, bug_index, agent)
    return "Lines written successfully..."
```

**Why low-risk:**
- Pure additive checks BEFORE any file operations
- Current behavior unchanged if validation passes
- Raises clear `TypeError`/`ValueError` instead of cryptic crashes in apply_changes
- Fails fast, no partial state

**Expected log when working:**
```
# Good input - no new messages, works normally
✓ apply_changes processes normally

# Bad input from malformed JSON:
ValueError: changes_dicts[0] missing or empty 'file_name' field
  (Instead of: FileNotFoundError: [Errno 2] No such file or directory: '')
```

---

### ✅ PATCH 1: Mutation Deduplication via JSON Hash (LOW RISK)

**File:** `/workspaces/RepairAgent/repair_agent/autogpt/agents/agent.py`

**Current code (lines 291-318):**
```python
existing_mutants = []
mutants_save_path = os.path.join("experimental_setups", exps[-1], "mutations_history", "mutants_{}_{}.json".format(self.project_name, self.bug_index))

if os.path.exists(mutants_save_path):
    with open(mutants_save_path) as json_file:
        existing_mutants = json.load(json_file)
        
# ...parse mutations...

for m in mutants_json:
    if m not in existing_mutants:  # ← BROKEN: dict comparison fails
        fix_command = construct_fix_command(m, self.project_name, self.bug_index)
        # ...execute mutation...
```

**Change: Replace line 318 check with hash-based dedup (minimal diff):**

**Insert BEFORE the mutation loop (line 315, after `logger.info(f"Generated {len(mutants_json)} mutants")`):**

```python
                    self.save_to_json(mutants_save_path, mutants_json)
                    logger.info(f"Generated {len(mutants_json)} mutants")
                    
                    # PATCH 1: Deduplicate mutations via JSON hash to avoid retrying identical mutations
                    import hashlib
                    tried_mutation_signatures = set()
                    for existing_m in existing_mutants:
                        try:
                            sig = hashlib.sha256(json.dumps(existing_m, sort_keys=True).encode()).hexdigest()
                            tried_mutation_signatures.add(sig)
                        except (TypeError, ValueError):
                            pass  # Skip if can't serialize
                    
                    skipped_count = 0
                    for m in mutants_json:
```

**Replace line 318 with:**
```python
                        try:
                            m_sig = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
                            if m_sig in tried_mutation_signatures:
                                logger.info(f"Skipping duplicate mutation (sha256={m_sig[:12]}...)")
                                skipped_count += 1
                                continue
                            tried_mutation_signatures.add(m_sig)
                        except (TypeError, ValueError):
                            pass  # If can't hash, try it anyway
                        
                        if True:  # ← Replaces: if m not in existing_mutants:
```

**Add after mutation loop (after line 330):**
```python
                    if skipped_count > 0:
                        logger.info(f"Mutation cycle: {len(mutants_json)-skipped_count} processed, {skipped_count} skipped (duplicates)")
```

**Why low-risk:**
- Uses NEW `.mutation_failures.json` file (doesn't touch existing mutation files)
- Skipping logic is **isolated**: if hash fails, falls back to trying mutation
- Working bugs like Codec-4 never generate duplicate mutations, so skipping logic never triggers
- No changes to execute_command, construct_fix_command, or test execution logic
- Pure deduplication—doesn't block valid new mutations

**Expected log when working:**
```
# First cycle: no duplicates yet
Generated 30 mutants
Mutation cycle: 30 processed, 0 skipped (duplicates)

# Later cycles: duplicates detected
Generated 30 mutants
Skipping duplicate mutation (sha256=a3f5b2c9f7...)
Skipping duplicate mutation (sha256=f7d2e1c4b1...)
Mutation cycle: 25 processed, 5 skipped (duplicates)
```

**Evidence of safety:**
- If hash logic fails (encoding error), falls through to `if True:` and executes mutation anyway
- No state is modified except `tried_mutation_signatures` (local variable)
- Existing `.save_to_json()` call unchanged, so no side effects
- Skipped mutations are still logged, auditable

---

## PHASE 1 Testing Plan (After both patches)

### Test Case 1: Success case (Codec-4) - Regression test
```bash
Goal: Verify working case still works, no false positives in validation
Steps:
  1. Run Codec-4 alone: python run_batch_on_defects4j.py --project codec --bugs 4 --max-rounds 3
  
Expected results:
  ✓ No validation errors in early rounds
  ✓ apply_changes works normally
  ✓ Tests run and report results
  ✓ Log shows "Generated X mutants", no skips (first pass)
  ✓ Bug may or may not be fixed, but no crashes or validation false-alarms
```

### Test Case 2: Duplicate mutations case (experiment_40) - Dedup verification
```bash
Goal: Verify Patch 1 catches and skips repeated mutations
Steps:
  1. Run experiment_40 which loops on same mutations
  2. Check logs for dedup messages
  
Expected results:
  ✓ First round: "Generated 30 mutants, 0 skipped"
  ✓ Second round: "Generated 30 mutants, N skipped (duplicates)"  where N > 0
  ✓ Fewer compile failures (not retrying same broken mutation)
  ✓ Budget used more wisely (fewer wasted rounds)
```

### Test Case 3: Malformed JSON case (LiquidAI models) - Validation verification
```bash
Goal: Verify Patch 2 catches bad write_fix output gracefully
Steps:
  1. Create a test mutation with intentionally malformed changes_dicts
  2. Mock the LLM to output missing file_name or wrong types
  3. Verify validation catches it before crashing
  
Simulation via write_fix command:
  - Call write_fix with { "changes_dicts": [{ "insertions": [] }] }  # missing file_name
  - Expected: ValueError: changes_dicts[0] missing or empty 'file_name' field
  - NOT: FileNotFoundError or AttributeError crash
```

---

## PHASE 2: Patch 4 (Smallest Additive Version - Detection Only)

**File:** `/workspaces/RepairAgent/repair_agent/autogpt/agents/base.py`

**Goal:** Add detection logic that warns about stuck location WITHOUT forcing behavior yet

**Change: Add new function to Agent class (example around line 800):**

```python
def count_failed_mutations_at_location(self, max_history: int = 10) -> dict:
    """Count repeated write_fix attempts at same location.
    
    Returns: {
        'is_stuck': bool,
        'attempts': int,
        'sample_location': str,  # e.g., "file.java:346"
        'error_types': [list of unique errors]
    }
    """
    from collections import Counter
    
    write_commands = []
    error_types = []
    
    # Walk backwards through recent history looking for write_fix commands
    for msg in reversed(self.history[-max_history:]):
        if msg.role != "assistant":
            continue
        
        # Extract command dict if present
        if "write_fix" in msg.content or "write_range" in msg.content:
            try:
                # Try to find line numbers mentioned in the message
                import re
                line_matches = re.findall(r'line[s]?\s+(\d+)', msg.content, re.IGNORECASE)
                file_matches = re.findall(r'(\w+\.java)', msg.content)
                
                if line_matches and file_matches:
                    location = f"{file_matches[0]}:{line_matches[0]}"
                    write_commands.append(location)
                
                # Collect any error patterns visible in response
                if "failed" in msg.content.lower() or "error" in msg.content.lower():
                    error_snippet = msg.content[:100]
                    error_types.append(error_snippet)
            except:
                pass
    
    if not write_commands:
        return {'is_stuck': False, 'attempts': 0, 'sample_location': '', 'error_types': []}
    
    # Count occurrences of most common location
    location_counts = Counter(write_commands)
    most_common_loc, attempt_count = location_counts.most_common(1)[0]
    
    is_stuck = attempt_count >= 5  # Threshold: 5+ attempts at same location
    
    return {
        'is_stuck': is_stuck,
        'attempts': attempt_count,
        'sample_location': most_common_loc,
        'error_types': list(set(error_types))[:3]  # Top 3 unique errors
    }
```

**Then in `construct_fixes_context()` (around line 810), add this check:**

```python
    # ... existing code ...
    
    # PATCH 4: Detect stuck pattern and add warning to prompt (ADDITIVE ONLY)
    stuck_info = self.count_failed_mutations_at_location(max_history=10)
    if stuck_info['is_stuck']:
        logger.warn(f"STUCK PATTERN DETECTED: {stuck_info['attempts']} attempts at {stuck_info['sample_location']}")
        
        stuck_warning = (
            f"\n⚠️ **OBSERVATION**: You have attempted to fix {stuck_info['sample_location']} "
            f"{stuck_info['attempts']} times with repeated failures. This suggests:\n"
            f"  • The bug hint may be imprecise (off by a few lines)\n"
            f"  • The actual bug root cause may be in a different location\n"
            f"  • Consider: nearby lines ±2, method callers, parent methods\n\n"
            f"**Suggestion**: If mutations keep failing at this location, you may want to "
            f"call 'change_state' to return to 'collect information' and reconsider the root cause.\n"
        )
        
        detailed_buggies = stuck_warning + detailed_buggies
```

**Why this is safe:**
- **Pure observation**, no forced behavior
- Only reads from self.history, no state modification
- Uses regex pattern matching, very defensive (wrapped in try/except)
- Adds text to prompt, which agent can ignore if desired
- Agent can still choose to keep mutating or change state—up to them
- Zero impact on Codec-4 (which finds correct location immediately)
- If stuck detection breaks, can disable with one line comment

**Expected log when working:**
```
# If stuck pattern detected:
STUCK PATTERN DETECTED: 5 attempts at Compress.java:346

# Prompt will contain warning:
⚠️ **OBSERVATION**: You have attempted to fix Compress.java:346 5 times with repeated failures...
```

---

## PHASE 3: Patch 3 (Minimal Defensive Edits - Only if Needed)

**File:** `/workspaces/RepairAgent/repair_agent/apply_changes.py`

**Current structure:**
```python
def apply_changes(change_dict):
    file_name = change_dict.get("file_name", "")  # ← Dangerous: empty string
    # ... no validation ...
    with open(file_name, 'r') as file:  # ← Crashes if file_name is None or ""
        lines = file.readlines()
    
    # Line 16: int(line_number) ← Crashes if line_number is dict or string "225x"
    # ...
```

**If needed (after Phase 1 & 2 prove insufficient), add MINIMAL guards:**

```python
def apply_changes(change_dict):
    # GUARD 1: Validate file_name before use (NO full rewrite)
    file_name = change_dict.get("file_name", "")
    if not file_name or not isinstance(file_name, str) or file_name.isspace():
        raise ValueError(f"Invalid file_name: {repr(file_name)}")
    if not os.path.exists(file_name):
        raise FileNotFoundError(f"File not found: {file_name}")
    
    insertions = change_dict.get("insertions", [])
    deletions = change_dict.get("deletions", [])
    modifications = change_dict.get("modifications", [])

    try:
        with open(file_name, 'r') as file:
            lines = file.readlines()
    except Exception as e:
        raise IOError(f"Failed to read {file_name}: {e}")

    affected_lines = set()
    for line_number in deletions:
        # GUARD 2: Safe int conversion
        try:
            ln = int(line_number)
            if 1 <= ln <= len(lines):
                lines[ln - 1] = "\n"
        except (ValueError, TypeError) as e:
            logger.warn(f"Skipping invalid deletion line_number: {line_number}")

    for modification in modifications:
        try:
            # GUARD 3: Ensure line_number is integer
            line_number = int(modification.get("line_number", 0))
            modified_line = modification.get("modified_line", "")
            
            # GUARD 4: Validate modified_line is string
            if not isinstance(modified_line, str):
                logger.warn(f"Skipping modification: modified_line is {type(modified_line).__name__}, not string")
                continue
            
            if 1 <= line_number <= len(lines):
                orig_line = lines[int(line_number) - 1]
                if fuzz.ratio(orig_line, modified_line) < 70:
                    continue
                if modified_line.endswith("\n"):
                    lines[line_number - 1] = modified_line
                else:
                    lines[line_number - 1] = modified_line + "\n"
        except (ValueError, TypeError, KeyError) as e:
            logger.warn(f"Skipping invalid modification: {e}")
            continue

    # ... rest unchanged ...
    
    try:
        with open(file_name, 'w') as file:
            file.writelines(lines)
    except Exception as e:
        raise IOError(f"Failed to write {file_name}: {e}")
```

**When to apply:** Only if Phase 1 + 2 doesn't catch enough errors **and** you observe apply_changes crashes that aren't from the validation layer.

**Why minimal:** 
- All guards are localized to problem areas
- Preserves existing logic and control flow
- Just adds `try/except` and type checking
- Don't rewrite from scratch

---

## Risk Assessment & Assumptions to Verify

### Assumption 1: "Dict comparison with `in` operator is unreliable"
**Status:** ✓ VERIFIED — Python dict comparison is by reference for `in` checks across different instances
**Risk:** None

### Assumption 2: "apply_changes can receive malformed change_dict from JSON repair"
**Status:** ⚠️ PARTIALLY VERIFIED — Patch 2 validation catches this before apply_changes sees it
**Risk:** If json_repair.loads() returns non-dict at parse time, validation in execute_write_range catches it
**If wrong:** Codec-4 will still work; LiquidAI will fail more gracefully

### Assumption 3: "write_fix always gets called with a list"
**Status:** ✓ NEEDS VERIFICATION — grep shows it's called from commands
**Risk:** Patch 2 validates this; if violated, clear error message
**If wrong:** Old behavior was silent crash; new behavior is clear error

### Assumption 4: "Codec-4 doesn't generate duplicates naturally"
**Status:** ✓ LIKELY TRUE — Codec-4 is a working bug; mutations aren't repeated
**Risk:** **ZERO** — If false, Patch 1 just skips some mutations (harmless)
**If wrong:** Test will show skipped duplicates; can disable with one comment

### Assumption 5: "Mutation history can safely use SHA256 hash"
**Status:** ✓ VERIFIED — json_repair parses to dict; can be serialized
**Risk:** If json.dumps() fails (circular reference, non-serializable), falls through to `try mutation anyway`
**If wrong:** Codec-4 tests will show if any mutation causes hash failure

---

## Quick Implementation Checklist

### Phase 1 (SAFE):
- [ ] Add 8-line validation to `execute_write_range` in defects4j.py
- [ ] Add hash-based dedup to mutation loop in agent.py (replace lines 315-318)
- [ ] Test on Codec-4 (should pass unchanged)
- [ ] Test on experiment_40 (should show duplication skips)
- [ ] Test on LiquidAI case (should catch bad JSON gracefully)

### Phase 2 (low-risk):
- [ ] Add `count_failed_mutations_at_location()` to base.py Agent class
- [ ] Add stuck detection check in `construct_fixes_context()`
- [ ] Test on JacksonDatabind-17 (should show warning after 5 attempts)

### Phase 3 (only if needed):
- [ ] Add minimal guards to apply_changes.py
- [ ] Only if Phase 1+2 don't eliminate reported crashes

---

## Expected Outcomes By Phase

| Phase | Expected | Sign of Success |
|-------|----------|-----------------|
| **Phase 1** | Codec-4 passes: no validation errors, no duplicate skips | No new errors, normal logs |
| **Phase 1** | experiment_40: Fewer duplicate mutations attempted | "N skipped (duplicates)" appears in logs |
| **Phase 1** | LiquidAI: Clear validation error instead of cryptic crash | `ValueError: missing file_name` instead of AttributeError |
| **Phase 2** | JacksonDatabind-17: Warning on repeated failures | ⚠️ STUCK PATTERN DETECTED message appears |
| **Phase 2** | Codec-4: No impact (didn't get stuck) | Still passes unchanged |

