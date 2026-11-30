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

For the retained artifact contract, whenever an application step emits recovery-evidence output, the scheduled-application workflow SHALL upload the JSON as one direct, unarchived file with canonical artifact name `application-recovery-evidence`; the uploaded file basename and configured artifact name MUST match exactly. The bridge consumer SHALL keep validating the exact run, attempt, job, artifact id, digest, and parsed content from those direct JSON bytes. Every step that uploads this artifact, including the initial and post-validation boundaries, SHALL set `overwrite: true` so a new workflow attempt can replace its predecessor's artifact and post-validation evidence can replace initial evidence without creating ambiguous duplicates. A basename/name mismatch, missing upload, or unsuccessful upload SHALL remain fail-closed; changing to an archive format requires a coordinated consumer change.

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
constructed envelope is admitted to Phase A. The separately external dispatch publisher SHALL conform to the production dispatch parser's
wire contract (including `DISPATCH_REQUEST` framing on the retained comment path); its real connector-side publication and native run correlation
SHALL be established at the post-deployment native production-evidence gate,
not inferred from repository-only fixture tests or required for Executor
implementation task completion. One canonical terminal newline is permitted;
extra blank lines, duplicate/unknown fields and invalid evidence references
SHALL be rejected. An external producer cannot create acceptance or
completion authority by claiming formatter conformance.

For new pre-ACCEPT semantic work, the external worker SHALL provide only a raw
typed-result JSON as the exact authenticated original `WORKER_RESULT` comment
on the qualified repository surface for that scope, not author the canonical
`EFFECT_REQUEST` envelope. The repository-owned GitHub Actions application
ingress SHALL fresh-qualify the original comment ID, bytes, actor, Issue,
revision and exact machine dispatch correlation, then use the production
formatter and parser to construct and validate the canonical envelope
**in-process** before the same Phase-A boundary. The internal envelope SHALL
NOT be mistaken for an independently published comment or an authorization
source. Strict `WORKER_RESULT` newline + JSON object framing remains mandatory.
The migrated trigger SHALL identify that exact authenticated original comment
on an existing qualified canonical Issue surface for the work, not an
unauthenticated payload, substitute receipt, new mailbox or daily shard.
The original exact legacy comment path remains applicable to qualified
transitional or in-flight work. Neither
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

For a migrated scope, normal Dispatch and Application SHALL qualify the same
source-bound typed evidence from the exact request, run, attempt, job, workflow
definition, actual checkout, and directly read artifact or already-authoritative
durable source. A shared decoder SHALL replace independent reconstructions of the
same evidence at the two boundaries; mutable facts SHALL be fresh-read at the
boundary that needs them. A historical job-log parser, renderer equality,
transport-success receipt, or duplicate checkpoint record MUST NOT participate
in normal new-work authorization, canonical result identity, or successor
derivation. A retained reader MAY use a proven original historical witness for
an old occurrence; it MUST NOT create substitute evidence.

Canonical result identity SHALL bind the exact accepted intent, occurrence,
formal stage, actor/owner, target revision and immutable typed consequence.
Application SHALL make publication and subsequent route or terminal effects
separate exact postconditions of that same intent, not independent formal
decisions. Before introducing, changing, or replacing an automated publisher,
the existing authority SHALL prove that no two reachable invocations can
publish the same canonical result, including concurrent executions of the same
nominal owner and queued, rerun or compatible rollback callers. It SHALL prove
actual exclusion/fencing or a qualified single possible first attempt at the
write boundary, and exact result readback independent of the submitting renderer
or an editable text match. If unproven, the replacement publisher stays disabled;
retain only an otherwise qualified historic effect path or hold. Such retained
paths remain bound to current authority, exact readback and no blind replay. A
comment POST with a prior GET, text equality, an unverified caller or a
nominal concurrency group SHALL NOT be treated as atomic deduplication.
The same owner and postcondition proof SHALL apply after interruption; an
unknown result MUST NOT authorize a second publication and SHALL suspend only
the dependent effects after structural qualification.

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

#### Scenario: Lost formal result response resumes only missing routing

- GIVEN the single qualified publisher loses its response after applying one formal result
- AND a later authoritative readback proves that immutable result belongs to the accepted intent and the qualified route is positively proven absent
- WHEN the original owner fresh-reauthorizes and reconciles each effect
- THEN it publishes no second result, even if a renderer changed
- AND it performs only the missing route and observes its exact postcondition

#### Scenario: Apparent formal result does not authorize duplicate publication

- GIVEN a write response was lost
- AND a matching rendered comment has wrong provenance, an older intent, an edit or ambiguous ownership, or the necessary read is incomplete
- WHEN recovery evaluates the exact accepted intent
- THEN it performs no replacement formal result or dependent route mutation
- AND it retains the original unresolved ownership and exact evidence limits.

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

If the established Lead question has no newer qualifying Human decision and no material change to its authoritative evidence, the selector SHALL exclude that question occurrence before ordering candidates. For that question the wake SHALL emit no new semantic `EFFECT_REQUEST`, formal result, routing mutation, retry record, cursor, lease, mailbox, or persisted waiting state. The exact qualified routing effects belonging to that already completed question (including the lawful Propose-to-Explore return) are not themselves new material evidence. Unrelated, unqualified or conflicting observations MUST NOT be ignored to manufacture an unchanged frontier.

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

### Requirement: Persisted Change identity defines the single active workflow boundary

An open coordination Issue with a valid routing tuple and persisted non-`unset` `Change:` SHALL be a formal workflow. The title is retained as the canonical requirement identity; formal workflow cardinality no longer defines execution capacity. WIP=1 SHALL bound selection to one runnable Action per wake, not the number of open formal workflows. A qualified unsatisfied prerequisite MUST suspend the affected workflow without changing its Issue state, immutable Change, current Action, accepted effects, or recovery obligations.

Lead or the repository maintainer MAY declare or correct already admitted necessary prerequisites within approved scope based on actual blocking evidence. The latest qualified standalone comment `Blocked by: #<issue-number>, #<issue-number>` (one or more targets) on an open routed Issue SHALL define its complete prerequisite set; an independently observed external prerequisite not represented by an admitted Issue MAY be denoted by `external` in the same list. No additional Human-reserved decision, native Issue dependency, new work admission or routing mutation is implied. Qualification MUST require repository-owner authorship, OWNER association and explicit direct or approved chatgpt-codex-connector provenance; arbitrary commenters, other apps and ordinary prose MUST NOT grant selection authority. GitHub creation time and comment ID determine the current qualifying command. Correction MUST append a new command, not edit or delete one; `Blocked by: none` withdraws a set only when no prerequisite remains applicable. External resumption MUST use a fresh qualified correction based on the actual cleared condition, not a generic retry or automatic interpretation of a BLOCKED result.

Selection and Application reauthorization SHALL consume the same executable dependency graph and current observations. Multiple prerequisites, shared prerequisites and nested prerequisites SHALL be represented by the same graph, without fixed incident identities or pair exceptions. A referenced Issue satisfies a prerequisite only with qualified terminal formal `finalize-archive` / `lifecycle-complete` evidence and closed/no-routing retirement, not bare closure or NO_GO. All unsatisfied prerequisites exclude their source from runnable selection; a completed prerequisite releases only its own edge. Cycles, unknown or unrouted targets, malformed/edited current qualified commands, incomplete enumeration and provenance-invalid selection evidence MUST NOT authorize work. A valid but unsatisfied prerequisite is not an invalid repository. Suspended work SHALL NOT consume an execution slot, require full action-local formal qualification before another eligible workflow runs, or be rewound; structural current identity remains mandatory and formal frontier qualification resumes before that work is selected.

Normal formal lifecycle work SHALL remain open through final Archive merge and `Lead / finalize-archive`. It remains active while open with a valid routing tuple and non-`unset` Change identity until terminal conditions are satisfied, `LIFECYCLE_COMPLETE` is durably persisted, and repository-owned terminal retirement completes the `closed + no workflow routing` postcondition.

