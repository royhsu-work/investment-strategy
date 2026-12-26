# Repair Runtime validation iteration and recovery

## Why

An admitted Work must be able to complete its approved outcome through normal validation failures, independent findings, partial saves and interruptions. Green checks or checked tasks do not demonstrate every approved behavior; a correction to one finding must not silently dispose of another. The current native workflow has the correct ownership boundaries, but the existing evidence and procedures do not adequately localize and carry all applicable obligations through correction.

Source: [#478](https://github.com/royhsu-work/investment-strategy/issues/478), [Human decision 7199792110](https://github.com/royhsu-work/investment-strategy/issues/478#issuecomment-7199792110), its [decision source](https://github.com/royhsu-work/investment-strategy/issues/478#issuecomment-7199709164), [checkpoint clarification 7217552309](https://github.com/royhsu-work/investment-strategy/issues/478#issuecomment-7217552309), and [formal fresh-main Explore 8075989828](https://github.com/royhsu-work/investment-strategy/issues/478#issuecomment-8075989828). The earlier ACCEPT/route/shard execution mechanisms in the historical input have been replaced by authoritative current-native governance. Preserve their valid outcomes and history, not their displaced mechanisms.

## What Changes

- G1: A current qualified mechanical validation failure identifies the exact failed obligation and lawful correcting owner; a pending, setup-failed, unavailable or conflicting observation does not masquerade as behavioral RED or qualified PASS. The same Work can revise and revalidate without a new approval merely for normal correction.
- G2: Proposal, implementation and applicable archive review/correction use one common evidence contract with identifiable findings, observable closure and qualified author correction. Actual independent reviewers decide closure; incomplete corrections and unresolved material questions cannot disappear or become acceptance.
- G3: The actual authored proposal and actual implementation/archival outcome are verified against their approved contracts, with independent clean-context assessment and actionable defect localization. Mechanical checks and bookkeeping are evidence, not substitutes for semantic conformance. Improve the procedure with discriminating, bounded evidence rather than adding more checklists.
- G4: Continue the same Work from preserved partial work and actual native facts after interruption, date change, definitive rejection or ambiguous effect. Preserve completed effects and still-applicable evidence, exact fresh authority, safe competing-write exclusion and affected-only uncertainty; establish actual canonical archive and native closure before releasing dependent work.

Preserve the same immutable Change and #478, original full delivery acceptance and current dependency declarations. The formerly rejected #479 has already been independently withdrawn on deployed authority; its content, tests, review and CI are not a baseline. Current prerequisite qualification (#481 and #493), and the deployed rejected-candidate replacement capability are reused, not reimplemented.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `scheduled-agent-workflow`: localizable current validation failures, common review/correction qualification and recoverable current-native continuation.
- `repository-governance`: author verification and independent review/correction of actual approved scope across review subjects.

## Impact

Affected responsibility areas: existing native review, validation-resource, current evidence and effect owners and their callers; author/independent reviewer procedures and relevant behavioral tests. No public Decision or Backtest artifact change.

Non-goals: new Action, role, ResultKind, gate, registry, tracker, persistent retry count, state machine, parallel dispatcher/writer, new ingress or legacy replay; no global scan of historical originals. No automatic fault classifier that decides semantic scope, no replacement of independent judgment by schema validation. No universal productivity or lower API-cost claim without evidence.

Preserve #474 required follow-up, duplicate retirement and dependency treatment; #473 artifact checkpointing, artifact-local validation and final exact review; #483 connector acquisition/technical retry; #470 broader bounded-await. Those remain separate work, not deferred portions of G1–G4. #498's deployed correction remains intact. Do not enlarge their scope, reopen completed work or change the dependency graph to obtain eligibility.
