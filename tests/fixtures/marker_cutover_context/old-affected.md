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

### Requirement: Accepted-application rejection recovery is exact and evidence-deduplicated

Accepted intent `I`, materialization/effect plan `P`, optional externally executable CarrierPlan `C` (which may be absent), and execution attempt `R` SHALL remain distinct. A failed effect SHALL NOT rewrite or replace `I`. Before an effect-precondition rejection is reduced to a generic batch outcome, the existing application/evidence owner SHALL preserve the exact failed effect and ordinal, operation/target, expected and observed preimage, guard reason, canonical completion proof, effects already proven complete, mutation status (`complete`, `not-complete`, or `unknown`), and unfinished boundary. Evidence SHALL bind the immutable accepted-decision digest and exact request/run/attempt/artifact and any plan ids that exist, and SHALL explicitly represent an absent CarrierPlan rather than guessing one. It SHALL not contain credentials or fabricate unobserved platform errors.

Before any later write, recovery SHALL use current repository truth and fresh authorization. Unknown or lost write outcomes SHALL be reconciled read-only first. A complete canonical proof SHALL skip duplicate mutation. A stale/expired `P` or existing `C` MAY receive a `PLAN_SUPERSEDED` disposition only after its invalidation and already-completed effects are proven; this ends that plan's execution authority without changing `I`. A replacement `P` or `C` MAY be created only when the same accepted intent remains current and the canonical proof plus exact current preimages, lineage, authorization, and non-conflict checks prove the operation remains safe. Same-path overlap or an unresolvable expected/observed preimage conflict SHALL remain fail-closed with its exact blocker and the existing governed correction path; no automatic overwrite, force update, semantic replay, or guessed payload is allowed.

For an already accepted Lead artifact save on its existing PR, an actual change to the observed PR-base precondition from a proven disjoint default-branch advance MAY qualify that same immutable accepted effect for the existing supersession continuation. The existing owner SHALL qualify the exact old Plan and unique accepted/attempt lineage, prove its invalidation and the completed-effect frontier with read-only canonical evidence, and rule out unresolved or competing authority. A still-matching plan, an unknown effect, or a transport or Plan-ID change alone is not supersession. A complete exact effect SHALL be reconciled without a new plan or write. Only a known missing exact effect SHALL qualify the same-ACCEPT continuation, and Application SHALL independently requalify current authority and exact materialization preconditions before reconstructing only that effect through the existing Plan and non-force Carrier path. A new plan SHALL NOT change the accepted scope, replay its semantic Worker, introduce another ACCEPT, or perform a second effective write. Exact postcondition readback remains required.

A `run_attempt > 1` value alone SHALL neither permanently block a safe continuation nor authorize rerunning its completed run/job. A continuation SHALL use the existing `APPLICATION_CONTINUATION` path and create a fresh run only after unique intent/current predecessor, current Issue/Change/Role/Action, exact evidence chain, fresh authorization, and a new qualified failure-evidence transition is proven. No new Action, ResultKind, retry registry, counter, queue, cursor, lease, or progress database is introduced.

The existing `APPLICATION_CONTINUATION` correlation SHALL be extended to bind the accepted-decision digest, one exact predecessor run/job/attempt and artifact id/digest, the structured rejection-evidence digest, and a stable causal-episode fingerprint. The per-transition correlation SHALL be deterministic from qualified evidence, not an arbitrary nonce; identical evidence SHALL map to the same correlation and at most one next continuation/run. Each new run SHALL have exactly one evidence-linked predecessor in one linear chain. Duplicate, branching, missing, or ambiguous continuation/run/artifact links SHALL fail closed **for continuation or replay of that physical operation**. The stable episode fingerprint, which excludes run id, plan id, nonce, and date, SHALL preserve causal identity across distinct transition correlations without imposing a numeric attempt cap. Historical intent-only continuation comments do not qualify as new failure evidence. When a legacy attempt has only generic or incomplete failure evidence and a fresh canonical/safety proof cannot uniquely recover the remaining work and evidence chain, the owner SHALL return a specific evidence-incomplete blocker without emitting an **old-plan continuation**. This historical blocker SHALL NOT alone prohibit an independently authorized prospective correction with sufficient current final-state and material safety evidence.

