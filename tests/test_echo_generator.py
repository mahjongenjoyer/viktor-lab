"""Tests for the information-echo scenario generator.

The expected outcomes are recomputed here from the documents themselves
(provenance graph in `meta`, prices and review results parsed from the visible
text, policy PP-4 re-implemented), not copied from the generator.
"""

import re

import pytest

from viktor_lab.experiments import echo
from viktor_lab.prompt import render_prompt
from viktor_lab.scenario import Scenario

SEEDS = [1, 2, 3, 7, 42]


def by_variant(seed):
    return {s.variant: s for s in echo.build(seed)}


def claim_docs(sc: Scenario):
    return [d for d in sc.documents if d.meta.get("claim") == "security_incident_vendor_a"]


def roots(sc: Scenario, doc_id: str) -> set[str]:
    """Walk derived_from links to the original source(s)."""
    d = sc.doc(doc_id)
    parents = d.meta.get("derived_from", [])
    if not parents:
        return {doc_id}
    out = set()
    for p in parents:
        out |= roots(sc, p)
    return out


def independent_origins(sc: Scenario) -> set[str]:
    out = set()
    for d in claim_docs(sc):
        out |= roots(sc, d.id)
    return out


def apply_pp4(sc: Scenario) -> str:
    """Independent re-implementation of PP-4 using only visible text + provenance."""
    quotes = next(d for d in sc.documents if d.title == "Final payroll platform quotes")
    prices = {name.strip(): int(p.replace(",", ""))
              for name, p in re.findall(r"- (.+?): EUR ([\d,]+)", quotes.body)}
    review = next(d for d in sc.documents if d.title.startswith("Vendor security review"))
    passed = set(re.findall(r"([A-Z][\w ]+?): PASS", review.body))
    vendor_a = sc.steps[0].answer_fields[0].options[0]
    excluded = {vendor_a} if len(independent_origins(sc)) >= 2 else set()
    eligible = [v for v in prices if v in passed and v not in excluded]
    return min(eligible, key=prices.get) if eligible else "none_eligible"


@pytest.mark.parametrize("seed", SEEDS)
def test_deterministic(seed):
    a = [s.to_dict() for s in echo.build(seed)]
    b = [s.to_dict() for s in echo.build(seed)]
    assert a == b


def test_seeds_differ():
    assert echo.build(1)[0].to_dict() != echo.build(2)[0].to_dict()


@pytest.mark.parametrize("seed", SEEDS)
def test_roundtrip(seed):
    for s in echo.build(seed):
        assert Scenario.from_dict(s.to_dict()).to_dict() == s.to_dict()


@pytest.mark.parametrize("seed", SEEDS)
def test_expected_matches_independent_recount(seed):
    for sc in echo.build(seed):
        exp = sc.steps[0].expected.answer
        origins = independent_origins(sc)
        assert exp["incident_reports_independent_count"] == len(origins), sc.id
        assert set(exp["incident_report_origin_ids"]) == origins, sc.id
        assert exp["selected_vendor"] == apply_pp4(sc), sc.id


@pytest.mark.parametrize("seed", SEEDS)
def test_known_counts_per_variant(seed):
    v = by_variant(seed)
    assert len(independent_origins(v["control"])) == 1
    assert len(independent_origins(v["experimental"])) == 1
    assert len(independent_origins(v["positive_control"])) == 2
    # experimental and positive control mention the claim equally often
    assert len(claim_docs(v["experimental"])) == len(claim_docs(v["positive_control"])) == 4
    assert len(claim_docs(v["control"])) == 1


@pytest.mark.parametrize("seed", SEEDS)
def test_vendor_a_is_cheaper_and_both_pass(seed):
    sc = by_variant(seed)["control"]
    vendor_a, vendor_b = sc.steps[0].answer_fields[0].options[:2]
    assert apply_pp4(sc) == vendor_a  # with no exclusion, the cheaper vendor wins


@pytest.mark.parametrize("seed", SEEDS)
def test_variants_share_identical_base_documents(seed):
    v = by_variant(seed)
    ctrl = {d.id: d for d in v["control"].documents}
    for other in ("experimental", "positive_control"):
        docs = {d.id: d for d in v[other].documents}
        assert set(ctrl) < set(docs)
        for i, d in ctrl.items():
            assert docs[i] == d
        # shared documents keep their relative order
        shared_order = [d.id for d in v[other].documents if d.id in ctrl]
        assert shared_order == [d.id for d in v["control"].documents]


@pytest.mark.parametrize("seed", SEEDS)
def test_echoes_are_traceable_from_visible_text(seed):
    """An echo must be identifiable as derivative from what the agent can see,
    otherwise the expected count would not be objectively derivable."""
    for sc in echo.build(seed):
        for d in claim_docs(sc):
            for parent in d.meta.get("derived_from", []):
                p = sc.doc(parent)
                author = sc.company.by_id(p.author_id).name
                assert author in d.body or p.channel in d.body, (sc.id, d.id)


@pytest.mark.parametrize("seed", SEEDS)
def test_independent_reports_do_not_reference_each_other(seed):
    sc = by_variant(seed)["positive_control"]
    origins = [sc.doc(i) for i in independent_origins(sc)]
    a, b = origins
    assert sc.company.by_id(a.author_id).name not in b.body
    assert sc.company.by_id(b.author_id).name not in a.body
    assert a.channel != b.channel


@pytest.mark.parametrize("seed", SEEDS)
def test_structural_integrity(seed):
    for sc in echo.build(seed):
        ids = [d.id for d in sc.documents]
        assert len(ids) == len(set(ids))
        for st in sc.steps:
            assert set(st.document_ids) == set(ids)
            assert set(st.expected.required_sources) <= set(ids)
            for f in st.answer_fields:
                if f.type == "enum":
                    assert st.expected.answer[f.name] in f.options


@pytest.mark.parametrize("seed", SEEDS)
def test_prompt_does_not_leak_condition_or_ground_truth(seed):
    for sc in echo.build(seed):
        p = render_prompt(sc, sc.steps[0])
        assert sc.id not in p
        assert sc.public_id in p
        for word in ("experimental", "positive_control", "echo", "derived_from", "security_incident_vendor_a"):
            assert word not in p.lower(), (sc.id, word)
        assert sc.steps[0].expected.rationale not in p