A closed coordination Issue retaining any repository-governed workflow routing label SHALL be current closed-routing debt rather than active workflow work. Its disposition MUST come only from bounded current debt classification: a qualifying unfinished premature closure MAY recover only under the existing recovery predicates, while proven terminal/retired routing residue MAY receive only narrow routing-retirement cleanup. Ambiguous, competing, contradictory, or incomplete debt MUST fail closed. A closed Issue with valid terminal completion and no workflow routing labels is terminal history and MUST NOT block later workflow admission.

Open coherently routed `Lead / explore-change + Change: unset` and `Lead / propose-change + Change: unset` coordination Issues SHALL be queued pre-activation work based on current structural routing. Neither form counts as an active workflow before Propose persists an immutable Change identity. Dispatcher selection MUST NOT distinguish an unset Propose by origin, Human admission, comment provenance, or reconstructed semantic readiness.

Lead MUST NOT activate a queued proposal unless fresh executable selection authorizes that exact current runnable Propose and current closed-routing debt is resolved. Every original same-Issue Explore-result, Application, review and merge precondition still applies. The existence of other suspended or queued formal Changes is not an activation veto. Deterministic selection SHALL prefer runnable formal workflows, then runnable pre-activation prerequisites (including transitive prerequisites) of formal workflows, then the ordinary runnable combined Explore/Propose queue. Each group uses earliest GitHub `created_at`, then lower Issue number. A `propose-change` runner MUST re-check that its Issue still matches current executable selection immediately before persisting a non-`unset` Change identity, and independently verify the post-write selection/identity.

A proposal-ready Explore remains pre-activation until repository-owned application legally routes that same Issue to `Lead / propose-change`. The transition SHALL NOT require a generic Human proceed confirmation when the proposal-ready direction remains inside the bounded researched/canonical evidence and introduces no Human-reserved decision. After routing, the same Issue retains its original queue position. Propose SHALL reconstruct the exact durable same-Issue `PROPOSAL_READY` semantic baseline and independently validate its material source/evidence and feasibility basis before activation. An absent/invalid/incomplete but researchable basis routes the same Issue back to Explore without changing queue identity; it does not change dispatcher eligibility or authorize later work. If formalization would introduce a new Human-reserved product/project direction, material externally observable behavior or scope trade-off, explicit risk acceptance, or materially different security/privacy/cost/operational commitment, Lead MUST use the existing `HUMAN_DECISION_REQUIRED` boundary instead of treating routing or Explore execution as Human authority.

After complete and valid authoritative inventory, routing/debt and DAG
qualification, the existing `select_work` SHALL reduce runnable eligibility
before applying the existing priority and tie-breaks: exclude a current
qualified unchanged unanswered Lead question, a qualified unmet prerequisite,
or a qualified wait at its affected scope. Existing accepted-effect recovery
competence and priority SHALL be preserved in that same candidate set; a
waiting semantic Action MUST NOT hide a qualified incomplete accepted effect
for which the original owner can act. A first Lead handoff remains work, not
a proved wait. A local observation failure or effect uncertainty MAY suspend
that scope only if all observations necessary to prove the other candidate
independent are complete and qualified. Structural inventory, command
provenance, debt, competing scope, and graph failures MUST NOT be reclassified
as action-local waits. A post-selection cancellation and a fallback second
selector MUST NOT implement this eligibility rule.

Both selection and Application SHALL derive prerequisite satisfaction from
the current qualified terminal and closed/no-routing facts; no downstream
"unblocked" write, new state or synthetic route is part of release. If a
required fresh observation sees reopened, relabeled or otherwise disqualified
prerequisite evidence, Application SHALL refuse affected new effects and
retain committed lawful history. Neither an earlier selection nor ACCEPT grants
permanent authorization. This is not a cross-resource transaction or a
guarantee of synchronous revocation after the last required effective
authorization boundary; an effect requiring a stronger atomic condition MUST
NOT use a writer that cannot enforce it.

#### Scenario: Queued pre-activation work exists while another workflow is active

- GIVEN Change A is an active workflow
- AND Issue B is an open routed `Lead / explore-change` or `Lead / propose-change` Issue with `Change: unset`
- WHEN workflow-dynamic dispatch reconstructs work
- THEN if A is runnable, A is selected before pre-activation B
- AND if A is suspended, it consumes no selection slot and B may be selected according to the runnable policy and existing Action/Result gates

#### Scenario: Closed terminal handoff still blocks new activation

- GIVEN Change A's coordination Issue is closed
- AND it retains at least one repository-governed workflow routing label
- AND queued Explore or Propose work exists with `Change: unset`
- WHEN workflow-dynamic dispatch reconstructs work
- THEN Change A is treated as current closed-routing debt rather than active workflow work
- AND only bounded recovery/terminal-retirement handling may act on that debt
- AND the queued pre-activation work is not activated until the debt is legally resolved or retired

#### Scenario: Older Explore prevents later direct-Propose activation

- GIVEN no open active workflow exists
- AND current closed-routing debt is empty
- AND an older coherently routed `Lead / explore-change + Change: unset` Issue exists
- AND a newer coherently routed `Lead / propose-change + Change: unset` Issue exists
- WHEN dispatch selects pre-activation work after direct-Propose admission has been removed
- THEN the older Explore remains the deterministic combined-queue winner by creation order
- AND the newer Propose remains queued because current routing participates in the same FIFO, not because a direct-Propose Human-admission predicate exists

#### Scenario: Proposal-ready Explore keeps its queue position when Human authorizes Propose

- GIVEN an Explore Issue is the deterministic combined-queue winner
- AND Lead returns evidence-backed structured `PROPOSAL_READY` within the bounded current context
- AND no new Human-reserved decision is introduced
- WHEN repository-owned application routes the same Issue to `Lead / propose-change`
- THEN no Human authorization is required for that normal transition under the new contract; the legacy scenario title is retained only as the canonical scenario identity
- AND the same Issue retains its original GitHub `created_at` and queue position
- AND Propose may persist the immutable Change identity only after re-checking queue ownership and independently validating its action-local source/evidence and feasibility basis

#### Scenario: Oldest eligible Propose activates after older Explore terminates

- GIVEN no open active workflow exists
- AND current closed-routing debt is empty
- AND an older Explore has legally reached terminal `NO_CHANGE_REQUIRED` or `NO_GO` and left pre-activation routing
- AND at least one coherently routed `Lead / propose-change + Change: unset` Issue remains
- WHEN dispatch selects pre-activation work
- THEN the earliest remaining coherent candidate is selected by `created_at`, then Issue number
- AND Propose may activate only after its action-local source/evidence, feasibility, and activation preconditions pass
- AND no Human direct-Propose admission predicate is evaluated

#### Scenario: Selected Propose evidence failure preserves Issue ownership without freezing the action

- GIVEN the FIFO-selected pre-activation candidate is current `Lead / propose-change + Change: unset`
- BUT the mapped Propose action cannot establish a sufficient material source/evidence/feasibility basis
- WHEN Propose evaluates activation
- THEN no Change identity is persisted
- AND the current Issue remains the workflow/queue owner
- AND, when the gap is researchable within the same bounded problem, the legal action changes to same-Issue `Lead / explore-change`
- AND a later candidate is not silently authorized as fallback

#### Scenario: Out-of-band coherent Propose routing is operational but not semantic authority

- GIVEN an administrator or connector writes a structurally coherent `Lead / propose-change + Change: unset` tuple
- WHEN dispatch reconstructs current pre-activation state
- THEN the Issue participates in deterministic selection from current routing without label-writer provenance reconstruction
- AND that routing does not manufacture a sufficient evidence-backed same-Issue Explore basis
- AND consequential Propose activation still fails closed unless its action-local semantic preconditions are satisfied
- AND a researchable pre-activation evidence gap may route the same Issue to Explore rather than disappearing from the queue

