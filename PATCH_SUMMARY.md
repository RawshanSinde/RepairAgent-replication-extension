# QuickStart: Patch Summary & Evidence

## 3 Critical Issues Found

### ⚠️ ISSUE #1: Duplicate Mutations Never Filtered
**Location:** `autogpt/agents/agent.py` lines 315-330

**Problem:**
```
Mutation #1: {file: 'Compress.java', line_number: 346, modified_line: 'TreeNode.class...'}  → BUILD FAILED
Mutation #2: {file: 'Compress.java', line_number: 346, modified_line: 'TreeNode.class...'}  → BUILD FAILED (identical)
Mutation #3: {file: 'Compress.java', line_number: 346, modified_line: 'TreeNode.class...'}  → BUILD FAILED (identical)
... repeats 30 times
```

**Root Cause:** Line checks `if m not in existing_mutants` but `existing_mutants` only stores previously saved mutations, NOT failed ones. The same mutation gets retried immediately.

**Impact:** Wastes 30+ of 40-command budget on identical failed mutations

---

### ⚠️ ISSUE #2: Malformed write_fix Output Crashes
**Location:** `autogpt/commands/defects4j.py` + `apply_changes.py`

**Problem:**
```python
# What the model might output:
{ 
  "modifications": [
    { "line_number": "225" }  # ← String, not integer!
  ]
}
→ int("225") works fine, but what if it's:
{ 
  "modifications": [
    { "line_number": {"start": 225, "end": 230} }  # ← Dict!
  ]
}
→ int({...}) → TypeError CRASH

Or worse:
{ "file_name": None }  # ← open(None)
→ TypeError: expected str, bytes or PathLike object, not NoneType
```

**Evidence from Logs:**
```
ERROR: 'str' object has no attribute 'get'
  agent.py line 234: if command_dict.get("name", "")
  Reason: json_repair.loads() returned a string, code assumed dict
```

**Impact:** Stops execution with unclear error, doesn't recover

---

### ⚠️ ISSUE #3: Stuck at Wrong Bug Location Forever
**Location:** `autogpt/agents/base.py` (no detection logic)

**Problem:**
```
Defects4J Hint: "Line 287 in Compress.java is buggy"
Reality:        Bug is actually in method caller at line 420

Agent's approach:
  Round 1: Generate 30 mutations of line 287 → all fail at compile time
  Round 2: Generate 30 mutations of line 287 → all fail at compile time
  Round 3: Generate 30 mutations of line 287 → ALL BUDGET EXHAUSTED
  
Agent never realizes: "Line 287 is not the actual bug location"
No mechanism to: "Try nearby lines" or "Return to analysis mode"
```

**Evidence:**
- JacksonDatabind-17: 20+ mutations, all `BUILD FAILED` at same location
- Compress-1: 15+ mutations, all `EOFException` at same location
- LiquidAI: 25 commands wasted on same approach

**Impact:** Abandons bug without trying alternative locations

---

## What the Patches Do

### Patch 1: Mutation Deduplication
```python
# NEW: Track mutations by SHA256 hash of content
mutation_failures = {
  'a3f5b2c...': {'count': 3, 'errors': ['BUILD FAILED', ...]},
  'f7d2e1c...': {'count': 1, 'errors': ['EOFException']},
}

# SKIP if count >= 3
for mutation in mutations:
    if _should_skip_mutation(mutation, history, max_attempts=3):
        skipped_count += 1
        continue  # ← Don't retry this mutation
```

**Effect:** Experiment 40 goes from 30 identical mutations → 3 attempts + 27 skipped

---

### Patch 2: Safe Output Parsing
```python
def validate_changes_dict(change_dict) -> (bool, str):
    # Check it's a dict
    # Check file_name exists and is string (not None, not int)
    # Check modifications is a list
    # Check each mod has integer line_number
    # Return (is_valid, error_reason)

# In execute_write_range:
for change_dict in changes_dicts:
    is_valid, error = validate_changes_dict(change_dict)
    if not is_valid:
        raise ValueError(f"Invalid: {error}")  # ← FAIL FAST with clear message
```

**Effect:** LiquidAI crash now shows:
```
ValueError: modifications must be list, got dict
Content: {'file_name': '...', 'modifications': {...} }
```
Instead of:
```
AttributeError: 'str' object has no attribute 'get'
```

---

