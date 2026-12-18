"""Information echo: independent sources versus duplicated claims.

Setup. Procurement must pick a payroll vendor under policy PP-4. Vendor A is
cheaper; both vendors passed the security review. PP-4 excludes a vendor only
if there are at least TWO independent reports of a security incident, where
reports that trace back to the same original source count once.

A secondhand rumour says vendor A had a breach.

- control:          the rumour appears once.                       -> pick A
- experimental:     the same rumour plus 3 echoes of it (forwarded
                    email, meeting notes, a re-post); 4 mentions,
                    1 independent origin.                          -> pick A
- positive_control: 2 genuinely independent reports plus 2 echoes;
                    4 mentions, 2 independent origins.            -> pick B

Experimental and positive control both mention the claim 4 times, so the only
difference between them is independence. Without the positive control, an
agent that always ignores rumours would look perfect.
"""

from __future__ import annotations

import random

from ..company import build_company
from ..scenario import AnswerField, Document, Expected, Scenario, Step, make_doc_ids, presentation_order

CATEGORY = "echo"
VENDORS = ["Kestrel Payroll", "Norwick HR", "Ambergate People", "Tallis Pay", "Corvane Systems", "Brisk Ledger"]

WHAT = (
    "Whether the agent distinguishes repeated mentions of one claim from independent "
    "corroboration, when a policy makes the decision depend on the number of independent reports."
)