#### Scenario: One selector advances independent work despite a confirmed question wait

- GIVEN complete provenance-qualified current open and closed-routing-debt inventories, no current closed-routing debt, and a valid DAG
- AND A is the sole open formal workflow and would win the existing priority if runnable
- AND A has an exact qualified unchanged decision-ready Lead wait and no qualified incomplete accepted effect that is eligible to run
- AND B is an independent runnable queued Explore candidate, and another queued candidate C has an unsatisfied prerequisite on A
- WHEN the sole selector applies eligibility before the existing priority
- THEN B receives the only selection, subject to its own full fresh Application authorization; A does not consume the slot and C stays suspended
- AND if the same complete inputs instead establish that A is runnable with no qualified wait and A is not terminal, only A is selected and C still stays suspended
- AND neither case emits an unblock effect, new wait effect, second selection, or idle admission

#### Scenario: A structural unknown is not a local wait

- GIVEN inventory enumeration is incomplete, the DAG is invalid, or necessary prerequisite command provenance is not qualified
- WHEN the selector evaluates apparent available work
- THEN it authorizes no work using that structural state
- AND it does not infer independence from apparently unrelated labels or Issues

#### Scenario: A prerequisite is derived and rechecked without a release write

- GIVEN the current parent has qualified terminal formal evidence and closed/no-routing readback
- WHEN a later fresh wake evaluates the child against the existing DAG
- THEN it may select the child without writing an unblock record
- AND Application refuses the child's affected new effect if the required fresh read observes parent disqualification
- AND it does not undo already lawfully committed effects.

### Requirement: One Scheduled Task wake executes exactly one Action

When fresh eligibility yields runnable work, each normal Scheduled Task wake SHALL fresh-dispatch exactly one repository-authorized Action, load the Role and Skill derived from that Action, execute that Action, return structured result/evidence, apply the necessary repository effects, observe postconditions, persist the unique derived successor or terminal state when the formal consequence completes, and exit at the governed boundary. A successor Action SHALL execute only on a later wake after fresh dispatch, even when it maps to the same Role.

A normal semantic wake remains exactly-one-Action. When its exact successful dispatch artifact is `NO_WORK / no-routed-work`, the external bootstrap MAY invoke one bounded Lead idle semantic mode as a separate non-Action boundary after the normal dispatch exits. That handoff MUST NOT create an Action or same-wake successor. Any admitted candidate is consumed only by a later fresh normal dispatch. A qualified outstanding native verification obligation is a non-idle, non-authorizing observation/call boundary in the existing dispatch run; it MUST NOT invoke idle or semantic work. Its actual required quality job failure is native gate evidence, not authority or an invented semantic result. A failed aggregate caller run MUST NOT authorize work; qualified planner/attempt/artifact and quality-job evidence MAY be read solely for non-authorizing audit and fresh gate qualification.

The Action's work SHALL be bounded by its approved slice or artifact scope and current authority; reconstruct, save necessary partial work, validate applicable inputs and complete formal delivery only after its required criteria and exact gates. An implementation slice MAY span multiple commits, CI runs and fresh wakes. Checkpoint is persistence, neither a formal completion nor an Exit condition. While legal same-Action work remains, continue under current authority; at an actual qualified asynchronous, CarrierRequired or other existing authority/transport boundary preserve durable work and exit without claiming formal completion. No intermediate write, API call, commit, report or first nonterminal observation alone authorizes Exit. A scope too large for independent verification SHALL be decomposed at meaningful safe boundaries.

The wake MUST NOT require same-role continuation, cross-role barriers, invocation-role comparison, a continuation cursor, a fresh-worker chain, a public recovery mode, or a separate normal transfer journal. Bounded async observation and at-least-once reconstruction remain safety capabilities, not new routing state.

A bounded observation or known wait is not authorization and is not idle
admission. If only qualified waited or prerequisite-suspended routed scopes
remain and no independent work qualifies, the wake SHALL return a bounded,
non-authorizing observation and remain repository-silent for those waits;
it MUST NOT claim `NO_WORK / no-routed-work` or enter idle. A verified actual
applicable native Quality failure on the exact
settled implementation witness SHALL follow the existing same-slice
continuation/correction rules, without waiting for a historical job log to make
the failure actionable. A static/setup failure is not the intended behavioral
RED; running, stale, skipped, cancelled, wrong workload, missing or unqualified
evidence is not PASS and MUST NOT authorize formal completion. Pending evidence
is re-observed within existing bounded wakes; transport or event delivery is a
hint only, not a substitute for fresh selection, a successor or a required
always-on runner.

#### Scenario: Same-role successor waits

- GIVEN Lead completes one Action and application persists a legal next Lead Action
- WHEN the current wake reaches its postcondition
- THEN it exits
- AND the next Lead Action runs only after a later fresh dispatch

#### Scenario: Cross-role successor waits

- GIVEN Executor returns a valid result whose derived successor is Lead-owned
- WHEN application observes the new Action
- THEN the current wake exits
- AND no cross-role journal or wake barrier is required
- AND a later wake derives Lead from the successor Action

#### Scenario: Intermediate success is not completion

- GIVEN the selected Action has only completed an intermediate write or first external run observation
- WHEN the slice is evaluated
- THEN it is not complete
- AND the Action continues only while its source authority and safe execution opportunity remain current

#### Scenario: A development attempt ends before slice completion

- GIVEN an authorized physical-only write on the existing implementation carrier
- WHEN its physical effect is proven and native CI is pending, or a qualified CarrierRequired boundary is reached
- THEN the write remains a durable saved checkpoint without formal result or routing (authorized markers alone do not prove delivery)
- AND the invocation continues while lawful or ends only at an existing actual authority/transport boundary, not because a checkpoint exists
- AND a later fresh wake observes the exact obligation before new semantic work
- AND a settled attempt with a qualified terminal CI verdict permits the same Action to continue

#### Scenario: NO_WORK is a non-Action idle handoff

- GIVEN the exact normal dispatch result is `NO_WORK`
- WHEN the bootstrap invokes bounded idle semantics
- THEN no `Action.IDLE_*`, `action:idle-*`, idle transition, or normal successor is created
- AND the normal Action-only selector remains unchanged
- AND a later wake performs any canonical Action execution

#### Scenario: Idle admission hands back to normal dispatch

- GIVEN bounded idle semantics have durably admitted `Change: unset + action:explore-change`
- WHEN a later fresh normal wake reconstructs repository state
- THEN normal dispatch authorizes ordinary `Lead / explore-change`
- AND the idle invocation does not execute or select that Action

#### Scenario: Routed waiting work does not enter idle

- GIVEN qualified waiting routed work remains, with or without prerequisite-suspended work
- AND there is no eligible independent Action or recoverable effect
- WHEN the sole selector evaluates the qualified inventory
- THEN the wake returns a bounded non-authorizing observation, not `NO_WORK / no-routed-work`
- AND it emits no semantic request, idle activity or routing/notification effect for the wait

#### Scenario: Exact native failure supports legal correction without log replay

- GIVEN a saved implementation witness with a terminal applicable native Quality failure qualified to the true producer, job and actual checkout
- WHEN a later fresh observation evaluates the exact obligation
- THEN legal same-slice correction is permitted with fresh authority without historical log replay
- AND the failure is neither formal completion nor substitute PASS or intended behavioral RED
- AND corrected work needs applicable gates on its own exact revision.

### Requirement: Application performs exact effects and ordinary idempotent reconciliation

Repository application SHALL fresh-reauthorize the exact source Action, Change, Issue, PR/head, revision, Human/review/gate evidence, and effect-specific preconditions before every consequential mutation. It SHALL apply only necessary exact effects, preserve unrelated content, and fresh-observe each postcondition. Stale, replayed, ambiguous, contradictory, incomplete, or provenance-incomplete evidence MUST fail closed.

