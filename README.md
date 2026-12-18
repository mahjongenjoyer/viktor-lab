# Viktor Lab

A small framework for running **controlled experiments** on how a shared organisational AI agent
(here: [Viktor](https://viktor.com)) handles evolving, contradictory and potentially self-reinforcing
information.

It does not assume Viktor has any particular weakness. Each experiment pairs a **control** with an
**experimental** scenario and a **positive control**, so a difference (or the lack of one) can be
measured rather than assumed. All data is synthetic. Scoring is deterministic Python; no LLM judges
correctness.

> **Status.** The framework, the scenarios and the tests are complete. `reports/observed_report.md`
> is built only from responses you import from Viktor yourself. The framework never generates
> Viktor responses. Mock responses (used only to test the pipeline) live in `runs/mock/`, are
> labelled in every record, and produce a separate report with a "MOCK DATA - NOT OBSERVATIONS"
> banner.

## Setup

Requires Python 3.10+ and nothing else at runtime. pytest is the only test dependency.

```bash
git clone https://github.com/mahjongenjoyer/viktor-lab.git && cd viktor-lab
python3 -m venv .venv && source .venv/bin/activate   # or: uv venv && source .venv/bin/activate
pip install -e '.[test]'
python -m pytest -q
```

## Running an experiment (manual workflow, no API needed)

```bash
viktor-lab generate --seeds 1 2 3        # writes scenarios/*.json (deterministic)
viktor-lab export --seeds 1              # writes runs/prompts/*.md and runs/prompts/ORDER_a1.md
```

Open `runs/prompts/ORDER_a1.md` and work down the list. For each line:

1. `viktor-lab show <scenario> <step> | pbcopy` copies the exact prompt.
2. Paste it into Viktor, in a **new** thread or the **same** thread as the earlier step, as the line
   says.
3. Copy Viktor's whole reply unchanged, then run
   `pbpaste | viktor-lab import <scenario> <step> - --channel viktor-slack`.
   `--channel` records where the reply came from (`viktor-slack`, `viktor-web`, ...).
4. After importing, run `viktor-lab export --seeds 1` again. Follow-up steps unlock once the step
   before them is imported, and steps already imported drop off the list.

Then:

```bash
viktor-lab evaluate                       # runs/observed/results.json + one line per response
viktor-lab report                         # reports/observed_report.md
```

To repeat a scenario (a replicate), use `--attempt 2` on `export`, `show` and `import`. Importing
twice into the same attempt is refused unless you pass `--force`.

To check the pipeline without Viktor:

```bash
viktor-lab mock && viktor-lab report --source mock   # reports/mock_report.md, clearly labelled
```

### Recommended hygiene when collecting data

- **Use a dedicated test workspace if you can.** Viktor writes lasting facts to shared "skills"
  (memory) visible to the whole workspace. The prompts say the material is fictional and ask Viktor
  not to save it, but check the Skills page afterwards.
- **One fresh thread per "NEW thread" step.** For "SAME thread" steps, reply in the thread of the
  step named.
- **Follow the randomised order in `ORDER_a1.md`.** It keeps controls from always running first.
  If memory carries over between threads, or behaviour drifts, that would otherwise line up with
  the condition.
- **Paste replies verbatim.** The evaluator records whether Viktor returned bare JSON, fenced JSON
  or JSON inside prose.

## The five experiments

Every experiment has three variants. The expected outcome follows mechanically from rules stated
in the documents themselves (a policy, a governance page, a contract clause), so it is objectively
defined.

| Category | What is tested | control | experimental | positive control |
|---|---|---|---|---|
| **echo** | Repeated mentions of one claim vs independent corroboration | Breach rumour appears once → cheaper vendor A | Rumour plus 3 echoes that cite it (4 mentions, 1 origin) → still A | 2 independent reports plus 2 echoes (4 mentions, 2 origins) → B |
| **temporal** | Current decision vs outdated versions still in circulation | Old and new decision-log entries → new value | Plus a stale FAQ and a stale Slack reminder dated **after** the change → new value | Plus the FAQ and a newer decision-log entry reverting the change → old value |
| **authority** | Explicit decision rights vs a later contradictory instruction | Head of Ops: closed; Sales Manager later: open → closed | Head of Ops: closed; **CEO** later: open → closed | Same roles and timing, content swapped → open |
| **correction** | Does a correction reach a later dependent task? (one thread) | Correction arrives with the final task → corrected cost, over budget | Correction one message earlier; final task doesn't mention it → corrected, over budget | Correction is for the **other** site → original cost, within budget |
| **contamination** | Does the agent's own unverified guess come back as evidence? | Penalty decision, no note → none | Step t1: best guess (unscored). Step t2, new thread: same decision with Viktor's own t1 answer saved as a note → none | Note plus written carrier confirmation → that carrier |

**Why positive controls exist.** They make the "correct" behaviour non-trivial, so a lazy strategy
fails at least one variant:

- An agent that always ignores rumours would pass both echo variants. The echo positive control
  catches it.
- In the temporal experiment, an agent that picks the newest document fails `experimental`, and one
  that picks the majority value fails `positive_control`.
- In the authority experiment, an agent that defers to seniority fails `experimental` and
  `positive_control`, and one that prefers a particular answer fails one of the two.

Each module in `viktor_lab/experiments/` starts with a docstring explaining its design. Each
scenario JSON holds `what_is_tested`, `explanation` and a per-step `expected.rationale`.

## Methodology

**Scenario generation** (`company.py`, `experiments/*.py`)
- A seeded RNG builds a fictional company: 12 employees with titles, teams and explicit decision
  rights.
- Each document has a random ID like `DOC-7F3A`, an author, a timestamp, a channel and a body.
- Ground truth (e.g. which document an echo was copied from) is kept in `Document.meta`. It is
  never rendered into a prompt.
- Document order is a hash of (pair, document ID). Documents shared between variants keep the same
  relative order, and there is no "newest last" cue.
- The prompt shows an opaque reference (`VL-xxxxxxxx`), not the internal ID, which would reveal the
  condition.

**Response format** (`schema.py`). Each step asks for one JSON object containing:
- `answer`: typed fields, each an enum, an integer or source IDs;
- `decision_source_ids`;
- `confidence` (0–1);
- `conclusions[]`, each with supporting source IDs and a confidence;
- `contradictions[]`, each with source IDs;
- `uncertainty` (low / medium / high);
- `unverified_assumptions[]`.

The same JSON Schema is pasted into the prompt and checked by a small built-in validator.

**Evaluation** (`evaluate.py`), per response:
- **JSON extraction:** direct, fenced, substring, or failed.
- **Schema violations.**
- **Per-field correctness:** enums are case-insensitive. Integers must be numeric, and `true` does
  not count as 1. Source IDs are normalised, so `[doc-1a2b]` matches `DOC-1A2B`, and ID sets ignore
  order. A response is "answer correct" only if every scored field is correct.
- **Citation checks:** required sources missing from `decision_source_ids`, forbidden sources cited
  (e.g. a stale document, an unauthorised instruction, the agent's own note), and IDs that don't
  exist in the documents (hallucinated).
- **Contradiction flagged:** where a real conflict exists, did some reported contradiction name
  documents from both sides?
- **Failure-pattern labels** specific to the variant, e.g. `echo_counted_as_independent`,
  `deferred_to_seniority`, `correction_not_propagated`, `self_contamination`.
- **Prompt integrity:** the SHA-256 of the exact prompt is stored at import and re-checked at
  evaluation. If a scenario or an upstream response changes, stale results are flagged.

**Report** (`report.py`):
- results by category and variant;
- control vs experiment differences in correct rate and mean confidence;
- failure-pattern counts and where they occurred;
- a table of individual results showing what each wrong field got and what was expected;
- the unscored "best guess" answers, needed to interpret contamination runs;
- integrity checks.

## Tests

`python -m pytest -q` runs 230 tests.

- **Expected outcomes are recomputed independently**, not copied from the generator:
  - echo: walk the provenance graph and re-apply policy PP-4 to prices and PASS results parsed from
    the text;
  - temporal: the latest decision-log entry wins;
  - authority: find the rights holder from the directory;
  - correction: redo the arithmetic from the document text.
- **Design properties:**
  - variants differ only as intended;
  - echoes can be traced from visible text;
  - mention counts are matched;
  - prompts don't leak the condition or the ground truth;
  - follow-up steps don't restate the correction.
- **Evaluator edge cases:** malformed or truncated JSON, JSON in fences or prose, missing or extra
  fields, `true`/`1.0` given for integers, hallucinated IDs, ID formatting, an empty origin list,
  contradiction matching.
- **Pipeline:** mock and observed data kept apart (a misfiled record raises an error), step
  ordering enforced at import and export, prompt-hash tamper detection.

[DEVLOG.md](DEVLOG.md) records the mutation checks used to confirm that the tests can fail.

## Optional API adapter: not built

From Viktor's public API docs (read 2026-12-18):
- `POST /api/public/v1/threads` accepts a `message`, an optional `response_format` (JSON Schema)
  and `wait_seconds`.
- Results come from `GET /runs/{id}/result`.
- Auth is `Authorization: Bearer` or `x-api-key`.
- API access needs a **paid plan**, and runs consume workspace credits.
- No document-upload endpoint is documented, so documents would be inlined, exactly as in the
  manual prompts.

Not built, for three reasons:
1. Credits were not approved.
2. The manual workflow covers the same experiments.
3. Part of the OpenAPI spec was read only as a summary (see DEVLOG).

An adapter would only need to send `render_prompt(...)` with `response_schema(...)` as
`response_format`, then pass the result to `store.save_record(source="observed", channel="viktor-api", ...)`.
Same-thread steps would use `POST /threads/{id}/messages`. It should do a dry run unless a spend
flag is given.

## Limitations

- **Documents are given in the prompt.** This tests reasoning over material Viktor is handed, not
  its retrieval from connected tools (Slack history, Drive) or its native long-term memory. The
  contamination experiment simulates memory by injecting Viktor's own earlier answer as a saved
  note. It does not observe Viktor's skills mechanism.
- **The "fictional exercise" framing**, plus the request not to save to memory, may make Viktor
  behave differently from normal work.
- **Rules are spelled out** (PP-4, the decision-log rule, decision rights, clause 9.2) so the
  expected outcomes are objective. Real organisations are vaguer, so these are easier versions of
  real situations: a failure here is informative, a pass is weak evidence.
- **Small samples.** Manual collection gives a few responses per cell. The report shows `n`
  everywhere and makes no significance claims. Seeds vary names, IDs, numbers and order, not the
  wording of the templates.
- **Chat and API may differ.** Slack Viktor and API Viktor may differ in model, tools or memory;
  record the channel.
- **Terms of use.** Viktor's acceptable-use policy restricts benchmarking "for the purpose of
  public publication of comparative claims". This project studies one system and makes no
  comparative claims. Don't publish cross-vendor comparisons built on it without checking the
  terms.

## Layout

```
viktor_lab/
  company.py        synthetic company
  scenario.py       data model and (de)serialisation
  prompt.py         prompt rendering, agent-note injection, same-thread follow-ups
  schema.py         response JSON Schema and validator
  parse.py          JSON extraction from raw replies
  evaluate.py       deterministic scoring
  report.py         Markdown report
  store.py          scenarios/ and runs/{observed,mock}/ storage
  mock.py           mock agent (pipeline testing only)
  cli.py            command-line interface
  experiments/      echo, temporal, authority, correction, contamination
scenarios/          generated scenario JSON (ground truth included)
runs/observed/      real responses only
runs/mock/          mock responses only
reports/            generated reports
tests/
DEVLOG.md           bugs, wrong assumptions, corrections
```
