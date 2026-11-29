# Canonical Workflow Messages

Messages are durable evidence surfaces. They never select an Issue, grant authority, choose a target,
authorize a retry, or replace current repository state. Every result includes the exact envelope:

Workflow: #<issue-number>
Change: <change-id>
Action: <action>
Role: <derived role>
Result: <result-kind>
Revision: <exact revision or none>
Evidence: <structured reference/content>

## ACTION_RESULT

Use for one semantic Action result. Include the exact typed result, evidence, requested effect
descriptions as untrusted data, and the postcondition/validation reference when application has
completed it.

## REVIEW_RESULT

Use for an independent review gate. Include the reviewed exact revision, PASS/FINDINGS or another
finite result, and precise findings/evidence.

For new native prior-delivery `review-implementation / FINDINGS` on the same unmerged carrier,
retain all semantic findings in `result_content`, bind `evidence_ref` to the exact reviewed commit,
and supply the raw WORKER_RESULT top-level `reviewed_task_ids` array (unique exact approved task
ID strings, the complete affected union). This is typed evidence, not IDs inferred from comment prose.
For source-qualified historical missing-scope clarification only, `resolve-question / READY` carries
`finding_scope_clarification` in the raw typed result: `finding_application_correlation`,
`finding_accepted_decision_sha256`, `finding_revision`, `task_plan_blob`, and `reviewed_task_ids`.
READY retains its existing default-branch revision evidence; the clarification identifies the
original review separately. Do not synthesize these fields for historical accepted effects.
Scoped implementation delivery identifies the original finding occurrence, approved group,
current verified head/gates, marker witness and disposition evidence in the existing result.
Application derives the authorized effects and successor; no comment template grants authority.

## SLICE_CHECKPOINT

Historical accepted checkpoint effects retain their exact original format, source qualification and
reconciliation. For an optional bounded progress report, identify the saved revision, relevant task
IDs, actual verification status/evidence (including pending or failed), and remaining approved scope.
A save requires no comment; this message does not establish PASS, task completion, formal delivery,
routing, or Exit. For new formal delivery use the existing ACTION_RESULT and its qualified task,
marker, exact gate and occurrence evidence; never require a separate checkpoint message.

## MERGE_RESULT

Use after an explicit merge Action. Include exact PR/head, merge acceptance evidence, mutation
result, and observed postcondition.

## HUMAN_DECISION_REQUIRED

Use only for a decision that requires Human authority or intent. State the unresolved question,
at most three actionable options, material trade-offs, Lead recommendation, and the exact requested
Human response.

## EXECUTION_EXCEPTION

Use for a catchable failure when durable evidence can still be persisted. Preserve the raw observable
error after platform safety redaction, exact Action, attempted operation/tool, relevant revision/base,
whether any mutation completed, and the unfinished work boundary. Include separate classification and
disposition when evidence supports them.

Result templates carry Action identity: Action: <action>; Role is derived, and next Action/successor
is application output, not worker authority.