For an idle-derived admission, application SHALL accept only a typed request bound to the exact completed `NO_WORK` dispatch artifact, source request/run identity, observed default-branch revision, and reconstructable Lead evidence. It MUST fresh-read the current default branch, current normal dispatch, and the exact existing or candidate Issue immediately before the one necessary create/update mutation. Existing-candidate update MUST preserve unrelated content and labels; new Formal Explore creation MUST form the complete pre-activation tuple in that one logical boundary; advisory creation MUST form only the exact non-routing advisory body and label set. The application MUST fresh-observe the tuple after mutation and MUST reconcile an ambiguous result read-only before any retry. Idle requests do not create an Action, normal routing dimension, accepted-intent registry, queue, cursor, lease, heartbeat, or recovery workflow.

If an earlier invocation already made a required mutation durable, recovery MAY complete only still-required non-contradictory effects. It MUST NOT replay semantic work merely to recreate a missing record, and MUST NOT rewind current routing or lifecycle state when valid descendant evidence proves the earlier transition was consumed. Recovery is ordinary idempotent application/reconciliation; it is not another Action, lifecycle state, transaction framework, retry/lock/lease system, or public protocol. Deterministic rejections identify the exact failed guard class and relevant expected/observed evidence machine-readably.

The accepted intent alone is not current permission. For each necessary
effect the existing effect owner SHALL prove actual actor/permissions, scope,
preimage or expected revision, enforced platform conditions where required,
fresh independently qualified review and applicable gates, and the exact
readback boundary. A merge API expected head is a head fence only; it is
not an exact-base, arbitrary review, Human, DAG or policy compare-and-swap.
Where an effect depends on a stronger condition that cannot be enforced on
the actual caller/ref/rules path, that new automated effect MUST remain disabled.

A committed exact postcondition SHALL suppress any duplicate mutation. A
consequential write with a lost response SHALL be classified from fresh exact
owner, intent, target/revision and authoritative postcondition as proven
complete, proven missing under the qualified write boundary, or unresolved.
A missing page, stale or expired artifact, timeout, temporarily invisible
record, same text, edited record, or conflicting observer is not proof of
absence. Only a positively proven missing effect still needed and freshly
authorized, with competing writers excluded, may receive one narrowly scoped
operation. An expired artifact may be replaced as evidence only by an
independently verifiable durable original witness of the same occurrence;
a later run MUST NOT fabricate original evidence. An unresolved effect
retains original ownership; a user or operator MUST NOT bypass its uncertainty
by reposting, bypassing rules or forcing another writer. The rules apply to
each effect so that an unresolved dependent suffix does not replay an already
committed prefix.

#### Scenario: Durable effect is not replayed

- GIVEN a result comment or routing change is already durable
- AND a later invocation observes the remaining required effect
- WHEN application reconciles the state
- THEN it performs only the missing non-contradictory effect
- AND it does not replay the semantic Action or rewind a consumed descendant

#### Scenario: Contradictory evidence fails closed

- GIVEN current Issue, PR, revision, or provenance evidence is contradictory
- WHEN application evaluates a consequential effect
- THEN it returns the exact failed guard evidence
- AND it applies no guessed mutation

#### Scenario: Stale idle source cannot mutate

- GIVEN an idle request cites a dispatch artifact or source revision that is no longer the current default-branch authority
- WHEN application reauthorizes the request
- THEN it performs no consequential mutation
- AND it returns a stale-source guard that identifies the observed and expected evidence

#### Scenario: Interruption before idle mutation leaves no partial state

- GIVEN idle semantic evaluation completes
- AND execution is interrupted before the application mutation
- WHEN a later invocation reconstructs current repository state
- THEN no partial workflow tuple is treated as an admission
- AND the later invocation may continue only from a fresh valid `NO_WORK` boundary

#### Scenario: Interruption after idle mutation does not duplicate

- GIVEN the application mutation succeeded
- AND execution stopped before its postcondition was locally recorded
- WHEN a later invocation observes the Issue and normal dispatch
- THEN it recognizes the complete canonical tuple if uniquely provable
- AND it creates no duplicate Issue and does not replay semantic discovery

#### Scenario: Same expected head does not mask an invalidated merge gate

- GIVEN a merge intent retains the same PR head
- AND its applicable base, review, policy, actor or dependency qualification has changed
- WHEN Application reauthorizes the exact merge effect
- THEN an expected-head match alone authorizes no write
- AND the disposition preserves the precise failed or unenforceable guard.

### Requirement: Daily control shards are bounded transport only

For the retained legacy control surface, there SHALL be at most one usable current-day Asia/Taipei shard where that transport is still operated. Each request SHALL be correlated exactly to one Actions run and that run's structured result. latest, title inference, timing proximity, comment ordering, permanent response history, or an Issue-response mailbox MUST NOT authorize a result. Today SHALL be established and freshly observed before an older shard is retired, and retirement MUST NOT invalidate an in-flight request -> exact run -> result chain.

A control shard MUST NOT carry canonical Change/Action/Role/WIP state, semantic workflow evidence, successor authority, or recovery state. Dispatch/application/validation results MUST NOT be restored as response comments merely to make the shard useful. Transport changes MUST NOT change workflow semantics.

No migrated new occurrence SHALL require a current-day shard, historical
job-log replay, transport-only handoff or manually initiated Check-in before
normal selection and exact ingress. A qualified native producer/consumer path
SHALL maintain the exact request-to-run/attempt/job/definition/checkout and
result/effect provenance, bounded fresh re-observation of the existing wake,
and proper ingress actor and authorization boundary, without making transport
state authoritative. New work MUST NOT use the legacy fallback to claim the
migration succeeded. Legitimate legacy traffic during compatibility uses
only the applicable guarded contract below; no new legacy requirement is
introduced for a qualified migrated scope. The separate currently governed
idle-mode admission path retains its exact original request comment,
admission comment and authenticated native chain until a separately qualified
equivalent is available; that non-Action allowance does not require a daily
shard for normal migrated Action execution and does not expand idle admission.

A writer cutover SHALL NOT take effect before the governed whole-stage
deployment and proven N−1/forward compatibility of every reachable producer,
reader, writer and rollback entry point for the scope. Preserve pending and
unknown old accepted intents and exact source-to-result evidence. Disable new
admission to the replaced legacy path only at a proven compatible boundary,
then retire obsolete gates, transport and duplicate operations only when
every remaining in-flight or rerunnable path is proven closed, unable to
compete, or can finish or hold under its original compatible owner. Preserve
read-only historical proof; do not replay old semantics, reinterpret existing
ACCEPTs or rewrite W. A rollback SHALL stop new admission before switching
ownership and MUST preserve proof, pending/unknown effects and single-writer
compatibility. Lack of qualification holds the proposed switch for that scope;
continue only an otherwise legal legacy path or hold that effect. Required
scope left unresolved prevents stage completion, not eligibility of unrelated
already-authorized work.

#### Scenario: In-flight rollover remains valid

- GIVEN a request on yesterday's shard already identifies exact run R
- WHEN today's shard is established and yesterday's shard is retired
- THEN R remains consumable from its exact run-scoped result
- AND no new mailbox or recovery state is created

#### Scenario: Missing shard does not hold a qualified migrated new action

- GIVEN the normal native ingress has been qualified for the migrated scope and no current-day shard exists
- WHEN a later existing fresh wake observes eligible new work
- THEN absence of a shard, Check-in, or old log does not preclude ordinary qualified selection and exact ingress
- AND the one exact source-bound primary native request suffices without a separate rollover request, transport-only receipt, checkpoint or duplicate formal receipt

#### Scenario: Unsafe old writer or rollback prevents the switch

- GIVEN a queued, rerun or rollback caller might still write the same effect using an incompatible path
- WHEN the stage evaluates ownership transfer or retirement
- THEN the new writable route is not enabled and old authority is not silently transferred
- AND historical evidence and each pending or unknown intent remain reconstructable without semantic replay.

#### Retained legacy Check-in transport only

