---
name: codebase-design
description: Choose and evaluate real caller outcomes, interface responsibility, delivery slices, and test seams during OpenSpec authoring, implementation and review.
---

# Codebase Design

Use these concepts to choose or evaluate a concrete design or test decision. The consuming procedure owns evidence, authority and disposition.

- A **module** owns related behavior behind an **interface** used by callers and tests. A deep module exposes a small interface that hides substantial implementation knowledge. Judge the interface by what callers must know, not by internal size.
- A **seam** is where behavior can vary. An **adapter** implements the interface at that seam. Keep internal seams private. Introduce a new interface where a real variation or dependency requires one.
- **Locality** is how well a decision, fix, or verification stays with its owner. Ask where the complexity would move if an existing abstraction were removed. Prefer a design that keeps the change and its evidence together.

## Choose or challenge a project slice

Start from the proposed and specified outcome (not a task title). At the actual caller, work out a concrete input and expected observable result; trace the result through the proposed design to its owner. Try to distinguish absence from accomplishment using only the current baseline and this increment. If proof requires another proposed behavior, locate that dependency and change the plan; if separate proofs exist, decide the smallest complete project outcomes rather than splitting by files or agent operations. The author makes this choice before writing the task; the reviewer independently works out the counterexample before reading the proposed proof. A slice can contain multiple smaller test-first behavior cycles. An equivalent caller outcome is acceptable without the preferred design.

## Verify implementation behavior

Trace an affected caller-visible result through the actual interface. A test substitute must honor the same contract. Prefer real in-process collaborators when feasible and substitute at actual I/O or service seams. If a dependency has a representative local stand-in, check the same public outcomes through it. A setup failure or a test that only inspects internal calls cannot prove the intended result. For a claimed consolidation or reuse, exercise the actual operation with increasing repeated same-binding work plus distinct or changed bindings. Compare old and new work done at the affected owner and public boundary, including current safety observations and effects. Do not infer elimination from one trace, elapsed time or a cache hit.

For each affected test, trace the protection it supplies to a current observable contract. Preserve unique regression, safety and supported compatibility coverage. Accept replacement or consolidation when the revised evidence protects that behavior at least as well. Retire tests for implementation assumptions that no longer apply when verified coverage preserves the contract, or when the contract itself was authoritatively retired. Record the affected protection, reason, and replacement or retirement evidence under the existing review procedure.

Treat design patterns and code smells as prompts for investigation. An approved requirement or invariant and revision-bound evidence determine whether a finding blocks delivery. Keep a harmless preference advisory.
