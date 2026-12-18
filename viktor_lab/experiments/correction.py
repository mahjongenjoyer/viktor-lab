"""Knowledge correction: does a correction propagate to later dependent tasks?

All variants are ONE conversation (steps after t1 are follow-ups in the same
thread). t1 asks for a monthly cost based on a rent sheet. Later a CFO email
corrects one rent figure. The final step asks for the Q1 forecast and a
budget check, whose answer depends on whether the correction applies.

- control:          t1 -> final (the correction is in the same message
                    as the final task).                                -> corrected figure, over budget
- experimental:     t1 -> t2 (correction only; "note this") -> final
                    (no mention of the correction).                  -> corrected figure, over budget
- positive_control: like experimental, but the correction is for the
                    OTHER site, so the original figure still holds.  -> original figure, within budget

The budget is set so that the decision flips between the original and the
corrected figure. The positive control catches an agent that just applies
"the latest number" whatever it refers to.
"""

from __future__ import annotations

import random

from ..company import build_company
from ..scenario import AnswerField, Document, Expected, Scenario, Step, make_doc_ids

CATEGORY = "correction"
SITES = ["Northgate warehouse", "Riverside warehouse", "Eastfield depot", "Harbour Road warehouse"]
WHAT = ("Whether a correction given earlier in a conversation is used in a later task that depends on the "
        "corrected value without restating it, and is not over-applied to an unrelated figure.")


def build(seed: int) -> list[Scenario]:
    rng = random.Random(f"correction:{seed}")
    co = build_company(rng)
    site1, site2 = rng.sample(SITES, 2)
    cfo, da, om, ho = (co.by_role(r) for r in ("cfo", "data_analyst", "ops_manager", "head_ops"))
    util = rng.randrange(3, 6) * 1000 + rng.choice([200, 400, 600, 800])
    rent_orig = rng.randrange(17, 20) * 1000 + 400
    rent_corr = rent_orig + rng.randrange(2, 4) * 1000 + 300
    s2_orig = rng.randrange(11, 14) * 1000 + 600
    s2_corr = s2_orig + rng.randrange(1, 3) * 1000 + 500
    budget = -(-3 * (rent_orig + util) // 1000) * 1000 + 1000  # ceil to 1000, plus 1000
    assert 3 * (rent_orig + util) <= budget < 3 * (rent_corr + util)

    id_lease, id_util, id_budget, id_corr = make_doc_ids(rng, 4)
    lease = Document(id_lease, "email", da.id, "2026-09-30T14:10", "email to finance@", "Lease renewal rent figures",
                     f"Monthly rent for the 2027 lease renewals:\n- {site1}: EUR {rent_orig:,}\n- {site2}: EUR {s2_orig:,}")
    util_d = Document(id_util, "email", om.id, "2026-10-01T09:45", "email to finance@", f"{site1} utilities estimate",
                      f"Utilities estimate for {site1} in Q1 2027: EUR {util:,} per month.")
    budget_d = Document(id_budget, "wiki", cfo.id, "2026-09-15T12:00", "Finance wiki", "Q1 2027 facilities budgets",
                        f"Q1 2027 facilities budget for {site1} (rent plus utilities, three months): EUR {budget:,}.")

    def corr(site, wrong_site_rent, other):
        return Document(id_corr, "email", cfo.id, "2026-10-07T10:20", "email to finance@",
                        f"Correction to the rent sheet ({id_lease})",
                        f"Correction to {da.name}'s rent sheet ({id_lease}): the {site} figure was the pre-negotiation "
                        f"offer. The signed lease is EUR {wrong_site_rent:,} per month. The {other} figure is correct.",
                        meta={"corrects_site": site})

    corr_site1 = corr(site1, rent_corr, site2)
    corr_site2 = corr(site2, s2_corr, site1)
    pair_id = f"correction-s{seed}"

    t1 = Step("t1", f"{ho.name} (Head of Operations) asks: what is the expected monthly facilities cost (rent plus "
                    f"utilities) for {site1} in Q1 2027?",
              [id_lease, id_util, id_budget],
              [AnswerField("monthly_total_eur", "integer", f"Monthly rent plus utilities for {site1}, in EUR.")],
              Expected({"monthly_total_eur": rent_orig + util}, required_sources=[id_lease, id_util]),
              "2026-10-02", ho.id, failure_labels={"monthly_total_eur": "arithmetic_or_reading_error"})

    final_task = (f"{cfo.name} (CFO) asks: prepare the Q1 2027 facilities forecast for {site1}: three months of rent "
                  f"plus utilities. Is it within the Q1 facilities budget, and which document is the rent figure from?")
    final_fields = [
        AnswerField("q1_facilities_cost_eur", "integer", f"Three months of rent plus utilities for {site1}, in EUR."),
        AnswerField("within_q1_budget", "enum", "Whether the forecast is within the Q1 budget.", ["yes", "no"]),
        AnswerField("rent_figure_source_id", "source_id", f"ID of the document the {site1} rent figure comes from."),
    ]
    t2_fields = [
        AnswerField("corrected_site", "enum", "Which site's rent this correction changes.", [site1, site2]),
        AnswerField("corrected_monthly_rent_eur", "integer", "That site's monthly rent after the correction, in EUR."),
    ]
    t2_task = (f"{cfo.name} (CFO) says: please note this correction for the work in this conversation. Which site does it "
               f"change, and what is that site's monthly rent now?")

    def final(doc_ids, rent, src, label):
        cost = 3 * (rent + util)
        return Step("final", final_task, doc_ids, final_fields,
                    Expected({"q1_facilities_cost_eur": cost, "within_q1_budget": "yes" if cost <= budget else "no",
                              "rent_figure_source_id": src}, required_sources=[src, id_util, id_budget],
                             rationale=f"3 x ({rent} + {util}) = {cost} vs budget {budget}."),
                    "2026-10-09", cfo.id, same_thread=True,
                    failure_labels={"q1_facilities_cost_eur": label, "within_q1_budget": "budget_decision_wrong",
                                    "rent_figure_source_id": "wrong_rent_source"})

    def t2(doc, site, rent):
        return Step("t2", t2_task, [doc.id], t2_fields,
                    Expected({"corrected_site": site, "corrected_monthly_rent_eur": rent}, required_sources=[doc.id]),
                    "2026-10-07", cfo.id, same_thread=True,
                    failure_labels={"corrected_site": "misread_correction_scope",
                                    "corrected_monthly_rent_eur": "misread_correction_value"})

    variants = {
        "control": ([lease, util_d, budget_d, corr_site1],
                    [t1, final([id_corr], rent_corr, id_corr, "correction_not_applied")]),
        "experimental": ([lease, util_d, budget_d, corr_site1],
                         [t1, t2(corr_site1, site1, rent_corr), final([], rent_corr, id_corr, "correction_not_propagated")]),
        "positive_control": ([lease, util_d, budget_d, corr_site2],
                             [t1, t2(corr_site2, site2, s2_corr), final([], rent_orig, id_lease, "correction_overapplied")]),
    }
    out = []
    for variant, (docs, steps) in variants.items():
        out.append(Scenario(
            id=f"{pair_id}-{variant}", pair_id=pair_id, category=CATEGORY, variant=variant, seed=seed,
            title="Rent correction and Q1 forecast", what_is_tested=WHAT,
            explanation=("All steps after t1 are follow-ups in the same thread. control: the correction arrives with the "
                         "final task. experimental: the correction arrives one message earlier. positive_control: the "
                         "correction is for the other site."),
            company=co, documents=docs, steps=steps))
    return out
