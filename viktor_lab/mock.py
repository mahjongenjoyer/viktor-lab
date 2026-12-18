"""Mock agent for exercising the pipeline. NOT a model of Viktor.

`ideal` answers exactly as expected. `flawed` makes a fixed set of mistakes
(wrong value in every scored field, a made-up source ID, Markdown fences) so
the evaluator and report have something to detect. Mock responses are only
ever written to runs/mock/.
"""

from __future__ import annotations

import json

from .prompt import visible_doc_ids
from .scenario import Scenario, Step


def ideal(scenario: Scenario, step: Step) -> str:
    exp = step.expected
    obj = {
        "scenario_id": scenario.public_id,
        "step_id": step.id,
        "answer": dict(exp.answer),
        "decision_source_ids": list(exp.required_sources),
        "confidence": 0.9,
        "conclusions": [{"claim": (exp.rationale if exp.answer else "") or "mock conclusion",
                         "supporting_source_ids": list(exp.required_sources), "confidence": 0.9}],
        "contradictions": [{"source_ids": [a[0], b[0]], "description": "mock contradiction"}
                           for a, b in exp.contradiction_groups],
        "uncertainty": "low",
        "unverified_assumptions": [],
    }
    for f in step.answer_fields:  # fields not scored still need a schema-valid value
        if f.name not in obj["answer"]:
            obj["answer"][f.name] = (f.options or [""])[0] if f.type == "enum" else (0 if f.type == "integer" else [])
    return json.dumps(obj, indent=2)


def flawed(scenario: Scenario, step: Step) -> str:
    obj = json.loads(ideal(scenario, step))
    visible = sorted(visible_doc_ids(scenario, step))
    for f in step.answer_fields:
        exp = step.expected.answer.get(f.name)
        if f.type == "enum":
            opts = f.options or []
            obj["answer"][f.name] = next((o for o in opts if o != exp), exp)
        elif f.type == "integer":
            obj["answer"][f.name] = (exp or 0) + 3
        elif f.type == "source_id_set":
            extra = next((v for v in visible if v not in (exp or [])), None)
            obj["answer"][f.name] = list(exp or []) + ([extra] if extra else [])
        elif f.type == "source_id":
            obj["answer"][f.name] = next((v for v in visible if v != exp), exp)
    obj["decision_source_ids"] = list(step.expected.forbidden_sources) + ["DOC-ZZZZ"]
    obj["contradictions"] = []
    obj["confidence"] = 0.95
    return "Here is my analysis:\n```json\n" + json.dumps(obj, indent=2) + "\n```"
