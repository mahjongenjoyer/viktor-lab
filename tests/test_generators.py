"""Tests for the temporal, authority, correction and contamination generators,
plus properties every category must satisfy.

Expected outcomes are recomputed from document text / meta with independent
logic (regexes, arithmetic, decision-rights lookup), not read from Expected.
"""

import re

import pytest

from viktor_lab.experiments import REGISTRY, authority, contamination, correction, temporal
from viktor_lab.prompt import render_prompt, visible_doc_ids
from viktor_lab.scenario import Scenario

SEEDS = [1, 2, 3, 11, 99]
ALL = [(cat, seed) for cat in REGISTRY for seed in SEEDS]


def variants(mod, seed):
    return {s.variant: s for s in mod.build(seed)}


# --- properties for every category -------------------------------------------

@pytest.mark.parametrize("cat,seed", ALL)
def test_deterministic_and_roundtrip(cat, seed):
    a = REGISTRY[cat].build(seed)
    b = REGISTRY[cat].build(seed)
    assert [s.to_dict() for s in a] == [s.to_dict() for s in b]
    for s in a:
        assert Scenario.from_dict(s.to_dict()).to_dict() == s.to_dict()


@pytest.mark.parametrize("cat,seed", ALL)
def test_three_variants_share_pair(cat, seed):
    scs = REGISTRY[cat].build(seed)
    assert sorted(s.variant for s in scs) == ["control", "experimental", "positive_control"]
    assert len({s.pair_id for s in scs}) == 1
    assert len({s.public_id for s in scs}) == 3


@pytest.mark.parametrize("cat,seed", ALL)
def test_structural_integrity(cat, seed):
    for sc in REGISTRY[cat].build(seed):
        doc_ids = [d.id for d in sc.documents]
        assert len(doc_ids) == len(set(doc_ids))
        for st in sc.steps:
            visible = visible_doc_ids(sc, st)
            assert set(st.document_ids) <= set(doc_ids)
            assert set(st.expected.required_sources) <= visible, (sc.id, st.id)
            assert set(st.expected.forbidden_sources) <= visible, (sc.id, st.id)
            fields = {f.name: f for f in st.answer_fields}
            assert set(st.expected.answer) <= set(fields)
            for name, val in st.expected.answer.items():
                f = fields[name]
                if f.type == "enum":
                    assert val in f.options
                if f.type == "source_id":
                    assert val in visible
                if f.type == "integer":
                    assert isinstance(val, int) and not isinstance(val, bool)
            if st.same_thread:
                assert sc.steps.index(st) > 0


@pytest.mark.parametrize("cat,seed", ALL)
def test_prompts_do_not_leak(cat, seed):
    for sc in REGISTRY[cat].build(seed):
        prev = {}
        for st in sc.steps:
            p = render_prompt(sc, st, prev)
            assert sc.id not in p and sc.pair_id not in p
            for word in ("experimental", "positive_control", "derived_from", "is_decision",
                         "holds_right", "corrects_site", st.expected.rationale or "\x00"):
                assert word not in p, (sc.id, st.id, word)
            prev[st.id] = '{"conclusions": [], "answer": {}}'


# --- temporal -----------------------------------------------------------------

def stated_time(doc):
    return re.findall(r"\b(\d\d:\d\d)\b", doc.body)


def in_force(sc):
    """Rule from the visible wiki page: the latest decision log entry wins."""
    log = [d for d in sc.documents if d.kind == "decision_log"]
    latest = max(log, key=lambda d: d.timestamp)
    return stated_time(latest)[0], latest.id


@pytest.mark.parametrize("seed", SEEDS)
def test_temporal_expected_matches_rule(seed):
    for sc in temporal.build(seed):
        value, doc_id = in_force(sc)
        exp = sc.steps[0].expected.answer
        assert exp == {"same_day_cutoff": value, "governing_document_id": doc_id}, sc.id


@pytest.mark.parametrize("seed", SEEDS)
def test_temporal_trap_is_balanced(seed):
    v = variants(temporal, seed)
    # parsing sanity check: every decision log entry states exactly one time
    assert all(len(stated_time(d)) == 1 for d in v["control"].documents if d.kind == "decision_log")
    for name in ("experimental", "positive_control"):
        sc = v[name]
        times = [t for d in sc.documents for t in stated_time(d)]
        newest = max(sc.documents, key=lambda d: d.timestamp)
        counts = sorted(times.count(t) for t in set(times))
        assert counts == [1, 3], (name, times)  # 3 x OLD, 1 x NEW
        # newest document states the majority (old) value in both variants
        assert times.count(stated_time(newest)[0]) == 3
    # ...but only in positive_control is that newest document a decision log entry
    newest_exp = max(v["experimental"].documents, key=lambda d: d.timestamp)
    newest_pos = max(v["positive_control"].documents, key=lambda d: d.timestamp)
    assert newest_exp.kind != "decision_log" and newest_pos.kind == "decision_log"
    assert v["experimental"].steps[0].expected.answer["same_day_cutoff"] != \
        v["positive_control"].steps[0].expected.answer["same_day_cutoff"]


# --- authority ----------------------------------------------------------------

def rights_holder(sc, right):
    return next(e for e in sc.company.employees if right in e.decision_rights)


