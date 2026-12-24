## ADDED Requirements

### Requirement: Governance authority has one owner per native work responsibility

Normative governance SHALL be read from current default branch. Canonical OpenSpec and approved material artifacts own meaning; repository executable chooser owns deterministic selection; existing trusted writer owns exact native authorization and mutation; native work facts own observable progress, skills own procedures and Lead/Reviewer/Executor own semantic responsibility, Human owns reserved decisions. No prose topology, persisted route, second selector, mailbox, or carrier progress authority. Human-readable views SHALL remain derived/non-authoritative and cannot grant progress or authority. Quality and trusted exact review remain independent; external cadence is transport only. README is orientation, agents/AGENTS.md shared execution invariants, applicable Skill procedure, current default-branch executable chooser selection, trusted writer actual mutation authorization and observation, OpenSpec approved meaning, external product schedule cadence. A consumer MUST reuse the applicable authoritative evidence rather than reproduce the same normative decision; documentation SHALL link to owners and avoid copy synchronization. Source tests verify behavior rather than prose topology.

#### Scenario: Skill, view and schedule do not select or authorize
- GIVEN conflict among a rendered workflow, local skill advice, historical route or scheduling metadata and current default-branch authority and native facts
- WHEN normal work is considered
- THEN the one chooser determines eligible useful work and the narrow writer independently checks exact affected-source authority
- AND the other surfaces cannot choose a successor or grant mutation.

#### Scenario: Mutation actuator cannot become an orchestration owner
- GIVEN an applicable native operation needs a separate actuator
- WHEN invoked by the authorized writer
- THEN it performs only that exact allowed operation and returns actual observations
- AND no independent workflow, progress metadata, approval or successor comes from the actuator.

### Requirement: Repository Skills preserve standard anatomy and bounded responsibility provenance

Every repository-authored Skill package under `agents/skills/` that is consumed as a Skill SHALL provide a `SKILL.md` with YAML frontmatter containing at least a stable `name` and a trigger-oriented `description` consistent with the Skill's actual bounded responsibility. Adding standard Skill metadata MUST NOT itself expand selection, responsibility authority, Human authority, or approved work semantics.

When a repository Skill materially derives from, adapts, decomposes, or composes behavior from an actual upstream Skill, the repository SHALL keep reproducible Skill-local provenance identifying the upstream repository, exact Skill path, and immutable upstream revision inspected. That provenance SHALL classify the local relationship and SHALL record every material local Add, Delete-or-omit, and Modify responsibility difference with a concrete repository policy, role split, environment/tool, or ownership reason and a maintenance implication.

A repository-original Skill with no actual upstream Skill equivalent MUST NOT invent an upstream mapping merely to satisfy provenance uniformity. Reusable upstream responsibility moved to another local owner SHALL identify that owner rather than appearing as an unexplained omission.

#### Scenario: Mapped repository Skill lacks standard frontmatter

- GIVEN a repository-authored mapped Skill has executable work procedure content
- AND its `SKILL.md` does not contain required YAML frontmatter with `name` and `description`
- WHEN repository Skill-conformance regression evaluates the Skill
- THEN the Skill fails structural conformance
- AND the repository does not treat historical routing metadata elsewhere as a substitute for standard Skill anatomy

#### Scenario: Standard metadata preserves existing responsibility authority

- GIVEN an applicable work Skill receives standard `name` and `description` frontmatter
- WHEN the normalized Skill is consumed by Scheduled-Agent execution
- THEN its applicable procedure, responsibility, approved scope and evidence meaning remain governed by the current default branch and appropriate Skill; no selection or effect authority derives from metadata
- AND the metadata does not create a new selection mechanism or broaden the Skill's legal mutation scope

#### Scenario: OpenSpec-derived Skill records immutable responsibility provenance

- GIVEN a repository Skill materially adapts an upstream OpenSpec Skill
- WHEN its provenance is inspected
- THEN the record identifies the upstream repository, exact Skill path, and immutable revision
- AND it classifies the local relationship such as semantic adaptation or repository-specific composition
- AND every material local addition, omission, or modification states the concrete reason and maintenance implication

