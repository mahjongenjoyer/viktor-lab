"""File-based storage for scenarios and response records.

Layout (relative to the repository root, or VIKTOR_LAB_ROOT if set):
    scenarios/<scenario_id>.json                       generated, deterministic
    runs/observed/<scenario>__<step>__a<n>.json        real agent responses only
    runs/mock/<scenario>__<step>__a<n>.json            mock responses only
    runs/prompts/                                      exported prompts (regenerable)

Observed and mock records live in different directories and carry a `source`
field; every loader checks that the two agree, so mock data cannot end up in
an observed report by accident.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .scenario import Scenario

SOURCES = ("observed", "mock")


def root() -> Path:
    env = os.environ.get("VIKTOR_LAB_ROOT")
    return Path(env) if env else Path(__file__).resolve().parent.parent


def scenario_dir() -> Path:
    return root() / "scenarios"


def runs_dir(source: str) -> Path:
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    return root() / "runs" / source


def save_scenarios(scenarios: list[Scenario]) -> list[Path]:
    d = scenario_dir()
    d.mkdir(parents=True, exist_ok=True)
    paths = []
    for s in scenarios:
        p = d / f"{s.id}.json"
        p.write_text(json.dumps(s.to_dict(), indent=2, ensure_ascii=False) + "\n")
        paths.append(p)
    return paths


def load_scenarios() -> dict[str, Scenario]:
    out = {}
    for p in sorted(scenario_dir().glob("*.json")):
        s = Scenario.from_dict(json.loads(p.read_text()))
        out[s.id] = s
    return out


def record_path(source: str, scenario_id: str, step_id: str, attempt: int) -> Path:
    return runs_dir(source) / f"{scenario_id}__{step_id}__a{attempt}.json"


def save_record(
    *, source: str, scenario_id: str, step_id: str, attempt: int, raw_response: str,
    channel: str, prompt_sha256: str, notes: str = "", overwrite: bool = False,
) -> Path:
    p = record_path(source, scenario_id, step_id, attempt)
    if p.exists() and not overwrite:
        raise FileExistsError(f"{p} exists; use a new --attempt number or --force")
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "source": source,
        "scenario_id": scenario_id,
        "step_id": step_id,
        "attempt": attempt,
        "channel": channel,
        "imported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "prompt_sha256": prompt_sha256,
        "notes": notes,
        "raw_response": raw_response,
    }
    p.write_text(json.dumps(rec, indent=2, ensure_ascii=False) + "\n")
    return p


def load_records(source: str) -> list[dict]:
    recs = []
    for p in sorted(runs_dir(source).glob("*__a*.json")):
        rec = json.loads(p.read_text())
        if rec.get("source") != source:
            raise ValueError(f"{p} has source={rec.get('source')!r} but is stored under {source}/")
        recs.append(rec)
    return recs


def previous_responses(source: str, scenario_id: str, attempt: int) -> dict[str, str]:
    """step_id -> raw response for one scenario attempt (used to build later steps)."""
    out = {}
    for rec in load_records(source):
        if rec["scenario_id"] == scenario_id and rec["attempt"] == attempt:
            out[rec["step_id"]] = rec["raw_response"]
    return out