A substantive recovery transition SHALL be eligible without a fixed numerical attempt ceiling only when its failure-evidence digest is new within the same stable causal episode and its exact predecessor is unique. The recovery ordinal SHALL be derived from the complete artifact chain for audit and structural validation; it SHALL NOT be used as a retry budget. New run ids, plan ids, nonces, dates, or unrelated default-branch changes SHALL NOT qualify as new evidence. An unchanged explicit refusal or repeated evidence digest SHALL NOT be retried. Missing/ambiguous evidence or a failed evidence write SHALL produce a precise fail-closed blocker and reopening condition. Only a newly qualified evidence transition or a newly governed correction may reopen evaluation.

For the initial preconstruction exception of a qualified single Test First materialization Effect on the unique existing implementation PR, the existing Application owner MAY qualify the exact missing original write for the existing same-ACCEPT continuation only after independently proving: (1) the unchanged unique accepted decision, typed original Effect and ordinal, and one complete native predecessor chain and exact artifacts proving no external Carrier plan was ever issued for this Effect and no downstream or other pending or competing write authority exists; (2) source-qualified evidence that the physical write was never entered across that chain and all applicable write paths; (3) current canonical proof that the exact effect is missing, exact preimages and requested-path disjointness still hold, no unsettled or competing write exists, and the current Issue/Change/Role/Action and authority still qualify; and (4) a new material change to the exact causal precondition, proven from the historical boundary and now-available safe single-parent operation for the same facts. An exception originally recorded as UNKNOWN MAY supply lineage/operation evidence but MUST NOT be rewritten or itself be treated as authority, a completed effect, a never-entered witness or a safe causal transition. Error text, traceback, uncorroborated counters, an unrelated default change or a different run/Plan identity SHALL NOT qualify. Missing or contradictory proof SHALL stay fail-closed with an exact blocker; an exact already complete outcome SHALL use the existing read-only reconciliation without repeating the write.

Dispatch SHALL use the existing transport and complete anchored history to admit at most one continuation from this qualifying initial predecessor. The predecessor artifact digest and failure-evidence binding SHALL locate and verify that immutable predecessor, not identify a new causal transition. Qualification and deduplication SHALL depend on the typed causal guard, immutable accepted Effect and existing stable episode, not diagnostics or changing transport identifiers. No later exception can obtain a fresh admission under this initial-exception rule; existing typed continuation rules remain applicable to independently qualifying later evidence. Application SHALL independently requalify the exact evidence and fresh authority and reconstruct at most one new CarrierPlan for the unchanged missing Effect using the existing materialization path. The earlier absence of a CarrierPlan refers to the historical chain, not to the plan reconstructed by this continuation. The existing Carrier SHALL be the sole non-force carrier-ref writer and SHALL recheck current authority and preimages immediately before the update. Exact effect readback SHALL settle the save through the existing owner. An already completed or lost-response handoff SHALL be reconciled without a second effective write; only already-permitted bounded observation or continuation of a separate missing nonphysical consequence may follow. This path SHALL NOT rerun the original job, replay semantic work, create a second ACCEPT or new scope, create another branch, duplicate another effect, or treat the physical save as formal completion. Unchanged refusal, a consumed transition or an unresolved intervening attempt SHALL NOT start another run. Existing independently authorized prospective correction remains unchanged.

#### Scenario: Effect rejection preserves the exact failed guard

- GIVEN an accepted application has three proposed effects and the second effect's expected preimage does not match the fresh observed target
- WHEN the application rejects the effect batch
- THEN durable qualified evidence names that exact effect, expected and observed preimage, guard reason, completed-effect set, mutation status, and unfinished boundary
- AND the batch result is not reduced to `effect precondition rejected` alone

#### Scenario: Same-path default advance remains a precise blocker

- GIVEN an accepted plan is missing a desired materialization
- AND fresh default-branch history changed the same requested path after the plan base
- AND the canonical proof cannot prove the accepted desired consequence complete or safely project it
- WHEN recovery reconciles the rejected plan
- THEN it reports the exact path conflict and expected/observed preimage and performs no old-plan carrier or repository mutation
- AND `PLAN_SUPERSEDED` is recorded only if **both** the plan invalidation and sufficient completed-effect frontier have been proven, otherwise historical UNKNOWN remains unchanged
- AND a new prospective operation requires separately qualified governed Forward Correction with fresh authorization and preimage, not silent rebasing of the rejected plan

#### Scenario: Safe disjoint evolution permits a fresh plan