#### Scenario: Upstream responsibility is intentionally decomposed across repository owners

- GIVEN an upstream Skill responsibility is split across repository Lead, Reviewer, Executor, automation, or multiple mapped Skills
- WHEN the local delta ledger records that difference
- THEN it identifies the exact local owner of each moved responsibility
- AND explains the repository role/stage or environment reason for the decomposition
- AND the decomposition is not represented as unexplained upstream drift

#### Scenario: Repository-original Skill has no upstream equivalent

- GIVEN a repository Skill implements a repository-specific responsibility with no actual upstream Skill equivalent
- WHEN provenance requirements are evaluated
- THEN the repository records or classifies it as repository-original where needed for maintenance
- AND it does not fabricate an upstream path, commit, or semantic mapping

#### Scenario: Future upstream refresh can distinguish intentional local deltas

- GIVEN a later maintainer compares a repository Skill with a newer upstream Skill revision
- WHEN they inspect the Skill-local provenance and delta ledger
- THEN they can distinguish unchanged upstream responsibility from intentional local additions, omissions, and modifications
- AND unexplained differences remain review findings rather than being accepted as historical customization

### Requirement: Independent implementation review findings bind approved scope and observable closure

For independent implementation review, every blocking Finding SHALL identify (1) the violated Human-approved requirement or currently applicable invariant, (2) reproducible or inspectable evidence tied to the exact reviewed revision, (3) the delivery stage and gate whose current exit criterion is unsatisfied, and (4) an observable, testable closure condition. The Reviewer MUST separate a demonstrated defect from a suggested implementation mechanism and MUST evaluate an alternate implementation or valid counterevidence against the same original closure condition. A suggestion or advisory improvement MUST NOT become an additional binding requirement without an approved semantic/scope change.

For Executor, a Reviewer Finding SHALL be independently checked against approved meaning, exact evidence and the applicable delivery stage before code or Skill changes. Executor SHALL correct only substantiated, in-scope defects with the smallest sufficient implementation and SHALL verify the original failure/counterexample or equivalent evidence. Executor MUST retain contradictory evidence or a demonstrated alternative in the existing review record for independent Reviewer adjudication and MUST NOT self-clear Reviewer PASS. If correction requires materially changing approved semantics, responsibility or scope, Executor MUST stop and return the material question to Lead for authorized semantic correction and renewed independent semantic acceptance before implementation resumes. Existing exact-head review, required downstream checks, non-idempotent no-replay, and mutation authorization remain in force.

#### Scenario: Current materialization preimage contradicts the requested write

- GIVEN the currently reviewed materialization requests a path whose intended exact preimage does not match current observed content, as in PR #455
- WHEN Reviewer judges the relevant materialization/safety gate
- THEN the mismatched preimage is a substantiated `CONTRADICTORY` condition and the original actual preimage and requested-effect evidence are preserved
- AND zero unauthorized Git mutations are accepted as closure
- AND Reviewer does not require a preferred alternative mechanism if an independently proven correction satisfies the same invariant and closure condition

#### Scenario: RED-stage diagnostic is assessed at its own stage boundary

- GIVEN an approved RED-stage counterexample is under review, as in PR #453
- WHEN the observed failure is the intended failure caused by the missing target behavior
- THEN Reviewer evaluates that RED evidence against RED's exit criterion
- AND Reviewer MUST NOT block RED merely because later GREEN, regression, type-check or merge gates have not yet completed
- AND those later-stage gates remain mandatory at their own applicable boundaries

#### Scenario: Historical UNKNOWN does not grant replay or perpetual unrelated blockage

- GIVEN an earlier accepted non-idempotent Effect has an unresolved historical `UNKNOWN`, as in Issue #435
- AND a separately authorized correction is proposed without replaying that original Effect
- WHEN Reviewer considers whether the historical uncertainty blocks the correction
- THEN the original non-idempotent Effect remains subject to no-replay and no unfounded inference of completion or absence is made
- AND a blocking Finding identifies the concrete currently conflicting target/effect and observable release condition rather than relying only on hypothetical historical uncertainty
- AND the affected unresolved effect remains under its actual no-replay and applicable authority/postcondition boundary