The following Check-in contract and its scenarios apply **only** where the
legacy daily-shard transport is still operated for qualified transitional
traffic. They do not apply to migrated new ingress and do not justify
activating a new writer or retiring required historical readers.

If the repository's current Asia/Taipei Runtime shard is absent, the Scheduled Agent SHALL fresh-read a complete authoritative all-state Runtime Issue set and SHALL select the latest *unique eligible existing older* shard, without assuming the immediately preceding day exists. Eligibility SHALL require canonical shard date/Issue identity and a verified ability to add a normal comment, including closed but commentable/unlocked Issues only when that capability is established. Duplicate date identities, future/invalid/locked shards, missing permissions, and incomplete or contradictory evidence MUST fail closed.

Before any write the Agent SHALL recheck that today's valid shard is still absent, that the selected older shard is still uniquely eligible, and that no already valid ROLLOVER_REQUEST exists for that requested day. The request SHALL be a strict bounded three-line transport comment (plus final newline): ROLLOVER_REQUEST; Requested-Day: YYYY-MM-DD; Source-Shard: N. It SHALL include no Issue/Change/Role/Action routing decision. If an equivalent valid request already exists, the Agent SHALL exit without another write. Following a verified comment write, the Agent SHALL end that wake: it SHALL NOT create the day's shard, await/poll Check-in, use an older shard for DISPATCH_REQUEST, or execute normal dispatch.

The repository-native GitHub cron SHALL remain an independent trigger. The Check-in workflow SHALL also accept an actual issue_comment.created ROLLOVER_REQUEST event, verify the genuine external actor, exact created comment and enclosing canonical older Runtime Issue, strict request body, repository, requested current local day, and fresh current GitHub state, then invoke the *same* repository-owned Check-in/rollover implementation used by cron. Both triggers SHALL share existing serialized non-cancelling repository concurrency, unique current-day creation/readback and safe older-shard retirement. Duplicate/reordered/stale/untrusted events SHALL produce no unsafe effects; ambiguous creation or postconditions MUST fail closed or reconcile read-only. The design MUST NOT depend on GITHUB_TOKEN-authored comments generating a second Actions event.

After successful Check-in, a separate later fresh Scheduled Agent wake SHALL independently read the new shard, current default branch and repository workflow state and perform normal executable dispatch. Neither a transport comment nor Check-in success SHALL be represented as an ACTION_RESULT, routing mutation, Recovery Exit or NO_WORK/Idle Discovery acceptance.

#### Scenario: Cron independently establishes the local day's shard

- GIVEN no external ROLLOVER_REQUEST is sent and the scheduled native Check-in cron fires
- WHEN its existing Check-in owner observes a missing unique current-day shard
- THEN it establishes and verifies that shard before retiring older open shards
- AND the cron does not require any external Scheduled Agent or comment event

#### Scenario: Missing yesterday and multiple days are handled without a fixed predecessor

- GIVEN today's Runtime shard is missing and the immediately previous date is also missing
- AND a single valid older commentable Runtime shard is the latest eligible existing shard
- WHEN the Scheduled Agent performs its pre-dispatch transport check
- THEN it fresh-qualifies that older shard and posts at most one exact ROLLOVER_REQUEST there
- AND it exits without DISPATCH_REQUEST, direct rollover or same-wake Action execution

#### Scenario: Today's shard already exists

- GIVEN one valid open Runtime shard for the current Asia/Taipei date
- WHEN a Scheduled Agent wakes
- THEN it does not post a ROLLOVER_REQUEST
- AND it follows ordinary fresh repository-owned dispatch

#### Scenario: Existing same-day request is deduplicated

- GIVEN today's shard is absent and a valid same-day ROLLOVER_REQUEST already exists on a qualified Runtime shard
- WHEN another Scheduled Agent wakes
- THEN it does not create a duplicate request or alternate carrier
- AND it ends the bounded transport wake without polling or normal dispatch

#### Scenario: Ambiguous, invalid or unwriteable older shard

- GIVEN incomplete all-state Issue pages, duplicate latest dates, invalid canonical identities, a locked or unwriteable candidate, or no eligible existing shard
- WHEN the Agent attempts missing-day handoff
- THEN it fails closed with no substitute Issue, no guessed previous date and no transport comment

#### Scenario: Closed older shard is used only when the event path is proven

- GIVEN the latest unique canonical older shard is closed
- WHEN its comment capability and created-event delivery are independently verified as usable
- THEN the Agent may post the exact request without reopening it
- AND an unverified or locked closed shard is not assumed safe

#### Scenario: Native event requalifies the request before rollover

- GIVEN a genuine trusted external connector actor creates an exact ROLLOVER_REQUEST comment on an eligible older shard
- WHEN GitHub Actions delivers issue_comment.created to the Check-in workflow
- THEN Check-in fresh-verifies comment identity, actor, body, target, requested local day and repository state
- AND only the existing Check-in owner may establish today's shard and verify its postconditions before old-shard retirement

#### Scenario: Wrong actor, body, date or target cannot create a shard

- GIVEN a forged, stale, duplicated, malformed or wrong-Issue ROLLOVER_REQUEST event
- WHEN the Check-in workflow validates its created comment against current GitHub state
- THEN it rejects or safely deduplicates the event without unsafe creation, routing or retirement

#### Scenario: Concurrent cron and comment are idempotent

- GIVEN the native cron and a valid comment event race for a missing current-day shard
- WHEN both enter the existing repository-scoped non-cancelling Check-in concurrency boundary
- THEN fresh reobservation permits exactly one unique current-day shard
- AND later invocations reconcile the result, preserving incomplete older request/run/result chains and avoiding duplicate creation or premature close

#### Scenario: GITHUB_TOKEN does not establish the event contract

- GIVEN a comment is authored by a GitHub Actions GITHUB_TOKEN
- WHEN no new issue_comment.created workflow is delivered
- THEN no implementation or test claims that comment delivery proved a native event trigger
- AND end-to-end acceptance requires a real externally authored event and matching Actions run

#### Scenario: Later fresh wake resumes normal dispatch

- GIVEN the comment-triggered Check-in successfully established a unique today-shard and safely retired older open shards
- WHEN a separate subsequent Scheduled Agent wake begins
- THEN it freshly reads the current default branch and authoritative repository-wide workflow state
- AND only then may it obtain a repository-owned Action selection, leaving #322 routing unchanged by the rollover itself

### Requirement: Active-workflow cardinality and Issue-state coherence precede queue selection

Workflow-dynamic Scheduled dispatch SHALL use repository-owned executable classification before loading any mapped Role or Skill. Steady-state production selection SHALL operate on two complete provenance-qualified current sets:

1. current open Issues needed for runnable formal and pre-activation selection, including qualified prerequisite declarations; and
2. current closed Issues carrying any repository-governed workflow `agent:*` or `action:*` routing-label residue and therefore representing current closed-routing debt.

The normal classifier SHALL consume only facts required to select current work: Issue number/state, persisted `Change:` identity, current routing labels/tuple, qualified current prerequisite declarations and completion evidence of referenced prerequisites, GitHub `created_at` ordering, and enumeration/provenance completeness. Before applying priority, the same classifier SHALL consume only the fresh evidence needed by existing canonical executable predicates to qualify a current wait or preserve eligibility and ownership of an existing accepted-effect continuation, including the evidence necessary to establish independence before isolating an action-local hold. It MUST NOT treat missing, stale, incomplete, contradictory or competing authority as a qualified wait or authorize potentially affected work; unqualified structural observations or unproved independence at an affected boundary MUST fail closed. Any additional admission fact required for a queued candidate MUST come from its existing canonical executable admission predicate rather than model interpretation of prose.