- GIVEN the accepted materialization is incomplete
- AND all intervening default-branch changes are proven disjoint from every requested path
- AND exact identity, content, lineage, current authorization, and prospective-parent preimages remain valid
- WHEN a fresh continuation reconstructs the necessary plan
- THEN it may create one new plan bound to the same immutable accepted intent and current proof
- AND it performs only the missing exact non-force operation
- AND it creates no duplicate, rewind, or semantic request

#### Scenario: Unknown write is reconciled before continuation

- GIVEN a connector may have applied an operation but its response or evidence write was lost
- WHEN a fresh recovery begins
- THEN it performs read-only reconciliation against the exact target and accepted intent first
- AND it does not issue another write until the outcome is proven incomplete and safe to continue
- AND ambiguous evidence returns a precise blocker

#### Scenario: Legacy generic rejection is not guessed into a recovery attempt

- GIVEN a historical accepted application has only a generic precondition-rejected result
- AND no exact failed effect, evidence chain, or remaining attempt history can be reconstructed
- WHEN the recovery owner evaluates the accepted intent
- THEN it performs only the fresh read-only proof required to determine whether the consequence is already complete
- AND if remaining work, a unique predecessor, and safe effect state are not provable, it returns an evidence-incomplete blocker
- AND it emits no new old-plan continuation and fabricates no guard reason
- AND that old-plan evidence gap does not independently prohibit a separately authorized safe prospective correction whose defined current postconditions and side-effect safety can be machine-verified

#### Scenario: New evidence continues after the former numeric threshold

- GIVEN one accepted intent has three substantive fresh recovery transitions for one unresolved causal episode
- AND a later run produces a new exact failure-evidence digest linked to the unique predecessor
- AND the current authorization and canonical proof still qualify the accepted intent and exact operation
- WHEN the recovery owner evaluates the new evidence
- THEN it may emit exactly one continuation for the new transition
- AND an unchanged refusal or repeated evidence digest still emits no continuation or mutation

#### Scenario: Transport identity alone never creates another attempt

- GIVEN one accepted intent has any number of substantive recovery transitions for one unresolved causal guard/path
- AND later wakes change only a transition correlation, request correlation, run id, plan id, or date without new qualified failure evidence or causal repair
- WHEN the recovery owner evaluates the intent
- THEN it emits no further continuation or mutation
- AND it preserves the exact blocker and reopening condition

#### Scenario: An unchanged refusal is not retried

- GIVEN the last qualified attempt was explicitly refused by the same unchanged guard
- AND no qualified causal repair or governed correction exists
- WHEN a later scheduled wake evaluates the accepted intent
- THEN it performs no application rerun or semantic replay
- AND it returns the existing evidence-bound fail-closed disposition

#### Scenario: Changed exact PR base admits only the same accepted missing effect

- GIVEN the unique qualified accepted Lead artifact save is still current on its existing PR, the actual PR base changed after a proved disjoint advance, the old exact Plan is invalid, and fresh canonical observations prove the effect is missing with no competing writer
- WHEN the existing Bridge and Application qualify the same ACCEPT and causal transition
- THEN the old Plan cannot write and only the existing continuation may replan the unchanged effect against exact fresh preimages
- AND the existing Carrier performs one non-force effective head update with exact readback and no replay or duplicate ACCEPT

#### Scenario: Already complete, unknown or competing outcomes never replan

- GIVEN the old Plan is invalid after a disjoint advance and read-only observation either proves the same exact effect complete or cannot resolve its outcome or competing authority
- WHEN the existing owner evaluates continuation
- THEN established completion is consumed without a new Plan or write, while ambiguous/stale or competing evidence remains fail closed and is not a new authorization

#### Scenario: Exact interrupted test save resumes once under the existing ACCEPT

- GIVEN the unique accepted test-only Effect has a terminal native predecessor and complete chain proving that no writer entered its physical mutation, no external Carrier plan for it was ever issued, and no downstream, pending or competing writer or authority exists
- AND the exact requested consequence is still missing, scope, authorization and preimages are current, and a qualified causal change now permits the same single-parent save
- WHEN the existing continuation path and Application independently qualify the evidence
- THEN one evidence-linked continuation can produce at most one new existing CarrierPlan, the existing Carrier alone performs the exact non-force update, and exact readback settles it
- AND the original ACCEPT, request and predecessor artifacts are unchanged, with no semantic replay or new formal consequence