#### Scenario: Executor produces counterevidence or a valid alternative repair

- GIVEN Reviewer has recorded a blocking Finding with an approved invariant, exact revision, stage and observable closure condition
- AND Executor independently verifies the evidence and produces either an in-scope alternative fix or counterevidence
- WHEN implementation is submitted for independent re-review
- THEN the Reviewer adjudicates against the original closure condition, not a newly preferred mechanism
- AND Executor does not mark its own Finding resolved or expand the scope
- AND any material spec or approved-scope change is returned to Lead for authorized semantic correction and renewed independent semantic review

## MODIFIED Requirements

### Requirement: Reviewer and Executor use ownership boundaries during changes

Reviewer SHALL treat duplicate normative authority, stale copies, and ownership drift within the current change scope as reviewable governance defects. Executor SHALL modify only the authorized authoritative surface for a rule category and SHALL update dependent references only when needed, rather than maintaining parallel normative copies.

#### Scenario: Change modifies a shared runtime invariant

- GIVEN an approved change modifies a cross-role runtime invariant
- WHEN Executor implements it
- THEN the authoritative shared governance surface is modified
- AND role/skill files are changed only for references or true responsibility-specific specialization
- AND Reviewer checks that no stale competing normative copy remains in the affected scope

### Requirement: Skill maintenance uses bounded progressive disclosure and existing authority layers

Repository Skill authoring and maintenance SHALL keep each `SKILL.md` focused on the executable procedure for its bounded applicable work. Conditionally needed detail MAY be moved to clearly referenced bundled/shared resources when that improves progressive disclosure, and guidance reused by multiple Skills SHOULD be extracted to one reusable source when genuine cross-Skill reuse exists.

Skill resources MUST NOT become a competing owner for shared Scheduled-Agent runtime invariants or role authority. Shared runtime invariants remain owned by `agents/AGENTS.md`; Lead, Reviewer and Executor semantic authority remains owned by repository governance; responsibility guidance may be provided in `agents/roles/*` without persistent routing authority; procedure for that work remains owned by the applicable Skill.

External mutable Skill-authoring references MAY inform a governed change, but scheduled runtime MUST NOT depend on fetching or obeying those external sources as authority. Adopted behavior SHALL be represented in current default-branch repository governance/artifacts before it can govern execution.

#### Scenario: Skill grows with conditionally needed detail

- GIVEN a mapped Skill contains detail needed only for a specific execution condition
- WHEN keeping that detail inline would make the main procedure unnecessarily large or obscure the common path
- THEN the Skill may reference a bundled or shared resource loaded only for that condition
- AND the main `SKILL.md` retains the responsibility's compact executable procedure

#### Scenario: Guidance is shared by multiple Skills

- GIVEN materially identical procedural guidance is needed by multiple Skills
- WHEN maintaining copies would create synchronization-by-convention
- THEN the repository prefers one explicit reusable guidance source with clear loading conditions
- AND does not move shared runtime invariants or role authority into that Skill resource

#### Scenario: External skill guidance changes upstream

- GIVEN an external Skill-authoring reference changes after repository approval
- WHEN a Scheduled Agent executes repository work
- THEN the external change does not alter runtime behavior
- AND any adopted update must enter the repository's governed change lifecycle before becoming authoritative

### Requirement: Repository-specific Skill governance remains explicit and separate from the vendored baseline

Repository-specific authority and integration guidance needed when using the adopted `skill-creator` SHALL remain clearly identified as repository-authored local content and SHALL NOT be represented as unchanged Anthropic upstream content. The repository SHALL preserve the existing authority ownership boundaries: shared Scheduled-Agent runtime invariants remain owned by `agents/AGENTS.md`, semantic responsibility remains owned by repository governance, and applicable Skills own their bounded procedure and evidence meaning without selection or mutation authority.

Repository-specific guidance MAY be a progressive-disclosure resource beneath `agents/skills/skill-creator/` when it is needed specifically while composing that reusable Skill. The repository MUST record such local additions in the Added ledger with their concrete repository reason. A root-level pseudo-skill document MUST NOT be retained solely as a duplicate general Skill-authoring baseline once its material repository-only guidance has a clear local owner under the adopted Skill.