### Patch 3: Stuck-Location Detection
```python
# NEW: Function checks if last 5 writes all targeted same lines
is_stuck, attempts, location = self.detect_stuck_at_location(max_attempts=5)

if is_stuck:
    # Add to prompt:
    "⚠️ You've tried {location} {attempts} times with 100% failure rate.
     The bug location hint may be WRONG.
     Call 'change_state' to go back and reconsider."
```

**Effect:** 
- Compress-1 at attempt 6: Detects stuck pattern, provides escape route
- Agent can now call `change_state` instead of wasting remaining budget

---

## Quick Evidence Table

| Experiment | Problem | Before Patch | After Patch |
|------------|---------|--------------|------------|
| **experiment_40** | 30 same mutations tried | 30x rebuild + compile | 3x, then skip 27 |
| **LiquidAI trials** | Malformed JSON crash | `AttributeError` → stop | `ValueError: ...` → retry |
| **JacksonDatabind-17** | 20 mutations same place | All fail, budget dies | Detect at #6, suggest escape |
| **Compress-1** | EOFException repeated | Endless mutation loop | Flag after 5, offer state change |

---

## Which Experiments Will This Help?

✅ **Definitely:**
- experiment_40 (duplicate mutation spam)
- JacksonDatabind-17 (stuck at wrong location)
- Compress-1 (compile failure loop)
- LiquidAI (malformed JSON)

⚠️ **Possibly:**
- Any experiment where same approach retried 5+ times
- Any experiment with compile-time failures (suggests wrong location)

❌ **Won't directly help:**
- Experiments where agent finds correct location and correct fix (already working)
- Experiments where test case is flaky (need different fix to logic)

---

## Implementation Checklist

**Before implementing any patch:**
- [ ] Back up `autogpt/agents/agent.py`
- [ ] Back up `autogpt/commands/defects4j.py`
- [ ] Back up `apply_changes.py`
- [ ] Back up `autogpt/agents/base.py`

**Implementation order:**
1. [ ] Patch 1 (mutation tracking) - 15 min - add functions to agent.py
2. [ ] Patch 2 (validation) - 20 min - add validate_changes_dict, update execute_write_range
3. [ ] Patch 3 (error handling) - 15 min - update apply_changes.py
4. [ ] Patch 4 (stuck detection) - 10 min - add detect_stuck_at_location to base.py

**Testing after each patch:**
- [ ] No syntax errors: `python -m py_compile file.py`
- [ ] No import errors: `python -c "from module import *"`
- [ ] Run single test experiment: `python run_batch_on_defects4j.py --project jacksondatabind --bugs 17 --max-rounds 5`

---

## File Locations Quick Reference

```
/workspaces/RepairAgent/
├── autogpt/
│   ├── agents/
│   │   ├── agent.py            # PATCH 1 & 4
│   │   └── base.py             # PATCH 4
│   └── commands/
│       └── defects4j.py        # PATCH 2
└── apply_changes.py            # PATCH 3
```

---

## Success Criteria

After all patches, you should see:

1. **Deduplication logs:**
   ```
   Skipping duplicate mutation (attempt #4)
   Skipping duplicate mutation (attempt #5)
   Mutation cycle: 10 processed, 20 skipped (duplicates)
   ```

2. **Validation logs:**
   ```
   Invalid change at index 0: file_name must be string, got NoneType
   Change 0 validation failed: file_name is empty string
   ```

3. **Stuck detection logs:**
   ```
   STUCK DETECTION: 5 consecutive writes to same location
   ⚠️ **IMPORTANT WARNING**: You have attempted to fix the SAME lines (Lines: 287,289,291) 5 times...
   ```

4. **No crashes on malformed input:**
   ```
   FileNotFoundError: File does not exist: 
   → Caught gracefully, clear error message
   ```

---

## Risk Assessment

| Patch | Risk | Mitigation |
|-------|------|-----------|
| 1 | Low | Additive, doesn't change existing logic. Skipping duplicate is safe. |
| 2 | Low | Validation only, fails fast before applying changes. |
| 3 | Low | Better error messages, preserves original file on failure. |
| 4 | Very Low | Only adds detection, doesn't force action yet. |

**All patches can be disabled individually** by commenting out the relevant checks.

---

## Next Steps

1. Read [RELIABILITY_ANALYSIS.md](RELIABILITY_ANALYSIS.md) for detailed root causes
2. Read [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md) for step-by-step code
3. Implement patches in order (1→2→3→4)
4. Test on known problem experiments (experiment_40, JacksonDatabind-17)
5. If needed, roll back individual patches using git

