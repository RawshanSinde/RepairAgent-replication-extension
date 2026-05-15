# Quick Reference: Patch Overview & Status

## TL;DR - The 4 Patches Explained in 5 Minutes

### Patch 1: Mutation Deduplication ✓
**Problem:** Same mutation tried 20+ times → wasted budget
**Solution:** Hash mutations, skip if already tried
**File:** `autogpt/agents/agent.py` lines 314-330
**Risk:** LOW (skipping is harmless)
**Code:** ~20 lines added
**When to apply:** PHASE 1

### Patch 2: Write_Fix Validation ✓
**Problem:** Malformed JSON crashes with unclear error
**Solution:** Validate changes_dicts before processing
**File:** `autogpt/commands/defects4j.py` line 556
**Risk:** VERY LOW (pure additive check)
**Code:** 8 lines added
**When to apply:** PHASE 1 (FIRST)

### Patch 3: apply_changes Guards ⚠️
**Problem:** apply_changes crashes on edge cases
**Solution:** Add type checks, safer error handling
**File:** `repair_agent/apply_changes.py` lines 1-46
**Risk:** LOW (only if needed)
**Code:** ~20 lines of guards
**When to apply:** PHASE 3 (only if 1+2 insufficient)

### Patch 4: Stuck Detection Warning ✓
**Problem:** Agent gives up after wrong location hint
**Solution:** Detect repeated failures, suggest strategy change
**File:** `autogpt/agents/base.py` around line 800
**Risk:** VERY LOW (observation only, no forced behavior)
**Code:** ~30 lines added
**When to apply:** PHASE 2 (optional)

---

## Patch Application Decision Matrix

```
START HERE: Is your RepairAgent currently stable?

         YES (Codec-4 works)         |      NO (crashes, hangs)
                 ↓                    |              ↓
        Apply Phase 1 (1+2)          |   Debug crash, then Phase 1


After Phase 1 is stable (testing passed):

    Do agents get stuck on wrong locations?
         NO                    |          YES
          ↓                    |           ↓
   SKIP Phase 2             APPLY Phase 2 (add Patch 4)


Do apply_changes crashes still occur?

         NO                    |          YES
          ↓                    |           ↓
   SKIP Phase 3             APPLY Phase 3 (minimal guards)
   [DONE]                   [DONE]
```

---

## Quick Patch Status Chart

| Aspect | Patch 1 (Dedup) | Patch 2 (Validation) | Patch 3 (Guards) | Patch 4 (Stuck) |
|--------|---|---|---|---|
| **Risk Level** | LOW | VERY LOW | LOW | VERY LOW |
| **Code Size** | 20 lines | 8 lines | 20 lines | 30 lines |
| **Impact on Codec-4** | None (no dupes) | None (valid input) | None (valid input) | None |
| **Helps experiment_40?** | YES ✓ | NO | NO | NO |
| **Helps LiquidAI?** | NO | YES ✓ | NO | NO |
| **Helps JacksonDatabind-17?** | MAYBE | NO | NO | YES ✓ |
| **Can break anything?** | Very unlikely | No (pre-check) | No (guards) | No (warning only) |
| **Safe to apply together?** | 1+2: YES | 2+3: YES | 3+4: YES | 1+2+4: YES |
| **Must apply in order?** | 2 before 1 | First | Last | Anytime |
| **Can disable?** | Yes (easy) | Yes (remove 8 lines) | Yes (remove guards) | Yes (comment out) |

---

## The Three Safest Combinations

### Safest: Apply Only Phase 1 (Patches 1+2)
```
Risk: VERY LOW
Testing time: ~30 min
Impact: Fixes dedup + validates JSON, nothing else
Works for: Any codebase
Recommendation: START HERE
```

### Recommended: Apply Phase 1 + Phase 2 (Patches 1+2+4)
```
Risk: VERY LOW
Testing time: ~1 hour
Impact: + stuck detection warnings
Works for: Agents stuck on wrong locations
Recommendation: If you have time
```

### Complete: Apply All Phases (Patches 1+2+3+4)
```
Risk: LOW
Testing time: ~2 hours
Impact: Everything + better error messages
Works for: Bulletproof RepairAgent
Recommendation: Only after 1+2 are stable 1+ week
```

---

## Red Flags (Stop & Fix)

