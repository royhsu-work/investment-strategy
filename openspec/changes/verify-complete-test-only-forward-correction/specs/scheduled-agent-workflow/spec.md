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

### Requirement: Ordinary implementation saves qualify exact native Git integration

For an ordinary implementation save on its unique existing PR that meets the other applicable eligibility requirements, overlap outside the authorized Manifest SHALL NOT by itself deny the save. The existing disjoint case SHALL remain eligible without a new three-way prerequisite. For overlap, the existing Materialization owner SHALL reproduce the complete conflict-free native Git three-way result from the exact current carrier head P and default revision D, the verified unique best merge base M, and the complete required underlying objects. The complete authored tree SHALL equal that normalization plus only the exact currently authorized Manifest changes, validated against the normalized preimages, permitted paths, blobs, modes and types, and the exact ordinary reconciliation lineage. Live carrier head P is the compare-and-set preimage and remains distinct from authored Git parent N. The existing Materialization owner SHALL construct or reproduce N with parents [P, D] and the complete native normalization tree, and T with sole parent N and the complete authored tree. The existing ref operation moves P to T, never to N. A fresh, lawfully qualified Manifest may name exact preimages at N under this ordinary path; a P-relative stale plan SHALL NOT silently adopt those identities. No general requested-path overlap exception is granted. Existing protected-path policy applies to source divergence and the complete normalized and authored trees. True conflict, changed bound preimage, protected or unauthorized content, incomplete source or a mismatched full tree SHALL reject the affected save. Mergeability, partial diffs and asserted trees cannot substitute for proof.

Application SHALL freshly qualify current authority, target, preimages, effect isolation and the exact Git evidence before handing the existing Carrier its single non-force expected-head update. A change to HEAD, base, Manifest or proof invalidates prior qualification. Verify the complete ref, PR head, commit lineage and resulting tree. Do not separately publish a normalization ref. If physical outcome is unknown, use existing read-only reconciliation; do not repeat an already observed complete effect or write on ambiguity or competing ownership. Existing independent Review and native exact-checkout Quality apply where already required; no routine pre-save Review gate is added. This shared proof does not substitute for prospective, protected-path, first-carrier, recovery or supersession authority, and does not reinterpret historical ACCEPT, UNKNOWN, prior evidence, or the test-only Test First effect.

#### Scenario: Ordinary disjoint and clean overlapping saves qualify

- GIVEN an otherwise eligible ordinary save on its unique existing PR and exact current Manifest, with disjoint or clean overlapping changes from default
- WHEN the existing Application and Carrier qualify the applicable exact path and update the current ref once
- THEN the complete authorized tree is read back and the existing exact-revision native Quality consequence can qualify

#### Scenario: Conflict, drift, or unapproved content does not move the ref

- GIVEN a real conflict, drifted head, base, Manifest preimage or proof, incomplete objects, unauthorized or protected content, mismatched complete tree, or competing writer
- WHEN the relevant existing owner verifies inputs, authority or effect
- THEN no unauthorized write or settled Quality is recognized, and changed inputs require fresh qualification

#### Scenario: Normalization cannot rebind an old Manifest

- GIVEN an ordinary candidate whose exact clean normalization changes the preimage of a requested path
- WHEN Application verifies the old P-relative Manifest, then independently verifies a fresh authorized N-relative Manifest for the same approved scope
- THEN the old Manifest has zero write authority and only the freshly qualified exact normalized preimages and full authored tree may reach the existing single Carrier operation

#### Scenario: An unknown write is reconciled without replay

- GIVEN response loss or uncertainty after the one qualified ref operation may have started
- WHEN the existing effect owner reconstructs the exact result read-only
- THEN an observed complete effect is not written again and unresolved effects do not acquire new write authority

## MODIFIED Requirements

### Requirement: Application consequence completion is reconstructable across interruption

The application bridge SHALL treat an `EFFECT_REQUEST` as an ingress candidate,
not as an accepted application. Each current-frontier candidate SHALL be
classified independently as exactly one of `ACCEPTED`, `LIVE_PREACCEPT`,
`TERMINAL_NO_ACCEPT`, `REJECTED`, or `INVALID/UNKNOWN` before reduction. A
missing or not-yet-visible Actions run is asynchronous observation evidence,
not terminal or rejected evidence; `TERMINAL_NO_ACCEPT` requires authoritative
terminal/non-mutation evidence from the exact application execution. Before applying the reducer to current-frontier owners, the existing qualification owner SHALL exclude only the independently proven causally ordered settled physical-only prefix under the development/completion requirement. Each attempt requires its own immutable W witness, source-bound fresh authorization, absence of competing acceptance and the applicable verification evidence required for continuation (including exact terminal CI at W for implementation behavior progression); a later T verdict cannot replace W and unknown, incomplete, conflicting or replayed evidence MUST NOT be erased. Historical acceptance and physical evidence remain immutable; historical formal-completion intents MUST NOT be reclassified. A marker-only physical acceptance carries no publication authority; qualified terminal FAIL permits same-slice correction without suspending an accepted completion. A publication-only acceptance invalidated before any publication effect SHALL release current ownership only under the exact terminal zero-effect and fresh failed-gate predicate in the development/completion requirement; unknown or partial publication retains original ownership. The reducer SHALL apply these rules to the remaining current owners: more than one `ACCEPTED` is ambiguous; one
`ACCEPTED` exclusively owns continuation and terminal/rejected noise does not
compete; zero accepted plus more than one live candidate is ambiguous; zero
accepted plus exactly one live candidate waits without semantic redispatch;
zero accepted plus only proven terminal-no-accept/rejected candidates returns
ownership to the semantic Action; and unknown or contradictory evidence fails
closed. N terminal or rejected candidates SHALL never become ambiguous merely
from raw count. Before any consequential effect, fresh application
authorization SHALL durably persist one exact `APPLICATION_DECISION: ACCEPTED`
bound to the request comment, source Issue, Role/Action, Change, authorization
revision, result, and immutable worker intent. Scope this reduction to effects that can compete for the current Action. Separately authorized inspection or validation is not a competing physical save and need not settle one. Applying a formal review or routing result still requires current authority and must not displace a relevant unresolved or competing effect. Unrelated physical evidence remains available to its original reconciliation owner.

Whenever an application step emits recovery-evidence output, the scheduled-application workflow SHALL upload the JSON as one direct, unarchived file with canonical artifact name `application-recovery-evidence`; the uploaded file basename and configured artifact name MUST match exactly. The bridge consumer SHALL keep validating the exact run, attempt, job, artifact id, digest, and parsed content from those direct JSON bytes. Every step that uploads this artifact, including the initial and post-validation boundaries, SHALL set `overwrite: true` so a new workflow attempt can replace its predecessor's artifact and post-validation evidence can replace initial evidence without creating ambiguous duplicates. A basename/name mismatch, missing upload, or unsuccessful upload SHALL remain fail-closed; changing to an archive format requires a coordinated consumer change.

After durable acceptance, interruption recovery SHALL use only that exact
accepted intent and idempotently reconcile missing effects.  It SHALL never
re-execute the semantic Action because mutable ingress was edited, deleted, or
re-observed after acceptance.  The one canonical `ACTION_RESULT`,
`REVIEW_RESULT`, or `MERGE_RESULT`, exact-bound by `Application-Correlation`
and qualified against repository postconditions, SHALL be the normal logical
formal application-consequence commit boundary. A physical-only accepted intent instead establishes durable saved work at its own exact physical postconditions without a formal result or successor; applicable verification is separately qualified before the next dependent operation. Routing or terminal state is a
projection of that committed consequence; `APPLICATION_OUTCOME: COMPLETED`
MUST NOT be an independent normal completion authority.

