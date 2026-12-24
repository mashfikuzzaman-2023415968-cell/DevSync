"""Decision templates (policy 10.2 and 14.4, D383). They prefill the finding, the decision and the
reason of a decision record as text an admin edits. A template never chooses the outcome, the
evidence, whom a finding is against, or a check: those are done by hand for every case."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DecisionTemplate:
    key: str
    situation: str  # as policy 10.2 words it, or the example's title in 14.4
    finding: str
    decision: str
    reason: str


TEMPLATES: tuple[DecisionTemplate, ...] = (
    DecisionTemplate(
        key="payment_client_responsible",
        situation="Payment dispute, client responsible",
        finding="The milestone met the documented acceptance criteria.",
        decision="Payment release is authorized through the applicable platform process.",
        reason="No supported contractual basis for withholding the payment was established.",
    ),
    DecisionTemplate(
        key="scope_additional_work",
        situation="Scope dispute, additional work requested",
        finding="The requested feature was not included in the original project scope.",
        decision=(
            "Both parties must agree on additional compensation and revised deadlines before "
            "the additional work is required."
        ),
        reason="The original scope cannot be unilaterally expanded.",
    ),
    DecisionTemplate(
        key="approved_payment_refused",
        situation="Client refuses an approved milestone payment without valid grounds",
        finding="The milestone was approved and no valid ground for refusing payment was shown.",
        decision="The payment is released through the platform's payment process.",
        reason="An approved milestone is payable under the agreement.",
    ),
    DecisionTemplate(
        key="work_fails_requirements",
        situation="Developer submits work that clearly fails agreed requirements",
        finding=(
            "The submitted work does not meet the acceptance criteria listed in this decision."
        ),
        decision=(
            "The developer makes the listed revisions, or the agreed rejection procedure applies."
        ),
        reason="The agreement makes acceptance depend on these criteria.",
    ),
    DecisionTemplate(
        key="new_requirements_added",
        situation="Client adds substantial new requirements without agreement",
        finding="Substantial new requirements were added without an agreed change.",
        decision="A plan change must be agreed before any of the added work is required.",
        reason="Work outside the agreed scope needs both sides' approval.",
    ),
    DecisionTemplate(
        key="deadline_with_blocker",
        situation="Developer misses a deadline but communicates a reasonable blocker",
        finding=(
            "The deadline was missed and the developer reported a reasonable blocker in time."
        ),
        decision="More time is allowed, as set out in this decision.",
        reason="The delay was communicated and its cause was reasonable.",
    ),
    DecisionTemplate(
        key="repeated_missed_deadlines",
        situation="Developer repeatedly misses deadlines without communication",
        finding=(
            "Deadlines were missed repeatedly without communication, as the project records show."
        ),
        decision="A warning is given, or the project is ended, as set out in this decision.",
        reason="The agreement asks for timely work and early notice of delays.",
    ),
    DecisionTemplate(
        key="review_delayed",
        situation="Client delays review without justification",
        finding="The client delayed the review without a stated reason.",
        decision="The agreed review procedure applies to the submitted work.",
        reason="The agreement sets the review period.",
    ),
    DecisionTemplate(
        key="project_abandoned",
        situation="Either party abandons a project",
        finding=(
            "One party stopped taking part in the project for the period shown in the records."
        ),
        decision=(
            "Completed work, payments due and the agreement's termination terms are applied as "
            "set out in this decision."
        ),
        reason="The other party cannot be left waiting without a remedy.",
    ),
    DecisionTemplate(
        key="confidentiality_breach",
        situation="A party shares confidential information without authorization",
        finding="Confidential information was shared without authorization.",
        decision="The sanction and directions set out in this decision apply.",
        reason="The agreement and the policy protect confidential information.",
    ),
    DecisionTemplate(
        key="fabricated_evidence",
        situation="A party submits fabricated evidence",
        finding="An item submitted as evidence appears not to be genuine.",
        decision="The item is given no weight here and a separate misconduct case is opened.",
        reason="Decisions must rest on genuine evidence, and the person concerned must be heard.",
    ),
    DecisionTemplate(
        key="harassment_or_threats",
        situation="Harassment or credible threats occur",
        finding="The records show harassment or a credible threat.",
        decision=(
            "Protective measures apply at once, and the sanction set out in this decision follows."
        ),
        reason="Everyone must be able to work without threats.",
    ),
)
BY_KEY = {t.key: t for t in TEMPLATES}
