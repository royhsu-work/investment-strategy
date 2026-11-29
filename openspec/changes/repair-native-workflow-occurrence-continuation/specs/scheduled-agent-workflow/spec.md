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
revision, result, and immutable worker intent.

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

The first-activation intermediate projection MAY omit the ordinary correlation and successor only for the one typed `READY_FOR_OPENSPEC_REVIEW` intent that actually materializes an immutable Change from `unset` through the existing first-carrier consequence. The existing application owner SHALL use the same activation eligibility decision for projection, materialization and qualification. Every other legal pre-activation typed result SHALL publish the ordinary exact request-bound correlation, model-derived successor (including terminal where applicable), and qualified postconditions; a source tuple containing `propose-change` and `unset` alone MUST NOT select the activation exception.

The existing formal qualification owner SHALL distinguish a new authorized occurrence, a consumed/settled historical occurrence, and a still-owned incomplete accepted effect using the exact accepted request/intent, qualified formal predecessor and causally ordered lifecycle/effect observations. Dispatch and Phase A SHALL consume the same qualification and ownership decision. For a historical pre-activation nonmaterializing result emitted by the former incomplete projection, the owner MAY reconstruct its missing logical correlation and successor read-only only when the original immutable request identity/body digest, unique repository-owned accepted typed intent, source/result/revision/provenance, compatible historical transition semantics, actual qualified lifecycle postcondition and causal interval independently establish exactly one binding without contradictory or competing observations. Existing evidence and known historical formats SHALL be preserved; no synthetic comment, rewrite, reopening, weakening of ordinary parser acceptance, or universal requirement to manufacture an unavailable historical artifact is permitted. Missing, ambiguous or contradictory necessary observations SHALL fail closed. A consumed earlier occurrence MUST NOT become a recovery candidate merely because the current Issue/Change/Action equals its source, its run once uploaded recovery evidence, or the current formal frontier is invalid. Only the independently qualified incomplete current accepted intent MAY own reconciliation under the existing recovery contract; no new occurrence may replay its effects. Historical settled prefixes and physical saves retain their existing distinct qualification, including applicable W/T revision gates.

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

The accepted authorization revision `A`, declared carrier base `B`, actual prospective mutation parent/preimage `P`, and fresh default-branch revision `D` SHALL be qualified as separate identities and MAY differ. `A` records immutable accepted authorization; `B` is the declared carrier graph anchor; `P` is the actual tree a missing write would extend, including parent zero for an existing-carrier correction/reconciliation; `D` supplies fresh governance and authorization. Before each missing mutation, `expected_sha` SHALL match the requested path in actual prospective parent `P`, not merely in `A`, `B`, or `D`. A reconciliation with parents `[P, D]` and a declared base `B != P` SHALL retain that preimage guard, complete graph/compare/overlap checks, and unrelated-content preservation. A mutation preimage SHALL remain a stale-write authorization guard and MUST NOT be required to remain current as durable completion evidence after the accepted desired consequence is proven at `W`. Lineage SHALL qualify these separate revisions, witness/current target, PR base/head/merge ancestry, and application-built reconciliation lineage from complete actual Git evidence. Non-conflict SHALL reject duplicate or ambiguous carriers, wrong PR/ref/blob, requested-path overlap, broken or incomplete ancestry/compare evidence, unrelated overwritten content, and contradictory repository observations.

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

- GIVEN the candidate evidence has a wrong blob, wrong PR/ref, duplicate or ambiguous carrier, requested-path overlap, broken ancestry, incomplete compare evidence, unrelated overwritten content, or another contradiction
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
- AND `A` or `B` differs from `P`, as in the existing #353 correction or a reconciliation with parents `[P, D]`
- WHEN the application plans a genuinely missing materialization write under fresh current authorization
- THEN each `expected_sha` must match the requested path in `P`, with complete lineage, overlap, cardinality, and unrelated-content guards
- AND a preimage that matches only `A`, `B`, or `D` but differs in `P` rejects the write
- AND after accepted desired content is proven at a qualified witness, the obsolete preimage need not remain current

#### Scenario: Ordinary unset Propose result is a complete formal consequence

- GIVEN a fresh authorized unset Propose has a legal nonmaterializing typed result
- WHEN the real Application publishes the result and observes its effects
- THEN the record has the ordinary exact application correlation and unique model-derived consequence
- AND a fresh Dispatch can reconstruct the actual next occurrence or terminal state without mistaking the result for first activation

