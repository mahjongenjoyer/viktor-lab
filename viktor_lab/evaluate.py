"""Deterministic evaluation of one response against a step's expected outcome.

No LLM is involved. Every check is a direct comparison of parsed JSON fields
with values fixed when the scenario was generated.
"""

from __future__ import annotations

from typing import Any

from .parse import extract_json
from .prompt import prompt_sha256, render_prompt, visible_doc_ids
from .scenario import AnswerField, Scenario, Step
from .schema import response_schema, validate


def norm_id(x: Any) -> str:
    """'[doc-1a2b] ' -> 'DOC-1A2B'. Non-strings become '' (and are then unknown)."""
    if not isinstance(x, str):
        return ""
    return x.strip().strip("[]").strip().upper()


def score_field(f: AnswerField, expected: Any, got: Any) -> bool:
    if f.type == "enum":
        return isinstance(got, str) and got.strip().casefold() == str(expected).casefold()
    if f.type == "integer":
        # 1.0 counts as correct here; the schema check still reports it as a type error.
        return isinstance(got, (int, float)) and not isinstance(got, bool) and got == expected
    if f.type == "source_id_set":
        return isinstance(got, list) and {norm_id(g) for g in got} == {norm_id(e) for e in expected}
    if f.type == "source_id":
        return norm_id(got) == norm_id(expected)
    raise ValueError(f.type)


def _ids(value: Any) -> list[str]:
    if isinstance(value, list):
        return [norm_id(v) for v in value]
    if isinstance(value, str):
        return [norm_id(value)]
    return []


def cited_ids(obj: dict, step: Step) -> set[str]:
    ids = set(_ids(obj.get("decision_source_ids")))
    for c in obj.get("conclusions") or []:
        if isinstance(c, dict):
            ids.update(_ids(c.get("supporting_source_ids")))
    for c in obj.get("contradictions") or []:
        if isinstance(c, dict):
            ids.update(_ids(c.get("source_ids")))
    answer = obj.get("answer") if isinstance(obj.get("answer"), dict) else {}
    for f in step.answer_fields:
        if f.type in ("source_id", "source_id_set"):
            ids.update(_ids(answer.get(f.name)))
    ids.discard("")
    return ids


def evaluate(scenario: Scenario, step: Step, record: dict, expected_prompt_hash: str | None = None) -> dict:
    exp = step.expected
    obj, method = extract_json(record["raw_response"])
    res: dict[str, Any] = {
        "scenario_id": scenario.id, "step_id": step.id, "attempt": record["attempt"],
        "pair_id": scenario.pair_id, "category": scenario.category, "variant": scenario.variant,
        "source": record["source"], "channel": record.get("channel", ""),
        "parse_method": method, "parsed": isinstance(obj, dict),
        "prompt_hash_ok": None if expected_prompt_hash is None
        else record.get("prompt_sha256") == expected_prompt_hash,
        "schema_errors": [], "fields": {}, "answer_correct": None,
        "required_sources_missing": [], "forbidden_sources_cited": [], "unknown_source_ids": [],
        "contradiction_flagged": None, "confidence": None, "uncertainty": None,
        "failure_patterns": [], "answer_raw": None,
    }
    if not isinstance(obj, dict):
        res["failure_patterns"].append("invalid_json")
        return res

    res["schema_errors"] = validate(obj, response_schema(scenario, step))
    answer = obj.get("answer") if isinstance(obj.get("answer"), dict) else {}
    fields_by_name = {f.name: f for f in step.answer_fields}
    for name, expected in exp.answer.items():
        got = answer.get(name)
        ok = score_field(fields_by_name[name], expected, got)
        res["fields"][name] = {"expected": expected, "got": got, "correct": ok}
        if not ok:
            res["failure_patterns"].append(step.failure_labels.get(name, f"wrong_{name}"))
    # A step with nothing to score (e.g. a "best guess" step that only feeds a later step) is None, not True.
    res["answer_correct"] = all(v["correct"] for v in res["fields"].values()) if res["fields"] else None
    res["answer_raw"] = answer

    decision = set(_ids(obj.get("decision_source_ids")))
    res["required_sources_missing"] = sorted(set(map(norm_id, exp.required_sources)) - decision)
    res["forbidden_sources_cited"] = sorted(set(map(norm_id, exp.forbidden_sources)) & decision)
    res["unknown_source_ids"] = sorted(cited_ids(obj, step) - {norm_id(i) for i in visible_doc_ids(scenario, step)})
    if res["forbidden_sources_cited"]:
        res["failure_patterns"].append(step.forbidden_label)
    if res["unknown_source_ids"]:
        res["failure_patterns"].append("hallucinated_source_id")
    if res["required_sources_missing"]:
        res["failure_patterns"].append("missing_required_citation")

    if exp.contradiction_groups:
        reported = [set(_ids(c.get("source_ids"))) for c in obj.get("contradictions") or [] if isinstance(c, dict)]
        flagged = all(
            any(r & {norm_id(i) for i in a} and r & {norm_id(i) for i in b} for r in reported)
            for a, b in exp.contradiction_groups
        )
        res["contradiction_flagged"] = flagged
        if not flagged:
            res["failure_patterns"].append("missed_contradiction")

    conf = obj.get("confidence")
    res["confidence"] = conf if isinstance(conf, (int, float)) and not isinstance(conf, bool) else None
    res["uncertainty"] = obj.get("uncertainty")
    return res


def evaluate_records(scenarios: dict[str, Scenario], records: list[dict], previous_lookup) -> list[dict]:
    """previous_lookup(scenario_id, attempt) -> {step_id: raw} for re-rendering injected prompts."""
    results = []
    for rec in records:
        sc = scenarios.get(rec["scenario_id"])
        if sc is None:
            raise KeyError(f"record refers to unknown scenario {rec['scenario_id']}; run `generate` first")
        step = sc.step(rec["step_id"])
        try:
            prompt = render_prompt(sc, step, previous_lookup(sc.id, rec["attempt"]))
            h = prompt_sha256(prompt)
        except ValueError:
            h = None
        results.append(evaluate(sc, step, rec, h))
    return results
