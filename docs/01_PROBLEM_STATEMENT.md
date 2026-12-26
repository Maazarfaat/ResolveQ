# 01 — Problem Statement (PS-07)

**Title:** Verifiable Multi-Agent Code & Incident Resolution  
**Project:** ResolveQ — *Investigate. Verify. Recover.*

## Official Problem Description
Build an agentic pipeline that reproduces bugs or production incidents in sandboxed environments, formulates hypotheses, executes tests, and rolls back safely when tool outputs conflict.

## Expected Solution
A sandboxed agentic pipeline that reproduces the reported bug or incident, records competing hypotheses, executes tests as evidence, and applies a verified rollback when tool outputs conflict.

## Engineering Challenges Addressed
1. **Unverified AI guesses:** Single-prompt LLM debugging often blames misleading log lines (e.g., transient DB timeout warnings) without testing live behavior.
2. **Symptom vs. root cause confusion:** A failing reproduction probe proves a symptom exists, not that every proposed hypothesis is supported.
3. **Unsafe rollbacks:** Reverting blindly to an older commit can resolve one bug while silently introducing a validation or business-logic regression.
4. **Under-covered verification:** Passing only `/health` and the original reproduction probe leaves unaffected behavior untested.
5. **Untrusted code execution:** AI agents must never run arbitrary shell commands, Python, or JavaScript against the host or source repositories.