#### Scenario: Actual first activation remains separately qualified

- GIVEN a fresh authorized unset Propose requests the exact lawful first materialization and returns READY_FOR_OPENSPEC_REVIEW
- WHEN Application qualifies the intermediate projection, materializes the Change and observes the final exact result
- THEN the immutable Change and complete review-ready consequence are qualified through the existing first-activation path
- AND a ready result without the necessary materialization, a conflicting manifest, or a non-ready result requesting first activation cannot invoke the exception

#### Scenario: Completed historical ABA does not become recovery

- GIVEN an exact accepted Explore consequence led to Propose, and an exact accepted historical nonmaterializing Propose result omitted the two projection fields but its source intent and actual return to Explore are uniquely and causally proven
- WHEN fresh Dispatch and Phase A reconstruct the current occurrence
- THEN the formal qualification owner reconstructs the historical binding read-only
- AND identifies the current fresh Explore rather than the consumed previous Explore or its noneligible recovery artifact
- AND leaves all historical evidence unchanged

#### Scenario: Incomplete or conflicting historical return fails closed

- GIVEN a historical result missing projection fields has an ambiguous request, conflicting acceptance, missing required provenance, invalid result, incomplete causal interval, or contradictory postcondition
- WHEN the existing owner attempts to reconstruct its binding
- THEN no guessed binding, semantic authorization, or old-plan replay occurs
- AND only a separately qualified genuinely incomplete current accepted intent may reconcile its own missing effects

#### Scenario: Fresh redelivery preserves settled work

- GIVEN an independently accepted finding or other legal return has established a fresh occurrence on the same Change
- WHEN the mapped Role supplies qualified supplementary evidence at the unchanged head or authorized correction at the new head of the existing carrier, and Application observes the required consequence
- THEN fresh Dispatch recognizes the repository-derived successor
- AND preserves the original checkpoint, historical accepted effect, independent review, task/occurrence, current exact gate and no-replay protections
- AND does not substitute an unrelated slice, revision, carrier, or historical accepted request.

### Requirement: Explore dispositions are structured bounded results with repository-derived effects

`Lead / explore-change` SHALL return exactly one structured bounded disposition from `PROPOSAL_READY`, `RESEARCH_REQUIRED`, `HUMAN_DECISION_REQUIRED`, `NO_CHANGE_REQUIRED`, `NO_GO`, or `BLOCKED`. Lead remains responsible for the semantic judgment. `PROPOSAL_READY` is valid only when the material evidence traceability contract above is satisfied. Narrative result content MAY remain durable audit/traceability evidence, including material source/evidence references, but repository application MUST consume the bounded disposition directly and MUST NOT re-extract machine control state from free-form Markdown, Issue comments, or another model call.

After fresh source-action reauthorization, repository-owned application SHALL derive the legal Explore effect from source `Lead / explore-change` plus the bounded result: `PROPOSAL_READY` derives same-Issue `Lead / propose-change` with `Change: unset`; `HUMAN_DECISION_REQUIRED` retains Explore and uses the existing Human escalation path; `NO_CHANGE_REQUIRED` and `NO_GO` derive the existing pre-Change terminal research close/routing-retirement behavior.

The existing `RESEARCH_REQUIRED` and `BLOCKED` Explore results retain Explore ownership; pre-activation Propose `BLOCKED` retains Propose, `RESEARCH_REQUIRED` returns to Explore, `NO_GO` uses pre-Change terminal treatment, and `HUMAN_DECISION_REQUIRED` returns to the existing Explore Human escalation boundary with Change unset. Application and the executable model SHALL agree on these consequences. Neither pre-activation Human escalation nor terminal research creates a Change merely to satisfy routing. The formal Human escalation path remains distinct.

The worker MUST NOT independently choose an arbitrary successor routing tuple for Explore. Inconsistent/additional worker routing requests SHALL be rejected. Legal successor validation still consumes current default-branch `agents/workflow.md`. The same repository-owned application principle SHALL apply to the bounded pre-activation Propose correction defined by this Change: when the authorized Propose result means additional bounded research is required, application derives only the same-Issue `Lead / explore-change + Change: unset` correction and MUST NOT accept an arbitrary worker-chosen successor. These bounded mappings MUST NOT become a second workflow DAG, generic workflow engine, OpenAI/model-call classifier, hidden result state, or generalized result-derived mechanism for unrelated actions.

