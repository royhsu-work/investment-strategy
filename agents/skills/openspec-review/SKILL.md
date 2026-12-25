---
name: openspec-review
description: Reviewer procedure for independent exact-revision OpenSpec semantic review and gate results.
---

# OpenSpec Review

Use when the current-work chooser selects independent semantic assessment of this Change.

When openspec/config.yaml declares schema: spec-driven, load
agents/skills/skill-creator/SKILL.md, agents/skills/skill-creator/references/repository-governance.md,
and agents/skills/openspec-semantic-adapter.md as procedural input. None of these resources is
runtime authority; Reviewer independence remains with default-branch governance.

Fresh-read the current default branch, Issue/Change/PR, exact proposed revision, canonical specs,
design, tasks, Human input, and exact-R validation. The semantic baseline B is the exact baseline, and the reviewed
target is R; a bookkeeping-only revision does not advance or invalidate B. Mechanical validation
alone does not create semantic acceptance, even when strict validation passes.

When the approved final candidate contains the archive rather than active artifacts, evaluate
the same complete Change in its actual archive path and canonical delta. Use
`agents/skills/archive-review/SKILL.md` for applicable canonical evidence, without a separate gate.

## Semantic-proof loop

When reviewing material interface, feasibility, testability, or slice design, load
`agents/skills/codebase-design/SKILL.md` and apply its OpenSpec Review guidance in CHALLENGE.
Use the existing requirement and evidence criteria for a finding.

Run one compact proof loop for every material semantic boundary before returning PASS:

1. **DERIVE** — Reconstruct the approved decision boundary independently from Human-approved intent, applicable same-Issue Explore evidence, canonical owners, current default-branch governance/config, and exact baseline `B` plus reviewed target `R`. Record outcomes, invariants, constraints, safety properties, and scope boundaries that the candidate must preserve.
2. **CHALLENGE** — Inspect the actual proposal, delta (or justified zero-delta), design and tasks against each artifact's applicable config and adapter responsibility; apparent consistency does not establish conformance. For each material acceptance predicate, choose the smallest discriminating case that could change PASS to FINDINGS: a negative case, twin, partition, bypass, replay, mutate-away-and-back case, exception, or competing-ownership comparison. Apply the caller, owner and independent slice-verification comparison from codebase-design to material delivery claims. Use the case to test consequence, not to expand scope or reject a valid alternative.
3. **REALIZE** — Classify each claimed proof by its observable substrate: current default/review execution, exact candidate revision, staged/future state, or unavailable/unverified evidence. Match current claims to current evidence; use candidate/staged/future evidence for claims about those states. Reconstruct history when the claim depends on ordering, provenance, replay, supersession, or review-time knowledge.
4. **CLOSE** — For reuse, consolidation, one-owner, removal, or no-delta claims, state the decided consequence and intended semantic owner, then disposition competing authority and affected boundaries enough to establish closure. OpenSpec review closes design/spec/task-level meaning; `review-implementation` closes exact code-level removal, consumer coverage, and runtime postconditions.

Before accepting the proposal, independently reconstruct the current decision boundary from current
Human-approved intent, applicable canonical specs, current default-branch governance/config, and
current repository evidence. Preserve decided outcomes, invariants, constraints, architecture
decisions, safety properties, and scope boundaries. Consume the existing project-wide proportionality
owner (`openspec/specs/repository-governance/spec.md`, referenced by `agents/proportionality.md`);
this reference is not a competing authority.

Apply remove -> reuse -> consolidate -> existing ownership layer before retaining or adding any mechanism.

Review reverse-first and forward traceability:
tasks -> design -> specs -> proposal
proposal -> specs -> design -> tasks
Both directions must be complete before PASS. Check scope, scenarios, safety invariants, design
trade-offs, task traceability, and Skill maintenance traceability. An undeclared material Skill,
differently classified material change, or Formatting drift is a finding. Review the complete current material meaning and cumulative unreviewed deltas in (B, R];
reuse a previously qualified assessment only where its reviewed meaning is still applicable.

If an exact same-Issue Explore result and supporting source/evidence are applicable, dereference and
preserve them before review; this is not a re-run of Explore. Missing, contradictory, stale, or
unqualified evidence is a finding or blocked result.

Reviewer symmetry is an independent predicate. A retained or additional mechanism without an exact
current requirement, concrete safety property, or demonstrated failure mode is an existing
`FINDINGS`. A removal, reuse, consolidation, or existing ownership layer that is sufficient while
a new mechanism remains is a substantiated finding. Lead evaluates and corrects material meaning in the same Issue and Change.

Record the independent assessment of the exact current Issue/Change/PR, base, reviewed revision,
full scope and findings in the existing native review evidence through the narrow writer
(`native_review_work.persist_review`). The trusted host that obtains the independent clean Reviewer
execution binds the actual reviewed source and report to its author and reviewer sources; shared
Connector login does not prove or disprove independence. No author can manufacture this provenance.
Mechanical Strict evidence is separate. A bookkeeping-only change retains semantic applicability,
but actual material change needs fresh review. Missing or contradictory evidence is not PASS.
The current-work chooser observes the findings or applicable assessment on the next wake; Reviewer
does not edit its own target, select work, or publish a candidate.

## Conditional repository Skill composition

When the proposed work materially creates or modifies a repository Skill, conditionally compose:
`agents/skills/skill-creator/SKILL.md`
and `agents/skills/skill-creator/references/repository-governance.md`.
This repository Skill guidance is procedural input, not runtime authority.

Reviewers must preserve every still-applicable scenario/content when evaluating a MODIFIED requirement.
Successful mechanical OpenSpec validation is not semantic PASS evidence; semantic review remains
independent.

Reviewer semantic uncertainty must fail closed: a missing or contradictory review context cannot be
treated as acceptance.

## Conditional staged-delivery composition

When reviewing a staged OpenSpec plan, load
`agents/skills/openspec-delivery/SKILL.md` as procedural input. Independently check that the reviewed
revision accounts for completed work, current delivery, and mandatory follow-up while preserving this
Action's exact-revision semantic gate and non-mutation boundary.
