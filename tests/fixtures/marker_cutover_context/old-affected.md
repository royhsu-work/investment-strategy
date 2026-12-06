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