| What You See | Means | Fix |
|---|---|---|
| `ValueError: changes_dicts[N] missing...` after Patch 2 | Normal validation working | No fix needed (expected) |
| `AttributeError` with Patch 2 applied | Validation didn't catch something | Relax validation check OR add Patch 3 |
| Codec-4 now crashes | A patch broke normal flow | Rollback that patch |
| Mutation cycle empty/zero | Dedup removed all mutations | Hash logic broken, disable Patch 1 |
| `ValueError: changes_dicts must be list` | Patch 2 catching bad input type | Check model output, may be malformed |
| Hash computation hangs | JSON serialization infinite loop | Disable Patch 1 hash, just use original `if m not in` |

---

## Success Signals By Phase

### After Phase 1
```
Logs show:
  ✓ "Generated 30 mutants"
  ✓ "Mutation cycle: N processed, M skipped..." (if duplicates exist)
  ✓ apply_changes completes
  ✓ Tests run normally

Tests pass:
  ✓ Codec-4 (unchanged behavior, no validation errors)
  ✓ experiment_40 (duplication skips visible)
  ✓ LiquidAI (malformed JSON caught before crash)
```

### After Phase 2
```
Additional logs show:
  ✓ "STUCK PATTERN DETECTED: N attempts at location" (if stuck)
  ✓ Warning message appears in prompt when stuck detected

Tests pass:
  ✓ JacksonDatabind-17 (warning on repeated failures)
  ✓ Codec-4 still works (no false positives)
```

### After Phase 3 (if applied)
```
Additional behavior:
  ✓ apply_changes logs validation details
  ✓ Clearer error messages on edge cases
  ✓ No crashes on unexpected input types

Tests pass:
  ✓ No apply_changes crashes
  ✓ Edge case inputs handled gracefully
```

---

## Command Reference (Copy-Paste Ready)

### Syntax Check
```bash
cd /workspaces/RepairAgent/repair_agent
python -m py_compile autogpt/commands/defects4j.py  # After Patch 2
python -m py_compile autogpt/agents/agent.py        # After Patch 1
python -m py_compile autogpt/agents/base.py         # After Patch 4
```

### Test Codec-4 (Quick regression)
```bash
cd /workspaces/RepairAgent
python repair_agent/run_batch_on_defects4j.py \
  --project codec \
  --bugs 4 \
  --max-rounds 1 \
  --timeout 600
```

### Check for Duplicate Mutations
```bash
# After running a bug multiple times
ls repair_agent/experimental_setups/*/mutations_history/mutation_failures*.json
# Should exist if duplicates were detected
```

### View Dedup Logs
```bash
cd /workspaces/RepairAgent
grep -i "skipping duplicate\|mutation cycle" *.log  # Adjust path to your logs
```

### Verify Stuck Detection
```bash
grep -i "stuck pattern detected" *.log  # If Patch 4 applied
```

---

## Document Navigation Map

```
You are here (README_PATCHES.md)
│
├─→ Want 30-sec summary?
│   └─ Read above ↑
│
├─→ Want step-by-step code to apply?
│   └─ Go to: PHASE_1_CODE_CHANGES.md
│
├─→ Want to understand why it's safe?
│   └─ Go to: SAFE_PATCH_PLAN.md
│
├─→ Want decision tree (which patch to apply)?
│   └─ Go to: IMPLEMENTATION_DECISION_FRAMEWORK.md
│
├─→ Want deep root cause analysis?
│   └─ Go to: RELIABILITY_ANALYSIS.md (original)
│
└─→ Want next steps?
    └─ Go to: README_PATCHES.md → "Next Action" ↓
```

---

## Next Action (Choose One)

### 🚀 FAST PATH: Apply Today
```
Time: 1 hour total
1. Open PHASE_1_CODE_CHANGES.md
2. Apply Patch 2 (8 lines, 5 min)
3. Apply Patch 1 (20 lines, 10 min)
4. Test Codec-4 (10 min)
5. Check logs for success signals
```

### 📚 KNOWLEDGE PATH: Understand First  
```
Time: 1 hour research + 1 hour apply
1. Read SAFE_PATCH_PLAN.md (15 min)
2. Read IMPLEMENTATION_DECISION_FRAMEWORK.md (10 min)
3. Read PHASE_1_CODE_CHANGES.md (10 min)
4. Questions? Email/chat
5. Apply when confident (40 min)
```

### 🤝 GUIDED PATH: Let Me Apply
```
Time: ~30 min for you
1. Tell me: "Apply Patches 1 & 2"
2. I apply using code tools
3. You test and report results
4. I help with any issues
```

**Which path? → Tell me now and let's go!**

