## Context

The immutable original #526 acceptance is #525 comment 7400202542, from Worker #527 comment 7399935196. Native run 47258241075/A1 recorded UNKNOWN after ACCEPT with zero Git write calls; run 47263565837/A1 produced no legal continuation. The old accepted plan and its UNKNOWN are not inputs that confer fresh authority. At baseline d43593077127a05d9e78d3c213640dd1dd65e4be, the prospective source and review digest bind a scalar path and blob pair; Application, native apply and Quality independently constrain the same scalar. The existing Materialization owner already proves each manifest entry and the complete tree.

## Goals / Non-Goals

Authorize and recognize precisely one independently authorized complete test-file replacement operation, preserving historic singleton evidence, without changing outcomes for unsupported operations. Do not replay the old request, allow arbitrary ref mutations, introduce a second writer, change ordinary selector logic, or alter D5.

## Decisions

1. **Consolidate the singleton restrictions in the prospective path around the existing complete write scope.** At the source boundary decode the complete ordered manifest into one nonempty exact collection of distinct path and old/new blob triples. Bind all entries to the same qualified accepted operation and the same fresh reviewed target. Reject missing, extra, duplicate, unchanged, non-test entries, as well as add/delete and wrong or stale preimages. Do not regenerate a historical approval by reserializing legacy bytes. Preserve the existing singleton wire form and digest for historical sources; normalize only after version/form-specific exact decode and review digest qualification. For larger collections use a single unambiguous canonical whole-manifest representation under the same approval/review ownership, not one request per path.
2. **Reuse canonical Materialization and the existing Native Application owner.** Match existing normalization and authorized ancestry (fresh target P, reviewed source D, normalization N and exact authored T), check each entry with existing scoped-path and full-tree proof, keep the current/prospective authority and competition checks, and perform one existing non-force exact preimage write. Only an independently verified full postcondition may count as a new effect. No new registry, artifact prerequisite or permanent second scope authority.
3. **Reuse Quality and historical recognition.** Bind existing exact checkout and immutable evidence to all accepted test replacements and the new physical effect; ordinary subsequent continuation consumes the qualified complete proof. Legacy historical singleton receipts retain exact IDs/digests and existing recognition. An unavailable read stays UNKNOWN and does not authorize write or replay; a mismatch cannot be ignored just to obtain a passing run.

## Risks / Trade-offs

- Raw shape compatibility: changing serialized old manifests changes approved digests. Verify historic bytes and unchanged legacy qualification rather than migrating historical evidence.
- Complete scope: a valid two-file example does not define a new eligibility boundary. Verify exact collection equality and full-tree equivalence, including reject-without-write controls.
- Live integration: local semantic outcomes do not prove a branch effect or native Quality. Verify revision, natural consumer and independent evidence at the existing release checks.

## Migration and delivery

One vertical Slice and one release: use existing Lead, Reviewer, Executor, exact native Quality and Archive on the deployed N−1 runtime. Author this Change and the normal Test First commits via existing Application, not via the feature being added. Establish exact representative behavior in scope before deployment and verify the deployed revision with the existing observable readbacks. Retain current protections and deployed prior behavior until replacement passes; no dual writer or ongoing second route. On premerge failure do not enable the change. If deployment evidence fails, stop the affected operation without replay; use the existing release correction or rollback authority. Archive independently of a real #526 write. Then #525/#526 remains a mandatory follow-through with fresh prospective Human authority, exact independent review, readback and intended native RED before normal D5 continuation. #496 and its downstream outcomes are not removed.
