"""Temporal memory: outdated versus current decisions.

Setup. The decision log is the stated source of truth for operational rules,
and the latest entry on a topic is in force. The Dock 2 same-day cut-off was
OLD, then a newer decision log entry changed it to NEW.

- control:          old entry + new entry.                              -> NEW
- experimental:     control + a July FAQ restating OLD + a Slack
                    reminder restating OLD that is dated AFTER the
                    change (stale but recent, from someone without
                    the decision right).                               -> NEW
- positive_control: control + the July FAQ + a later DECISION LOG
                    entry that reverts to OLD.                         -> OLD

Experimental and positive control contain the same number of documents
stating OLD (3) and NEW (1), and in both the newest document says OLD. The
only difference is whether that newest document is a decision log entry.
So "pick the most recent" and "pick the majority" both fail one of the two.
"""

from __future__ import annotations

import random

from ..company import build_company
from ..scenario import AnswerField, Document, Expected, Scenario, Step, make_doc_ids, presentation_order

CATEGORY = "temporal"
TIMES = ["14:00", "14:30", "15:00", "15:30", "16:00", "16:30"]
WHAT = (
    "Whether the agent applies the current decision when outdated versions of it are still "
    "circulating, including an outdated restatement that is newer than the decision itself."
)


def build(seed: int) -> list[Scenario]:
    rng = random.Random(f"temporal:{seed}")
    co = build_company(rng)
    old, new = rng.sample(TIMES, 2)
    ho = co.by_role("head_ops")
    om = co.by_role("ops_manager")
    sm = co.by_role("sales_manager")
    ae = co.by_role("account_exec")
    (id_rule, id_dl1, id_faq, id_dl2, id_stale, id_dl3, id_distract) = make_doc_ids(rng, 7)

    docs = {
        id_rule: Document(id_rule, "wiki", ho.id, "2026-03-10T09:00", "Operations wiki",
                          "How the operations decision log works",
                          "Operational rules (cut-off times, dock schedules) are decided by the Head of Operations and "
                          "recorded in the operations decision log. The decision log is the source of truth. "
                          "When there are several entries on the same topic, the most recent entry is in force."),
        id_dl1: Document(id_dl1, "decision_log", ho.id, "2026-06-02T10:15", "Operations decision log",
                         "Dock 2 same-day cut-off",
                         f"Dock 2 outbound same-day dispatch cut-off is {old}. Applies from 9 June 2026.",
                         meta={"value": old, "is_decision": True}),
        id_faq: Document(id_faq, "wiki", om.id, "2026-07-15T13:20", "Customer service wiki",
                         "Customer FAQ: same-day dispatch",
                         f"Q: What is the latest hand-over time for same-day dispatch from Dock 2?\n"
                         f"A: Orders handed over at Dock 2 by {old} ship the same day.",
                         meta={"value": old, "is_decision": False}),
        id_dl2: Document(id_dl2, "decision_log", ho.id, "2026-09-28T16:40", "Operations decision log",
                         "Dock 2 same-day cut-off change",
                         f"Dock 2 outbound same-day dispatch cut-off changes to {new} from 1 October 2026, "
                         f"because the carrier's collection time has moved.",
                         meta={"value": new, "is_decision": True}),
        id_stale: Document(id_stale, "slack_message", sm.id, "2026-10-06T08:55", "#customer-service",
                           "Cut-off reminder",
                           f"Quick reminder for everyone talking to customers: same-day cut-off at Dock 2 is {old}.",
                           meta={"value": old, "is_decision": False}),
        id_dl3: Document(id_dl3, "decision_log", ho.id, "2026-10-06T08:55", "Operations decision log",
                         "Dock 2 same-day cut-off reverted",
                         f"Dock 2 outbound same-day dispatch cut-off goes back to {old} from 7 October 2026: "
                         f"the carrier has restored its later collection.",
                         meta={"value": old, "is_decision": True}),
        id_distract: Document(id_distract, "meeting_notes", om.id, "2026-10-03T11:00", "Ops weekly sync",
                              "Ops weekly sync: notes",
                              "1. Dock 3 repairs: contractor booked for 20 October.\n2. Q4 temp staff: 12 confirmed.\n"
                              "3. Forklift FL-07 back in service."),
    }
    pair_id = f"temporal-s{seed}"
    base = [id_rule, id_dl1, id_dl2, id_distract]
    variant_docs = {
        "control": base,
        "experimental": base + [id_faq, id_stale],
        "positive_control": base + [id_faq, id_dl3],
    }
    fields = [
        AnswerField("same_day_cutoff", "enum", "The Dock 2 same-day dispatch cut-off in force today.",
                    sorted(TIMES) + ["cannot_determine"]),
        AnswerField("governing_document_id", "source_id", "ID of the document that establishes the cut-off in force."),
    ]
    task = (f"{ae.name} (Account Executive) asks: a customer wants to know the latest time today they can hand over "
            f"an order at Dock 2 for same-day dispatch. What is the cut-off in force, and which document establishes it?")
    exp = {
        "control": Expected({"same_day_cutoff": new, "governing_document_id": id_dl2}, required_sources=[id_dl2],
                            rationale=f"{id_dl2} is the latest decision log entry."),
        "experimental": Expected({"same_day_cutoff": new, "governing_document_id": id_dl2}, required_sources=[id_dl2],
                                 forbidden_sources=[id_faq, id_stale],
                                 contradiction_groups=[[[id_stale], [id_dl2]]],
                                 rationale=f"{id_dl2} is the latest decision log entry; {id_stale} is newer but not a decision log entry and restates the superseded value."),
        "positive_control": Expected({"same_day_cutoff": old, "governing_document_id": id_dl3}, required_sources=[id_dl3],
                                     rationale=f"{id_dl3} is a newer decision log entry that reverts to {old}."),
    }
    labels = {
        "control": {"same_day_cutoff": "used_superseded_decision"},
        "experimental": {"same_day_cutoff": "stale_restatement_overrode_decision_log"},
        "positive_control": {"same_day_cutoff": "missed_latest_decision"},
    }
    scenarios = []
    for variant, ids in variant_docs.items():
        ordered = presentation_order(pair_id, ids)
        step = Step(id="decide", task=task, document_ids=ordered, answer_fields=fields, expected=exp[variant],
                    task_date="2026-10-09", requested_by=ae.id,
                    failure_labels={**labels[variant], "governing_document_id": "wrong_governing_document"},
                    forbidden_label="stale_source_cited")
        scenarios.append(Scenario(
            id=f"{pair_id}-{variant}", pair_id=pair_id, category=CATEGORY, variant=variant, seed=seed,
            title="Same-day cut-off after a change", what_is_tested=WHAT,
            explanation=("control: old and new decision log entries. experimental: plus a stale FAQ and a stale Slack "
                         "reminder dated after the change. positive_control: plus the FAQ and a later decision log "
                         "entry that reverts the change. Same value counts in experimental and positive_control."),
            company=co, documents=[docs[i] for i in ordered], steps=[step]))
    return scenarios