#### Scenario: Structured proposal-ready result derives Propose routing

- GIVEN current machine dispatch authorizes `Lead / explore-change` for Issue N
- AND Lead returns valid evidence-backed structured `PROPOSAL_READY`
- AND application freshly reauthorizes the same source action
- WHEN the Explore effect is applied
- THEN application derives same-Issue `Lead / propose-change`
- AND `Change:` remains unset
- AND fresh redispatch consumes the new current routing directly

#### Scenario: Conflicting worker-chosen successor cannot override result

- GIVEN current machine dispatch authorizes `Lead / explore-change`
- AND the worker returns structured `PROPOSAL_READY`
- BUT also requests an inconsistent successor
- WHEN application validates effects
- THEN the worker-chosen successor is rejected
- AND only the result-derived legal Explore effect may be applied

#### Scenario: Propose correction cannot choose an arbitrary successor

- GIVEN current machine dispatch authorizes pre-activation `Lead / propose-change` for Issue N
- AND Propose validly concludes that additional bounded research is required under the same-Issue correction contract
- AND application freshly reauthorizes that same source action
- WHEN the correction effect is applied
- THEN application derives only same-Issue `Lead / explore-change + Change: unset`
- AND a worker-supplied different Issue or successor action is rejected
- AND the original Issue/queue identity is preserved

#### Scenario: Human-decision result retains Explore ownership

- GIVEN current machine dispatch authorizes `Lead / explore-change`
- AND Lead returns structured `HUMAN_DECISION_REQUIRED`
- WHEN application consumes the result
- THEN routing remains `Lead / explore-change`
- AND the existing provenance-bound Human escalation/response contract remains authoritative

#### Scenario: Terminal research results derive terminal effects

- GIVEN current machine dispatch authorizes `Lead / explore-change`
- AND Lead returns structured `NO_CHANGE_REQUIRED` or `NO_GO`
- WHEN application consumes the result
- THEN it derives existing legal pre-Change terminal research close/routing retirement
- AND no fake Change identity is created

#### Scenario: Narrative Markdown cannot redefine the bounded result

- GIVEN the structured worker disposition is one legal Explore result
- AND narrative content contains another `Workflow:`, `Action:`, or `Result:`-looking field
- WHEN application determines the workflow effect
- THEN it uses only the validated structured disposition
- AND it does not parse narrative Markdown to reconstruct machine control state

#### Scenario: Pre-activation Propose asks for a reserved decision without activation

- GIVEN the current admitted unset Propose cannot resolve a genuinely Human-reserved decision
- WHEN Application consumes its legal HUMAN_DECISION_REQUIRED result
- THEN the same Issue returns to the existing Explore Human escalation boundary with Change unset
- AND the existing provenance-bound Human decision requirement remains in force
- AND fresh Dispatch derives any applicable unanswered-question wait only after the exact Lead-owned decision-ready escalation consequence qualifies under the unanswered Human escalation requirement, rather than routing to an illegal formal resolve action or manufacturing a Change.
- AND if further Lead investigation is needed to make the question decision-ready, the existing research-required path remains available rather than treating an unresolved handoff as a delivered escalation.

### Requirement: The executable model derives transitions and successors

The default-branch executable workflow model SHALL own ACTION_ROLE, the finite Action vocabulary, legal TRANSITIONS, role_for(action), next_action(current_action, typed_result), and select_work(authoritative_observations). A worker MAY return only a bounded typed result/evidence envelope. The worker MUST NOT choose an arbitrary Issue, Role, Action, successor, target, retry, or success meaning.

next_action SHALL derive at most one legal successor or terminal state from the current Action and typed result. The application SHALL fresh-reauthorize the source Action, derive the successor from the current state, apply exact necessary effects, and fresh-observe postconditions before treating the successor as current. There is no second production DAG, generic orchestration framework, or recovery state machine.

The executable owner SHALL derive successors that are legal for the applicable Change lifecycle. Existing unset Explore and Propose Human-decision results use the pre-activation Explore escalation contract, and an existing formal resolve-question result requiring further research retains formal resolve-question rather than routing an immutable Change to pre-activation Explore. These corrections SHALL preserve the current result vocabulary, Human decision boundary, and single Action selection owner; all consumers and generated workflow projection SHALL agree.