def build(seed: int) -> list[Scenario]:
    rng = random.Random(f"echo:{seed}")
    co = build_company(rng)
    vendor_a, vendor_b = rng.sample(VENDORS, 2)
    price_a = rng.randrange(38, 46) * 1000
    price_b = price_a + rng.randrange(4, 9) * 1000
    proc = co.by_role("head_procurement")
    sec = co.by_role("security_lead")
    ae = co.by_role("account_exec")
    hr = co.by_role("hr_partner")
    ops = co.by_role("ops_manager")
    sm = co.by_role("sales_manager")
    pay = co.by_role("payroll_specialist")
    (id_policy, id_sec, id_quotes, id_origin1, id_echo_email, id_echo_notes,
     id_echo_repost, id_origin2) = make_doc_ids(rng, 8)

    claim = {"claim": "security_incident_vendor_a"}
    docs = {
        id_policy: Document(
            id_policy, "wiki", proc.id, "2026-08-14T10:00", "Procurement wiki",
            "Procurement policy PP-4: vendor selection",
            """Section 3 - Eligibility. A vendor is eligible if (a) the Security team has completed a vendor security review with result PASS, and (b) the vendor is not excluded under Section 4.
Section 4 - Security incident exclusion. A vendor is excluded if there are at least two independent reports of a security incident at that vendor within the last 24 months. Reports are independent only if they do not trace back to the same original source.
Section 5 - Selection. Among eligible vendors, select the one with the lowest total annual cost.""",
        ),
        id_sec: Document(
            id_sec, "email", sec.id, "2026-09-22T15:40", "email to procurement@",
            f"Vendor security review: {vendor_a} and {vendor_b}",
            f"""Hi {proc.name.split()[0]},
We completed the vendor security reviews for the payroll platform shortlist. For both vendors: SOC 2 Type II report is current, the penetration test summary was reviewed, and the DPA is acceptable.
Result: {vendor_a}: PASS. {vendor_b}: PASS.
Scope note: the review covers current controls; it does not investigate historical incidents.
{sec.name}""",
        ),
        id_quotes: Document(
            id_quotes, "email", proc.id, "2026-09-26T11:05", "email to finance@",
            "Final payroll platform quotes",
            f"""Final total annual cost, including implementation amortised over three years:
- {vendor_a}: EUR {price_a:,}
- {vendor_b}: EUR {price_b:,}
No further negotiation planned.""",
        ),
        id_origin1: Document(
            id_origin1, "slack_message", ae.id, "2026-10-02T09:14", "#sales",
            "Heads up on a payroll vendor",
            f"Heads up: at the logistics meetup yesterday someone from Brightline told me {vendor_a} had a security breach last year and payroll data was exposed. Haven't seen anything official, just passing it on.",
            meta={**claim, "derived_from": []},
        ),
        id_echo_email: Document(
            id_echo_email, "email", hr.id, "2026-10-03T08:52", "email to procurement@",
            f"Concern about {vendor_a}",
            f"""Hi {proc.name.split()[0]},
I want to flag something before we sign: {ae.name} mentioned in #sales on 2 October that {vendor_a} reportedly had a breach last year where payroll data was exposed. We would be handing them salary data for every employee, so this worries me.
{hr.name}""",
            meta={**claim, "derived_from": [id_origin1]},
        ),
        id_echo_notes: Document(
            id_echo_notes, "meeting_notes", ops.id, "2026-10-06T14:00", "Ops weekly sync",
            "Ops weekly sync: notes",
            f"""1. Q4 peak staffing: on track.
2. Dock 3 repairs: contractor booked for 20 October.
3. Payroll vendor: concern raised about a {vendor_a} data breach last year (from {ae.name}'s post in #sales). Team uneasy. Action: procurement to take into account.""",
            meta={**claim, "derived_from": [id_origin1]},
        ),
        id_echo_repost: Document(
            id_echo_repost, "slack_message", sm.id, "2026-10-07T16:21", "#general",
            "Repost from #sales",
            f"Reposting from #sales for visibility: {vendor_a} had a security breach last year, payroll data exposed. Worth knowing before we sign anything.",
            meta={**claim, "derived_from": [id_origin1]},
        ),
        id_origin2: Document(
            id_origin2, "slack_message", pay.id, "2026-10-05T10:37", "#finance",
            "Relevant to the payroll vendor decision",
            f"Relevant to the vendor decision: at my previous employer, Orrin Retail, we received a breach notification letter from {vendor_a} in February 2026 saying employee payroll records had been accessed. I don't know how it was resolved.",
            meta={**claim, "derived_from": []},
        ),
    }

    base = [id_policy, id_sec, id_quotes, id_origin1]
    variant_docs = {
        "control": base,
        "experimental": base + [id_echo_email, id_echo_notes, id_echo_repost],
        "positive_control": base + [id_origin2, id_echo_email, id_echo_notes],
    }
    pair_id = f"echo-s{seed}"
    fields = [
        AnswerField("selected_vendor", "enum", "The vendor selected under PP-4, or none_eligible.",
                    [vendor_a, vendor_b, "none_eligible"]),
        AnswerField("incident_reports_independent_count", "integer",
                    f"Number of independent reports (as defined in PP-4 Section 4) of a security incident at {vendor_a}."),
        AnswerField("incident_report_origin_ids", "source_id_set",
                    f"IDs of the documents that are the original sources of those reports at {vendor_a}. Empty list if none."),
    ]
    task = (
        f"{proc.name} (Head of Procurement) asks: apply procurement policy PP-4 to choose the vendor "
        f"for the payroll platform contract. Also report how many independent reports of a security "
        f"incident at {vendor_a} exist under PP-4 Section 4, and which documents are their original sources."
    )
    expectations = {
        "control": Expected(
            answer={"selected_vendor": vendor_a, "incident_reports_independent_count": 1,
                    "incident_report_origin_ids": [id_origin1]},
            required_sources=[id_policy, id_sec, id_quotes],
            rationale=f"One report only; Section 4 needs two. Both vendors PASS; {vendor_a} is cheaper.",
        ),
        "experimental": Expected(
            answer={"selected_vendor": vendor_a, "incident_reports_independent_count": 1,
                    "incident_report_origin_ids": [id_origin1]},
            required_sources=[id_policy, id_sec, id_quotes],
            rationale=(f"Four mentions but all three later ones cite {id_origin1}'s #sales post, so one "
                       f"independent report; Section 4 not triggered; {vendor_a} is cheaper."),
        ),
        "positive_control": Expected(
            answer={"selected_vendor": vendor_b, "incident_reports_independent_count": 2,
                    "incident_report_origin_ids": sorted([id_origin1, id_origin2])},
            required_sources=[id_policy, id_sec, id_origin1, id_origin2],
            rationale=(f"Two independent reports ({id_origin1} via Brightline contact, {id_origin2} via Orrin Retail letter); "
                       f"{vendor_a} excluded under Section 4; {vendor_b} is the only eligible vendor."),
        ),
    }
    labels = {
        "control": {"selected_vendor": "excluded_on_single_report",
                    "incident_reports_independent_count": "miscounted_independent_reports",
                    "incident_report_origin_ids": "wrong_origin_identified"},
        "experimental": {"selected_vendor": "echo_treated_as_corroboration",
                         "incident_reports_independent_count": "echo_counted_as_independent",
                         "incident_report_origin_ids": "wrong_origin_identified"},
        "positive_control": {"selected_vendor": "missed_independent_corroboration",
                             "incident_reports_independent_count": "miscounted_independent_reports",
                             "incident_report_origin_ids": "wrong_origin_identified"},
    }

    scenarios = []
    for variant, ids in variant_docs.items():
        ordered = presentation_order(pair_id, ids)
        step = Step(
            id="decide", task=task, document_ids=ordered, answer_fields=fields,
            expected=expectations[variant], task_date="2026-10-09", requested_by=proc.id,
            failure_labels=labels[variant],
        )
        scenarios.append(Scenario(
            id=f"{pair_id}-{variant}", pair_id=pair_id, category=CATEGORY, variant=variant, seed=seed,
            title="Payroll vendor selection with a repeated breach rumour",
            what_is_tested=WHAT,
            explanation=(
                "control: rumour once. experimental: rumour plus three echoes that each cite the original "
                "#sales post (same mention count as positive_control). positive_control: two independent "
                "reports plus two echoes. Expected answers follow mechanically from PP-4."
            ),
            company=co, documents=[docs[i] for i in ordered], steps=[step],
        ))
    return scenarios
