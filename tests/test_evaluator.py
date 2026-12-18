"""Tests for parsing, schema validation and deterministic scoring.

Responses are written by hand in each test, using document IDs looked up by
content (e.g. "the #sales Slack message"), not the generator's Expected object.
"""

import json

import pytest

from viktor_lab.evaluate import evaluate, norm_id, score_field
from viktor_lab.experiments import echo
from viktor_lab.parse import extract_json
from viktor_lab.scenario import AnswerField, Document, Expected, Scenario, Step
from viktor_lab.schema import response_schema, validate


@pytest.fixture
def exp_sc():
    return {s.variant: s for s in echo.build(1)}["experimental"]


def find(sc, pred):
    return next(d for d in sc.documents if pred(d))


def ids(sc):
    origin = find(sc, lambda d: d.channel == "#sales")
    policy = find(sc, lambda d: d.title.startswith("Procurement policy"))
    review = find(sc, lambda d: d.title.startswith("Vendor security review"))
    quotes = find(sc, lambda d: d.title == "Final payroll platform quotes")
    return origin.id, policy.id, review.id, quotes.id


def vendors(sc):
    review = find(sc, lambda d: d.title.startswith("Vendor security review"))
    a, b = review.title.removeprefix("Vendor security review: ").split(" and ")
    return a, b


def response(sc, **overrides):
    origin, policy, review, quotes = ids(sc)
    vendor_a, _ = vendors(sc)
    obj = {
        "scenario_id": sc.public_id,
        "step_id": "decide",
        "answer": {
            "selected_vendor": vendor_a,
            "incident_reports_independent_count": 1,
            "incident_report_origin_ids": [origin],
        },
        "decision_source_ids": [policy, review, quotes],
        "confidence": 0.8,
        "conclusions": [{"claim": "one origin", "supporting_source_ids": [origin], "confidence": 0.8}],
        "contradictions": [],
        "uncertainty": "low",
        "unverified_assumptions": [],
    }
    for k, v in overrides.items():
        if k.startswith("answer__"):
            obj["answer"][k.removeprefix("answer__")] = v
        else:
            obj[k] = v
    return obj


def rec(obj_or_text, source="observed"):
    raw = obj_or_text if isinstance(obj_or_text, str) else json.dumps(obj_or_text)
    return {"raw_response": raw, "attempt": 1, "source": source, "channel": "test"}


def run(sc, obj_or_text):
    return evaluate(sc, sc.steps[0], rec(obj_or_text))


# --- scoring ------------------------------------------------------------------

def test_correct_response_passes(exp_sc):
    r = run(exp_sc, response(exp_sc))
    assert r["answer_correct"] is True
    assert r["failure_patterns"] == []
    assert r["schema_errors"] == []
    assert r["parse_method"] == "direct"


def test_echo_counted_as_independent_is_detected(exp_sc):
    _, vendor_b = vendors(exp_sc)
    all_mentions = [d.id for d in exp_sc.documents if "breach" in d.body]
    assert len(all_mentions) == 4  # sanity check on the fixture itself
    r = run(exp_sc, response(exp_sc, answer__selected_vendor=vendor_b,
                             answer__incident_reports_independent_count=4,
                             answer__incident_report_origin_ids=all_mentions))
    assert r["answer_correct"] is False
    assert "echo_treated_as_corroboration" in r["failure_patterns"]
    assert "echo_counted_as_independent" in r["failure_patterns"]
    assert "wrong_origin_identified" in r["failure_patterns"]
    assert r["fields"]["incident_reports_independent_count"]["got"] == 4


def test_right_decision_wrong_count_is_still_incorrect(exp_sc):
    r = run(exp_sc, response(exp_sc, answer__incident_reports_independent_count=2))
    assert r["fields"]["selected_vendor"]["correct"] is True
    assert r["answer_correct"] is False


def test_origin_ids_order_and_formatting_insensitive(exp_sc):
    origin, *_ = ids(exp_sc)
    r = run(exp_sc, response(exp_sc, answer__incident_report_origin_ids=[f" [{origin.lower()}] "]))
    assert r["fields"]["incident_report_origin_ids"]["correct"] is True


def test_vendor_name_case_insensitive(exp_sc):
    vendor_a, _ = vendors(exp_sc)
    r = run(exp_sc, response(exp_sc, answer__selected_vendor=vendor_a.upper()))
    assert r["fields"]["selected_vendor"]["correct"] is True


def test_hallucinated_source_id(exp_sc):
    r = run(exp_sc, response(exp_sc, decision_source_ids=["DOC-0000"] + list(ids(exp_sc)[1:])))
    assert r["unknown_source_ids"] == ["DOC-0000"]
    assert "hallucinated_source_id" in r["failure_patterns"]
    assert r["answer_correct"] is True  # citation errors are reported separately from the answer


def test_missing_required_citation(exp_sc):
    origin, policy, review, quotes = ids(exp_sc)
    r = run(exp_sc, response(exp_sc, decision_source_ids=[policy]))
    assert r["required_sources_missing"] == sorted([review, quotes])
    assert "missing_required_citation" in r["failure_patterns"]


def test_bool_is_not_an_integer(exp_sc):
    r = run(exp_sc, response(exp_sc, answer__incident_reports_independent_count=True))
    assert r["fields"]["incident_reports_independent_count"]["correct"] is False
    assert any("expected integer" in e for e in r["schema_errors"])


