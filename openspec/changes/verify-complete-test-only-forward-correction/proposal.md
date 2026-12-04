## Why

The existing prospective Forward Correction path can independently authorize and recognize a correction for one test file, but cannot authorize a complete accepted operation that changes more than one existing test file. #526 demonstrated the gap: the original Application accepted the operation before an API failure, made no Git write, and fresh native observation found no legal continuation. Neither replaying that acceptance nor writing first and later attaching Quality can establish fresh pre-write authority. [Release-fit evidence on #529](https://github.com/royhsu-work/investment-strategy/issues/529#issuecomment-7406901879) exposed a separate limit: the existing path rejects any overlap between the carrier and the advanced default branch. Isolated Git merged the exact input trees cleanly while preserving every accepted test preimage and mode. That proves feasibility for those inputs, not deployment or authority to move #526.

## What Changes

- Qualify one exact complete nonempty manifest of changed existing allowed test files for the existing prospective Forward Correction path.
- For that same prospective path, permit overlapping paths outside the manifest only when the exact reviewed clean Git integration can be reproduced and verified as a complete tree. Preserve ordinary materialization, disjoint handling and prior workflow-import restrictions.
- Keep existing authority, independent review, one non-force preimage-bound ref update, exact effect readback and Quality. Retain historical single-file bytes, digests and evidence eligibility.
- Do not create a new writer, recovery workflow, state, gate, add/delete capability, or special case for a particular number of files. No ordinary Dispatch, #526, or downstream lifecycle scope is changed by this proposal.

## Capabilities

### Modified Capabilities

- `scheduled-agent-workflow`: qualify and recognize the same complete authorized test-only correction through exact carrier integration, materialization, Quality and history.

## Impact

Coordination: #529. #525/#526 remains a distinct downstream consumer; #496/#503 and existing downstream obligations are unchanged. Deliver this capability in one independently deployable stage on the current N−1 workflow, through the existing exact OpenSpec and implementation review, native Quality and archive paths. Do not require a #526 mutation to deliver #529. After deployment and lifecycle completion, resume #526 under fresh authority and independently verify the intended RED and normal continuation.
