---
name: implementation-review
description: Reviewer procedure for exact-head independent review of completed implementation.
---

# Implementation Review

Mapped Action: Reviewer / review-implementation.

Fresh-read the current implementation carrier, base, files, task markers, quality runs, OpenSpec gate,
Human freshness, and prior findings. Review implementation behavior, approved scope, tests,
stale/replay/no-rewind guards, effect authorization, carrier separation, and unrelated-file changes.
For an open non-Draft carrier, the exact implementation head and exact current implementation PR head are the review identity. For a
closed+merged carrier, review the immutable historical PR head together with the current default-branch
revision, merge metadata, ancestry, and all post-merge repair changes in scope. PASS must bind both
`Revision: <historical PR head>` and `Default-Branch-Revision: <current main SHA>`; a PASS for another
head or default-branch revision is invalid.

Check Skill maintenance traceability: every materially affected Skill has a declaration, and a
differently classified or undeclared Skill change is a finding.

## Substantiate blocking findings

Own proactive refactoring assessment of the exact implementation and test evidence. Assess design
and test quality through the existing approved requirement, evidence and closure criteria. For
executable behavior, consult `agents/skills/tdd/SKILL.md` to assess the actual source-bound RED/GREEN
chronology and test seam. For material procedural-only changes, assess the actual before/after
semantic evaluation and consulted inputs. Reviewer does not modify its own target; Executor corrects
substantiated findings and independent re-review qualifies the corrected exact revision.

When the diff affects module responsibilities, test seams, or existing test protections, load
`agents/skills/codebase-design/SKILL.md` and apply its Implementation Review guidance to the exact head.
For any test replacement or retirement, verify the affected protection and supporting evidence under
this review's existing finding and closure criteria.

For each blocking finding, identify the violated approved requirement or invariant, the evidence at
the reviewed revision, the delivery stage or gate it blocks, and the observable condition that
would close it. Evaluate an approved stage against its own exit criteria and dependencies. Carry
required downstream acceptance forward to its applicable gate.

Distinguish the defect from any suggested implementation. Assess alternative fixes and
counterevidence against the same closure condition in the independent re-review. Raise material
semantic or scope questions through the existing governance path. Keep advisory improvements in
the review evidence without making them new acceptance conditions.

### Map native prior-delivery findings to approved tasks

For a new independent implementation FINDINGS on the same unmerged carrier entering prior-delivery
correction, first retain **all** blocking findings with their requirement, exact evidence, stage
and closure condition. Read the approved tasks blob at the reviewed revision R and relate each
finding to every affected approved task. Supply the complete union as the raw typed result's
top-level `reviewed_task_ids` (nonempty list of unique exact task ID strings). Use the reviewed
commit URL as `evidence_ref`; keep the findings and rationale in `result_content`.
Several findings affecting one task contribute that ID once; cross-cutting findings can affect
several individually unique task groups. Do not split or omit findings to fit one execution slice.

Before returning FINDINGS, check each ID resolves to exactly one approved group at R, with original
qualified delivery/marker evidence and complete source identity. Wording, language, incidental
numbers and the fact that only one group exists cannot establish scope. Do not guess a missing,
unknown or nonunique mapping or duplicate IDs in the union. If the scope cannot be established,
use the existing applicable semantic question/blocked path rather than inventing a mapping;
invalid new native ingress must not ACCEPT or route. A fresh review can provide corrected evidence.
Application independently qualifies objective identity/provenance before acceptance; it does not
adjudicate the findings. Historical accepted findings keep their original evidence and reconciliation.

On final exact-head re-review, independently assess every original finding, including alternate
fixes and counterevidence, against its original closure condition and current applicable gates.
A scoped Executor disposition or earlier GREEN does not establish independent PASS.

Return one structured PASS, FINDINGS, HUMAN_DECISION_REQUIRED, NO_GO, or BLOCKED result. PASS on the
exact unchanged open head, or on the exact historical-head/current-default-revision tuple for a
closed+merged carrier, derives merge-implementation-pr in the executable Action model. A merged-carrier
PASS never authorizes reopening or rewriting the carrier. Reviewer does not merge, mutate routing,
select a PR, or execute the successor.

## Skill maintenance and reserved capabilities

When a mapped Action materially creates or modifies a repository Skill, load
agents/skills/skill-creator/SKILL.md and
agents/skills/skill-creator/references/repository-governance.md. This repository Skill guidance is
procedural input, not runtime authority. The reserved capabilities `human:approved` and
`intake:approved` are never added, removed, restored, or manufactured by a Scheduled Role.

The exact-current-head gate is mandatory. A semantic OpenSpec bookkeeping exception does not weaken
this gate.

## Conditional staged-delivery composition

When the implementation is one stage of an approved parent outcome, load
agents/skills/openspec-delivery/SKILL.md as procedural input. Check exact-head stage coverage and
uncompleted mandatory work before PASS, while preserving this Action's existing implementation-review
scope and derived merge handoff.