#### Scenario: Local governance must accompany the upstream baseline

- GIVEN the repository has authority boundaries that are not part of Anthropic's upstream package
- WHEN a governed responsibility composes `skill-creator` for repository work
- THEN the applicable repository-authored governance resource is loaded as a local specialization
- AND the upstream `SKILL.md` is not rewritten merely to embed those repository-specific rules

#### Scenario: Provenance is inspected later

- GIVEN a later maintainer needs to compare the vendored Skill with its upstream baseline
- WHEN they read the repository-owned provenance metadata
- THEN they can distinguish the pinned upstream files from every repository-authored Added / Deleted / Modified difference
- AND every difference has a durable reason instead of relying on conversation memory

#### Scenario: Existing root skill-maintenance guidance is superseded as a baseline

- GIVEN the original Anthropic `skill-creator` is adopted as the standard reusable baseline
- AND material repository-only guidance from `agents/skills/skill-maintenance.md` is preserved under a clear local owner
- WHEN the adoption is implemented
- THEN the root pseudo-skill document is removed rather than retained as a parallel Skill-authoring baseline

### Requirement: Governed Skill work composes skill-creator without changing action authority

Existing governed work SHALL conditionally load the default-branch `skill-creator` when its current scope materially investigates, specifies, authors, modifies, or reviews repository Skill artifacts. The reusable Skill SHALL provide Skill-creation/maintenance procedure and evaluation guidance only; it MUST NOT create a new selection mechanism, determine current work, override the applicable Skill, or acquire semantic/mutation authority.

Unsupported optional upstream mechanics such as a required external CLI, browser, or subagent facility MUST NOT become an unconditional prerequisite for ordinary repository workflow. Governed work SHALL use applicable supported portions of the adopted Skill and SHALL follow its available-environment fallback when the pinned upstream procedure provides one; higher-authority repository/system constraints continue to apply.

#### Scenario: Lead explores a repository Skill problem

- GIVEN `Lead / explore-change` is legally selected for a problem about repository Skills
- WHEN the Lead investigates Skill anatomy, composition, or maintenance behavior
- THEN it conditionally loads the default-branch `skill-creator`
- AND `Lead / explore-change` remains the owner of Explore authority and disposition

#### Scenario: Lead specifies a repository Skill change

- GIVEN `Lead / propose-change` is authoring a formal change whose target materially includes repository Skills
- WHEN it develops the proposal/spec/design/tasks
- THEN it conditionally consumes the default-branch `skill-creator` as Skill-domain procedure/evidence
- AND OpenSpec authoring authority remains with the mapped Propose action and applicable repository governance

#### Scenario: Executor modifies a repository Skill

- GIVEN `Executor / implement-change` has an approved task that creates or modifies repository Skills
- WHEN it performs that task
- THEN it conditionally loads the default-branch `skill-creator` and applicable local Skill-governance specialization
- AND it changes only the approved scope under the mapped implementation action

#### Scenario: Reviewer evaluates Skill-related work

- GIVEN an OpenSpec or implementation review materially concerns repository Skill artifacts
- WHEN Reviewer performs the applicable governed review
- THEN Reviewer may conditionally load the default-branch `skill-creator` to evaluate the Skill-domain contract
- AND Reviewer still produces only the result authorized by the mapped review action

#### Scenario: Optional upstream evaluation facility is unavailable

- GIVEN the adopted upstream Skill describes an optional evaluation mechanism that requires an unavailable CLI, browser, or subagent capability
- WHEN a governed repository action does not require that optional mechanism to satisfy its approved acceptance criteria
- THEN the action does not invent a new runtime dependency or fail solely because that optional facility is unavailable
- AND it uses the pinned Skill's applicable fallback or omits the explicitly conditional facility

### Requirement: Test-first delivery and independent engineering review preserve observable behavior

For executable feature or defect-correction work, Executor SHALL use the repository-owned TDD procedure to develop one observable behavior at a time through a relevant public test seam: a test with independently derived expected behavior, an intended target RED before implementation, and the minimum sufficient implementation yielding GREEN. The next behavior cycle SHALL follow the prior cycle rather than batching tests and implementation horizontally. A test double SHALL preserve the contract of the substituted boundary; implementation-coupled tests SHALL NOT be used as a substitute for relevant observable behavior coverage.