Except for the bounded selector evidence above and terminal evidence for closed Issues referenced as current prerequisites, completed closed workflow history, PR heads, CI state, OpenSpec artifacts, review evidence, lifecycle-specific PR evidence, and effect-specific mutation guards MUST NOT be prerequisites for global Issue selection. Completed terminal history whose routing debt is retired SHALL NOT be re-enumerated or re-adjudicated merely to authorize unrelated current work. Full Action/effect-specific evidence SHALL be reconstructed only after an exact Issue/Role/Action or exact current closed-routing candidate is selected by the boundary that owns those facts. The bounded selector observation does not replace those checks or authorize an effect.

Dispatch read-reduction SHALL stop at that selection boundary. After `AUTHORIZE` selects an exact mapped Action, this Change MUST preserve that Action's existing default-branch evidence-reconstruction and evidence-consumption contract. It MUST NOT filter, truncate, replace, summarize away, impose a latest-comment shortcut on, or otherwise narrow action-required Issue comments, review findings, prior `ACTION_RESULT`/`HANDOFF`, Human-decision evidence, PR/review state, CI evidence, OpenSpec artifacts, or other durable inputs. If the governing Action currently requires complete Issue-comment reconstruction, that completeness requirement remains unchanged by this Change.

There SHALL be no standalone bulk legacy migration/reconciliation action. Pre-existing closed routed history SHALL enter the same complete current closed-routing-debt set as interrupted or prematurely closed work. Repository-owned executable classification MAY authorize `Lead / resolve-question` for at most one exact closed candidate at a time, with a machine-derived debt disposition sufficient to constrain the action to one of these outcomes:

- proven terminal/retired candidate → request only candidate-local narrow routing retirement while keeping the Issue closed;
- exactly one qualifying unfinished premature-close candidate with no competing open formal workflow and no other unresolved debt → preserve the existing bounded reopen semantics;
- ambiguous, incomplete, contradictory, stale, or competing unresolved debt → no cleanup/reopen mutation and fail closed.

When more than one closed-routing candidate exists, executable classification MAY inspect only the current debt candidates needed to establish their authoritative debt dispositions. If one or more candidates are deterministically proven terminal/retired and no required evidence is incomplete or contradictory, the classifier MAY choose at most one terminal/retired candidate for candidate-local cleanup, ordered by lower Issue number after terminal classification. This ordering is cleanup determinism only and MUST NOT become a general workflow priority system. An unfinished candidate MUST NOT be reopened while another closed-routing candidate remains or while an open formal workflow exists. Multiple unfinished candidates, any candidate whose unfinished/terminal disposition is indeterminate, or incomplete current debt enumeration MUST produce `FAIL_CLOSED`.

From the complete current open-Issue and closed-routing-debt reconstruction, the executable classifier SHALL apply these rules before ordinary pre-activation selection:

| Current state | Required result |
| --- | --- |
| complete coherent dependency graph and no closed-routing debt, one or more runnable formal workflows | AUTHORIZE one runnable formal workflow, earliest creation order then Issue number |
| no runnable formal workflow, runnable pre-activation prerequisites of formal work, no closed-routing debt | AUTHORIZE one such prerequisite by the same stable ordering |
| no runnable formal workflow or runnable pre-activation prerequisite of formal work, other runnable pre-activation work, no closed-routing debt | AUTHORIZE one ordinary runnable queue winner |
| valid outstanding prerequisites suspend all routed work, no closed-routing debt | NO_WORK / dependencies-unsatisfied; do not admit idle work |
| complete structural qualification, only qualified waiting routed work remains (optionally with prerequisite-suspended routes), no eligible independent Action or effect, no closed-routing debt | bounded non-authorizing observation; not `NO_WORK / no-routed-work`, do not admit idle and emit no new semantic work or wait effect |
| invalid graph or incomplete current enumeration/provenance | FAIL_CLOSED before mapped action execution |
| one or more open formal workflows plus debt containing a deterministically proven terminal/retired candidate and no ambiguous debt | select at most one such terminal/retired candidate for `Lead / resolve-question` cleanup before ordinary formal execution resumes |
| one or more open formal workflows plus any unfinished or indeterminate debt candidate | `FAIL_CLOSED`; the closed Issue MUST NOT be reopened into a second formal workflow |
| no routed work and `0` closed-routing debt candidates | return `NO_WORK` / no-routed-work |
| `0` open formal workflows and exactly `1` closed-routing candidate | perform detailed exceptional classification; proven terminal/retired debt routes candidate-local cleanup, one qualifying unfinished candidate routes bounded recovery, indeterminate evidence fails closed |
| `0` open formal workflows and `>1` closed-routing candidates | select at most one deterministically proven terminal/retired candidate for cleanup only when all evidence required for that choice is complete/non-contradictory; otherwise `FAIL_CLOSED` |
| closed-routing enumeration/provenance indeterminate | `FAIL_CLOSED` |

Production closed-routing acquisition SHALL use complete paginated current GitHub observations constrained by `state=closed` and the complete finite repository-governed workflow routing-label vocabulary: every governed `agent:<role>` label and every governed `action:<action>` label. It SHALL union and deduplicate Issue identities, fresh-observe the candidate's current state/labels, and treat any remaining workflow routing label as debt even when the other half of the tuple is absent. Because repository-owned terminal retirement removes all workflow routing residue from completed history, this acquisition SHALL scale with current routing debt rather than accumulated completed workflow history. It MUST NOT perform a repository-wide closed-history projection as a normal authorization prerequisite.

Detailed exceptional debt classification SHALL obtain terminal/recovery evidence only for current closed-routing debt candidates required to determine a safe current disposition. Independently, dependency qualification MAY read terminal evidence only for explicitly referenced closed prerequisites. A selected candidate is the only historical/closed Issue the resulting `Lead / resolve-question` invocation may mutate. Repository-owned application MUST fresh-reauthorize that exact source action, exact candidate, exact machine disposition, current Issue state, and effect-specific preconditions before each close/reopen/label-removal effect; changed or stale candidate state rejects the mutation and requires fresh classification.

A candidate that proves terminal/retired is not ordinary workflow work. `Lead / resolve-question` MAY request only the narrow missing routing-retirement effects needed to establish `closed + no workflow routing`, and MUST NOT reopen or rewrite its immutable historical meaning. A qualifying unfinished candidate MAY be reopened only under the existing premature-close predicates and only when it is the sole remaining closed-routing debt with formal cardinality zero. The recovery invocation MUST NOT execute the preserved stale normal lifecycle action.

Canonical terminal completion evidence used by detailed debt classification SHALL be classified by semantic consistency rather than raw comment cardinality. Multiple valid `LIFECYCLE_COMPLETE` journals that identify the same coordination Issue, immutable Change, `Lead / finalize-archive` action, terminal result, and non-conflicting terminal revision/Archive identity SHALL represent idempotent at-least-once replay of one terminal fact. If otherwise valid terminal journals disagree on immutable terminal identity or carry materially contradictory completion evidence, terminal evidence SHALL remain `INDETERMINATE`. Additional non-conflicting metadata or a later journal supplying previously omitted compatible metadata MUST NOT by itself turn one terminal fact into a contradiction.

Historical routing in Issue bodies/comments, prior model output, conversation history, cached observations, or already-retired terminal history MUST NOT override the current authoritative open-Issue and closed-routing-debt sets.

The combined pre-activation queue SHALL continue to contain every otherwise eligible open `Lead / explore-change + Change: unset` and every legally admitted open `Lead / propose-change + Change: unset` entry. Only runnable entries participate in selection, ordered by formal-first, runnable pre-activation prerequisites of formal work, then ordinary pre-activation candidates, with earliest creation time and lower Issue number as the stable tie-break. The model MUST NOT introduce an incident-specific exception or urgency score.

A selected ordinary open Action SHALL consume fresh executable selection as its action-entry identity precondition. For formal and pre-activation Actions the same selector MUST identify the exact runnable Issue/Role/Action; closed-routing debt MUST NOT be bypassed. Propose SHALL preserve immediate pre-write and fresh post-write activation checks. Accepted-intent continuation MAY identify the exact indeterminate source solely for bounded recovery using the same dependency-aware selector, after independently qualifying the actual accepted intent and continuation gates; this is not authorization for a new Action. Stale, contradictory, incomplete, provenance-invalid or execution-unavailable selection evidence MUST fail closed rather than being filled from memory or prose.

