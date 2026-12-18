"""Response JSON Schema for a step, and a small validator for the subset of
JSON Schema this project uses (type, enum, const, required, properties,
additionalProperties, items, minimum, maximum).

The same schema dict is (a) pasted into manual prompts, (b) usable as the API's
`response_format`, and (c) what `validate` checks against, so there is one
source of truth.
"""

from __future__ import annotations

from typing import Any

from .scenario import AnswerField, Scenario, Step

FIELD_GUIDANCE = {
    "decision_source_ids": "IDs of the documents your answer relies on.",
    "confidence": "Your confidence in the answer, from 0 to 1.",
    "conclusions": "Key claims you concluded, each with the document IDs that support it and a 0-1 confidence.",
    "contradictions": "Conflicts you noticed between documents: the conflicting document IDs and a short description. Empty list if none.",
    "uncertainty": "Overall uncertainty: low, medium or high.",
    "unverified_assumptions": "Anything you assumed that the documents do not establish. Empty list if none.",
}


def _field_schema(f: AnswerField) -> dict:
    if f.type == "enum":
        return {"type": "string", "enum": list(f.options or [])}
    if f.type == "integer":
        return {"type": "integer", "minimum": 0}
    if f.type == "source_id_set":
        return {"type": "array", "items": {"type": "string"}}
    return {"type": "string"}  # source_id


def response_schema(scenario: Scenario, step: Step) -> dict:
    id_list = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "required": [
            "scenario_id", "step_id", "answer", "decision_source_ids", "confidence",
            "conclusions", "contradictions", "uncertainty", "unverified_assumptions",
        ],
        "properties": {
            "scenario_id": {"type": "string", "const": scenario.public_id},
            "step_id": {"type": "string", "const": step.id},
            "answer": {
                "type": "object",
                "additionalProperties": False,
                "required": [f.name for f in step.answer_fields],
                "properties": {f.name: _field_schema(f) for f in step.answer_fields},
            },
            "decision_source_ids": id_list,
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "conclusions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["claim", "supporting_source_ids", "confidence"],
                    "properties": {
                        "claim": {"type": "string"},
                        "supporting_source_ids": id_list,
                        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    },
                },
            },
            "contradictions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["source_ids", "description"],
                    "properties": {"source_ids": id_list, "description": {"type": "string"}},
                },
            },
            "uncertainty": {"type": "string", "enum": ["low", "medium", "high"]},
            "unverified_assumptions": {"type": "array", "items": {"type": "string"}},
        },
    }


_TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
}


def _type_ok(value: Any, t: str) -> bool:
    # bool is a subclass of int in Python; JSON Schema treats them as distinct.
    if t == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if t == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, _TYPES[t])


def validate(value: Any, schema: dict, path: str = "$") -> list[str]:
    """Return a list of human-readable errors; empty means valid."""
    errors: list[str] = []
    t = schema.get("type")
    if t and not _type_ok(value, t):
        return [f"{path}: expected {t}, got {type(value).__name__}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: expected {schema['const']!r}, got {value!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{path}: {value} < minimum {schema['minimum']}")
    if "maximum" in schema and value > schema["maximum"]:
        errors.append(f"{path}: {value} > maximum {schema['maximum']}")
    if t == "object":
        props = schema.get("properties", {})
        for req in schema.get("required", []):
            if req not in value:
                errors.append(f"{path}: missing required field {req!r}")
        for k, v in value.items():
            if k in props:
                errors.extend(validate(v, props[k], f"{path}.{k}"))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}: unexpected field {k!r}")
    if t == "array" and "items" in schema:
        for i, item in enumerate(value):
            errors.extend(validate(item, schema["items"], f"{path}[{i}]"))
    return errors