#### Scenario: An exception envelope alone cannot open a missing test save

- GIVEN at least one blocker remains: a fresh UNKNOWN or CONTRADICTORY physical outcome; a proven INCOMPLETE outcome without independently proven complete never-entry, current authority/preimages or exact causal repair; a previously issued Carrier plan; a competing write; or an unchanged causal refusal
- WHEN the same accepted save is observed again, including after an unrelated default advance or a duplicate transition
- THEN this initial-exception rule emits no old-plan continuation or write; existing reconciliation and separately qualifying supersession or prospective correction retain their own rules
- AND a proven already complete original write is reconciled without a repeated physical mutation

#### Scenario: Diagnostics and revocation do not authorize another attempt

- GIVEN an apparently fresh exception changes only diagnostic or run identity within the same causal episode, or authority or a preimage changes after Dispatch qualification
- WHEN the existing owner evaluates admission or requalifies before the proposed write
- THEN diagnostics and run identity cannot create a new transition, and revoked or stale authority prevents the write
- AND an entered or unresolved write, including a lost response after Carrier handoff, is handled by existing read-only reconciliation rather than another CarrierPlan or effective write

### Requirement: Durable qualified carrier outcome gates continuation

The external Scheduled Task consumes only a repository-produced, schema-valid dispatch artifact. It does not invent a target, plan, operation, or successor. Before any connector write it fresh-reads the exact target and verifies the plan precondition; after a connector call or exception it fresh-reads and compares the exact expected postcondition.

An `APPLICATION_CARRIER_OUTCOME` comment is evidence only and SHALL use this exact ordered schema:

1. `APPLICATION_CARRIER_OUTCOME`
2. `Schema: application-carrier-outcome/v1`
3. `Repository`
4. `Issue`
5. `Request-Comment`
6. `Accepted-Decision-SHA256`
7. `Continuation-Correlation`
8. `Predecessor-Run-ID`
9. `Predecessor-Run-Attempt`
10. `Predecessor-Job-ID`
11. `Recovery-Artifact-ID`
12. `Recovery-Artifact-Digest`
13. `Failure-Evidence-SHA256`
14. `Recovery-Episode-SHA256`
15. `Carrier-Artifact-ID`
16. `Carrier-Artifact-Digest`
17. `Plan-ID`
18. `Operation`
19. `Outcome`
20. `Mutation-Status`
21. `Precondition`
22. `Observed-Precondition-JSON-B64`
23. `Postcondition`
24. `Unfinished-Boundary`
25. `Failure-Code`
26. `Failure-Summary`

The observed precondition is canonical JSON containing exactly the fields checked against the carrier plan, URL-safe base64 encoded without padding; use `none` only when the precondition was not observed or was unnecessary because the expected postcondition already held. The parser MUST decode and re-encode the value and require byte-for-byte equality with that canonical unpadded URL-safe encoding. Outcome is `COMPLETE|REFUSED|ERROR|UNKNOWN`; mutation status is `NO_WRITE|COMPLETED|UNKNOWN`; precondition is `MATCH|MISMATCH|UNKNOWN|NOT_REQUIRED`; postcondition is `COMPLETE|INCOMPLETE|UNKNOWN`. `COMPLETE` requires an exact complete postcondition and no failure. A mismatch/unknown precondition never authorizes a write. Failure summaries are one-line and redacted.

The bridge SHALL match every report field to the exact accepted intent, continuation, application recovery artifact, carrier artifact, Plan-ID and operation. For an existing Plan it releases one exact continuation only for one valid `COMPLETE` report whose observed precondition agrees with that plan. It then reauthorizes and rechecks canonical postconditions. Other report outcomes do not continue or retry the same plan. The bounded same-ACCEPT supersession continuation defined by accepted-application rejection recovery does not retry the old Plan. It may use an exact report only as evidence, and requires independently qualified invalidation, completed-effect and causal proof through the same existing continuation owner.

