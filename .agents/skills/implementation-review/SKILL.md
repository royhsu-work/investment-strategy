---
name: implementation-review
description: Reviewer procedure for exact-head independent review of completed implementation.
---

# Implementation Review

Use for independently assessing the current exact implementation candidate and its findings.

Fresh-read the current native PR, base, files, actual task criteria, exact Quality and Strict,
Human freshness, and prior findings. Review implementation behavior, approved scope, tests,
stale/replay/no-rewind guards, effect authorization, carrier separation, and unrelated-file changes. The applicable review identity is the actual exact current candidate head
and current base, not its prior Ready or checkpoint status. A changed head needs independent current review.

When the current candidate includes actual canonical archive scope, load
`.agents/skills/archive-review/SKILL.md` as conditional procedure within this independent exact
review. Verify archive/history semantics and actual scope, not an archive readiness marker.

Check Skill maintenance traceability: every materially affected Skill has a declaration, and a
differently classified or undeclared Skill change is a finding.

## Substantiate blocking findings

Derive the expected observable result independently from the approved contract before accepting
author assertions or tests. For executable behavior or affected module responsibilities, test seams
or protections, load `.agents/skills/codebase-design/SKILL.md` and apply its Implementation Review
guidance: trace the real affected caller/interface to its owner and challenge the candidate with the
smallest contrasting input, boundary or failure case that could distinguish it from that expectation.
Prefer a safe actual caller probe with a representative I/O substitute when available; otherwise
inspect qualified exact source and evidence, distinguishing unsupported claims from demonstrated defects.

Own proactive refactoring assessment of the exact implementation and test evidence. For executable
behavior, consult `.agents/skills/tdd/SKILL.md` to assess independently expected results, actual source-bound
RED/GREEN chronology and test seam. For material procedural-only changes, assess actual before/after
decisions and consulted inputs. Assess design and test quality through the existing approved
requirement, evidence and closure criteria, including every affected test's replacement or retirement.
Reviewer does not modify its own target; Executor corrects substantiated findings and independent
re-review qualifies the corrected exact revision.

For each blocking finding, identify the violated approved requirement or invariant, the evidence at
the reviewed revision, the delivery stage or gate it blocks, and the observable condition that
would close it. Evaluate an approved stage against its own exit criteria and dependencies. Carry
required downstream acceptance forward to its applicable gate.

Distinguish the defect from any suggested implementation. Assess alternative fixes and
counterevidence against the same closure condition in the independent re-review. Raise material
semantic or scope questions through the existing governance path. Keep advisory improvements in
the review evidence without making them new acceptance conditions.

### Findings and independent re-review

Retain every blocking finding with its violated requirement, reviewed source, affected behavior,
closure condition and counterevidence. Relate findings to all affected approved criteria rather than
requiring evidence of an earlier task/marker delivery. The author may correct code, a nonmaterial
criterion, or supply qualified same-head counterevidence. A material question goes to Lead. No
dummy commit, retrospective checkbox error proof, or occurrence reconstruction is required.

Record the independent current assessment through `native_review_work.persist_review`, the
existing narrow writer, with exact Issue/Change/PR/base/head, findings and actual reviewed evidence.
The trusted host must obtain and bind independent clean Reviewer execution and author sources
before accepting the assessment. The same Connector account is not itself independence. On fresh
review examine every still-relevant finding and cumulative unreviewed delta against its closure
condition. Author correction, test PASS and task checkboxes do not create independent PASS.
Review exact current native gate evidence separately. Only the current-work chooser considers
delivery when an applicable independent PASS and all actual readiness evidence exist. Reviewer
does not edit its target, merge, or derive a route.

## Skill maintenance and reserved capabilities

When the current work materially creates or modifies a repository Skill, load
.agents/skills/skill-creator/SKILL.md and
.agents/skills/skill-creator/references/repository-governance.md. This repository Skill guidance is
procedural input, not runtime authority. The reserved capabilities `human:approved` and
`intake:approved` are never added, removed, restored, or manufactured by a Scheduled Role.

The exact-current-head gate is mandatory. A semantic OpenSpec bookkeeping exception does not weaken
this gate.

## Conditional staged-delivery composition

When the implementation is one stage of an approved parent outcome, load
.agents/skills/openspec-delivery/SKILL.md as procedural input. Check exact-head stage coverage and
uncompleted mandatory work before PASS, while preserving this Skill's existing implementation-review
scope and actual delivery readiness.