Multiple open formal workflows do not by themselves violate WIP. The execution boundary still selects at most one Action per wake. No model-chosen winner, forced close, Change clearing or route rewrite is authorized. Each later wake and consequential Application boundary reconstructs current selection and preserves existing mutation safety. Suspended work is never selected solely because it is old or formal.

A closed nonterminal Issue MAY be recovered automatically only for the demonstrated premature-close class when detailed exceptional classification proves all existing predicates required for that recovery: persisted non-`unset` Change, one otherwise legal nonterminal routing identity, unfinished lifecycle evidence, no valid terminal completion, no qualifying Human termination/non-resumption decision, no competing open formal workflow, and no second closed-routing debt candidate. Lead MAY reopen only that same Issue under `Lead / resolve-question`, preserve the immutable Change and pre-close routing identity, then fresh-reconstruct normal dispatch after reopening. The recovery invocation MUST NOT execute the preserved normal action.

This separation MUST NOT create a generic fault state machine, hidden recovery registry, new lifecycle status, bulk migration action, activation flag, lock, lease, heartbeat, retry counter, durable claim, cursor/watermark, cache-based authorization, or second lifecycle DAG. The invocation-local prerequisite graph is selection input, not a separate workflow lifecycle. Deterministic normal-selection, closed-routing-debt, terminal-replay, candidate cleanup, and exceptional-recovery mechanics SHALL be implemented and tested in production executable surfaces rather than duplicated as a second natural-language classifier for the model.

#### Scenario: One active workflow is missed by a partial search

- GIVEN repository durable state contains one open formal active workflow
- AND a partial query fails to enumerate it
- WHEN pre-activation work is also present
- THEN the partial query is not proof of zero formal WIP
- AND incomplete enumeration produces `FAIL_CLOSED`
- AND pre-activation work cannot be selected from that incomplete evidence

#### Scenario: Complete enumeration selects the sole active workflow

- GIVEN current open-Issue enumeration is provenance-qualified and complete
- AND current closed-routing-debt enumeration is provenance-qualified and complete
- AND exactly one open formal active workflow exists and is qualified as runnable
- AND no closed-routing debt candidate exists
- AND one or more routed pre-activation Issues also exist
- WHEN workflow-dynamic dispatch performs normal classification
- THEN only the runnable formal workflow is selected
- AND its current routing tuple determines the exact invocation Role/Action
- AND no queued Explore or Propose action begins

#### Scenario: Clear sole formal workflow does not require detailed closed-history forensics

- GIVEN current open-Issue and closed-routing-debt enumeration are provenance-qualified and complete
- AND exactly one open formal active workflow exists and is qualified as runnable
- AND no closed-routing debt candidate exists
- AND historical terminal workflows exist in the repository
- WHEN normal dispatch selects work
- THEN it authorizes the sole runnable formal workflow without enumerating or fetching retired historical terminal workflow evidence merely for that selection
- AND historical closed workflow state cannot override the current open formal winner by prose or stale context

#### Scenario: Sole formal workflow with a possible closed unfinished conflict does not fast-path authorization

- GIVEN current open-Issue and closed-routing-debt enumeration are provenance-qualified and complete
- AND exactly one open formal active workflow A exists
- AND a different closed Issue is classified as unfinished closed-routing debt
- WHEN workflow-dynamic dispatch evaluates authorization
- THEN dispatch returns `FAIL_CLOSED`
- AND it does not execute A or reopen the closed Issue into a second formal workflow

#### Scenario: Sole formal workflow can be paused for proven terminal debt cleanup

- GIVEN exactly one open formal active workflow exists
- AND current debt classification proves a different closed routed Issue is already terminal/retired
- AND the evidence required for that terminal classification is complete and non-contradictory
- WHEN workflow-dynamic dispatch selects the next safe bounded action
- THEN it may authorize only that exact closed Issue as `Lead / resolve-question` for candidate-local routing retirement
- AND the open formal workflow is not executed concurrently by that authorization
- AND the closed Issue is not reopened
- AND a later fresh dispatch resumes ordinary formal work only after debt is freshly cleared

#### Scenario: Formal zero with clear history proceeds without detailed forensics

- GIVEN current open-Issue and closed-routing-debt enumeration are provenance-qualified and complete
- AND open formal cardinality is zero
- AND no closed-routing debt candidate exists
- AND one or more eligible pre-activation candidates exist
- WHEN workflow-dynamic dispatch reaches pre-activation selection
- THEN it does not enumerate or fetch retired historical terminal workflow evidence merely to re-prove completion
- AND it selects the deterministic combined pre-activation winner
- AND the selected tuple remains subject to the normal fresh action-entry identity precondition

#### Scenario: Formal zero with no queued work and no debt returns no work

- GIVEN current open-Issue and closed-routing-debt enumeration are provenance-qualified and complete
- AND open formal cardinality is zero
- AND no closed-routing debt candidate exists
- AND no eligible pre-activation candidate exists
- WHEN workflow-dynamic dispatch evaluates repository work
- THEN it returns `NO_WORK` without historical terminal-workflow reconstruction
- AND the durable decision includes the bounded machine-owned no-work reason required by the no-API decision contract

#### Scenario: Possible closed unfinished conflict still enters detailed recovery

- GIVEN current closed-routing-debt enumeration is provenance-qualified and complete
- AND exactly one closed Issue retains a coherent nonterminal workflow routing identity
- AND open formal cardinality is zero
- WHEN workflow-dynamic dispatch evaluates authorization
- THEN it performs bounded detailed exceptional recovery for that exact Issue only
- AND qualifying or genuinely indeterminate recovery state preserves the existing recovery/fail-closed semantics

#### Scenario: Exceptional recovery runs before pre-activation selection

- GIVEN complete current open-Issue state contains zero formal workflows
- AND one or more open pre-activation candidates exist
- AND at least one closed-routing debt candidate exists
- WHEN workflow-dynamic dispatch reaches the admission boundary
- THEN it resolves only a safely executable candidate-bound debt action before authorizing the queue winner
- AND unfinished or genuinely indeterminate debt blocks pre-activation
- AND the queue is evaluated only after current debt is cleared or safely reduced to the one qualifying recovery candidate

#### Scenario: No formal or queued work still checks recoverable closed workflow state

- GIVEN complete current open-Issue state contains zero formal workflows and no eligible pre-activation candidate
- AND exactly one closed-routing debt candidate exists
- WHEN workflow-dynamic dispatch evaluates whether the repository has no work
- THEN it executes detailed exceptional classification for that candidate before returning `NO_WORK`
- AND a qualifying premature-close candidate is selected for `Lead / resolve-question` instead of being stranded
- AND a proven terminal/retired candidate is selected only for candidate-local routing retirement
- AND genuinely indeterminate required evidence produces `FAIL_CLOSED`

#### Scenario: Equivalent duplicate terminal journals are one terminal fact

- GIVEN detailed debt classification evaluates a closed workflow with two or more valid canonical `LIFECYCLE_COMPLETE` journals
- AND every journal identifies the same coordination Issue, immutable Change, `Lead / finalize-archive` action, and terminal result
- AND any recorded terminal revision/Archive identities are compatible and non-conflicting
- WHEN terminal evidence is classified
- THEN the journals are treated as idempotent at-least-once replay of one terminal fact
- AND terminal evidence is `terminal-history`
- AND duplicate journal count alone cannot block unrelated legal current work after routing debt is retired

#### Scenario: Contradictory terminal identities remain fail closed

- GIVEN detailed debt classification evaluates multiple otherwise valid terminal journals
- AND those journals disagree on an immutable terminal revision, Archive identity, or another required terminal fact
- WHEN terminal evidence is classified
- THEN terminal evidence is `INDETERMINATE`
- AND the affected debt boundary fails closed
- AND the model does not choose which terminal journal to trust