Before emitting another carrier handoff, the bridge SHALL inspect every earlier trusted `DISPATCH_REQUEST` comment on the runtime shard. A same-plan handoff without one exact durable outcome, an orphan request, an incomplete run, an ambiguous run, or an unreadable artifact fails closed. A later fail-closed dispatch cannot erase an older unresolved plan. The bridge never merges legacy application runs by shared accepted-decision hash or continuation correlation. The runtime shard is the issue from the current `DISPATCH_REQUEST` event. Evidence lookup SHALL paginate that issue's complete comment history without a `since` date or fixed recent-comment window; it SHALL use that complete history for continuation transports, carrier outcome reports, and prior dispatches. The repository-wide 30-day scan MAY remain for recent ingress discovery, but it is not an evidence-retention boundary. If the current request is absent from the complete shard history or any page cannot be read, the bridge SHALL fail closed.

For the bounded accepted Lead artifact-save recovery, the bridge SHALL retain that complete trusted request and native run/attempt discovery. Before artifact I/O the bridge MAY omit only an exact attempt whose inability to emit the same Plan is positively proven from its complete qualified identity and causal relation to the first possible emission of the exact Plan in its accepted lineage. Plan-ID alone does not bind ACCEPT. The accepted timestamp SHALL NOT be used alone when earlier equivalent Plan generation remains possible. Equal, late, active, rerun, incomplete, missing or unorderable evidence, or a potentially relevant unresolved same-plan handoff, SHALL remain in the existing scan unless proved non-emitting. Existing freshness and exact artifact/outcome checks remain in force at emission and actuation; unresolved relevant evidence still fails closed.

#### Scenario: One exact complete outcome resumes the application

- GIVEN one completed Application run produced an exact qualified carrier and continuation
- AND one valid outcome report matches the full request/run/artifact/plan/operation lineage
- AND the report proves the expected postcondition
- WHEN a fresh dispatcher evaluates the accepted intent
- THEN it emits only the exact repository-produced continuation once
- AND the next Application run fresh-reauthorizes and verifies canonical postconditions

#### Scenario: Duplicate carrier outcome reports remain ambiguous

- GIVEN two trusted outcome comments match the same exact Plan-ID and lineage, including byte-identical report bodies
- WHEN a fresh dispatcher evaluates the accepted intent
- THEN it emits no continuation
- AND it preserves the ambiguous carrier-outcome blocker

#### Scenario: Missing or failed carrier outcome does not replay or continue

- GIVEN any earlier dispatch artifact handed off the same Plan-ID
- AND its outcome report is absent, invalid, refused, error, unknown, or ambiguous
- WHEN a later dispatch evaluates the accepted intent
- THEN it emits no carrier write, retry, or continuation for that same Plan
- AND it preserves the precise blocker and emits no separate continuation unless all independent same-ACCEPT supersession predicates are proven
- AND an exact changed-PR-base `REFUSED` / `NO_WRITE` report can contribute evidence but cannot by itself authorize supersession; missing, invalid, error, unknown, ambiguous, or otherwise unproven outcome evidence stays fail closed

#### Scenario: Same-lineage plan conflicts cannot be hidden by a valid report

- GIVEN a complete outcome report and another trusted report with the same accepted-request/run/recovery/carrier lineage but a missing or different `Plan-ID`
- WHEN a fresh dispatcher evaluates the accepted intent
- THEN it blocks the contradictory lineage even if the valid report is present
- AND it ignores reports whose exact lineage belongs to another request or carrier artifact

#### Scenario: Runtime-shard evidence remains visible beyond thirty days

- GIVEN an earlier runtime-shard dispatch handed off a Plan-ID more than thirty days ago without one exact durable outcome
- AND newer dispatches produced no carrier plan
- WHEN a fresh dispatcher evaluates the accepted intent
- THEN it paginates the complete runtime-shard comment history without an age cutoff
- AND it fails closed on the old unresolved handoff without reissuing the carrier

#### Scenario: A later fail-closed request does not hide an earlier plan

- GIVEN an older dispatch artifact handed off a Plan-ID without a report
- AND one or more newer dispatch requests produced no carrier plan
- WHEN another fresh dispatch evaluates the accepted intent
- THEN it searches the complete earlier request chain
- AND it still fails closed on the older unreported Plan-ID

#### Scenario: A proven pre-emission attempt avoids only its artifact reads

- GIVEN complete trusted request/run inventory, an otherwise-qualified handoff, and an exact earlier attempt independently proven unable to have emitted the same Plan, even though its artifacts are unavailable
- WHEN Carrier history qualification projects eligible attempts
- THEN it retains complete inventory and does not list or download that attempt's artifacts
- AND that attempt's unavailable artifact does not block the otherwise-qualified handoff

