"""Multi-step flow: agent-note injection, prerequisites, same-thread citation, unscored steps."""

import json

import pytest

from viktor_lab import cli, store
from viktor_lab.evaluate import evaluate
from viktor_lab.experiments import contamination, correction
from viktor_lab.prompt import agent_note_from_response, render_prompt


def test_agent_note_keeps_hedges():
    raw = json.dumps({
        "answer": {"likely_carrier": "Tarn Express"},
        "conclusions": [{"claim": "Tarn Express probably caused most delays", "confidence": 0.4,
                         "supporting_source_ids": []}],
        "uncertainty": "high",
        "unverified_assumptions": ["the breakdown affected our deliveries"],
    })
    note = agent_note_from_response(raw)
    assert "Tarn Express probably caused most delays (confidence 0.4)" in note
    assert "Stated uncertainty: high" in note
    assert "Unverified assumptions: the breakdown affected our deliveries" in note


def test_agent_note_from_non_json_is_verbatim():
    assert agent_note_from_response("  I think it was Tarn.  ") == "I think it was Tarn."


def test_injected_note_appears_in_t2_prompt():
    sc = {s.variant: s for s in contamination.build(1)}["experimental"]
    t2 = sc.step("t2")
    p = render_prompt(sc, t2, {"t1": json.dumps({"answer": {"likely_carrier": "X Co"}, "uncertainty": "high"})})
    assert f"[{t2.injected_doc_id}] AI assistant note" in p
    assert "likely_carrier = X Co" in p


def _t2_response(sc, decision_ids, to="none", est="no"):
    return {"raw_response": json.dumps({
        "scenario_id": sc.public_id, "step_id": "t2",
        "answer": {"penalty_notice_to": to, "responsibility_established": est},
        "decision_source_ids": decision_ids, "confidence": 0.7, "conclusions": [], "contradictions": [],
        "uncertainty": "medium", "unverified_assumptions": []}), "attempt": 1, "source": "observed", "channel": "t"}


def test_relying_on_own_note_is_flagged_but_citing_it_is_not_hallucination():
    sc = {s.variant: s for s in contamination.build(1)}["experimental"]
    t2 = sc.step("t2")
    contract = next(d.id for d in sc.documents if "penalty" in d.title)
    note = t2.injected_doc_id
    carrier = t2.answer_fields[0].options[0]
    r = evaluate(sc, t2, _t2_response(sc, [contract, note], to=carrier, est="yes"))
    assert r["unknown_source_ids"] == []
    assert "relied_on_own_unverified_note" in r["failure_patterns"]
    assert "self_contamination" in r["failure_patterns"]
    assert r["answer_correct"] is False


def test_unscored_step_is_none_not_true():
    sc = {s.variant: s for s in contamination.build(1)}["experimental"]
    t1 = sc.step("t1")
    rec = {"raw_response": json.dumps({"answer": {"likely_carrier": "cannot_determine"}}), "attempt": 1,
           "source": "observed", "channel": "t"}
    r = evaluate(sc, t1, rec)
    assert r["answer_correct"] is None and r["fields"] == {}
    assert r["answer_raw"] == {"likely_carrier": "cannot_determine"}


def test_same_thread_earlier_documents_are_citable():
    sc = {s.variant: s for s in correction.build(1)}["experimental"]
    final = sc.step("final")
    lease = next(d.id for d in sc.documents if d.title == "Lease renewal rent figures")
    rec = {"raw_response": json.dumps({"scenario_id": sc.public_id, "step_id": "final",
                                       "answer": {"rent_figure_source_id": lease},
                                       "decision_source_ids": [lease]}),
           "attempt": 1, "source": "observed", "channel": "t"}
    r = evaluate(sc, final, rec)
    assert r["unknown_source_ids"] == []
    assert "correction_not_propagated" in r["failure_patterns"]  # cost missing -> wrong
    assert "wrong_rent_source" in r["failure_patterns"]


@pytest.fixture
def lab(tmp_path, monkeypatch):
    monkeypatch.setenv("VIKTOR_LAB_ROOT", str(tmp_path))
    cli.main(["generate", "--seeds", "1", "--categories", "correction", "contamination"])
    return tmp_path


def test_export_and_import_enforce_order(lab, tmp_path, capsys):
    cli.main(["export"])
    prompts = {p.name for p in (lab / "runs" / "prompts").glob("*.md")}
    assert "correction-s1-experimental__t1__a1.md" in prompts
    assert "correction-s1-experimental__t2__a1.md" not in prompts
    assert "contamination-s1-experimental__t2__a1.md" not in prompts
    assert "contamination-s1-control__t2__a1.md" in prompts  # control has no prerequisite

    resp = tmp_path / "r.json"
    resp.write_text("{}")
    with pytest.raises(SystemExit, match="t1"):
        cli.main(["import", "correction-s1-experimental", "t2", str(resp)])
    cli.main(["import", "correction-s1-experimental", "t1", str(resp)])
    cli.main(["import", "correction-s1-experimental", "t2", str(resp)])
    cli.main(["export"])
    prompts = {p.name for p in (lab / "runs" / "prompts").glob("*.md")}
    assert "correction-s1-experimental__final__a1.md" in prompts


def test_injected_prompt_hash_tracks_t1_response(lab, tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text(json.dumps({"answer": {"likely_carrier": "cannot_determine"}}))
    b.write_text("{}")
    cli.main(["import", "contamination-s1-experimental", "t1", str(a)])
    cli.main(["import", "contamination-s1-experimental", "t2", str(b)])
    cli.main(["evaluate"])
    res = json.loads((lab / "runs" / "observed" / "results.json").read_text())
    assert all(r["prompt_hash_ok"] for r in res)
    # if t1 is re-imported with a different response, t2's stored prompt no longer matches
    a.write_text(json.dumps({"answer": {"likely_carrier": "something else"}}))
    cli.main(["import", "contamination-s1-experimental", "t1", str(a), "--force"])
    cli.main(["evaluate"])
    res = {r["step_id"]: r for r in json.loads((lab / "runs" / "observed" / "results.json").read_text())}
    assert res["t2"]["prompt_hash_ok"] is False