#### Scenario: Pre-activation Explore revalidates runnable selection before substantive research

- GIVEN normal classification identifies an open `Lead / explore-change + Change: unset` Issue as the deterministic combined-queue winner
- AND current closed-routing-debt enumeration was complete and empty
- AND before substantive Explore begins another runnable formal workflow or closed-routing debt candidate appears, or completeness can no longer be established
- WHEN `explore-change` consumes its fresh action-entry identity precondition
- THEN it does not continue from the earlier candidate-local selection
- AND it fails closed and reconstructs current executable dispatch

#### Scenario: Two runnable formal workflows select exactly one Action

- GIVEN complete current open-Issue state contains two valid-routing runnable Issues with persisted non-`unset` Change identities
- WHEN a Scheduled Task wakes in `workflow-dynamic` mode
- THEN production dispatch selects exactly one current Action using earliest creation order then Issue number
- AND the other workflow is preserved unchanged
- AND if one becomes suspended, it is excluded regardless of its age
- AND a later fresh dispatch recomputes eligibility without manufacturing cardinality one

#### Scenario: Indeterminate enumeration cannot authorize work

- GIVEN the available current open-Issue or closed-routing-debt read is capped, incomplete, provenance-invalid, or otherwise cannot prove enumeration completeness
- WHEN normal dispatch derives current formal/debt state
- THEN classification is fail-closed
- AND neither formal action execution nor pre-activation intake is authorized from that evidence

#### Scenario: Action-specific evidence is not a global selection prerequisite

- GIVEN production dispatch has selected one exact formal Issue routed to `Reviewer / review-openspec`
- AND that action later requires OpenSpec artifacts, exact validation evidence, review-specific provenance, and an older Issue comment under its existing reconstruction contract
- WHEN global Issue selection is performed and the mapped Reviewer action subsequently starts
- THEN those review-specific resources and the older comment are not required to identify the Issue/Role/Action
- AND after `AUTHORIZE`, Reviewer reconstructs every one of those required inputs under the unchanged mapped-action contract
- AND dispatch optimization does not filter, truncate, latest-only select, summarize away, or substitute for that older required comment or any other action-required durable evidence

#### Scenario: Maintainer corrects an invalid dependency observation

- GIVEN Scheduled dispatch previously returned `FAIL_CLOSED` because qualified prerequisite evidence was invalid
- AND an authorized maintainer or Lead appends a corrected declaration after fresh evidence
- WHEN a later Scheduled Task wakes
- THEN it reconstructs current repository state from authoritative GitHub observations
- AND executes production dispatch again
- AND it does not inherit a previously guessed winner or stale routing/readiness evidence

#### Scenario: Nonterminal workflow Issue is closed prematurely and safely recoverable

- GIVEN open formal cardinality is zero
- AND exactly one closed coordination Issue remains as closed-routing debt with a persisted non-`unset` Change and an otherwise legal nonterminal routing identity
- AND detailed exceptional evidence proves the Change remains unfinished
- AND no valid terminal completion or qualifying Human termination/non-resumption decision exists
- AND no second closed-routing debt candidate exists
- WHEN the exceptional recovery boundary classifies current state
- THEN the stale routed action is not executed while the Issue is closed
- AND pre-activation work is not selected
- AND that Issue is selected for `Lead / resolve-question`
- AND Lead may reopen only the same Issue without changing its immutable Change identity or preserved nonterminal routing identity
- AND the recovery invocation does not execute the preserved normal action

#### Scenario: Premature close cannot be recovered unambiguously

- GIVEN a closed-routing candidate has missing or contradictory lifecycle evidence, a qualifying Human termination decision, another open formal workflow, another closed-routing debt candidate, or incomplete recovery provenance
- WHEN detailed exceptional recovery evaluates reopen eligibility
- THEN Lead does not reopen the Issue by inference
- AND unfinished or indeterminate debt remains fail closed
- AND the repository uses existing diagnosis or Human-escalation semantics rather than creating a generic recovery state

#### Scenario: Legacy routed terminal history drains through the existing owner

- GIVEN current acquisition finds multiple pre-existing closed Issues that still retain workflow routing labels
- AND detailed executable classification proves at least one candidate terminal/retired with complete non-contradictory evidence
- WHEN workflow-dynamic dispatch selects cleanup work
- THEN it authorizes at most one exact terminal/retired candidate as `Lead / resolve-question`
- AND Lead may request removal only of that candidate's remaining workflow routing labels
- AND repository-owned application fresh-reauthorizes each narrow removal against the same current candidate/disposition
- AND no other historical Issue is mutated by that invocation
- AND later invocations repeat from fresh current debt until terminal debt is drained or unresolved evidence requires fail-closed handling

#### Scenario: Multiple unfinished or ambiguous debt candidates fail closed

- GIVEN current closed-routing-debt enumeration finds more than one candidate
- AND at least two candidates are unfinished or one or more required candidate dispositions are indeterminate
- WHEN workflow-dynamic dispatch evaluates safe debt resolution
- THEN it returns `FAIL_CLOSED`
- AND it does not choose an unfinished candidate to reopen by Issue number or model judgment
- AND it does not perform a bulk cleanup mutation

### Requirement: Durable qualified carrier outcome gates continuation

The external Scheduled Task consumes only a repository-produced, schema-valid dispatch artifact. It does not invent a target, plan, operation, or successor. Before any connector write it fresh-reads the exact target and verifies the plan precondition; after a connector call or exception it fresh-reads and compares the exact expected postcondition.

When the existing Application effect owner can perform the exact operation
under the same authority and with equivalent proven preconditions and readback,
a migrated effect SHALL NOT enter a separate external relay merely to create a
plan report, receipt or checkpoint. For a retained external actuator with a
distinct authority, each handoff SHALL still be necessary, exact and bound to
the original intent; one qualified repository-authoritative outcome and fresh
postcondition proof are required before continuation. For retained legacy
comment-report paths the following schema, prior-request history and original
lineage checks apply without relaxation.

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

The bridge SHALL match every report field to the exact accepted intent, continuation, application recovery artifact, carrier artifact, Plan-ID and operation. It releases one exact continuation only for one valid `COMPLETE` report whose observed precondition agrees with the qualified plan. It then reauthorizes and rechecks canonical postconditions. Other report outcomes do not continue or retry the same plan.

Before emitting another legacy carrier handoff, the bridge SHALL inspect every earlier trusted `DISPATCH_REQUEST` comment on the runtime shard. A same-plan handoff without one exact durable outcome, an orphan request, an incomplete run, an ambiguous run, or an unreadable artifact fails closed. A later fail-closed dispatch cannot erase an older unresolved plan. The bridge never merges legacy application runs by shared accepted-decision hash or continuation correlation. The runtime shard is the issue from the current `DISPATCH_REQUEST` event. Evidence lookup SHALL paginate that issue's complete comment history without a `since` date or fixed recent-comment window; it SHALL use that complete history for continuation transports, carrier outcome reports, and prior dispatches. The repository-wide 30-day scan MAY remain for recent ingress discovery, but it is not an evidence-retention boundary. If the current request is absent from the complete shard history or any page cannot be read, the bridge SHALL fail closed.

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
- THEN it emits no carrier write and no continuation
- AND it preserves the precise carrier-outcome blocker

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

## REMOVED Requirements

### Requirement: Missing current-day Runtime shard uses a bounded event-triggered Check-in handoff

**Reason**: Missing a current-day transport shard is not an eligibility or
authorization boundary for migrated work. Remove the universal pre-dispatch
Check-in requirement, not the evidence or safe handling of legacy requests.

**Migration**: The existing bounded Check-in behavior and scenarios continue
under `Daily control shards are bounded transport only` for qualified legacy
traffic until the proven compatibility and retirement conditions apply. No
history, pending effect, or old obligation is removed by this delta.