#### Scenario: A late or partial rerun cannot be excluded using earlier timestamps

- GIVEN an earlier run began before the phase boundary but a late, active, partially observed or unorderable attempt can still carry retained output or a relevant unknown handoff
- WHEN Carrier history qualification evaluates that run
- THEN it retains the relevant attempt and outcome checks, and fails closed if an eligible or unresolved attempt has an unavailable required artifact or unresolved exact outcome

### Requirement: Entitled saves share exact Git proof without sharing effect authority

Existing Application, Materialization and Carrier owners SHALL share exact Git object, full-tree, lineage, expected-head non-force ref, effect readback and read-only unknown-effect reconciliation mechanics wherever an ordinary implementation, Test First, marker-only or authorized artifact save is already entitled to use them. Each effect SHALL retain its own action, owner, authority, Manifest, preimage, protection, effect-isolation, and review/validation policy. Ordinary disjoint saves retain their existing path. Test First SHALL preserve its test-only effect and existing outside-conflict no-import behavior; common proof does not confer permission to import default changes. Artifact saves SHALL NOT acquire authority to normalize, write, or import by analogy with ordinary saves.

For a fresh physical-only Executor save that marks already satisfied tasks on the unique existing implementation PR, Application SHALL require an authorized exact marker-only Manifest, prior implementation gates at live carrier head H, satisfied criteria of the same approved slice, and unambiguous ownership. Qualification of any historical physical-only acceptance SHALL use its original source-bound acceptance, owner and immutable witness W (including the applicable exact-W native verdict and causal order); neither the current gate at H nor a verdict at the resulting T replaces W. Application SHALL separately qualify current authority, latest eligible task scope, current H/default D, protected paths, exact preimages and absence of live, unknown or competing effects in existing Phase A.

When overlap outside that Manifest prevents the existing disjoint path, existing Materialization SHALL use the ordinary exact native Git integration proof, including exact no-tag fetches of the underlying objects, verified unique best merge base and complete conflict-free native tree. It SHALL construct N with ordered parents [H, D] and that complete tree, and T with sole parent N. Every requested entry (path, type, mode and blob) MUST have the same exact preimage at H and N. The complete N→T effect MUST consist only of the authorized monotonic checkbox changes in the active Change's tasks file, preserving mode and normative text. All imported `.github/workflows/` changes and non-entitled protected imports or overlap MUST be denied before any write, under the existing protected-path policies; only entitled default integration may otherwise change H→N. Apply these controls to fresh qualification and the proof of any reconciled effect. No force, preimage rebinding, separate N ref, pre-ACCEPT candidate execution, mixed effects or new gate is permitted. Existing Carrier alone MAY move the ref once, expected H→T, after fresh qualification and ACCEPT; Application SHALL verify the actual ref, PR head, lineage and complete tree and reconcile a possible unknown write read-only without replay.

For this marker write alone, this requirement takes narrow precedence over the applicability rule in “Mechanical OpenSpec validation and semantic OpenSpec review have separate invalidation boundaries”: the original exact independent semantic PASS at S against historical default A MAY establish **only the already approved task scope and criteria** when native current default D has actually deployed this precisely identified additive marker requirement and its complete scenarios, and the sole new governed semantic delta from A to D is that rule. “Sole” concerns governed meaning, not the repository path list: the independently reviewed release may include implementing code and tests. The original PASS remains at S and does not approve the additive rule, D, N, T, or any changed meaning. There is no general canonical-equality bypass and no wider substitution for semantic review, native validation or fresh authority.

Under already-deployed release governance, before publishing this material amendment the existing publisher MUST verify the current directly authenticated and separate exact Owner release authority, independent exact semantic and implementation reviews, and qualified native CI, bound as applicable to the repository, exact PR, head, observed base, intended integration tree, native workflow, actual checkout, run, job and attempt. After publication the publisher MUST read back the actual merge and resulting default revision and complete tree, verify them against the qualified release, and retain the attributable exact evidence in the existing durable release audit. Candidate rules MUST NOT govern their own release. This is the publisher's responsibility, not a new approval token, Runtime state or per-marker approval; Application does not requalify that non-routed publication evidence for each marker.

