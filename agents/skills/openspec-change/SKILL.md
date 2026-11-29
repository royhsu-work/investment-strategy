---
name: openspec-change
description: Lead procedure for authoring or correcting an existing OpenSpec Change through bounded semantic Actions.
---

# OpenSpec Change

Mapped Actions: Lead / propose-change and Lead / resolve-question.

Read current default-branch governance, the existing Issue/Change/PR, Human intent, applicable canonical
specs, openspec/config.yaml, and exact validation evidence before editing. The existing Change is the
single semantic vehicle for the current Issue; do not create a duplicate Change or PR.

Before material Proposal, Design, Tasks solution formation or semantic correction, reconstruct the
current decision boundary from current Human-approved intent, applicable canonical specs, current
default-branch governance/config, and current repository evidence. Preserve already-decided
outcomes, invariants, constraints, architecture decisions, safety properties, and scope boundaries.

Within that boundary, consume the existing project-wide proportionality owner
(`openspec/specs/repository-governance/spec.md`, referenced by `agents/proportionality.md`) and
apply remove -> reuse -> consolidate -> existing ownership layer. Only when those options are
insufficient may a new mechanism be retained, and the exact current requirement, concrete safety
property, or demonstrated failure mode that requires it must be recorded. Hypothetical future
generality is not sufficient evidence. This action-local procedure does not define a second normative
rule or competing authority.

Author only the approved semantic meaning: proposal intent, affected capabilities, requirements,
scenarios, design decisions, traceability, and tasks. Keep implementation structure in design/tasks
and keep unrelated files untouched. A required separate follow-up must have an exact durable source decision and one deduplicated target;
 optional or deferred prose creates no routing obligation.

When content must cross the worker/application boundary, create only unreferenced Git blobs only and return
an exact manifest with path, blob SHA, and current expected SHA. The worker MUST NOT create a Git tree
or commit, move a ref, mutate an Issue, or choose routing. Application owns those operations and
freshly verifies parent, tree, ref, PR/head, file, and validation postconditions.

For authorized artifact saves, apply the shared persistence and continuation contract in
`agents/AGENTS.md`. Reconstruct the saved content and qualified applicable verification using the
artifact's exact content, relevant upstream/canonical/config and validator identities. Reuse only
still-valid work; requalify affected evidence when inputs change. Save/report is not a formal result
or exit; report artifact-local success only after its applicable validation and fresh readback.
Preserve the spec-driven DAG, capability coverage, scope, lawful semantic correction, final exact-R
strict and independent review. The full artifact-specific preactivation delivery in #473 remains
required; this common procedure does not grant new unset-Change ingress or require full Python CI
for each artifact.

For a material correction, return one structured ready-for-openspec-review result or one bounded
human-decision-required/blocked result with exact evidence. Do not choose or execute the successor
in the same wake. Independent Reviewer / review-openspec must review the resulting exact revision.

For `resolve-question`, return `lifecycle-ready` only when no material semantic OpenSpec revision remains, the already-merged implementation remains valid, and the post-merge lifecycle is again the legal consumer; the executable model derives `finalize-change` and the successor waits for a later wake. A material correction returns `ready-for-openspec-review`, while an implementation-ready resolution keeps `ready` and its existing `implement-change` handoff. `resolve-question` does not perform direct archive mutation.

### Clarify an otherwise qualified historical implementation finding

For resolve-question reached through an implementation SPEC_BLOCKER because the accepted historical
finding lacks its semantic task mapping, read the exact original accepted FINDINGS and formal
correlation, reviewed commit R, approved tasks blob, original qualified delivery/marker evidence,
current carrier and qualified SPEC_BLOCKER frontier. Establish every affected approved task from
the original finding and plan; each exact ID must resolve uniquely to one group. Multiple valid
groups are not ambiguity, and repeated findings on one task contribute one ID. Do not reinterpret
the finding's merits, rewrite its acceptance, infer scope from incidental numbers or expand the
approved meaning.

When the entire mapping is proven without a material semantic change, return existing
resolve-question / READY with the raw typed `finding_scope_clarification` object:
`finding_application_correlation`, `finding_accepted_decision_sha256`, `finding_revision`,
`task_plan_blob`, and `reviewed_task_ids` (the complete unique affected union). Bind the first
four fields to the exact original accepted source and reviewed plan; retain the ordinary READY
default-branch revision evidence separately. Request no PR mutation, replacement review or
new approval. Application qualifies the source and current plan/carrier before acceptance;
a fresh implement-change dispatch consumes the clarified scope.

If the actual approved meaning must change, use the ordinary material OpenSpec correction and
independent semantic review. If the semantic mapping is unresolved, use the existing question/
blocked path with the precise unresolved evidence. Missing raw source, ambiguous provenance or
competing effects are not clarification authority; retain existing fail-closed/reconciliation
protection. Original accepted historical effects remain under their own schema.

Skill maintenance traceability: Lead owns the declaration of materially affected Skills, their
responsibility treatment, source/reference, rationale, and replacement. Reviewer independently checks
the declaration; implementation does not reinterpret it.

## Spec-driven semantic adapter

When openspec/config.yaml declares schema: spec-driven, load
agents/skills/openspec-semantic-adapter.md. The adapter is a closed Apply context, not runtime
authority. Strict validation alone does not establish semantic acceptance, even when strict validation
passes. Preserve the approved proposal, applicable delta specs, design, tasks, canonical specs, and
materially applicable config context; do not choose which upstream/config semantics count. Missing or contradictory context fails closed.

## Conditional repository Skill composition

When this Action materially creates or modifies a repository Skill, conditionally compose:
`agents/skills/skill-creator/SKILL.md`
and `agents/skills/skill-creator/references/repository-governance.md`.
This repository Skill guidance is procedural input, not runtime authority.

For the semantic gate, strict validation alone does not create semantic acceptance; missing or contradictory context must fail closed. The Lead must record the source decision, and an independent Reviewer / review-openspec must review the resulting exact revision.



## Conditional staged-delivery composition

When the Proposal, Design, or Tasks describe staged delivery, load
agents/skills/openspec-delivery/SKILL.md as procedural input. Use it to record stage coverage and
mandatory continuation without changing approved meaning; preserve this Action's existing semantic
authoring, review handoff, and application-materialization boundaries.