Current application ownership SHALL be derived from the existing formal
lifecycle qualifier: current routing is owned by the latest qualified formal
predecessor whose repository-derived successor equals that routing.  The
derivation SHALL preserve legal same-Action recurrence and alternating
recurrence (including `A -> A` and `A -> B -> A`) without persisting an epoch,
generation, retry counter, lease, mailbox, or second lifecycle/state system.

Phase A SHALL resolve the exact machine dispatch, derive authoritative source
and Change, normalize the semantic worker payload, validate it, fresh-
reauthorize the current repository, derive the exact effect plan, perform any
required executable verification, and persist `APPLICATION_DECISION:
ACCEPTED` or `REJECTED`. No consequential repository mutation may precede
`ACCEPTED`. The semantic worker MAY omit `requested_effects` and `evidence_ref`,
which normalize to `[]` and `null`; it SHALL not be required to recreate
Issue/Role/Action/Change/Authorization-Revision/routing/successor/formal
headers. The application-owned envelope SHALL carry those machine facts from
fresh dispatch evidence, preferably through one opaque exact dispatch
correlation. Phase B SHALL accept only the immutable accepted intent, fresh-
observe the repository, reconcile exact missing idempotent effects, use a
carrier only when required, validate postconditions, persist the canonical
formal result, and derive routing/terminal projection. Failure before ACCEPT
has zero authoritative repository consequence; failure after ACCEPT resumes
the same intent and semantic replay count remains zero. For qualified physical-only implementation materialization, Phase A authorizes the exact physical consequence without requiring future candidate CI PASS (marker-only materialization requires the prior implementation head's qualified gates and task criteria); Phase B proves the save and separately observes applicable exact native verification. It MUST NOT publish a formal result or routing effect, and no independent checkpoint comment is required. Phase A and Dispatch consume the same current-frontier, authorized scope and effect qualification. For new formal completion publication, Phase A SHALL accept only after independently qualified already durable markers, current exact native gates and completion criteria; retain non-executable and review/Human guards, never invoke a competing executable overlay. Phase B SHALL commit and observe only required formal/readiness/routing effects of this exact publication; no checkpoint-derived acceptance or repeated marker/code materialization. Historical accepted checkpoint and completion effects retain their original reconciliation, and other Action verification obligations remain unchanged.

When an exact GitHub Actions run terminates before ACCEPT and every relevant
native `EXECUTION_EXCEPTION` attempt proves `NO_APPLICATION_WRITE_ATTEMPTED`,
the existing ingress qualifier MAY classify the original request as
`TERMINAL_NO_ACCEPT` without waiting for application code on `main` to change,
but only if the exact source/Change/request comment/revision/run/head/attempt/
exception correlation and the typed pre-accept worker-result validation stage
are uniquely and completely qualified, no accepted intent exists, and the
original immutable payload is deterministically invalid under the same
canonical typed worker-result parser. A valid worker payload with an execution
defect, unknown or contradictory evidence, another failure stage, a possible
write, or an accepted intent SHALL NOT receive this terminal-input exception.
Terminal disposition of the old ingress SHALL never retry, replay, accept, or
mutate it; only a later independently authorized fresh dispatch may proceed.

The repository-defined dispatch and application request formatters SHALL
round-trip through the actual production request parsers whenever they
construct a canonical envelope. The repository-owned application entrypoint
SHALL invoke its formatter/parser and SHALL preflight the embedded typed
worker result with the actual production validator before the internally
constructed envelope is admitted to Phase A. The separately external
`DISPATCH_REQUEST` publisher SHALL conform to the production dispatch parser's
wire contract; its real connector-side publication and native run correlation
SHALL be established at the post-deployment native production-evidence gate,
not inferred from repository-only fixture tests or required for Executor
implementation task completion. One canonical terminal newline is permitted;
extra blank lines, duplicate/unknown fields and invalid evidence references
SHALL be rejected. An external producer cannot create acceptance or
completion authority by claiming formatter conformance.

For new pre-ACCEPT semantic work, the external worker SHALL provide only the
raw typed-result JSON in a minimally framed `WORKER_RESULT` comment on the
existing runtime shard (exact first line `WORKER_RESULT`, then a newline and
one JSON object in the remainder, tolerating ordinary JSON whitespace and
one terminal newline); it SHALL NOT author the canonical `EFFECT_REQUEST`
envelope itself. The existing GitHub Actions application ingress SHALL
fresh-qualify the original external comment and authoritative machine source,
then use the repository's production application formatter and parser to
construct and validate the canonical envelope **in-process** before the same
Phase-A authorization/acceptance boundary. The original comment id, bytes,
actor, Issue, revision and correlation SHALL remain the provenance of the
application; the internally formatted envelope SHALL NOT be mistaken for an
independently published GitHub comment or an authorization source. Neither
the formatter nor the external transport may choose routing, source, Change,
successor or acceptance. Malformed/unqualified worker input SHALL cause zero
application ACCEPT/effects, with existing bounded rejection/exception evidence.
This mechanism SHALL NOT depend on an Actions-bot comment triggering a second
workflow. Historical or already accepted `EFFECT_REQUEST` ingress SHALL retain
its immutable original identities, legacy qualification and no-replay recovery;
the new raw input path SHALL activate only prospectively at the default-branch
merge boundary. The separate external dispatch emitter still requires proof
of actual producer-side contract use; unit-test-only renderers do not qualify.

For first-carrier materialization, the apply-side already-complete check, immediate postcondition, and later fresh observer SHALL use one canonical durable-consequence proof for exact Issue, Change, branch, head, PR, manifest/content identity, lineage, and non-conflict. A pending continuation MAY remain valid after default-branch advancement only when the same proof classifies the consequence `INCOMPLETE` rather than complete or contradictory and the immutable original base is its ancestor with all carrier paths disjoint from intervening changes. Existing stale, overlap, identity, cardinality, and ambiguity guards remain mandatory. When an exact accepted intent has the verified branch ref and content but no matching PR, recovery SHALL emit only the missing application-owned PR consequence against fresh current main after the canonical proof plus ancestry, disjointness, exact branch/head/content, and complete all-head PR cardinality checks. It SHALL NOT rerun semantic work, recreate the branch, move the ref, or blindly create a duplicate PR.

A fresh process SHALL reconstruct materialized-consequence completion from the existing `ConsequenceSpec.evidence_target` through the same canonical durable-consequence proof owner. It MUST NOT require invocation-local `_materialization_targets` to recognize an already durable consequence. Implementation-carrier qualification remains in its existing owner except where that owner supplies materialization proof primitives; it MUST NOT become a competing positive definition for the same materialized consequence. If an uncorrelated legacy result invalidates formal-frontier qualification while the exact source route remains current, recovery MAY resume only one accepted intent and its unique request-bound run/job after exact Issue/Change/Role/Action checks. For a completed request-bound run, `run_attempt` is GitHub-owned invocation evidence and is not the recovery budget. `run_attempt > 1` alone SHALL NOT permanently block recovery or authorize a rerun of that same run/job. A safe continuation MAY use the existing `APPLICATION_CONTINUATION` transport to start one fresh, separately identified run only after exact failure evidence, unique accepted intent/run/job, current authorization, and the bounded-recovery requirement below qualify it. Changed identity/routing, duplicate intent/run/job, or incomplete evidence SHALL fail closed. Existing correlation, formal qualification, source/frontier, carrier, validation, review, successor, and terminal gates remain in force.

The materialized durable consequence itself SHALL have exactly one authoritative positive proof definition. Given one accepted intent and fresh repository state, the proof owner SHALL return exactly one of `COMPLETE(target, witness)`, `INCOMPLETE`, `CONTRADICTORY(reason)`, or `UNKNOWN(reason)`. `UNKNOWN` means an authoritative source observation was unavailable rather than an observed conflicting Git state; it neither proves a missing mutation nor permits completion. All consumers SHALL fail closed without mutation and SHALL preserve the evidence boundary until a new complete authoritative observation exists. Historical missing artifacts likewise SHALL NOT be treated as evidence of a write or no write. `COMPLETE` SHALL require coherent Identity, Content, Lineage, and Non-conflict evidence together. Git topology labels such as historical, replacement, merged, reconciled, or direct SHALL be treated only as evidence/witness shapes and MUST NOT create separate top-level positive completion semantics.

Identity SHALL include the exact repository, Issue, immutable Change, source Role/Action, intended PR/ref/branch, and unique carrier/cardinality. Content SHALL prove every accepted desired blob/content identity in the immutable qualified witness `W`. The current target `T` SHALL be the exact freshly qualified carrier/consumer revision for the requested evidence target; exact review and validation SHALL bind `T`. The proof MAY return `COMPLETE(T, W)` with `T != W` after legal same-Change evolution changes the target or accepted paths, provided Identity, complete Lineage from `W` to the qualified target, and Non-conflict remain proven. It MUST NOT require original desired bytes at a legal later `T`, `T == W`, or equality with an invocation-local apply target as durable completion predicates.

The accepted authorization revision `A`, declared carrier base `B`, actual prospective mutation parent/preimage `P`, and fresh default-branch revision `D` SHALL be qualified as separate identities and MAY differ. `A` records immutable accepted authorization; `B` is the declared carrier graph anchor; `P` is the actual prospective parent (including parent zero and the exact live ref for existing-carrier reconciliation); `D` supplies fresh governance and authorization. First-carrier cases retain their independently qualified actual prospective parent/preimage without requiring an existing ref. In the direct and existing legacy reconciliation cases the Manifest preimage SHALL match the requested path in the actual parent `P`, not merely in `A`, `B`, or `D`; reconciliation with parents `[P, D]` retains that preimage and the existing graph, compare, overlap and unrelated-content preservation predicates. Solely for the independently qualified ordinary exact native integration case, `N` is the detached normalization commit with parents `[P, D]` and the exact conflict-free native tree; `T` is the authored revision with sole parent `N`. The existing plan SHALL bind both the live ref preimage `P` and the authored Manifest preimages in `N`; the Carrier moves only `P` to `T`. Requested-path overlap without this exact native proof and fresh authorization of the complete `N`-relative Manifest remains a contradiction. An old `P`-relative Manifest SHALL NOT bind silently to a changed `N` preimage. A mutation preimage SHALL remain a stale-write authorization guard and MUST NOT be required to remain current as durable completion evidence after accepted desired content is proven at `W`. Lineage SHALL qualify these separate revisions, witness/current target, PR base/head/merge ancestry, and application-built reconciliation lineage from complete actual Git evidence. Non-conflict SHALL reject true conflicts, unauthorized overlap, duplicate or ambiguous carrier, wrong PR/ref/blob, broken or incomplete ancestry/compare evidence, unrelated overwritten content and contradictory observations. Apply admission, missing-effect classification and fresh durable proof to the same exact lineage without changing historical witnesses.

Application/apply-side already-complete checks, materialization observation/postcondition, fresh interruption recovery, and consequence completion classification SHALL all consume that same proof owner. Existing exact-manifest, historical-ancestry, merged-witness, reconciliation, and replacement-carrier helpers MAY remain as proof primitives or witness finders, but MUST NOT independently define top-level completion. After any consequential mutation the application SHALL discard local success as authority, fresh-read repository state, and use the same proof; only fresh `COMPLETE` permits completion to proceed.

The existing application-completion owner SHALL reconstruct pending carrier work before selecting a producer continuation. It SHALL qualify one immutable accepted intent and the unique current necessary CarrierPlan from complete source request, application run/attempt, artifact identity/digest/content, plan correlation, and fresh repository evidence. It SHALL preserve current Human disposition, governance, Issue/Change/Role/Action, exact branch/ref/PR/head/base, commit parents/tree/manifest/content, actual preimage, lineage, overlap, and cardinality guards. A saved plan SHALL NOT grant semantic, successor, routing, or terminal authority to the external actuator.

When the canonical proof returns `COMPLETE(T, W)`, recovery SHALL execute zero duplicate materialization mutation and satisfy only missing qualified evidence, exact-target validation, or derived consequence. When a valid current plan exists and the exact physical effect remains missing under fresh authorization, a later fresh external boundary SHALL perform only that plan's allowed non-force operation. The owner SHALL reconstruct a producer only when necessary plan absence or invalidation requiring a legal current reconstruction is proven; an unconsumed valid plan alone MUST NOT trigger another producer run. Stale, conflicting, duplicate, expired, superseded, incomplete, ambiguous, or contradictory evidence SHALL fail closed with its precise reason, never guessed selection, rewind, force-update, substitute carrier, or semantic replay. Safe disjoint evolution MAY qualify through the existing proof; unconditional revision equality SHALL NOT erase that existing capability.

Normal `CarrierRequired` SHALL remain an application invocation exit and normal external handoff, distinct from actual actuator rejection/error and unknown write response. Catchable external outcomes SHALL preserve exact source request/run/attempt/artifact/plan, operation/tool, target versions/preimage, platform-redacted raw observable error, separately justified classification, whether mutation is proven complete, proven not complete, or unknown, and the unfinished boundary. The legal repository-owned evidence/application path SHALL fresh-qualify and deduplicate this bounded evidence against immutable accepted intent and actual GitHub truth. It SHALL reuse canonical `EXECUTION_EXCEPTION` for exceptions without adding a lifecycle Action, ResultKind, state, queue, lease, cursor, retry registry, or progress database. External reports MUST NOT overwrite accepted intent, authorize routing/termination, or manufacture Human approval. A report's claimed success SHALL NOT substitute for the canonical postcondition.

After a lost or ambiguous write response, recovery SHALL observe/reconcile the exact target before any further write and SHALL fail closed when unique identity or completion cannot be proven. When reporting itself fails, the invocation SHALL retain the observable platform/run error and its evidence limits wherever a legal path remains, without claiming an absent GitHub record. A later wake SHALL recover solely from actual durable truth; uncatchable termination SHALL not produce fabricated prior observations. Exceptions SHALL obey existing disposition and unchanged-denial retry rules. No fixed numerical ceiling applies to new substantive recovery transitions; each later attempt SHALL require a new exact evidence digest, one uniquely linked predecessor, fresh authorization, and current canonical proof. An unchanged refusal or repeated evidence digest SHALL NOT be retried.

#### Scenario: Invalid typed worker input terminates a zero-write pre-ACCEPT failure

- GIVEN an exact source-bound native application run terminated before ACCEPT
- AND bot-authored evidence uniquely proves the same request and every attempt's typed worker-result qualification stage with zero application writes
- AND the immutable input deterministically fails the canonical worker parser
- WHEN a later wake reads the same current `main` and the complete original evidence
- THEN the existing ingress reducer classifies the failed request as `TERMINAL_NO_ACCEPT`
- AND the next authorized semantic Action is eligible only in a separate fresh wake
- AND neither the failed request nor its effects are replayed

#### Scenario: Ambiguous failure cannot become terminal through parser inference

- GIVEN a failed application request whose native run, source, revision, attempt, correlation, HEAD, stage, zero-write, ACCEPT absence, or complete evidence cannot be positively established
- OR the original worker input remains valid under the canonical parser
- WHEN the completion owner evaluates the current frontier
- THEN it does not infer deterministic malformed-input termination
- AND it retains existing fail-closed or Lead/code-repair disposition without mutation

#### Scenario: Request emitter and consumer share the typed wire contract

- GIVEN a dispatch or application request is constructed for an authorized source
- WHEN its canonical renderer packages the exact request bytes
- THEN the corresponding production parser accepts the emitted bytes and typed fields
- AND the application emitter validates the embedded worker result before any canonical application envelope is admitted into Phase A
- AND malformed evidence, duplicate terminal blank lines and unknown or repeated fields fail preflight

#### Scenario: Actions owns production envelope construction for an external raw result

- GIVEN a newly created, uniquely source-qualified external `WORKER_RESULT` comment on the current runtime shard
- AND a current repository dispatch authorizes its Issue, Role, Action and Change
- WHEN the existing application Actions job processes that immutable comment
- THEN its production Python entrypoint validates the raw typed result and invokes the canonical renderer/parser before the existing Phase A
- AND the original comment remains the unique provenance and correlation without a second comment or workflow event
- AND only the existing Application may persist ACCEPT and subsequent effects

#### Scenario: Invalid raw input cannot publish a canonical application intent

- GIVEN an external raw-result comment has an invalid evidence reference, malformed JSON, wrong claimed source, changed provenance or incomplete current dispatch evidence
- WHEN the same production Actions job attempts to form the application request
- THEN the canonical typed preflight rejects it before ACCEPT or any consequential effect
- AND it never posts a synthetic `EFFECT_REQUEST`, retries an accepted intent or manufactures a successor
- AND a later fresh wake is governed solely by the existing terminal/unknown evidence reducer

#### Scenario: Recovery evidence remains named and replaceable

- GIVEN the application publishes recovery evidence as a direct JSON artifact

- WHEN the first upload, post-validation upload, or a later workflow attempt publishes that evidence

- THEN the uploaded file basename and configured artifact name both equal `application-recovery-evidence`

- AND every upload permits replacement while preserving one exact current run/attempt/job artifact

- AND the consumer parses and digest-checks the same direct JSON bytes

- AND missing, duplicate, stale, or mismatched artifact evidence fails closed

#### Scenario: Valid pending plan selects the consumer rather than the producer

- GIVEN one accepted current intent has one fully qualified saved CarrierPlan and the canonical proof is `INCOMPLETE` solely because its external operation has not occurred
- WHEN a later fresh wake reconstructs pending application work
- THEN the repository exposes that exact plan for fresh qualification and external actuation
- AND it does not rerun semantic work or rerun the producer merely to regenerate that saved plan
- AND only a still later fresh application boundary proves the consequence and performs missing validation or handoff

#### Scenario: Completed effect and missing plan select different missing work

- GIVEN complete current evidence either proves the desired consequence or proves a necessary plan is absent
- WHEN application-completion selects recovery
- THEN proven completion permits only missing evidence, validation, or derived consequence with zero duplicate mutation
- AND proven plan absence permits only the existing owner's legally required reconstruction
- AND absent or incomplete observations alone do not prove either case

#### Scenario: Carrier qualification rejects ambiguous or conflicting plans

- GIVEN a plan has stale/expired/superseded identity, overlap, wrong content/lineage, duplicate current ownership, wrong request/run/attempt/artifact digest, or incomplete observations
- WHEN the current repository-owned boundary qualifies it
- THEN it records the precise fail-closed reason and performs zero connector mutation
- AND it does not force-update, rewind, choose a substitute carrier, or replay semantic intent

#### Scenario: External outcome evidence cannot grant completion authority

- GIVEN a qualified carrier operation returns explicit refusal, a catchable error, or an ambiguous response
- WHEN the invocation captures and reports its observable outcome
- THEN raw platform-redacted evidence and exact source/operation/version identity remain separate from classification and mutation status
- AND the repository-owned consumer qualifies and deduplicates that evidence without changing accepted intent
- AND only fresh canonical proof establishes completed mutation; the report cannot route or terminate work

#### Scenario: Write and evidence interruptions reconstruct only missing effects

- GIVEN execution interrupts before write, after successful write before response, before evidence persistence, or before/after continuation or validation
- WHEN a later fresh wake reconstructs actual durable GitHub truth
- THEN it identifies proven complete, proven missing, or unknown boundaries through the same owners
- AND completed writes, semantic results, and qualified evidence are not duplicated
- AND unknown writes receive read-only reconciliation before any new write

#### Scenario: Reporting denial preserves an explicit evidence limit

- GIVEN an observable external operation outcome exists and the legal result-reporting path returns a catchable rejection or error
- WHEN the invocation retains the remaining legal platform/run evidence
- THEN it records the observable reporting error and that repository persistence is unproven
- AND it does not fabricate a successful comment, approval, completion, or prior error
- AND later recovery uses actual GitHub truth rather than conversation memory

#### Scenario: Accepted application resumes without semantic replay

- GIVEN an `APPLICATION_DECISION: ACCEPTED` is durable for one exact request
- AND an interruption occurs after any requested effect, carrier, validation, formal-result, routing, terminal, or final-postcondition prefix
- WHEN a later process reconstructs the application
- THEN it uses the immutable accepted intent
- AND applies only missing idempotent effects
- AND persists no second semantic Action execution or independent completion truth

#### Scenario: Historical same-Action evidence does not poison the current frontier

- GIVEN the current formal qualifier reconstructs a later `A -> A` or `A -> B -> A` frontier
- AND an earlier accepted/rejected/aborted application has the same Role/Action
- WHEN application completion is qualified
- THEN the earlier occurrence remains historical
- AND it does not block the current frontier

#### Scenario: Terminal pre-accept noise does not compete by count

- GIVEN the current frontier has N independently observed terminal-no-accept or rejected ingress candidates
- AND no candidate has durable `APPLICATION_DECISION: ACCEPTED`
- WHEN application completion is qualified
- THEN the candidates are inert evidence rather than competing application owners
- AND N does not by itself produce ambiguity

#### Scenario: One live candidate wins over terminal noise

- GIVEN the current frontier has one live pre-accept candidate and any number of terminal-no-accept or rejected candidates
- WHEN application completion is qualified
- THEN application waits for that one live ingress
- AND it does not redispatch the semantic Action

#### Scenario: Accepted intent wins over terminal or rejected noise

- GIVEN one current-frontier candidate has durable `APPLICATION_DECISION: ACCEPTED`
- AND other candidates are terminal-no-accept or rejected
- WHEN application completion is qualified
- THEN only the immutable accepted intent owns continuation
- AND the noise does not create ambiguity or replay
#### Scenario: Apply postcondition accepts a valid disjoint first-carrier continuation

- GIVEN an accepted first-carrier intent was based on a default-branch revision that remains an ancestor of current main
- AND the intervening main paths are disjoint from the exact requested manifest
- AND the exact branch head, one-commit file set, content, Issue, Change, and PR on its original base are freshly observed
- WHEN application observes its materialization postcondition on current main
- THEN the canonical durable-consequence proof returns `COMPLETE` for the same accepted consequence
- AND apply-side and postcondition consumers reuse that result
- AND it does not reject solely because main advanced

#### Scenario: Branch-ref recovery emits only the missing PR carrier

- GIVEN accepted immutable first-carrier intent has an exact branch ref and content commit
- AND current main has advanced from the accepted base along a disjoint path
- AND no PR exists for that exact head on any base branch
- WHEN a later application invocation resumes the accepted intent
- THEN it emits one exact PR-create plan against current main using the existing head
- AND it creates no replacement commit, branch, or semantic result

#### Scenario: Unsafe first-carrier continuation fails closed

- GIVEN the original base is not an ancestor, paths overlap, source/Change identity changed, the head/content differs, PR discovery is incomplete, or any wrong/duplicate PR uses the branch head
- WHEN application observes or resumes the carrier
- THEN it rejects the continuation without creating or changing a branch or PR

#### Scenario: Restart recognizes an already completed consequence

- GIVEN accepted consequence evidence and its exact effect payload are durable
- AND a later process starts without access to state held only in the earlier process
- WHEN consequence completion observes the current carrier
- THEN it recognizes the exact already completed consequence from current repository evidence
- AND it preserves the existing source, correlation, qualification, validation, review, and successor gates
- AND it does not replay an already-completed effect

#### Scenario: Merged materialization is not converted into a replacement

- GIVEN an accepted materialization names one exact PR carrier
- AND that PR is closed and merged, its merge commit and recorded head are in current main
- AND the accepted base is an ancestor of the PR base
- AND one complete compare-history commit reachable from the recorded head contains every requested blob
- WHEN a later application process resumes or observes the materialization
- THEN the canonical proof returns the freshly qualified consumer target `T` together with the exact historical content witness `W`, which may differ from `T`
- AND it creates no same-Change replacement branch, commit, or PR
- AND later same-Change updates to those files do not erase the historical consequence
- AND missing, truncated, stale, or contradictory ancestry/content evidence fails closed

#### Scenario: Merged same-Change successor satisfies an older carrier intent

- GIVEN an accepted materialization names a historical PR carrier whose merge commit is in current main
- AND the accepted base is newer than that carrier's recorded PR base
- AND one complete compare-history commit from the accepted base to current main contains every requested blob
- AND the historical carrier merge commit is an ancestor of that exact materialization commit
- WHEN a later application process resumes or observes the materialization
- THEN it returns `COMPLETE(T, W)` with that exact historical materialization revision as immutable witness `W` and the freshly qualified consumer revision as target `T`
- AND it creates no replacement branch, commit, or PR
- AND missing, truncated, stale, or contradictory ancestry/content evidence fails closed

#### Scenario: Accepted application resumes across an uncorrelated legacy result

- GIVEN one immutable accepted application intent exactly matches the current open Issue, Change, Role, and Action
- AND an earlier invocation made an application-owned effect durable but left only an uncorrelated legacy result before the formal frontier became unqualifiable
- AND the current-state observer finds the one exact application run and its one `apply` job
- WHEN a fresh bridge invocation checks application completion
- THEN it resumes only that accepted application job through the existing accepted-intent owner
- AND the uncorrelated result does not qualify a formal consequence or authorize a successor
- AND the application still performs fresh authorization and exact postcondition checks before any remaining mutation
- AND semantic work is not repeated

#### Scenario: A later run attempt does not permanently block bounded recovery

- GIVEN one immutable accepted application intent still matches the current open Issue, Change, Role, and Action
- AND its completed request-bound application run reports `run_attempt > 1`
- AND qualified durable evidence proves a specific incomplete effect, no unresolved write ambiguity, and remaining recovery capacity
- WHEN a fresh bridge invocation checks application completion
- THEN it does not rerun that same completed run/job
- AND it MAY emit only the existing `APPLICATION_CONTINUATION` for a new fresh run bound to the same intent and exact evidence
- AND semantic work is not replayed and fresh authorization/preconditions remain mandatory

#### Scenario: Ambiguous accepted-application recovery remains fail closed

- GIVEN the current source/Change differs, more than one accepted intent or application run/job matches, authorization is stale, or required evidence is incomplete
- WHEN a fresh bridge invocation checks application completion
- THEN it does not resume or select any guessed application job
- AND it does not qualify the uncorrelated result or derive a successor
- AND the existing fail-closed or ambiguous classification is preserved

#### Scenario: Apply and fresh observation have one completion meaning

- GIVEN repository application legally produces fresh state `S'` for accepted materialization intent `I`
- WHEN a new process evaluates the canonical durable-consequence proof using only fresh GitHub truth
- THEN it returns `COMPLETE` for that same consequence
- AND no apply-side, postcondition, recovery, or classifier-specific positive rule can disagree

#### Scenario: Completion survives safe repository evolution

- GIVEN the canonical proof has returned `COMPLETE` for an accepted materialized consequence
- AND current repository state later undergoes a disjoint default-branch advance, legal application reconciliation, legal merge, or legal same-Change descendant
- WHEN the consequence is freshly proven again
- THEN it remains `COMPLETE` when Identity, Content, Lineage, and Non-conflict still hold
- AND it does not become `INCOMPLETE` merely because the Git topology shape changed

#### Scenario: Mutation preimage is not durable completion evidence

- GIVEN an accepted materialization was authorized against one exact preimage `expected_sha`
- AND the desired accepted blob/content identities are now durably present in a qualified witness
- AND legal later evolution means the original preimage is no longer current
- WHEN the canonical proof evaluates the consequence
- THEN the absent old preimage does not by itself make the consequence `INCOMPLETE`
- AND content and lineage are proven from the accepted desired identities and fresh GitHub graph evidence

#### Scenario: Contradictory or incomplete proof remains fail closed

- GIVEN the candidate evidence has a wrong blob, wrong PR/ref, duplicate or ambiguous carrier, requested-path overlap without exact current ordinary native integration and fresh normalized Manifest authorization, broken ancestry, incomplete compare evidence, unrelated overwritten content, or another contradiction
- WHEN any completion consumer evaluates the materialized consequence
- THEN the canonical proof returns `CONTRADICTORY` or otherwise fails closed
- AND no topology-specific fallback manufactures `COMPLETE` or authorizes a mutation

#### Scenario: Interruption reconstruction uses the same proof

- GIVEN execution interrupts after any durable boundary including accepted decision, blob/tree/content commit, branch/ref, PR carrier, CarrierRequired exit, validation, formal result, merge, successor routing, terminal transition, or final postcondition
- WHEN a later process resumes from fresh repository truth
- THEN it reconstructs materialized-consequence completion through the same canonical proof
- AND it does not depend on invocation-local memory or replay completed semantic work

#### Scenario: Legal same-Change correction separates current target from immutable witness

- GIVEN accepted desired content is proven at immutable witness `W`
- AND a qualified legal same-Change descendant `T` changes one accepted path while preserving complete lineage and non-conflict
- WHEN a fresh consumer proves the older accepted materialized consequence
- THEN the canonical proof returns `COMPLETE(T, W)` with `T != W` and no materialization replay
- AND exact-head review and validation consume `T`, not the historical witness or invocation-local target
- AND wrong Issue/Change/carrier identity, broken descendant lineage, incomplete compare evidence, or conflicting evolution fails closed

#### Scenario: Existing-carrier mutation guards its actual parent rather than declared base

- GIVEN accepted authorization revision `A`, declared carrier base `B`, fresh main `D`, and actual current PR-head prospective parent `P` are separately qualified
- AND this is an existing direct or legacy reconciliation case, not the detached ordinary native integration shape
- AND `A` or `B` differs from `P`, as in the existing #353 correction or a reconciliation with parents `[P, D]`
- WHEN the application plans a genuinely missing materialization write under fresh current authorization
- THEN each `expected_sha` must match the requested path in `P`, with complete lineage, overlap, cardinality, and unrelated-content guards
- AND a preimage that matches only `A`, `B`, or `D` but differs in `P` rejects the write
- AND after accepted desired content is proven at a qualified witness, the obsolete preimage need not remain current

### Requirement: Development materialization and verified slice completion are distinct consequences

For an approved implementation scope, Application SHALL authorize exact-preimage partial-work saves independently of verification and formal delivery, using the existing shared persistence contract. A physical-only implementation save SHALL be derived from its existing typed ingress and single authorized materialization effect. Development writes preserve normative OpenSpec content and task markers; an authorized marker-only save requires current satisfied task criteria and applicable exact implementation gates. Neither kind may publish a formal result, readiness, merge, terminal or routing effect. No new checkpoint comment is required. Preserve exact carrier, scope, authorization, review, preimages, immutable acceptance and observed physical effects. Mixed or disallowed requests MUST NOT be silently downgraded. Historical accepted completion intents retain their original meaning.

When the existing whole-tree reconciliation would otherwise reject a qualified physical-only Test First save solely because native history proves different preimages at overlapping paths outside its one authorized test-only materialization manifest, Application SHALL use a single-parent save on the unique existing implementation PR. Saved revision W SHALL have one parent, the freshly verified expected carrier head P, and its tree SHALL change only the authorized manifest paths against their exact preimages. Complete history SHALL prove intervening default changes are disjoint from every requested path, scope and authority still qualify, and no competing or unresolved write exists. The save SHALL NOT import, resolve or absorb the outside-manifest conflict, permit requested-path overlap, change integration or merge eligibility, bypass scope or protection guards, or authorize a workflow, task-marker, formal publication or routing effect. Use the existing CarrierPlan handoff, the Carrier as the sole non-force ref writer, and exact ref readback. Qualify native Quality for W separately. Existing save behavior when the specified outside-manifest rejection does not apply, including legal disjoint reconciliation, remains unchanged. This preserves the scope and ordinary disjoint case of the Test First rule; the separately authorized ordinary exact-native-integration requirement governs eligible ordinary overlapping saves and does not permit Test First to import a conflict.

The existing native Python Quality job SHALL execute Ruff lint, Ruff format check, Mypy, then pytest, stopping at the first failed step. It SHALL verify and report actual checkout HEAD, target and qualified producer identity; run head association alone is insufficient. Source-bound actual test-only CI before target implementation SHALL qualify intended behavioral RED only after all static steps PASS and the target test fails for the missing or incorrect approved behavior. Static, syntax, format, type, import, fixture/setup, environment, unrelated, skipped, missing or canceled verification MUST NOT qualify as intended RED or GREEN. Minimum corrected behavior and exact required gates SHALL establish GREEN; changed revisions require revalidation. No local toolchain assumption, new CI runner, TEST/VERIFY mode, direct Actions execution, separate persisted TDD phase or semantic Action is permitted.

The existing materialization owner SHALL prove the physical save at its own immutable witness W independently of validation, even if the current qualified descendant T later changes those bytes. The current-frontier owner SHALL separately qualify the applicable native terminal CI at W when required for implementation continuation, not use a later T verdict. Saving incomplete, pending or failed work is not a completion claim or failed physical effect. Before excluding any accepted candidate, the shared owner SHALL independently establish immutable source request/dispatch/ACCEPT binding, physical witness, exact run/attempt and verdict, and the lawful causal sequence of fresh authorizations: a successor dispatch MUST have been independently authorized after its predecessor's qualifying settlement evidence was available, with an exact then-current carrier base and no competing live or unknown ingress. Existing source identities, causal timestamps, qualified dispatch and acceptance evidence, and Git lineage SHALL establish this sequence; missing or ambiguous ordering, conflicting/replayed acceptance, or missing W verdict MUST NOT be erased by filtering. Only a uniquely qualified settled prefix may leave the existing current-frontier reduction. A later T PASS cannot settle W. One unresolved accepted tail retains existing ownership protection; after qualified settled PASS or mechanical FAIL the next fresh Dispatch MAY authorize same-Action correction or completion without physical replay or intermediate formal result. Ordinary qualified mechanical FAIL is correction input, not itself mutation Recovery.

The existing verification owner SHALL derive an outstanding exact quality obligation from current qualified source, complete run/attempt/job evidence and physical proof. It SHALL use the same native read-only quality job through an existing source-bound native caller run when no usable verdict or eligible active attempt exists, without a second asynchronous workflow-dispatch API request. A missing/not-yet-visible caller or job is not proof of non-invocation. A fresh later source run MAY invoke only after a qualified earlier caller/attempt is terminal, complete native job/plan evidence proves no usable verdict and no eligible active attempt, and source/head/producer authority is rechecked. Qualify ordinary push/PR runs and caller-bound native jobs by exact repository, target checkout, required producer definition, native run/attempt/job, source correlation where applicable and required steps. Equivalent qualified verdicts may be consumed without creating competing mutation authority. Separate genuine qualified mechanical FAIL and PASS outcomes for the same required gate MUST NOT establish affirmative PASS merely by selection; they permit normal correction when the physical effect is settled. Contradictory source/attempt facts and incomplete evidence MUST NOT be resolved by guessing the latest run. A later attempt cannot erase qualified historical evidence used by a proven successor. No native CI job or non-authorizing observation may publish completion or select a semantic successor. Missing or failed CI never authorizes physical effect replay.

Verified formal delivery SHALL remain a distinct affirmative consequence. The existing shared task/formal owner SHALL derive work scope from approved tasks, current marker bytes and qualified formal occurrence/evidence, not checkpoint existence or first unchecked position alone. Checked-but-unpublished work remains eligible for delivery or authorized correction. An exact current independently qualified correction obligation MAY target previously delivered work within existing authority. Historical qualified completion remains historical and does not freeze the work or grant current PASS. Same-head supplementary verification and new-head content correction SHALL preserve valid historical evidence, requalify affected inputs and avoid replay. Unqualified scope, competing or unknown effects retain existing protection.

For a new independent implementation FINDINGS result entering the native prior-delivery correction path on the same unmerged carrier, Reviewer SHALL retain every blocking finding and identify the union of its affected approved task identities as structured evidence within the existing typed result, independently of its human-readable explanation. Multiple findings may affect the same task; multiple distinct, individually qualified task groups are a valid affected set, not ambiguity. The existing Application/formal qualification owner SHALL qualify the new evidence before ACCEPT against the exact reviewed carrier/revision and approved task plan, then bind it to the immutable accepted finding and formal occurrence. Each task identity MUST resolve uniquely to one approved group; the complete set of affected groups and original qualified delivery/marker evidence SHALL determine the available correction scopes. Reviewer evidence alone is not mutation or publication authority. Equivalent explanations in any language, incidental numbers, keywords and formatting SHALL NOT grant, expand or select scope. Missing, malformed, unknown, duplicate identities within the structured payload, nonunique task-to-group mappings, stale or contradictory source evidence MUST NOT select an arbitrary slice even when there is only one; invalid new native finding ingress MUST NOT be accepted or change routing. A subsequent fresh review Action may supply valid evidence; no accepted result is rewritten or replayed.

Application SHALL derive one bounded correction scope at a time from the affected groups in the approved plan order and the existing qualified formal consequences of that exact finding occurrence. Each verified scoped correction (or substantiated counterevidence submitted for independent adjudication) SHALL use the existing publication-only formal delivery with its exact scope, finding occurrence, applicable marker and verification evidence. MORE_IMPLEMENTATION_REQUIRED retains implement-change while another affected group requires delivery; a fresh Dispatch reconstructs the same finding and previously delivered scoped consequences and selects the next group. A saved or failed candidate is not a formal delivery. READY is eligible only after all affected groups have qualified dispositions and the existing current exact-head criteria and review-readiness gates pass; any invalidated affected evidence MUST be requalified, not borrowed from an earlier head. The original review findings remain for independent adjudication at the final exact-head implementation re-review. A correction can serve more than one affected criterion without artificial repeated writes; a later group may supply same-head evidence under fresh authority. An interrupted or unknown publication retains original accepted ownership; already delivered consequences are not replayed. A new independent finding after re-review is a new occurrence. This uses the existing formal results and effect protection, not a new per-finding status, checkpoint gate, intermediate review, or parallel workflow.

An accepted historical finding without the newly required structured scope MUST NOT be rewritten or invalidated retroactively. Its original qualified effects and legacy reconciliation remain applicable. For a new native correction under an otherwise qualified historical finding, consume independently proven existing scope evidence when available. If the actual semantic mapping is missing, Executor SHALL use the existing SPEC_BLOCKER to Lead / resolve-question, preserving the exact accepted finding and reviewed task plan. Lead may clarify all affected approved identities from the original qualified evidence, without modifying the finding or adjudicating its merits, and return the existing READY with source-bound structured clarification if the approved meaning is unchanged and the mapping is proven. Application SHALL qualify that clarification and its model-derived return to implement-change against the original finding, current carrier and plan before using it. Material semantic changes still require the existing OpenSpec correction and independent review path; unresolved ambiguity cannot authorize correction. Missing raw provenance or competing effects are not a semantic clarification opportunity and retain existing fail-closed/reconciliation protection. No new approval, ResultKind, routing dimension or persisted state is introduced.

Fresh marker materialization SHALL consume exact native quality PASS and applicable semantic/strict evidence at implementation H and preserve non-executable scope, carrier, manifest, path/blob/preimage, task, review and Human checks, without executable pre-ACCEPT overlay or formal publication. The actual marker revision H' requires its own applicable exact gates. Qualified ordinary FAIL permits normal same-scope correction without clearing markers or replaying the settled save. Checked markers or H PASS do not establish H' PASS. Pending verification does not erase saved work.

Application SHALL accept fresh formal READY or MORE_IMPLEMENTATION_REQUIRED publication only when current authorized scope/task criteria, durable valid marker bytes, exact current applicable quality/strict PASS, required review/readiness and fresh authority are independently qualified. Existing accepted intent and formal result evidence SHALL identify the exact formal occurrence, relevant task scope, verified revision, gate and marker proof; a separate checkpoint comment MUST NOT be an acceptance predicate or required effect. No materialization is repeated when marker bytes are already valid. Publish one formal consequence for the authorized occurrence and observe its required effects and existing successor. Unknown or partial publication retains original accepted authority; terminal zero-effect invalidation may permit fresh correction only after exact qualified evidence of no live/unknown/competing effect and failed/stale required authority. Historical accepted bundles and actual checkpoint effects retain original source-specific reconciliation and deduplication; no invented or replayed historical comment. Independent reviews, exact-head merge, approved task criteria, material semantic correction, dependencies and no replay/no rewind remain unchanged.

#### Scenario: A test-only candidate reaches intended RED

- GIVEN an independently approved slice with an incomplete target behavior and a qualified existing carrier
- WHEN Executor submits the normal authorized test-only manifest
- THEN Application can accept and materialize the exact bytes before CI PASS
- AND the saved Git revision is a durable checkpoint even before verification, with no task completion marker, mandatory progress comment, formal result or routing change
- AND native CI can establish static PASS and intended target RED at the actual test-only revision

#### Scenario: A corrected candidate resumes the same slice

- GIVEN a settled test-only write and its qualified exact intended RED
- WHEN a later fresh Dispatch reconstructs the current frontier
- THEN the same Action may continue the first incomplete slice
- AND a fresh minimal correction can reach native GREEN without replay or intermediate formal result

#### Scenario: Uncertain development effects retain ownership

- GIVEN an accepted request with uncertain write or unresolved native verdict
- WHEN Dispatch and Application reconstruct the current frontier
- THEN they preserve accepted intent and prevent competing writes and completion
- AND only the necessary existing proof or verification obligation may be satisfied under fresh authorization

#### Scenario: Exact verification is reacquired without physical replay

- GIVEN the exact current development or marker head is proven and complete native source/run/attempt/job evidence establishes no usable verdict or eligible active attempt
- WHEN the existing verification owner derives the required quality obligation
- THEN the same native Python Quality job can be called within a fresh source-bound dispatch run for that exact repository and head without a second asynchronous dispatch request
- AND no physical save, historical comment, formal result or routing is repeated
- AND incomplete inventory or unqualified target fails closed

#### Scenario: Exact settlement retains its own witness across legal descendants

- GIVEN I1 has immutable witness W1 with a qualified native RED and a later independently authorized I2 has W2 with exact GREEN
- AND the source evidence proves the later dispatch followed I1 settlement
- WHEN the physical proof now returns COMPLETE(T, W1) for I1 at T=W2
- THEN I1 is settled using W1 RED, not W2 GREEN
- AND I2 qualifies independently and the proven ordered prefix may leave current ownership reduction

#### Scenario: A later head cannot hide competing or unresolved acceptance

- GIVEN the same apparent route and T=W2 but W1 verdict is missing or the later dispatch did not follow qualified I1 settlement
- WHEN the shared owner reconstructs the accepted candidates
- THEN W2 PASS MUST NOT settle I1
- AND an unqualified, competing or replayed acceptance MUST NOT be excluded before reduction
- AND no competing physical write or completion is authorized

#### Scenario: A pending native call is not absent

- GIVEN the source-bound native caller or exact attempt/job is active or not fully observable
- WHEN a later dispatch observes no usable quality verdict
- THEN it only observes the outstanding exact obligation without a second call
- AND after the exact earlier attempt is terminal with complete evidence of skipped/not-invoked or no-verdict execution, a newly authorized caller can run the same read-only gate
- AND a qualified ordinary FAIL is not retried merely to obtain PASS

#### Scenario: Duplicate native verification is evidence not authority

- GIVEN push and pull-request quality runs or a caller-bound job target the same exact revision
- WHEN the verification owner qualifies the required gate
- THEN only source-, producer-, checkout-, run-, attempt- and step-qualified evidence can satisfy it
- AND equivalent verdicts grant no duplicate completion authority while contradictory or incomplete evidence cannot establish PASS

#### Scenario: Native GREEN replaces the overlay but not structural guards

- GIVEN current implementation H has qualified exact native GREEN and an otherwise lawful marker-only physical manifest
- WHEN fresh Application qualifies the marker write
- THEN an unavailable or failing hypothetical executable overlay cannot veto the exact native gate
- AND wrong task identity, stale preimage, unauthorized path, mixed manifest or absent H PASS prevents marker authority
- AND no publication intent is accepted before actual current H' passes its own required gates

#### Scenario: Settled marker failure permits correction without premature completion

- GIVEN the physical-only marker acceptance M has been proven complete but H' has a qualified ordinary FAIL
- WHEN the current frontier is freshly reconstructed
- THEN M is settled with no publication obligation and the checked-but-undelivered slice remains current, including the last slice
- AND a fresh authorized physical correction D can reach exact T PASS without reverting markers or replaying M
- AND only then a fresh publication-only acceptance P owns one formal result at T, with no second marker write or separate checkpoint effect
- AND only after observing that publication may the next slice or existing final review successor begin
- AND missing or conflicting physical or CI evidence does not grant competing authority

#### Scenario: Development cannot manufacture completion

- GIVEN a code/test save requests a completion marker, formal result, routing or another disallowed effect, or its required exact verification is not PASS
- WHEN Application qualifies the intended consequence
- THEN it cannot accept those effects as development-only or claim verified completion without the required evidence
- AND historical saved work and independent review gates are preserved

#### Scenario: One formal delivery follows multiple saved development revisions

- GIVEN several settled development commits, verified task criteria and a separately settled marker-only write whose exact current required gates pass
- WHEN a fresh Application qualifies the publication-only consequence
- THEN it accepts and persists one effective formal result and derives the existing successor without requiring a checkpoint comment
- AND a later wake neither replays those commits nor bypasses required review

#### Scenario: Qualified prior delivery and uncertain publication are not marker preparation

- GIVEN a checked slice with a qualified formal completion or an accepted publication with unknown or partial effects
- WHEN the current logical slice is reconstructed
- THEN a qualified delivered slice remains delivered and an unresolved publication retains its original correlation and effect protection
- AND neither is treated as a new physical-only marker candidate or permits a second publisher

#### Scenario: Unstarted publication invalidated by ordinary mechanical failure

- GIVEN a publication-only acceptance at exact PASS has no publication effects attempted, proven by complete terminal source evidence, and its gate now has qualified ordinary FAIL
- WHEN fresh qualification proves no live, unknown or competing effect
- THEN the original immutable acceptance grants no new publication authority and normal correction may continue the same logical slice
- AND a later exact PASS must independently authorize publication
- AND an unknown or partially written publication cannot use this path

#### Scenario: A prior saved or verified scope can be corrected

- GIVEN an authorized saved or previously verified implementation scope and a current qualified correction obligation for that scope
- WHEN Executor supplies fresh evidence at the same exact head or an authorized correction at a new head
- THEN valid historical save, validation and formal completion evidence remains intact
- AND current affected criteria and gates are qualified independently without clearing old markers, replaying effects or requiring a new checkpoint comment
- AND the existing review and formal consequence owner alone determines current delivery

#### Scenario: Correction scope is independent of finding prose

- GIVEN two previously delivered slices and a current exact accepted implementation finding with structured evidence uniquely identifying the earlier affected task scope
- WHEN Application and fresh Dispatch reconstruct an authorized same-head supplementary verification or a new-head content correction using equivalent human-readable explanations in different languages or containing incidental numeric references
- THEN the same earlier scope is derived from qualified task identities and prior delivery evidence
- AND later markers and historical effects remain intact and only the new qualified formal consequence can be delivered after current exact gates

#### Scenario: Missing or incompatible correction scope cannot authorize delivery

- GIVEN a new native finding whose structured correction evidence is missing, malformed, duplicated within the payload, incompatible with the approved task plan, not uniquely mappable by task identity, or not bound to the exact reviewed revision
- WHEN the existing owner qualifies the finding before acceptance, including when the task plan has only one slice
- THEN it MUST NOT accept the invalid finding ingress, derive scope from free text, choose a default slice, grant a new publication or treat the finding as resolved
- AND review-implementation remains current for a fresh qualified result, without replay of an accepted result
- AND independently qualified historical effects retain their original reconciliation semantics

#### Scenario: One review identifies multiple valid correction scopes

- GIVEN qualified prior deliveries for S1 and S2 and a current accepted exact-R finding result retaining all substantive findings with structured affected task identities uniquely mapping to both groups
- WHEN the existing Application authorizes a bounded S1 repair or evidence-only disposition and the exact applicable gates and criteria are satisfied
- THEN its publication-only MORE_IMPLEMENTATION_REQUIRED is bound to that finding occurrence and S1, and fresh Dispatch continues S2 from the same immutable finding evidence and qualified S1 result
- AND an interrupted or partially published S1 result retains its original owner until settled, without skipping S1 or granting a competing publisher
- AND S2 can deliver at the same qualified head or a later authorized head, preserving prior markers and all findings
- AND READY is rejected while S2 or invalidated affected verification remains outstanding, and is eligible after all scoped dispositions and current exact gates are qualified
- AND a final independent implementation review adjudicates every original finding at the actual corrected head, without replay, task reset or intermediate review

#### Scenario: A qualified historical finding can receive source-bound scope clarification

- GIVEN a qualified historical accepted implementation finding on the same carrier and approved plan whose structured scope is unavailable but original review evidence is intact
- WHEN Executor cannot derive a qualified scope and uses SPEC_BLOCKER, and Lead independently establishes all affected approved identities from the original source and returns resolve-question / READY with exact source-bound clarification without changing approved meaning
- THEN Application qualifies the clarification and the existing return to implement-change; fresh Dispatch derives the affected scopes from the original finding and that qualified clarification, not from a manufactured review or edited acceptance
- AND ambiguity that cannot be resolved within existing authority, missing source evidence, a stale or different carrier/plan or unresolved competing effects does not authorize this path
- AND material semantic change still uses existing independent OpenSpec review; original historical effects retain their original reconciliation semantics

#### Scenario: Exact Test First save does not integrate an unrelated conflict

- GIVEN one approved test-only Effect on a unique existing implementation PR with exact expected head and file preimages
- AND complete history proves default changes are disjoint from the manifest even though whole-tree integration would conflict outside it
- WHEN the existing owner reconstructs the save, the Carrier updates the ref, and the existing owner reads it back
- THEN exactly one non-force update preserves the expected head as its sole parent and changes only the manifest
- AND integration remains independently gated and native Quality runs against the actual saved revision

#### Scenario: Scope and path overlaps remain protected for a Test First save

- GIVEN a candidate has a requested-path conflict, stale carrier or preimage, unknown history, competing write, or unauthorized path or scope
- WHEN the existing owner evaluates the physical-only save
- THEN it makes no write and does not project the scope into a narrower authorized manifest
