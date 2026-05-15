# Decision Framework: Which Patches to Apply & When

## The Core Question
**"Should I apply all 4 patches at once, or incrementally?"**

### Answer: INCREMENTAL via 3 phases

The patches have **different risk profiles and dependencies**:
- Patch 2 (validation) is **prerequisite** for safe file operations
- Patch 1 (dedup) is **independent** of Patch 2
- Patch 4 (stuck detection) is **observation only**, can't break anything
- Patch 3 (apply_changes guards) is **last resort**, only if 1+2 insufficient

---

## Phase-by-Phase Decision Tree

### PHASE 1: Is your current RepairAgent working or broken?

**If WORKING (e.g., Codec-4 passes):**
```
→ Apply Patch 2 FIRST (validation)
  Why: Adds safety net, catches model mistakes
  Risk: 0 (pure additive check before operations)
  Test: Run Codec-4 again, should pass identically
  Time: 5 minutes
  
→ Then apply Patch 1 (dedup)
  Why: Prevents wasting budget on identical mutations
  Risk: Very low (skipping duplicates is safe)
  Test: Check logs for duplication detection
  Time: 10 minutes
  
Decision: APPLY BOTH patches
```

**If BROKEN (crashes, hangs):**
```
→ Before applying ANY patches, get test case that reproduces crash
  Why: Need to verify patches actually fix the issue
  
→ If crash is: FileNotFoundError in apply_changes
   → Patch 2 (validation) will catch earlier, give better error
   → Apply Patch 2 FIRST
   
→ If crash is: Repeated mutations fail identically
   → Patch 1 (dedup) will reduce wasted attempts
   → Apply Patch 1 SECOND
   
Decision: APPLY BOTH, but with working test case first
```

---

### PHASE 2: After Phase 1 is stable, should you add Patch 4?

**Yes, IF:**
- Phase 1 tests pass without issues
- You want to detect stuck patterns (agents repeating same location)
- You have time for one more round of testing

**No, IF:**
- Phase 1 is working fine, no stuck pattern in known bugs
- You're confident Codec-4 and others complete successfully
- You want to minimize changes

**Decision tree:**
```
Run experiment on known stuck case (e.g., JacksonDatabind-17):
├─ If it gets stuck repeatedly → APPLY Patch 4 (adds warnings)
├─ If it succeeds or times out gracefully → SKIP Patch 4 (not needed)
└─ If it improves with just Patch 1 → MAYBE add Patch 4 (nice-to-have)
```

---

### PHASE 3: When to apply Patch 3 (apply_changes guards)?

**Apply Patch 3 ONLY IF:**
1. Phase 1 and Phase 2 are deployed and stable
2. You observe apply_changes crashes that aren't caught by Patch 2 validation
3. You're comfortable with ~15-line additions to apply_changes

**DO NOT apply Patch 3 if:**
- Patch 2 is catching all validation errors (it should)
- apply_changes is working fine
- You want minimal code changes

**Decision logic:**
```
After 1 week of Phase 1+2 in production:
├─ No apply_changes crashes? → SKIP Patch 3
├─ Crashes with new models? → CHECK if Patch 2 validation caught it
│  └─ If yes, model was wrong and validation corrected it → SKIP Patch 3
│  └─ If no, Patch 2 missed something → APPLY Patch 3 guards
└─ Crashes due to edge case in insertions/modifications?
   → APPLY Patch 3 guards for those specific operations
```

---

## Risk vs. Benefit Matrix

| Patch | Risk | Upside | Downside | Apply Now? |
|-------|------|--------|----------|-----------|
| **Patch 2** | **Very Low** | Catches bad JSON **before** crashing | 8 extra lines | **YES** |
| **Patch 1** | **Low** | Saves 30+ wasted mutations/attempt | Minor log noise | **YES** |
| **Patch 4** | **Very Low** | Warns when stuck, suggests strategy | Text in prompt | **Maybe** |
| **Patch 3** | **Low** | Clearer error messages | 15+ lines, more exception handling | **Later** |

**Bottom line:** Apply 1 & 2 immediately. 4 if you want warnings. 3 only if problems persist.

---

## Assumptions That Need Verification

### Critical Assumption: "Patch 2 validation won't reject valid mutations"

**Test method:**
```python
# Run Codec-4 with Patch 2
# If you see: ValueError: changes_dicts[i]...
#   → FALSE POSITIVE (should not happen)
# If you see: apply_changes completes normally
#   → CORRECT (validation passed)
```

**Expected:** Codec-4 passes validation silently (no error messages from Patch 2)

**If FALSE:** Disable validation for that case, investigate why mutation generation is invalid

---

### Important Assumption: "Running `if m not in existing_mutants` is ineffective"

**Current code problem:**
```python
existing_mutants = [
    {'file_name': 'A.java', 'modifications': [...], 'insertions': []},
    {'file_name': 'A.java', 'modifications': [...], 'insertions': []},  # identical
]

new_mutation = {'file_name': 'A.java', 'modifications': [...], 'insertions': []}

if new_mutation not in existing_mutants:  # ← Returns TRUE even though it's in the list!
```

**Why:** Python's `not in` for dicts uses object identity, not value equality, when comparing across different dict instances.

**Patch 1 fixes this by:** Using SHA256 hash of serialized JSON, which WILL match identical mutations.

