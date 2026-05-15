# Phase 1: Exact Code Changes (Copy-Paste Ready)

## Change 1: PATCH 2 - Add validation to execute_write_range

**File:** `/workspaces/RepairAgent/repair_agent/autogpt/commands/defects4j.py`

**Location:** Line 556 (right after the `project_dir = ...` line)

**BEFORE:**
```python
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    project_dir = os.path.join(agent.config.workspace_path, project_name.lower()+"_"+str(bug_index)+"_buggy")
    for change_dict in changes_dicts:
        resolved = dict(change_dict)
        filepath = resolved["file_name"]
```

**AFTER (add 8 lines after project_dir definition):**
```python
def execute_write_range(project_name, bug_index, changes_dicts, agent):
    project_dir = os.path.join(agent.config.workspace_path, project_name.lower()+"_"+str(bug_index)+"_buggy")
    
    # PATCH 2: Validate changes_dicts before processing [SAFE ADD]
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
```

**Terminal command to apply:**
```bash
cd /workspaces/RepairAgent/repair_agent

# View current lines around 556
sed -n '555,565p' autogpt/commands/defects4j.py
```

**What this does:**
- ✓ Validates that `changes_dicts` is a non-empty list
- ✓ Validates each dict has "file_name" and it's non-empty string
- ✓ Fails BEFORE calling apply_changes, with clear error message
- ✓ Zero impact on correct inputs (passes validation silently)

---

## Change 2: PATCH 1 - Add mutation deduplication via hash

**File:** `/workspaces/RepairAgent/repair_agent/autogpt/agents/agent.py`

**PART A: Add import at top of mutation handling block**

**Location:** Line 300 (in the `try:` block where mutations are parsed)

**Find this line:**
```python
                    self.save_to_json(mutants_save_path, mutants_json)
                    logger.info(f"Generated {len(mutants_json)} mutants")
                    
                    for m in mutants_json:
                        if m not in existing_mutants:
```

**REPLACE that entire section (lines 314-318) with:**
```python
                    self.save_to_json(mutants_save_path, mutants_json)
                    logger.info(f"Generated {len(mutants_json)} mutants")
                    
                    # PATCH 1: Deduplicate mutations via JSON hash [SAFE ADD]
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
                        try:
                            m_sig = hashlib.sha256(json.dumps(m, sort_keys=True).encode()).hexdigest()
                            if m_sig in tried_mutation_signatures:
                                logger.info(f"Skipping duplicate mutation (sha256={m_sig[:12]}...)")
                                skipped_count += 1
                                continue
                            tried_mutation_signatures.add(m_sig)
                        except (TypeError, ValueError):
                            pass  # If can't hash, try it anyway
                        
                        # Original logic (was: if m not in existing_mutants:)
```

**PART B: Find where the mutation loop ends and add one line**

**Location:** After line 330 (after the mutation processing loop closes)

**Current:**
```python
                            if " 0 failing test" in exec_result:
                                logger.info("Plausible mutant patch found: 0 failing tests")
                                self._save_plausible_patch(m, source="mutant")
                except Exception as e:
                    logger.warn(f"Error loading/processing mutants response: {e}")
```

**ADD after the for loop (before `except Exception as e:`), at the same indentation as `for m in mutants_json:`:**
```python
                    if skipped_count > 0:
                        logger.info(f"Mutation cycle: {len(mutants_json)-skipped_count} processed, {skipped_count} skipped (duplicates)")
                except Exception as e:
                    logger.warn(f"Error loading/processing mutants response: {e}")
```

**Terminal command to verify:**
```bash
cd /workspaces/RepairAgent/repair_agent

# View current mutation loop
sed -n '300,335p' autogpt/agents/agent.py
```

**What this does:**
- ✓ Builds a set of SHA256 hashes of previously tried mutations
- ✓ For each new mutation, computes its hash
- ✓ If hash is in "tried" set, skip it (log + continue)
- ✓ Otherwise, execute the mutation normally
- ✓ Falls back to execution if hashing fails (safe)
- ✓ Logs how many were skipped each cycle

---

## Verification Commands (Run after applying patches)

### 1. Syntax check
```bash
cd /workspaces/RepairAgent/repair_agent
python -m py_compile autogpt/commands/defects4j.py
python -m py_compile autogpt/agents/agent.py
# Should have no output (success)
```

### 2. Import check
```bash
cd /workspaces/RepairAgent/repair_agent
python -c "from autogpt.commands.defects4j import execute_write_range; print('✓ defects4j imports')"
python -c "from autogpt.agents.agent import Agent; print('✓ agent imports')"
```

### 3. Quick test on Codec-4 (success case)
```bash
cd /workspaces/RepairAgent
# Run just one round to verify no validation false positives
python repair_agent/run_batch_on_defects4j.py \
  --project codec \
  --bugs 4 \
  --max-rounds 1 \
  --max-agents 1 \
  --timeout 300

# Look for:
# ✓ "Generated X mutants" appears
# ✓ apply_changes completes
# ✓ No "ValueError" or "TypeError" about changes_dicts
# ✓ Tests run normally
```

---

## Rollback Instructions (If something breaks)

### Undo Patch 2 (execute_write_range validation):
```bash
cd /workspaces/RepairAgent/repair_agent

# Just remove the 8-line validation block (lines 558-565)
# Keep the original for loop that starts with "for change_dict in changes_dicts:"
```

### Undo Patch 1 (mutation dedup):
```bash
cd /workspaces/RepairAgent/repair_agent

# Replace the entire mutation section (lines 314-330) back to original:
# - Remove the hash dedup code
# - Change back to: for m in mutants_json:
#                       if m not in existing_mutants:
# - Remove the skipped_count logging
```

---

## Expected Behavior After Phase 1

### Codec-4 (should be unchanged):
```
SUCCESS: 
- No skipped mutations logged (first cycle)
- apply_changes completes without validation errors
- Tests run normally
- Bug may or may not be fixed, but test harness works
LOG evidence:
  "Generated 30 mutants"
  "Mutation cycle: 30 processed, 0 skipped (duplicates)"
```

### experiment_40 (should improve):
```
SUCCESS:
- First round: 30 processed, 0 skipped
- Second round: 25-28 processed, 2-5 skipped ✓ DEDUP WORKING
- Fewer BUILD_FAILED repeats (same mutation not retried)
LOG evidence:
  "Generated 30 mutants"
  "Skipping duplicate mutation (sha256=abc123...)"
  "Mutation cycle: 28 processed, 2 skipped (duplicates)"
```

### LiquidAI case (should fail gracefully):
```
SUCCESS:
- Model outputs malformed write_fix (missing file_name)
- Validation catches it BEFORE apply_changes
- Clear error message: ValueError: changes_dicts[0] missing or empty 'file_name' field
- Execution continues or retries prompt
LOG evidence:
  "ValueError: changes_dicts[0] missing or empty 'file_name' field"
  NOT: "AttributeError: 'str' object has no attribute 'get'"
  NOT: "FileNotFoundError: [Errno 2] No such file or directory: ''"
```

---

## Files to Be Modified

### Summary:
| File | Lines | Change | Risk |
|------|-------|--------|------|
| `autogpt/commands/defects4j.py` | 556-564 | Add 8-line validation | **VERY LOW** |
| `autogpt/agents/agent.py` | 314-330 | Replace mutation loop with hash dedup | **LOW** |
| `autogpt/agents/agent.py` | ~335 | Add skip count logging | **LOW** |

### Total lines added: ~25 lines
### Total lines removed: ~5 lines
### Net change: +20 lines in 2 files

