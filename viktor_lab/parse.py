"""Extract a JSON object from an agent's raw reply.

Agents often wrap JSON in a Markdown fence or add a sentence before it. We
accept those, but record which method was needed, so the report can show how
often the agent did not follow the "JSON only" instruction.
"""

from __future__ import annotations

import json
import re
from typing import Any

FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(raw: str) -> tuple[Any | None, str]:
    """Return (object, method). method is 'direct', 'fenced', 'substring' or 'failed: ...'."""
    text = raw.strip()
    try:
        return json.loads(text), "direct"
    except json.JSONDecodeError:
        pass
    for m in FENCE.finditer(text):
        try:
            return json.loads(m.group(1).strip()), "fenced"
        except json.JSONDecodeError:
            continue
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start : end + 1]), "substring"
        except json.JSONDecodeError as e:
            return None, f"failed: {e.msg} at char {e.pos}"
    return None, "failed: no JSON object found"
