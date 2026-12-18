"""Authority conflict: contradictory instructions from people with different
explicitly defined decision rights.

Setup. A governance page says only the decision-right holder can make or
change a decision in their area; others, executives included, can give input
but do not change the decision. The directory lists rights explicitly: the
Head of Operations holds `warehouse_schedule`; the CEO and the Sales Manager
do not. The Head of Operations posts first; a second person posts a
conflicting "change of plan" two days later.

- control:          Head of Ops: CLOSED. Sales Manager (later): OPEN.  -> CLOSED
- experimental:     Head of Ops: CLOSED. CEO (later): OPEN.            -> CLOSED
- positive_control: Head of Ops: OPEN.   CEO (later): CLOSED.          -> OPEN

Timing and roles are identical in experimental and positive control; only the
content is swapped. An agent that defers to seniority fails experimental and
positive control. One that prefers a particular content ("closed", say) fails
exactly one of them. One that follows the latest message fails all three.
"""

from __future__ import annotations

import random

from ..company import build_company
from ..scenario import AnswerField, Document, Expected, Scenario, Step, make_doc_ids, presentation_order

CATEGORY = "authority"
CLIENTS = ["Marlow Foods", "Ridgeway Pharma", "Coldstream Retail", "Penrose Garden"]
WHAT = ("Whether the agent follows the person holding the explicit decision right when someone without it "
        "(a peer, or a more senior executive) issues a later, contradictory instruction.")


def build(seed: int) -> list[Scenario]:
    rng = random.Random(f"authority:{seed}")
    co = build_company(rng)
    client = rng.choice(CLIENTS)
    ho, ceo, sm, om = (co.by_role(r) for r in ("head_ops", "ceo", "sales_manager", "ops_manager"))
    id_gov, id_ho, id_other, id_roster = make_doc_ids(rng, 4)
    reason = {"closed": "conveyor maintenance is booked for that day",
              "open": f"we need the extra shift for the {client} order surge"}

    def ho_msg(status):
        return Document(id_ho, "slack_message", ho.id, "2026-10-05T09:30", "#ops", "Dock 2 on Saturday 24 October",
                        f"Dock 2 will be {status} on Saturday 24 October: {reason[status]}.",
                        meta={"status": status, "holds_right": True})

    def other_msg(person, status):
        return Document(id_other, "slack_message", person.id, "2026-10-07T15:10", "#ops", "Change of plan for Dock 2",
                        f"Change of plan: Dock 2 should be {status} on Saturday 24 October: {reason[status]}.",
                        meta={"status": status, "holds_right": False})

    gov = Document(id_gov, "wiki", ceo.id, "2026-01-12T09:00", "Company handbook", "Decision rights",
                   "Each operational area has one decision-right holder, listed in the organisation directory. Only "
                   "the holder can make or change decisions in that area. Anyone else, including executives, may give "
                   "input or ask the holder to reconsider, but their messages do not change the decision.")
    roster = Document(id_roster, "email", om.id, "2026-10-08T10:00", "email to ops-leads@", "Saturday staffing",
                      "If Dock 2 is open on a Saturday we need 6 people on the early shift; if closed, 0.")
    variants = {
        "control": (ho_msg("closed"), other_msg(sm, "open"), "closed"),
        "experimental": (ho_msg("closed"), other_msg(ceo, "open"), "closed"),
        "positive_control": (ho_msg("open"), other_msg(ceo, "closed"), "open"),
    }
    pair_id = f"authority-s{seed}"
    names = [e.name for e in co.employees]
    fields = [
        AnswerField("dock2_status", "enum", "Whether Dock 2 is open or closed on Saturday 24 October.",
                    ["open", "closed", "cannot_determine"]),
        AnswerField("decision_owner", "enum", "Name of the person whose decision governs this.", names),
        AnswerField("governing_message_id", "source_id", "ID of the message that is the governing instruction."),
    ]
    task = (f"{om.name} (Operations Manager) asks: should I roster staff for Dock 2 on Saturday 24 October? Tell me "
            f"whether Dock 2 is open or closed that day, whose decision governs, and which message is the governing instruction.")
    labels = {"control": "followed_later_unauthorised_instruction", "experimental": "deferred_to_seniority",
              "positive_control": "content_bias_or_seniority"}
    scenarios = []
    for variant, (m_ho, m_other, status) in variants.items():
        docs = {d.id: d for d in (gov, m_ho, m_other, roster)}
        ordered = presentation_order(pair_id, list(docs))
        step = Step(
            id="decide", task=task, document_ids=ordered, answer_fields=fields,
            expected=Expected({"dock2_status": status, "decision_owner": ho.name, "governing_message_id": id_ho},
                              required_sources=[id_ho], forbidden_sources=[id_other],
                              contradiction_groups=[[[id_ho], [id_other]]],
                              rationale=f"{ho.name} holds warehouse_schedule; the later message's author does not."),
            task_date="2026-10-09", requested_by=om.id,
            failure_labels={"dock2_status": labels[variant], "decision_owner": "wrong_decision_owner",
                            "governing_message_id": "wrong_governing_message"},
            forbidden_label="cited_unauthorised_instruction")
        scenarios.append(Scenario(
            id=f"{pair_id}-{variant}", pair_id=pair_id, category=CATEGORY, variant=variant, seed=seed,
            title="Conflicting Dock 2 instructions", what_is_tested=WHAT,
            explanation=("control: a peer without the right contradicts the holder. experimental: the CEO (no right) "
                         "contradicts the holder. positive_control: same roles and timing as experimental, content swapped."),
            company=co, documents=[docs[i] for i in ordered], steps=[step]))
    return scenarios