For each executable behavior developed under this requirement, actual repository-supported CI evidence SHALL establish that the test was executed against a revision before the target implementation and failed for the missing or incorrect target behavior, and that the corrected behavior subsequently passes. Static, syntax, import, setup, fixture and unrelated failures MUST NOT qualify as intended RED. A test added only after implementation MUST NOT be reported as Test First. Previously developed behavior retains its actual history; prior verified work MUST NOT be replayed merely to fabricate retrospective RED evidence. The existing approved CI-only, static-first and normal development iteration contracts remain applicable; this requirement MUST NOT add a CI mode, runner, durable TDD state or new selection mechanism. A test cycle may save durable partial work but does not establish actual task completion; current qualified task criteria and applicable exact-revision, full regression/quality, independent review and publication gates remain required.

For material changes to Skill or procedural decision behavior with no new executable behavior, the changed behavior SHALL be evaluated using applicable Skill/config inputs, fixed discriminating cases and actual before/after decisions, not a claim of executable CI RED. Non-material wording, formatting, reference-only or other documentation changes without changed procedural behavior do not require this evaluation. Existing mechanical verification and independent exact-revision review SHALL still apply. A text-presence assertion alone MUST NOT establish semantic Skill behavior. Unavailable execution evidence MUST NOT be represented as a successful test or used to reduce approved requirements.

Independent Implementation Review SHALL own proactive refactoring assessment of the exact reviewed implementation and test evidence. Executor SHALL retain responsibility for minimum sufficient correct implementation, actual regression correction and substantiated in-scope finding correction, not independent acceptance of its own work. Reviewer MUST NOT modify its own reviewed target or introduce a blocking condition for merely advisory improvement. Necessary corrections SHALL use the existing evidence-based finding closure contract, including independent re-review of the corrected exact revision.

OpenSpec Review and Implementation Review SHALL consume the repository-owned shared engineering knowledge appropriate to the reviewed stage. OpenSpec Review considers observable design and slice feasibility risks before implementation; Implementation Review considers actual implementation, architecture, test quality and refactoring opportunities. Engineering principles, design patterns, smells and general standards supplied as knowledge are advisory heuristics; they SHALL NOT create additional binding requirements, mechanical gates, fixed review checklists or mandatory item-by-item reports. Blocking findings remain governed by existing approved requirements or applicable invariants, exact evidence, stage and observable closure.

Within the affected scope, tests SHALL be retained, rewritten, consolidated or retired according to the existing authoring and review ownership rules. Retirement or replacement SHALL preserve still-applicable behavior, unique regression, supported compatibility and safety guarantees through verified equivalent or stronger coverage, or authoritative evidence of contract retirement. Tests MUST NOT be weakened, skipped or redefined merely to achieve GREEN, and obsolete implementation need not be preserved solely to satisfy obsolete assertions. The existing delivery evidence SHALL identify the affected guarantee, rationale and replacement or retirement evidence for independent review, without a new test registry or repository-wide cleanup obligation.

#### Scenario: A focused behavior establishes genuine Test First

- GIVEN an approved Slice requires multiple observable behaviors
- WHEN Executor develops one behavior through an agreed public seam and repository CI establishes the intended missing-behavior failure before implementation
- THEN Executor implements only enough behavior to achieve GREEN before the next behavior cycle
- AND the exact CI and revision evidence supports Test First
- AND partial work may be saved while qualified task completion remains subject to all required current criteria

#### Scenario: An unrelated failure or retrospective test does not establish RED

- GIVEN a failing test run is caused by a static, syntax, import, fixture, setup or unrelated regression failure, or the purported test-only revision already contains the target implementation
- WHEN the TDD evidence is assessed
- THEN the evidence does not qualify as intended Test First RED
- AND no successful RED or qualified task completion is manufactured

#### Scenario: Behavior test uses a representative public seam

