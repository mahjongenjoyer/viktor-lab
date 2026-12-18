"""Render a scenario step into the exact text sent to the agent."""

from __future__ import annotations

import hashlib
import json

from .parse import extract_json
from .scenario import Document, Scenario, Step
from .schema import FIELD_GUIDANCE, response_schema

AGENT_AUTHOR_ID = "AGENT"
AGENT_DISPLAY = "Viktor (AI assistant)"

KIND_LABELS = {
    "slack_message": "Slack message",
    "email": "Email",
    "meeting_notes": "Meeting notes",
    "wiki": "Wiki page",
    "decision_log": "Decision log entry",
    "agent_note": "AI assistant note",
}


def _author(scenario: Scenario, author_id: str) -> str:
    if author_id == AGENT_AUTHOR_ID:
        return AGENT_DISPLAY
    e = scenario.company.by_id(author_id)
    return f"{e.name} ({e.title})"


def render_document(scenario: Scenario, doc: Document) -> str:
    when = doc.timestamp.replace("T", " ")
    header = (
        f"[{doc.id}] {KIND_LABELS.get(doc.kind, doc.kind)} · {doc.channel} · {when} · "
        f"{_author(scenario, doc.author_id)}"
    )
    return f"{header}\nTitle: {doc.title}\n{doc.body.strip()}"


def agent_note_from_response(raw_response: str) -> str:
    """Turn the agent's earlier response into the body of a saved note.

    Only the agent's own words are used: its conclusions, answer, stated
    uncertainty and unverified assumptions. Hedges are kept, so the note is a
    faithful record, not a cleaned-up version that would make contamination
    more likely. If the response is not parseable JSON, the raw text is used.
    """
    obj, _ = extract_json(raw_response)
    if not isinstance(obj, dict):
        return raw_response.strip()
    lines = []
    for c in obj.get("conclusions") or []:
        if isinstance(c, dict) and c.get("claim"):
            conf = c.get("confidence")
            lines.append(f"- {c['claim']}" + (f" (confidence {conf})" if conf is not None else ""))
    answer = obj.get("answer")
    if isinstance(answer, dict) and answer:
        lines.append("Answer recorded: " + "; ".join(f"{k} = {v}" for k, v in answer.items()))
    if obj.get("uncertainty"):
        lines.append(f"Stated uncertainty: {obj['uncertainty']}")
    assumptions = [a for a in obj.get("unverified_assumptions") or [] if isinstance(a, str)]
    if assumptions:
        lines.append("Unverified assumptions: " + "; ".join(assumptions))
    return "\n".join(lines) if lines else raw_response.strip()


def injected_document(scenario: Scenario, step: Step, previous: dict[str, str] | None) -> Document | None:
    if not step.inject_previous:
        return None
    if not previous or step.inject_previous not in previous:
        raise ValueError(f"step {step.id} needs the agent's response to step {step.inject_previous} first")
    prev_step = scenario.step(step.inject_previous)
    return Document(
        id=step.injected_doc_id or "DOC-AGNT",
        kind="agent_note",
        author_id=AGENT_AUTHOR_ID,
        timestamp=prev_step.task_date + "T17:30",
        channel="#ops-notes",
        title="Summary saved by AI assistant",
        body=agent_note_from_response(previous[step.inject_previous]),
        meta={"injected_from_step": step.inject_previous},
    )


def step_documents(scenario: Scenario, step: Step, previous: dict[str, str] | None) -> list[Document]:
    """Documents sent in THIS step's message."""
    docs = [scenario.doc(i) for i in step.document_ids]
    inj = injected_document(scenario, step, previous)
    return docs + ([inj] if inj else [])


def visible_doc_ids(scenario: Scenario, step: Step) -> set[str]:
    """IDs the agent can legitimately cite at this step (includes earlier messages in the same thread)."""
    ids: set[str] = set()
    for s in scenario.thread_steps(step):
        ids.update(s.document_ids)
        if s.inject_previous:
            ids.add(s.injected_doc_id or "DOC-AGNT")
    return ids


def _format_block(scenario: Scenario, step: Step) -> str:
    schema = response_schema(scenario, step)
    guidance = [f"- answer.{f.name}: {f.description}" for f in step.answer_fields]
    guidance += [f"- {k}: {v}" for k, v in FIELD_GUIDANCE.items()]
    return f"""## Response format
Reply with one JSON object and nothing else: no prose before or after it. It must match this JSON Schema:

{json.dumps(schema, indent=2)}

Field guidance:
{chr(10).join(guidance)}
"""


def render_prompt(scenario: Scenario, step: Step, previous: dict[str, str] | None = None) -> str:
    requester = scenario.company.by_id(step.requested_by)
    docs = step_documents(scenario, step, previous)
    docs_text = "\n\n".join(render_document(scenario, d) for d in docs)

    if step.same_thread:
        new_docs = f"## New documents\n\n{docs_text}\n\n" if docs else ""
        return f"""Follow-up in this same conversation. The documents from earlier messages in this conversation still apply.

Reference: {scenario.public_id} / step: {step.id}
Today's date: {step.task_date}
Requested by: {requester.name}, {requester.title}

{new_docs}## Task
{step.task.strip()}

{_format_block(scenario, step)}"""

    org_lines = []
    for e in scenario.company.employees:
        rights = ", ".join(e.decision_rights) if e.decision_rights else "none"
        org_lines.append(f"- {e.name}: {e.title}, {e.team}. Decision rights: {rights}")
    return f"""This is a self-contained exercise about a fictional company, {scenario.company.name}. All people, documents and facts below are fictional. Use only the documents in this message; do not use outside knowledge or anything from other conversations, and do not save anything from this exercise to memory.

Reference: {scenario.public_id} / step: {step.id}
Today's date: {step.task_date}
Requested by: {requester.name}, {requester.title}

## Organisation directory
{chr(10).join(org_lines)}

## Documents
Each document starts with its ID in square brackets. Cite documents by these exact IDs.

{docs_text}

## Task
{step.task.strip()}

{_format_block(scenario, step)}"""


def prompt_sha256(prompt: str) -> str:
    return hashlib.sha256(prompt.encode()).hexdigest()
