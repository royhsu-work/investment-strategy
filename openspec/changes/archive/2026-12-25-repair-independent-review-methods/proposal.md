# Repair independent engineering authoring and review methods

## Why

The exact semantic review of #491 accepted an artifact set containing implementation choices in its proposal and capability delta. The work therefore needs a better authoring method as well as independent semantic and implementation review that challenge material decisions rather than confirm the author's claims. Correctly passing Strict or obtaining green tests is necessary evidence, not proof that the approved behavior, artifact responsibilities or delivery feasibility are correct. The goal is better engineering decisions, not additional rules, longer instructions or a prescribed implementation preference.

## What changes

- Lead produces a coherent complete OpenSpec artifact set with each artifact serving its own purpose and an independently verifiable delivery plan grounded in actual affected responsibilities and observable behavior.
- Independent OpenSpec Review distinguishes material artifact, requirement, acceptance-boundary and feasibility defects from valid alternatives, while retaining source evidence and both directions of traceability.
- Independent Implementation Review establishes expected observable behavior independently, challenges actual affected behavior and test evidence, and distinguishes real defects and necessary refactoring from harmless preferences.
- Preserve applicable independence, Human authority, exact revision, source chronology, scope, safety, finding closure and lifecycle protections, including #481's Test First and test-protection outcomes. Demonstrate the affected procedural behavior with actual fixed before/after decisions and independent Reviewer discovery on previously unused answer-undisclosed cases. Known-case rehearsal alone is not independent discovery.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None at the normative specification level. Existing repository-governance and scheduled-agent-workflow requirements already establish artifact conformance, source-backed feasibility, proportionality, Skill maintenance, Test First, independent review and exact-revision closure. Use the explicit zero-delta path; this change repairs execution of those existing responsibilities, not their authority or normative acceptance predicates.

## Scope and impact

The three approved procedural responsibilities are Lead's OpenSpec change authoring and both existing independent Reviewer methods. Reuse their existing shared engineering knowledge and canonical owners; align only directly affected provenance and verification. Preserve deployed native workflow, exact source and authority boundaries. No new role, runtime state, result category, gate, workflow, evaluator infrastructure, canonical standard or approval mechanism. Archive Review and unrelated governance are excluded. Executor/TDD procedure consolidation is separate follow-up #498; this repair consumes, rather than redefines, the TDD contract.

Deliver the full approved outcome in the existing Change and PR, as one release stage with independently verifiable project increments on the current deployed substrate. Prior historical task markers do not establish completion for revised meaning. Do not advance or reconsider #491 or #478 within this Change; preserve their independently applicable dependency and scope decisions and require appropriate fresh review of affected work under the deployed method.

## Authority and source

- [#493](https://github.com/royhsu-work/investment-strategy/issues/493), including [Human supplementation](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7221538321) and [scope clarification](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7221691634); #498 remains separate.
- [Accepted Explore evidence](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7210723113), [historical acceptance](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7210722422), [#491 historical review](https://github.com/royhsu-work/investment-strategy/pull/491#pullrequestreview-6082424882), and [#486 positive method witness](https://github.com/royhsu-work/investment-strategy/pull/486#pullrequestreview-6076168321).
- [Initial corrective findings](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7211825342), [F1 evaluation evidence](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7214330366), [subsequent F1 review](https://github.com/royhsu-work/investment-strategy/issues/493#issuecomment-7214687485). Preserve their historical dispositions; revised criteria require current applicable evidence.
- Current authoring baseline [c9467e7889955b5ad9bcadb2a8695f285ffcc9f5](https://github.com/royhsu-work/investment-strategy/commit/c9467e7889955b5ad9bcadb2a8695f285ffcc9f5), existing [#494](https://github.com/royhsu-work/investment-strategy/pull/494) head 9dd8000c4332250bbecbf7a58d4b72ca6d7050fb. Current deployed governance controls authoring; the historical branch's old procedure and prior approval do not establish present acceptance.