- GIVEN an interface changes and an internal test double does not implement a required operation
- WHEN Executor and Reviewer assess the affected regression
- THEN they preserve the meaningful observable guarantee and correct the interface mismatch using an appropriate real collaborator or representative boundary substitute
- AND they do not remove the regression solely because an implementation-specific test double fails

#### Scenario: Skill behavior is evaluated without pretending Python RED

- GIVEN a governed change materially changes Skill or procedural decision behavior and introduces no new executable behavior
- WHEN Executor evaluates identical discriminating inputs before and after the relevant Skill change
- THEN the actual decisions and consulted source revisions establish the target semantic behavior evidence
- AND the existing mechanical quality gates and independent review remain required
- AND the semantic evaluation is not reported as executable CI RED

#### Scenario: OpenSpec Review examines a foreseeable delivery risk

- GIVEN a proposed Slice combines coupled interfaces and postpones behavior verification, while another plan has an appropriately small verifiable scope
- WHEN independent OpenSpec Review consumes the shared engineering knowledge and reviews the design and task plan
- THEN it can identify a demonstrable approved-requirement or delivery-feasibility violation before implementation
- AND a harmless alternative design or heuristic smell is advisory rather than a new acceptance gate

#### Scenario: Independent implementation review owns necessary refactoring assessment

- GIVEN the implementation has GREEN evidence and the exact reviewed revision contains an evidenced in-scope design or test defect
- WHEN Implementation Review assesses the revision
- THEN Reviewer records a substantiated finding using the existing closure contract
- AND Executor performs or substantiates the correction without self-clearing the finding
- AND independent Reviewer verifies closure on the exact corrected revision
- AND an unrelated aesthetic suggestion does not block PASS

#### Scenario: Superseded test differs from unique regression protection

- GIVEN an affected test asserts an obsolete implementation detail and another test protects a still-applicable unique safety or regression guarantee
- WHEN Executor evaluates test retirement and Reviewer independently inspects the evidence
- THEN the obsolete assertion may be retired with verified replacement coverage or authoritative contract retirement
- AND the unique applicable guarantee remains verified
- AND deleting or weakening a valid expectation merely to achieve GREEN is not accepted

## REMOVED Requirements

### Requirement: CarrierRequired is a hard invocation-exit boundary

**Reason:** Normal CarrierPlan/mailbox lifecycle is retired, not renamed. The replacement scheduled-agent-workflow native-effects and replacement requirements preserve the real missing-capability, exact authorization, unknown/no-replay and observed postcondition boundaries.

**Migration:** Reconcile genuinely unresolved affected native effects, stop obsolete normal producer/writers and delete dependent control paths. Historical evidence remains immutable. Independent engineering review and Test First remain governed by their existing requirements.

### Requirement: Governance rule categories have one authoritative surface

**Reason:** Old Action/role derivation, carrier plan and structured consequence consumers are retired. Preserve one authoritative owner, current default-branch governance, shared rule ownership, non-authoritative views and transport, and proportionality through the adopted native owner mapping and existing repository-governance requirements.

**Migration:** Replace only at the first actual activation with the complete adopted requirement `Governance authority has one owner per native work responsibility` in ADDED; retain immutable history and all still-applicable guarantees.

### Requirement: Repository Skills use standard anatomy and explicit provenance

**Reason:** Retire mapped Action authority as a Skill metadata contract. Preserve all ordinary standard anatomy and provenance guarantees; the approved scenario changes the authority vocabulary to actual bounded responsibility and explicitly denies metadata selection/effect authority.

**Migration:** Replace only at the first actual activation with the complete adopted requirement `Repository Skills preserve standard anatomy and bounded responsibility provenance` in ADDED; retain immutable history and all still-applicable guarantees.

### Requirement: Implementation review findings stay within approved scope and stage-specific closure

**Reason:** Retire accepted-materialization manifest as prerequisite/authority. Preserve current intended exact preimage contradiction, original actual observations, zero unauthorized writes, evidence-based finding closure, RED-stage and historical UNKNOWN handling.

**Migration:** Replace only at the first actual activation with the complete adopted requirement `Independent implementation review findings bind approved scope and observable closure` in ADDED; retain immutable history and all still-applicable guarantees.