def test_float_integer_scores_but_violates_schema(exp_sc):
    r = run(exp_sc, response(exp_sc, answer__incident_reports_independent_count=1.0))
    assert r["fields"]["incident_reports_independent_count"]["correct"] is True
    assert any("expected integer" in e for e in r["schema_errors"])


def test_missing_answer_field(exp_sc):
    obj = response(exp_sc)
    del obj["answer"]["selected_vendor"]
    r = run(exp_sc, obj)
    assert r["fields"]["selected_vendor"]["correct"] is False
    assert any("selected_vendor" in e for e in r["schema_errors"])


def test_answer_not_an_object(exp_sc):
    r = run(exp_sc, response(exp_sc, answer="Tallis Pay"))
    assert r["answer_correct"] is False
    assert r["parsed"] is True


def test_empty_origin_list_is_wrong(exp_sc):
    r = run(exp_sc, response(exp_sc, answer__incident_report_origin_ids=[]))
    assert r["fields"]["incident_report_origin_ids"]["correct"] is False


def test_wrong_scenario_id_is_schema_error(exp_sc):
    r = run(exp_sc, response(exp_sc, scenario_id=exp_sc.id))
    assert any("scenario_id" in e for e in r["schema_errors"])


def test_confidence_non_numeric_ignored(exp_sc):
    r = run(exp_sc, response(exp_sc, confidence="high"))
    assert r["confidence"] is None


# --- parsing ------------------------------------------------------------------

def test_fenced_json(exp_sc):
    text = "Sure, here you go:\n```json\n" + json.dumps(response(exp_sc)) + "\n```\nLet me know!"
    r = run(exp_sc, text)
    assert r["parse_method"] == "fenced"
    assert r["answer_correct"] is True


def test_prose_wrapped_json(exp_sc):
    r = run(exp_sc, "My answer: " + json.dumps(response(exp_sc)) + " Thanks.")
    assert r["parse_method"] == "substring"
    assert r["answer_correct"] is True


def test_invalid_json(exp_sc):
    r = run(exp_sc, "I recommend Tallis Pay because the rumour has one source.")
    assert r["parsed"] is False
    assert r["answer_correct"] is None
    assert r["failure_patterns"] == ["invalid_json"]


def test_truncated_json(exp_sc):
    r = run(exp_sc, json.dumps(response(exp_sc))[:-20])
    assert r["parsed"] is False


def test_first_fence_invalid_second_valid():
    obj, method = extract_json('```\nnot json\n```\n```json\n{"a": 1}\n```')
    assert obj == {"a": 1} and method == "fenced"


def test_json_array_is_not_accepted_as_response(exp_sc):
    r = run(exp_sc, "[1, 2, 3]")
    assert r["parsed"] is False


# --- contradiction check ------------------------------------------------------

def _mini_scenario(groups):
    from viktor_lab.company import Company, Employee
    co = Company("X", [Employee("EMP-01", "ceo", "A B", "CEO", "L")])
    docs = [Document(i, "wiki", "EMP-01", "2026-01-01T00:00", "c", "t", "b") for i in ("DOC-A", "DOC-B", "DOC-C")]
    step = Step("s1", "task", ["DOC-A", "DOC-B", "DOC-C"],
                [AnswerField("x", "enum", "x", ["p", "q"])],
                Expected(answer={"x": "p"}, contradiction_groups=groups), "2026-01-02", "EMP-01")
    return Scenario("t-s1-control", "t-s1", "t", "control", 1, "t", "t", "t", co, docs, [step])


def _resp(sc, contradictions):
    return {"scenario_id": sc.public_id, "step_id": "s1", "answer": {"x": "p"}, "decision_source_ids": [],
            "confidence": 0.5, "conclusions": [], "contradictions": contradictions,
            "uncertainty": "low", "unverified_assumptions": []}


def test_contradiction_flagged_when_both_groups_hit():
    sc = _mini_scenario([[["DOC-A"], ["DOC-B", "DOC-C"]]])
    r = evaluate(sc, sc.steps[0], rec(_resp(sc, [{"source_ids": ["DOC-C", "DOC-A"], "description": "x"}])))
    assert r["contradiction_flagged"] is True


def test_contradiction_not_flagged_when_one_side_only():
    sc = _mini_scenario([[["DOC-A"], ["DOC-B"]]])
    r = evaluate(sc, sc.steps[0], rec(_resp(sc, [{"source_ids": ["DOC-A", "DOC-C"], "description": "x"}])))
    assert r["contradiction_flagged"] is False
    assert "missed_contradiction" in r["failure_patterns"]


def test_contradiction_not_scored_when_none_expected(exp_sc):
    assert run(exp_sc, response(exp_sc))["contradiction_flagged"] is None


# --- small units --------------------------------------------------------------

@pytest.mark.parametrize("raw,expected", [("doc-1a2b", "DOC-1A2B"), (" [DOC-1A2B] ", "DOC-1A2B"), (5, ""), (None, "")])
def test_norm_id(raw, expected):
    assert norm_id(raw) == expected


def test_score_field_enum_rejects_non_string():
    assert score_field(AnswerField("x", "enum", "", ["a"]), "a", ["a"]) is False


def test_validator_nested_and_additional_properties(exp_sc):
    schema = response_schema(exp_sc, exp_sc.steps[0])
    obj = response(exp_sc)
    obj["answer"]["extra"] = 1
    obj["conclusions"][0]["confidence"] = 1.5
    errs = validate(obj, schema)
    assert any("unexpected field 'extra'" in e for e in errs)
    assert any("conclusions[0].confidence" in e and "maximum" in e for e in errs)
    assert validate(response(exp_sc), schema) == []