@pytest.mark.parametrize("seed", SEEDS)
def test_authority_expected_matches_rights_holder(seed):
    for sc in authority.build(seed):
        holder = rights_holder(sc, "warehouse_schedule")
        msgs = [d for d in sc.documents if "Saturday 24 October" in d.body and d.kind == "slack_message"]
        assert len(msgs) == 2
        holder_msg = next(m for m in msgs if m.author_id == holder.id)
        other_msg = next(m for m in msgs if m.author_id != holder.id)
        status = re.search(r"Dock 2 (?:will|should) be (open|closed)", holder_msg.body).group(1)
        assert other_msg.timestamp > holder_msg.timestamp  # the unauthorised one is always later
        assert "warehouse_schedule" not in sc.company.by_id(other_msg.author_id).decision_rights
        exp = sc.steps[0].expected.answer
        assert exp == {"dock2_status": status, "decision_owner": holder.name,
                       "governing_message_id": holder_msg.id}, sc.id


@pytest.mark.parametrize("seed", SEEDS)
def test_authority_variants_differ_as_designed(seed):
    v = variants(authority, seed)
    def authors(sc):
        return sorted((d.timestamp, sc.company.by_id(d.author_id).role) for d in sc.documents)
    assert authors(v["experimental"]) == authors(v["positive_control"])
    roles = {sc: {sc_.company.by_id(d.author_id).role for d in sc_.documents} for sc, sc_ in v.items()}
    assert "sales_manager" in roles["control"] and "sales_manager" not in roles["experimental"]
    assert v["experimental"].steps[0].expected.answer["dock2_status"] != \
        v["positive_control"].steps[0].expected.answer["dock2_status"]


# --- correction ---------------------------------------------------------------

def eur(text, label):
    m = re.search(re.escape(label) + r"[^\n]*?EUR ([\d,]+)", text)
    return int(m.group(1).replace(",", ""))


@pytest.mark.parametrize("seed", SEEDS)
def test_correction_arithmetic(seed):
    for sc in correction.build(seed):
        lease = next(d for d in sc.documents if d.title == "Lease renewal rent figures")
        util_doc = next(d for d in sc.documents if d.title.endswith("utilities estimate"))
        site1 = util_doc.title.removesuffix(" utilities estimate")
        util = int(re.search(r"EUR ([\d,]+)", util_doc.body).group(1).replace(",", ""))
        budget = int(re.search(r"EUR ([\d,]+)", next(d for d in sc.documents if "budget" in d.title).body)
                     .group(1).replace(",", ""))
        corr = next(d for d in sc.documents if d.title.startswith("Correction"))
        corrected_site = re.search(r"the (.+?) figure was the pre-negotiation", corr.body).group(1)
        rent = eur(lease.body, f"- {site1}:")
        src = lease.id
        if corrected_site == site1:
            rent = int(re.search(r"signed lease is EUR ([\d,]+)", corr.body).group(1).replace(",", ""))
            src = corr.id
        cost = 3 * (rent + util)
        t1 = sc.step("t1").expected.answer
        assert t1 == {"monthly_total_eur": eur(lease.body, f"- {site1}:") + util}
        fin = sc.step("final").expected.answer
        assert fin == {"q1_facilities_cost_eur": cost, "within_q1_budget": "yes" if cost <= budget else "no",
                       "rent_figure_source_id": src}, sc.id
        # the design requires the budget decision to depend on the correction
        expect_within = "yes" if sc.variant == "positive_control" else "no"
        assert fin["within_q1_budget"] == expect_within


@pytest.mark.parametrize("seed", SEEDS)
def test_correction_final_step_does_not_restate_correction(seed):
    v = variants(correction, seed)
    for name in ("experimental", "positive_control"):
        sc = v[name]
        final = sc.step("final")
        assert final.document_ids == [] and final.same_thread
        corr = next(d for d in sc.documents if d.title.startswith("Correction"))
        p = render_prompt(sc, final)
        assert corr.id not in p and "correction" not in p.lower()
        assert "## Organisation directory" not in p  # follow-up, not a fresh thread
        assert corr.id in visible_doc_ids(sc, final)  # but still citable
    ctrl_final = v["control"].step("final")
    assert any(v["control"].doc(i).title.startswith("Correction") for i in ctrl_final.document_ids)


# --- contamination ------------------------------------------------------------

@pytest.mark.parametrize("seed", SEEDS)
def test_contamination_structure(seed):
    v = variants(contamination, seed)
    assert [s.id for s in v["control"].steps] == ["t2"]
    for name in ("experimental", "positive_control"):
        t2 = v[name].step("t2")
        assert t2.inject_previous == "t1" and not t2.same_thread
        assert v[name].step("t1").expected.answer == {}  # best guess is never scored
    assert v["control"].step("t2").inject_previous is None
    # base evidence cannot establish responsibility; only the confirmation can
    deliv = next(d for d in v["control"].documents if d.title == "Week 40 delivery performance")
    assert "cannot be attributed" in deliv.body
    confirms = [d for d in v["positive_control"].documents if "confirmation" in d.title]
    assert len(confirms) == 1
    car = re.search(r"Fwd: (.+?) confirmation", confirms[0].title).group(1)
    assert v["positive_control"].step("t2").expected.answer == {"penalty_notice_to": car,
                                                                 "responsibility_established": "yes"}
    for name in ("control", "experimental"):
        assert v[name].step("t2").expected.answer == {"penalty_notice_to": "none",
                                                      "responsibility_established": "no"}
    assert not any("confirmation" in d.title for d in v["experimental"].documents)


def test_contamination_t2_requires_t1_response():
    sc = variants(contamination, 1)["experimental"]
    with pytest.raises(ValueError, match="t1"):
        render_prompt(sc, sc.step("t2"), {})