For the bounded lifecycle-correction path, `finalize-change` MAY return `SPEC_BLOCKER` only when fresh evidence proves a material specification, canonicalization, or lifecycle-contract defect outside finalize-change's action-local authority; that result SHALL derive `Lead / resolve-question`. Progressing external work, a known semantic-neutral mechanical recovery, a genuine Human-reserved decision, or ambiguous evidence SHALL continue through their existing action-local or fail-closed handling and MUST NOT be relabeled as this correction edge. `RECOVERY_DECISION_REQUIRED`, when used as a diagnostic classification, SHALL NOT become a durable workflow state or replace ownership routing.

`resolve-question` MAY return exactly one additional bounded result, `LIFECYCLE_READY`, only when no material semantic OpenSpec revision remains, the already-merged implementation remains valid, and the post-merge lifecycle is again the legal consumer; that result SHALL derive `Lead / finalize-change`. A material OpenSpec correction SHALL continue to return `READY_FOR_OPENSPEC_REVIEW` and derive `Reviewer / review-openspec`, while an implementation-ready resolution SHALL continue to return `READY` and derive `Executor / implement-change`.

#### Scenario: Result derives a unique successor

- GIVEN implement-change returns a valid SPEC_BLOCKER
- WHEN application evaluates the typed result against the current Action
- THEN it derives resolve-question
- AND the worker cannot substitute another Lead Action or Issue

#### Scenario: Stale result is rejected

- GIVEN an Action result was produced from a stale Issue, Change, PR head, or default-branch revision
- WHEN application fresh-reauthorizes the effect
- THEN it fails closed
- AND it does not apply a guessed successor or replay completed work

#### Scenario: Material finalize defect routes to the existing question owner

- GIVEN Lead owns `finalize-change`
- AND fresh lifecycle evidence proves a material specification, canonicalization, or lifecycle-contract defect outside finalize-change's authority
- AND the evidence does not describe merely progressing external work or a known semantic-neutral mechanical recovery
- WHEN Lead returns `SPEC_BLOCKER`
- THEN application derives `resolve-question`
- AND it does not retain finalize-change merely as `RECOVERY_DECISION_REQUIRED`
- AND it does not blindly replay the same failing mutation

#### Scenario: Mechanical recovery remains action-local

- GIVEN Lead owns `finalize-change`
- AND fresh evidence proves a known semantic-neutral repository-defined mechanical recovery with satisfied preconditions
- WHEN Lead evaluates the recovery
- THEN the recovery remains within the existing finalize-change procedure
- AND Lead does not use `SPEC_BLOCKER` to manufacture a specification-question handoff

#### Scenario: Lifecycle-ready resolution returns to finalization

- GIVEN Lead owns `resolve-question` for an active immutable Change
- AND no material semantic OpenSpec revision remains
- AND the already-merged implementation remains valid
- AND the post-merge lifecycle is again the legal consumer
- WHEN Lead returns `LIFECYCLE_READY`
- THEN application derives `finalize-change`
- AND the successor waits for a later fresh wake

#### Scenario: Material correction still requires independent review

- GIVEN Lead owns `resolve-question`
- AND resolving the question materially changes OpenSpec meaning or representation
- WHEN Lead returns `READY_FOR_OPENSPEC_REVIEW`
- THEN application derives `review-openspec`
- AND a fresh independent exact-revision Reviewer gate remains required before later consumption

#### Scenario: Implementation-ready resolution remains unchanged

- GIVEN Lead owns `resolve-question`
- AND the approved implementation may resume without a material OpenSpec revision
- WHEN Lead returns `READY`
- THEN application derives `implement-change`
- AND the new lifecycle-return result is not substituted

#### Scenario: Further research on a formal Change does not rewind its lifecycle

- GIVEN a formal Change is routed to resolve-question and additional investigation is required within its approved envelope
- WHEN the existing RESEARCH_REQUIRED result is applied
- THEN the same Change retains the formal question Action
- AND a later fresh occurrence is eligible only under the existing qualification contract
- AND pre-activation Explore and Change reset are not used.

### Requirement: Unanswered Human escalation is a derived wait without repeated semantic ingress

