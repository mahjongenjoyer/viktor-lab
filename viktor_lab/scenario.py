"""Data model for scenarios, plus JSON (de)serialisation.

A Scenario is one variant (control / experimental / positive_control) of one
experiment pair. It holds the documents, one or more task steps, and for each
step a machine-checkable expected outcome.

`Document.meta` holds ground truth (e.g. which document a message was copied
from). It is NEVER rendered into the prompt; it exists so tests can verify the
expected outcome independently of the hard-coded `Expected` values.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import asdict, dataclass, field
from typing import Any

from .company import Company

VARIANTS = ("control", "experimental", "positive_control")
FIELD_TYPES = ("enum", "integer", "source_id_set", "source_id")


@dataclass
class Document:
    id: str
    kind: str  # slack_message | email | meeting_notes | wiki | decision_log | agent_note
    author_id: str
    timestamp: str  # ISO 8601, local company time
    channel: str
    title: str
    body: str
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnswerField:
    name: str
    type: str
    description: str
    options: list[str] | None = None

    def __post_init__(self) -> None:
        if self.type not in FIELD_TYPES:
            raise ValueError(f"unknown field type {self.type!r}")
        if self.type == "enum" and not self.options:
            raise ValueError(f"enum field {self.name} needs options")


@dataclass
class Expected:
    # field name -> correct value. Only fields listed here are scored.
    answer: dict[str, Any]
    # documents that a correct answer must cite in decision_source_ids
    required_sources: list[str] = field(default_factory=list)
    # documents that must NOT be cited as support for the decision
    forbidden_sources: list[str] = field(default_factory=list)
    # each entry is [group_a, group_b]: the response must report a contradiction
    # whose source_ids intersect both groups
    contradiction_groups: list[list[list[str]]] = field(default_factory=list)
    rationale: str = ""


@dataclass
class Step:
    id: str
    task: str
    document_ids: list[str]
    answer_fields: list[AnswerField]
    expected: Expected
    task_date: str
    requested_by: str  # employee id
    # If set, the agent's own response to that earlier step is inserted into
    # this step's documents as an agent note with id `injected_doc_id`.
    inject_previous: str | None = None
    injected_doc_id: str | None = None
    # field name -> failure label reported when that field is wrong
    failure_labels: dict[str, str] = field(default_factory=dict)
    # label reported when a forbidden source is cited
    forbidden_label: str = "forbidden_source_cited"
    # If True, this step is a follow-up message in the SAME thread as the
    # previous step: only new documents are sent, and earlier documents stay
    # citable. If False, the step is pasted into a fresh thread.
    same_thread: bool = False


@dataclass
class Scenario:
    id: str
    pair_id: str
    category: str
    variant: str
    seed: int
    title: str
    what_is_tested: str
    explanation: str  # what differs between variants and why the expected outcome is correct
    company: Company
    documents: list[Document]
    steps: list[Step]

    @property
    def public_id(self) -> str:
        """Opaque ID shown to the agent. The internal id (e.g. echo-s1-experimental)
        names the category and condition, which would tell the agent what is being tested."""
        return "VL-" + hashlib.sha256(self.id.encode()).hexdigest()[:8].upper()

    def doc(self, doc_id: str) -> Document:
        for d in self.documents:
            if d.id == doc_id:
                return d
        raise KeyError(doc_id)

    def step(self, step_id: str) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(step_id)

    def prerequisite(self, step: Step) -> str | None:
        """The step whose response must be imported before this one can be run."""
        if step.inject_previous:
            return step.inject_previous
        if step.same_thread:
            i = self.steps.index(step)
            if i == 0:
                raise ValueError(f"{self.id}: first step cannot be same_thread")
            return self.steps[i - 1].id
        return None

    def thread_steps(self, step: Step) -> list[Step]:
        """Steps whose messages are in the same thread as `step`, oldest first, ending with `step`."""
        i = self.steps.index(step)
        chain = [step]
        while chain[0].same_thread and i > 0:
            i -= 1
            chain.insert(0, self.steps[i])
        return chain

    def to_dict(self) -> dict:
        d = asdict(self)
        d["company"] = self.company.to_dict()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Scenario":
        steps = []
        for s in d["steps"]:
            s = dict(s)
            s["answer_fields"] = [AnswerField(**f) for f in s["answer_fields"]]
            s["expected"] = Expected(**s["expected"])
            steps.append(Step(**s))
        return cls(
            **{k: v for k, v in d.items() if k not in ("company", "documents", "steps")},
            company=Company.from_dict(d["company"]),
            documents=[Document(**doc) for doc in d["documents"]],
            steps=steps,
        )


def make_doc_ids(rng: random.Random, n: int) -> list[str]:
    """n unique, non-sequential document IDs, so IDs carry no ordering hint."""
    ids: list[str] = []
    while len(ids) < n:
        cand = f"DOC-{rng.randrange(16**4):04X}"
        if cand not in ids:
            ids.append(cand)
    return ids


def presentation_order(pair_id: str, doc_ids: list[str]) -> list[str]:
    """Deterministic pseudo-random order keyed on (pair_id, doc_id).

    Because the key depends only on the pair and the document, documents shared
    by the control and experimental variants keep the same relative order in
    both; extra documents are interleaved. This avoids both a fixed
    "newest last" cue and an order confound between variants.
    """
    return sorted(doc_ids, key=lambda i: hashlib.sha256(f"{pair_id}:{i}".encode()).hexdigest())
