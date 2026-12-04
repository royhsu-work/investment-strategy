## ADDED Requirements

### Requirement: Prospective Forward Correction qualifies one complete test-only manifest

The existing prospective Forward Correction owner SHALL qualify a single nonempty complete manifest for one existing accepted test-only operation. The distinct current permitted test paths and their changed old/new blob identities SHALL be identical across the immutable accepted operation, fresh prospective Human authorization and independent review, and actual materialized scope. Evidence tied only to the same accepted-operation identity SHALL NOT qualify a different collection. Only changes to existing allowed test files are eligible. Missing, added, duplicated, deleted, unchanged, out-of-scope, mixed or mismatched entries SHALL NOT confer authority. The operation SHALL use fresh existing pre-write authority, current target and exact preimage qualification, existing writer isolation and a single non-force materialization. No existing historical ACCEPT is replayed or reclassified.

The existing effect and Quality owners SHALL recognize the correction only from an exact full postcondition and native Quality for the actual resulting revision. An incomplete postcondition, an unqualified checkout, an unknown relevant read, or a competing or stale target SHALL NOT be treated as success or authorization for a write or replay. Previously supported single-file manifests SHALL retain their exact canonical bytes, digests, authority and historical recognition under the existing evidence predicates. No new Action, owner, state, gate or file-count-based recovery route SHALL be introduced.

#### Scenario: An authorized complete manifest reaches exact Quality

- GIVEN an immutable accepted test-only intent for multiple changed existing permitted test files, no overlapping writer, and a current separately authorized and independently reviewed exact full manifest
- WHEN the existing owner qualifies its exact preimage and materializes the correction
- THEN one non-force update applies the complete manifest, the actual postcondition and native checked-out revision are verified, and the existing Quality chain may qualify subsequent continuation without replaying the original accepted operation

#### Scenario: An inexact manifest cannot confer authority

- GIVEN an otherwise eligible prospective correction whose supplied manifest differs from the immutable accepted collection even if the same new scope was approved and reviewed, or whose manifest omits or adds a file, repeats a path, includes a non-test file or does not match a required blob, or whose required current source or target is stale, competing or unknown
- WHEN the existing owner attempts qualification
- THEN it emits no unauthorized ref update and does not recognize the attempted correction as a new settled Quality obligation

#### Scenario: A freshly authorized single-file correction retains its behavior

- GIVEN a new qualifying prospective correction whose complete accepted scope is one changed permitted test file
- WHEN the existing path qualifies and materializes it under fresh authority and independent review
- THEN the established single-file form remains eligible for the exact effect, readback, native Quality and lawful continuation under the same existing authority

#### Scenario: Historical single-file evidence stays valid

- GIVEN a previously qualified one-file correction and its original manifest bytes, digest, authorization and Quality lineage
- WHEN the existing consumer reconstructs the corresponding historical evidence
- THEN it qualifies the same evidence under the existing predicates without rewriting or replacing the original records