Application MUST verify, for this limited reuse, (1) the original independent attributed PASS and its exact semantic target S, source/correlation, historical default commit A and its complete tree; (2) D as the repository's actually observed current default commit and complete tree by native default-ref readback, with complete Git ancestry proof that A is an ancestor of D; (3) a mechanical comparison of the complete prior canonical Purpose, normative Requirement and scenario bodies from A to D, preserving each, and matching the sole added Requirement and its full scenarios at D to the known complete body of this additive marker rule as natively released on the default branch, with all other applicable governed artifacts and all relevant protected workflow and authority definitions unchanged; and (4) the same attributed Issue and owner, Change, approved slice, scope and criteria, proposal/design/delta/traceability and normative task bodies at S, H and projected N, unchanged dependencies and task impact, and exact authorized archive projection preserving the rule and all other canonical bodies. Compare complete authoritative artifacts, not headings, path lists, clean merges, version labels, partial diffs or asserted semantic equality. A candidate, trial, cached default observation or candidate-defined substitute MUST NOT establish deployment or authorize the marker. Separately qualify exact live H native gates, exact native N preimages and fresh authority for the actual mutation under the existing gates. If any required evidence is missing, ambiguous, conflicting or altered, or any other applicable normative change cannot be proved covered, do not write the marker, request speculative review of an unqualified or diverged H, or move H to acquire that review.

Actual T MUST earn its own exact native Quality and strict OpenSpec gates. Before formal publication, if integration materially changes applicable governed meaning relied on for delivery and no applicable PASS covers that meaning (including an actually relied-on new substantive rule), use the existing `files:[]` Lead validation-only path at actual T followed by fresh independent exact `review-openspec` at T against actual D, using the existing qualified validation target. A checkbox-only update, a HEAD change, or a nonsemantic canonical byte change does not by itself require fresh semantic review. Binder SHALL carry only the actual source-bound marker ACCEPT, observed T settlement and exact-T Quality evidence into publication, including across any required formal role handoff. It MUST independently establish the same Issue, Change, carrier PR, branch and slice, exact unchanged T/ref and complete tree, and the fully observed causal sequence from marker settlement through any required validation-only Lead and independent Reviewer events back to Executor. Use existing attributed/formally correlated Application owners, native source/attempt/job evidence and complete postconditions proving no intervening authority or scope change, competing acceptance, unknown or partial effect and, where that cycle is required, `files:[]` and no ref write by either role. Matching revisions, labels or comment text alone cannot prove continuity. The old evidence is not current authority and is not a publication or another marker grant. Physical settlement, exact native Quality, applicable semantic review and current authority MUST be qualified independently.

The existing Binder SHALL use that same continuity proof for fresh publication-only READY eligibility and reconciliation of an already ACCEPTed publication at T. Fresh READY additionally requires current independent authority and all existing formal-publication gates. An interrupted publication retains its original accepted owner/correlation; reconcile observed delivery or only the still-missing authorized consequence under existing ownership and fresh checks, without a second acceptance, formal result, marker or checkpoint effect. Incomplete continuity or unresolved effects do not grant rights to replay or write. READY, independent implementation Review, authorized exact Merge and Archive SHALL remain governed by their existing respective owners and gates. No additional generic merge authority is introduced; any material change to authorized archive bodies requires fresh independent review of the full authorized bodies.

#### Scenario: The sole authored effect is authorized marker persistence followed by one formal result

- GIVEN historical approval applicability, fresh authority and H's native gates all qualify, and entitled D integrates conflict-free outside the marker Manifest
- WHEN existing Dispatch, Application and Carrier qualify the effect, move H→T once and read back the exact full tree
- THEN the complete marker preimages match at H and N and only the authorized checkbox characters differ from N
- AND exact T earns its own native gates, any required proven zero-ref-write Lead/Reviewer cycle at T retains only the real settlement evidence, and fresh publication-only READY hands off to existing implementation review
- AND interruption after publication ACCEPT uses the same continuity proof and original owner to reconcile one result without a repeated marker, acceptance or formal effect.

#### Scenario: Source and effect identity cannot be inferred from file or head equality

- GIVEN a conflict, unentitled import, changed marker preimage, absent or ambiguous historical proof, material drift, an authority change, an unproved ref-write-free review cycle or an unresolved effect
- WHEN the existing qualification or reconciliation owner evaluates the corresponding request
- THEN that equality cannot authorize a new write, a stale review, a fabricated settlement or a replay, even when the final blob or head matches
- AND any possible prior write is reconciled read-only before another affected mutation is considered.