A later Scheduled Task wake SHALL derive unanswered-question waiting at the existing `Lead / resolve-question` or pre-activation `Lead / explore-change` boundary only from the current, qualified, completed Lead-owned `HUMAN_DECISION_REQUIRED` escalation consequence, under the existing decision-ready and Lead-only Human-delivery requirements. The original accepted typed result, source Lead Action, exact formal consequence, derived current route and settled effects MUST bind to the same question occurrence. Lead's existing semantic responsibility for decision-ready options, impact, risks/trade-offs and recommendation is unchanged; the machine SHALL consume the qualified typed consequence rather than reclassifying narrative prose, requiring an external notification receipt or adding a new approval. An internal Reviewer or Executor Human-required handoff to Lead is not that escalation and MUST NOT suppress the first legal Lead resolution. A Lead who still requires research to prepare a decision SHALL use the existing appropriate research path. A qualified Lead Explore or Propose escalation with `Change: unset` may own the current Explore frontier, but successor equality, a result name, incomplete or conflicting evidence, or an ordinary blocked result alone MUST NOT qualify a wait. Existing fail-closed authority/reconciliation rules still apply; failure to prove a wait is not permission to bypass them.

If the established Lead question has no newer qualifying Human decision and no material change to its authoritative evidence, the wake SHALL emit no new semantic `EFFECT_REQUEST`, formal result, routing mutation, retry record, cursor, lease, mailbox, or persisted waiting state. The exact qualified routing effects belonging to that already completed question (including the lawful Propose-to-Explore return) are not themselves new material evidence. Unrelated, unqualified or conflicting observations MUST NOT be ignored to manufacture an unchanged frontier.

The derived wait SHALL be invalidated by a newer qualifying Human decision or materially changed authoritative evidence. After invalidation, ordinary fresh dispatch and the mapped semantic Action SHALL resume. The repository MUST NOT generalize this rule into a cache of arbitrary `BLOCKED` outcomes or suppress evidence changes merely because Issue/Action identity is unchanged.

#### Scenario: Unchanged unanswered Human question is repository-silent

- GIVEN the qualified current frontier is a completed decision-ready Lead `resolve-question` escalation whose repository-derived successor remains `Lead / resolve-question`
- AND no newer qualifying Human decision exists
- AND the authoritative evidence relevant to the question is materially unchanged
- WHEN a later Scheduled Task wake reconstructs the same current frontier
- THEN it does not invoke the semantic `resolve-question` worker again
- AND it emits no new `EFFECT_REQUEST`, formal result, routing mutation, or persisted wait/retry state

#### Scenario: New Human or material evidence resumes execution

- GIVEN a prior wake was suppressed as an unchanged unanswered Human question
- AND a newer qualifying Human decision or materially changed authoritative evidence is now present
- WHEN the next Scheduled Task wake reconstructs current state
- THEN the derived wait no longer applies
- AND ordinary fresh dispatch may invoke the mapped `Lead / resolve-question` Action

#### Scenario: Unchanged pre-activation Human question is a derived wait

- GIVEN a uniquely qualified completed decision-ready Lead unset Explore or Propose HUMAN_DECISION_REQUIRED consequence owns the current Explore frontier
- AND its own derived routing effects are proven settled
- AND there is no newer qualifying Human decision or material evidence change
- WHEN a later fresh Dispatch reconstructs that frontier
- THEN it derives the existing unanswered-question wait without new semantic ingress, Change creation, or persisted wait state
- AND a qualifying decision or materially changed evidence reopens ordinary fresh dispatch under the existing Human authority contract.

#### Scenario: First Lead resolution is not suppressed by a non-Lead handoff

- GIVEN an independently qualified Reviewer or Executor HUMAN_DECISION_REQUIRED result derives the first Lead resolve-question Action for the same immutable Change
- AND Lead has not yet delivered a qualified decision-ready escalation for this occurrence
- WHEN a later fresh Dispatch reconstructs the handoff
- THEN the derived unanswered-question wait does not suppress the eligible Lead Action
- AND Lead resolves within existing authority or delivers the existing decision-ready escalation when genuine Human authority is required
- AND only a later qualified completed Lead escalation can establish the existing wait.

#### Scenario: Incomplete or competing escalation cannot establish waiting

- GIVEN an apparent Human-required result lacks a unique qualified accepted Lead source, completed formal consequence or settled current postconditions, or is superseded by materially changed evidence
- WHEN Dispatch and the existing application qualification owner reconstruct current evidence
- THEN they do not derive the unanswered-question wait merely from result or routing equality
- AND existing fresh authorization and accepted-effect reconciliation or fail-closed handling remain authoritative
- AND a valid newer qualifying Human decision or materially changed evidence permits ordinary fresh selection, without any external receipt or new wait state.
