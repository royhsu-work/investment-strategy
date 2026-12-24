## ADDED Requirements

### Requirement: Prospective Forward Correction qualifies one complete test-only manifest

The existing prospective Forward Correction owner SHALL qualify a single nonempty complete manifest for one existing accepted test-only operation. The distinct current permitted test paths and their changed old/new blob identities SHALL be identical across the immutable accepted operation, fresh prospective Human authorization and independent review, and actual materialized scope. Evidence tied only to the same accepted-operation identity SHALL NOT qualify a different collection. Only changes to existing allowed test files are eligible. Missing, added, duplicated, deleted, unchanged, out-of-scope, mixed or mismatched entries SHALL NOT confer authority. The operation SHALL use fresh existing pre-write authority, current target and exact preimage qualification, existing writer isolation and a single non-force materialization. No existing historical ACCEPT is replayed or reclassified.

For a prospective correction only, overlap between carrier and default-branch changes outside the authorized manifest SHALL be eligible only when the existing carrier admission and Materialization use the same reproducible, conflict-free, native Git three-way integration of the exact reviewed and current carrier/default revisions and their qualified common ancestor. The complete result SHALL equal the independently reviewed normalization tree and contain every exact accepted old blob with its permitted regular-file mode unchanged from the carrier. Default-branch changes to a manifest path remain disallowed. The exact authored tree SHALL differ from the normalization tree only by the reviewed manifest blob replacements, preserving their modes. A mergeability flag, stale merge ref, incomplete input, conflict, changed target or a mismatch in any tree entry SHALL NOT authorize an update or recognition. This provision does not authorize ordinary materialization, change protected workflow imports, or change historical evidence predicates. Ordinary integration qualifies only under its own requirement.

The existing effect and Quality owners SHALL recognize the correction only from an exact full postcondition and native Quality for the actual resulting revision. An incomplete postcondition, an unqualified checkout, an unknown relevant read, or a competing or stale target SHALL NOT be treated as success or authorization for a write or replay. Previously supported single-file manifests SHALL retain their exact canonical bytes, digests, authority and historical recognition under the existing evidence predicates. No new Action, owner, state, gate or file-count-based recovery route SHALL be introduced.

#### Scenario: An authorized complete manifest reaches exact Quality

- GIVEN an immutable accepted test-only intent for multiple changed existing permitted test files, no overlapping writer, and a current separately authorized and independently reviewed exact full manifest
- WHEN the existing owner qualifies its exact preimage and materializes the correction
- THEN one non-force update applies the complete manifest, the actual postcondition and native checked-out revision are verified, and the existing Quality chain may qualify subsequent continuation without replaying the original accepted operation

#### Scenario: An inexact manifest cannot confer authority

- GIVEN an otherwise eligible prospective correction whose supplied manifest differs from the immutable accepted collection even if the same new scope was approved and reviewed, or whose manifest omits or adds a file, repeats a path, includes a non-test file or does not match a required blob, or whose required current source or target is stale, competing or unknown
- WHEN the existing owner attempts qualification
- THEN it emits no unauthorized ref update and does not recognize the attempted correction as a new settled Quality obligation

#### Scenario: Exact clean integration preserves overlapping non-manifest changes

- GIVEN a freshly authorized and independently reviewed prospective full manifest, a fresh carrier and default revision with overlapping non-manifest changes, and exact normalization and authored trees
- WHEN the existing owners reproduce a conflict-free native Git integration of those inputs and verify the complete trees, manifest preimages and modes
- THEN the one existing non-force update writes the exact reviewed authored revision without a separate import update, both sides' changes are integrated as computed by Git, and fresh exact readback and native Quality can qualify continuation

#### Scenario: Unproven integration is not authority

- GIVEN a prospective correction with a Git conflict, overlap on a manifest path, changed old blob or mode, a stale or incomplete merge input, or a normalization or authored tree that differs from the exact result even outside the manifest
- WHEN carrier admission, Materialization, or the effect/Quality owner evaluates the correction
- THEN no new ref update or settled Quality is authorized, even if GitHub reports the PR mergeable or the proposed revision is already visible

#### Scenario: Ordinary disjoint handling is unchanged

- GIVEN ordinary disjoint materialization, an already supported disjoint prospective correction, or historical evidence
- WHEN the existing owners evaluate eligibility or reconstruct evidence
- THEN the established disjoint and historical predicates remain applicable without a new clean-integration prerequisite

#### Scenario: A freshly authorized single-file correction retains its behavior

- GIVEN a new qualifying prospective correction whose complete accepted scope is one changed permitted test file
- WHEN the existing path qualifies and materializes it under fresh authority and independent review
- THEN the established single-file form remains eligible for the exact effect, readback, native Quality and lawful continuation under the same existing authority

#### Scenario: Historical single-file evidence stays valid

- GIVEN a previously qualified one-file correction and its original manifest bytes, digest, authorization and Quality lineage
- WHEN the existing consumer reconstructs the corresponding historical evidence
- THEN it qualifies the same evidence under the existing predicates without rewriting or replacing the original records