**Test verification:**
```bash
# Check mutation_failures_<project>_<bug>.json is created
ls repair_agent/experimental_setups/*/mutations_history/mutation_failures*.json

# Should exist after first mutation round where duplicates occurred
```

---

### Risky Assumption: "LiquidAI models produce unpredictable JSON"

**Test this explicitly:**
```bash
# Run one round with LiquidAI on Codec-4
# Check logs for:
#   - Validation errors (expected occasional ones)
#   - Each error is clear (file_name missing, etc)
#   - Execution continues after error (doesn't crash)

# If you see: "changes_dicts[N] missing or empty 'file_name' field"
#   → GOOD (Patch 2 is catching it)
# If you see: "FileNotFoundError: [Errno 2]..." or "AttributeError..."
#   → BAD (Patch 2 didn't catch it, may need Patch 3)
```

---

## What Happens If You Apply All 4 at Once (Not Recommended)

| If True | Result | Recovery |
|---------|--------|----------|
| All patches are implemented correctly | ✓ Everything works great | N/A |
| Patch 2 has a false-positive | ✗ Rejects valid mutations | Disable one validation check |
| Patch 1 hash logic fails | ✗ Hangs on JSON serialization | Add `timeout` to hash, skip mutation |
| Patch 4 detection crashes | ✗ Stuck detection throws exception | Wrap in try/except, disable |
| Patch 3 and others interact | ✗ apply_changes modified twice | Use git diff to see conflicts |

**Cost of being wrong:** You have to debug 4 patches simultaneously instead of pinpointing the issue.

**Cost of going incremental:** 3 rounds of testing instead of 1, but you gain confidence at each step.

---

## My Recommendation: SAFE PATH FORWARD

### Week 1: Phase 1 (Apply Patches 1 & 2)
```
Monday:
  - Apply Patch 2 (validation) to defects4j.py
  - Review code visually
  - Test on Codec-4 (1 round)
  
Tuesday:
  - Apply Patch 1 (dedup) to agent.py
  - Review code visually
  - Test on experiment_40 (full run)
  
Wednesday:
  - Verify logs show skipped duplicates
  - Verify Codec-4 still passes
  - Run batch on 3-5 bugs
  
Thursday-Friday:
  - Monitor for any new errors
  - If stable, declare Phase 1 successful
  - If issues found, fix individually
```

### Week 2: Phase 2 (Patch 4, optional)
```
Monday:
  - Review stuck detection logic
  - Add to base.py Agent class
  
Tuesday:
  - Test on JacksonDatabind-17 (known stuck case)
  - Verify warning appears in logs
  - Verify doesn't break working cases
  
Wednesday-Thursday:
  - Monitor for usability (is warning helpful?)
  - If good, keep it; if noisy, refine threshold
```

### Week 3+: Phase 3 (Patch 3, if needed)
```
Only if:
  - Phase 1+2 are running 1+ week without issues
  - New crash appears that Patch 2 didn't catch
  - Worth adding final defensive guards

Then:
  - Apply minimal Patch 3 edits to apply_changes.py
  - Test on crash case
  - Verify fix
```

---

## Questions to Ask Before You Start

1. **Q: Is Codec-4 currently passing?**
   - If YES → Apply both patches, confident they won't break it
   - If NO → Fix Codec-4 first, then apply patches

2. **Q: Do you have logs showing the exact crash on LiquidAI?**
   - If YES → Can verify Patch 2 catches it
   - If NO → Apply Patch 2 anyway (general protection)

3. **Q: How many bugs are in your test suite?**
   - If <5 → Run all after each patch
   - If 5-20 → Run subset (Codec-4, experiment_40, JacksonDatabind-17)
   - If >20 → Run 5 representative ones

4. **Q: How much time do you have for testing?**
   - <2 hours → Apply Patches 1+2 only, test once
   - 2-4 hours → Apply 1+2, test twice, add Patch 4
   - >4 hours → Full 3-phase rollout

---

## Success Criteria for Phase 1

All three must be true:

**Success Criterion 1: Codec-4 still works**
```
"Generated X mutants"
"Mutation cycle: Y processed, 0 skipped..."
(No validation errors)
apply_changes succeeds
Tests run to completion
```

**Success Criterion 2: experiment_40 shows dedup**
```
First round: "Mutation cycle: 30 processed, 0 skipped..."
Later round: "Mutation cycle: 25 processed, 5 skipped (duplicates)"
No duplicate compile failures
```

**Success Criterion 3: LiquidAI case fails gracefully**
```
Model outputs malformed JSON
Patch 2 validation: ValueError: changes_dicts[0] missing...
NOT: AttributeError or FileNotFoundError crash
Execution continues
```

**If all three are true:** Phase 1 is successful, safe to proceed to Phase 2.

---

## Red Flags That Mean "Stop and Fix"

| Red Flag | Means | Action |
|----------|-------|--------|
| Codec-4 now fails to run | Patch broke normal flow | Rollback that patch immediately |
| apply_changes not called anymore | Validation rejects all inputs | Validation is too strict, relax it |
| Mutation cycle empty | Dedup removed all mutations | Hash logic broken, disable it |
| Hash computation hangs | JSON serialization infinite loop | Add timeout to hash, skip mutation |
| Tests don't run | early abort somewhere | Check logs, find which patch breaks flow |

**If you hit any red flag:** Don't push forward. Roll back one patch, investigate, fix, test again.

